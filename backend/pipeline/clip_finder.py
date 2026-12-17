"""One-pass clip finding for fast output: the whole transcript in, finished clips out.

The legacy pipeline (outline → timeline → scoring → titles) was built for small context windows:
the transcript was cut into 5000-character chunks and each chunk went through four calls, with
JSON repair and mechanical length fixes in between (a 20 s range stretched to the 90 s minimum).
Today's models read a two-hour transcript at once, so one call returns complete clips — rows
from the question's start to the end of its answer, with title, reason and score.

Rows go to the model as `id|time|text` lines (no SRT timestamps: ~40 % fewer tokens). Long
videos are split into ~60-minute windows with overlap, analysed in parallel; overlapping picks
across windows are deduplicated. Local models (Ollama, LM Studio, a local/LAN compatible server)
usually run with a much smaller context, so they get ~20-minute / 12K-character windows instead
(RC156 Win QA #14b); cloud windows are unchanged. Every clip is validated, snapped by `refine_timeline` and
selected by `select_clips` exactly like the legacy path, and returned in the legacy
`titled_clips` shape so studio and the clip database are unchanged. Raises `ClipFinderError`
when nothing valid comes back, so the caller can fall back to the legacy steps.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.job_budget import JobDurationExceeded, clip_job_read_timeout, promote_if_budget_spent
from backend.core.llm_retry import backoff_seconds, classify_for_retry
from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted, checkpoint

from .quality import (
    DurationProfile, SHORT_MIN_CLIP_SEC, profile_from_srt, refine_timeline,
    save_profile, save_report, select_clips, to_seconds, to_srt_time,
)

logger = logging.getLogger(__name__)

WINDOW_SEC = 60 * 60
OVERLAP_SEC = 4 * 60
WINDOW_CHARS = 70_000     # keep one request well inside a 128K-token context
DUPLICATE_OVERLAP = 0.5   # picks sharing more than half of the shorter one are the same moment
CJK = re.compile(r'[\u4e00-\u9fff]')


def short_video_profile(profile: DurationProfile) -> DurationProfile:
    """Clip lengths for short-video platforms.

    The legacy long-video tier (90 s minimum, 2–6 min target) was a podcast-clip rule; padding a
    60 s answer to 90 s drags in the next question. Short sources keep their own tighter tier.
    """
    if profile.tier == 'short':
        return profile
    return dataclasses.replace(profile, min_clip_sec=60, target_clip_sec=(90, 180), max_clip_sec=300)


class ClipFinderError(RuntimeError):
    pass


@dataclasses.dataclass(frozen=True)
class WindowSize:
    seconds: float
    overlap: float
    chars: int
    kind: str


CLOUD_WINDOW = WindowSize(WINDOW_SEC, OVERLAP_SEC, WINDOW_CHARS, 'cloud')
# Local servers often default to a 4–8K context (Ollama num_ctx, LM Studio context length) and
# silently drop the start of a longer prompt. ~12K characters is ~8K tokens of transcript, which
# with the instructions and the answer fits a 16K context; the UI asks local users for >= 16384.
# The overlap keeps the cloud ratio (4 min per 60 min).
LOCAL_WINDOW_SEC = 20 * 60
LOCAL_WINDOW = WindowSize(LOCAL_WINDOW_SEC, OVERLAP_SEC * LOCAL_WINDOW_SEC / WINDOW_SEC, 12_000, 'local')
_MIN_LOCAL_CHARS = 800
_OLLAMA_PROBE_TIMEOUT_SEC = 1.5


def _normalize_ollama_model_name(name: str) -> str:
    """Resolve an omitted Ollama tag to `:latest` (ignoring colons in registry host:port)."""
    cleaned = name.strip().lower()
    if not cleaned:
        return ''
    last_segment = cleaned.rsplit('/', 1)[-1]
    return cleaned if ':' in last_segment else f'{cleaned}:latest'


_OLLAMA_COLD_DEFAULT_CTX = 4_096


def _parse_ollama_num_ctx(parameters: object) -> int | None:
    if not isinstance(parameters, str):
        return None
    for line in parameters.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0].lower() == 'num_ctx' and parts[1].isdigit():
            val = int(parts[1])
            if val > 0:
                return val
    return None


def _parse_ollama_model_info_ctx(model_info: object) -> int | None:
    if not isinstance(model_info, dict):
        return None
    for key, val in model_info.items():
        if isinstance(key, str) and key.endswith('.context_length') and isinstance(val, int) and val > 0:
            return val
    return None


def _local_probe_root(base_url: str) -> str | None:
    from urllib.parse import urlsplit
    try:
        parsed = urlsplit(base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            return None
        host = parsed.hostname or ''
        port = parsed.port
    except ValueError:
        return None
    if host.lower() == 'localhost':
        port_part = f':{port}' if port else ''
        return f'{parsed.scheme}://127.0.0.1{port_part}'
    return f'{parsed.scheme}://{parsed.netloc}'


def _safe_url_port(base_url: str) -> int | None:
    from urllib.parse import urlsplit
    try:
        return urlsplit(base_url).port
    except ValueError:
        return None


def _lmstudio_context_length(base_url: str, raw_target: str) -> int:
    """Best-effort read of LM Studio's actively loaded context length via /api/v0/models, else safe 4K default."""
    root = _local_probe_root(base_url) if base_url else None
    if root:
        try:
            import httpx
            resp = httpx.get(f'{root}/api/v0/models', timeout=_OLLAMA_PROBE_TIMEOUT_SEC, trust_env=False)
            if resp.status_code == 200:
                payload = resp.json() or {}
                models = payload.get('data') if isinstance(payload, dict) else None
                if isinstance(models, list):
                    target = raw_target.strip().lower()
                    matched = None
                    for item in models:
                        if not isinstance(item, dict):
                            continue
                        mid = str(item.get('id') or '').strip().lower()
                        if target and mid == target:
                            matched = item
                            break
                        if not target and item.get('state') == 'loaded':
                            matched = item
                            break
                    if matched is not None and matched.get('state') == 'loaded':
                        for key in ('loaded_context_length', 'context_length'):
                            val = matched.get(key)
                            if isinstance(val, int) and val > 0:
                                return val
        except Exception:  # noqa: BLE001 - best-effort local probe
            pass
    return _OLLAMA_COLD_DEFAULT_CTX


def _ollama_context_length(settings: dict[str, Any]) -> int | None:
    """Best-effort read of local Ollama / LM Studio context_length.

    Returns ``_OLLAMA_COLD_DEFAULT_CTX`` (4096) when an Ollama or LM Studio server's
    active context cannot be verified, preventing 12K-char prompts from overflowing a 4K window.
    """
    import os

    preset = str(settings.get('llm_provider_preset') or settings.get('connection_provider') or '').strip().lower()
    base_url = str(settings.get('openai_base_url') or settings.get('base_url') or '').strip()
    raw_target = str(settings.get('model_name') or settings.get('model') or '').strip()
    port = _safe_url_port(base_url) if base_url else None
    is_ollama = preset == 'ollama' or (preset != 'lmstudio' and port == 11434)
    is_lmstudio = preset == 'lmstudio' or (not is_ollama and port == 1234)
    if is_lmstudio:
        return _lmstudio_context_length(base_url, raw_target)
    if not is_ollama:
        return None
    target_model = _normalize_ollama_model_name(raw_target)
    raw_env = os.environ.get('OLLAMA_CONTEXT_LENGTH', '').strip()
    env_ctx = int(raw_env) if raw_env.isdigit() and int(raw_env) > 0 else None
    root = _local_probe_root(base_url) if base_url else None
    if root:
        try:
            import httpx
            resp = httpx.get(f'{root}/api/ps', timeout=_OLLAMA_PROBE_TIMEOUT_SEC, trust_env=False)
            if resp.status_code == 200:
                models = (resp.json() or {}).get('models') or []
                matched = None
                if isinstance(models, list):
                    if target_model:
                        for item in models:
                            if not isinstance(item, dict):
                                continue
                            name = _normalize_ollama_model_name(str(item.get('name') or item.get('model') or ''))
                            if name == target_model:
                                matched = item
                                break
                    elif len(models) == 1 and isinstance(models[0], dict):
                        matched = models[0]
                if matched is not None:
                    ctx = matched.get('context_length')
                    if isinstance(ctx, int) and ctx > 0:
                        return ctx
                # Model is not currently loaded (cold); query /api/show for Modelfile num_ctx
                # or cap at Ollama's cold runtime default when OLLAMA_CONTEXT_LENGTH is unset.
                if raw_target:
                    show = httpx.post(
                        f'{root}/api/show',
                        json={'model': raw_target},
                        timeout=_OLLAMA_PROBE_TIMEOUT_SEC,
                        trust_env=False,
                    )
                    if show.status_code == 200:
                        payload = show.json() or {}
                        param_ctx = _parse_ollama_num_ctx(payload.get('parameters'))
                        if param_ctx is not None:
                            return param_ctx
                        if env_ctx is not None:
                            return env_ctx
                        arch_ctx = _parse_ollama_model_info_ctx(payload.get('model_info'))
                        return min(arch_ctx, _OLLAMA_COLD_DEFAULT_CTX) if arch_ctx else _OLLAMA_COLD_DEFAULT_CTX
        except Exception:  # noqa: BLE001 - best-effort local probe
            pass
    return env_ctx if env_ctx is not None else _OLLAMA_COLD_DEFAULT_CTX


def _local_window_for_settings(settings: dict[str, Any]) -> WindowSize:
    """Shrink LOCAL_WINDOW.chars when Ollama reports a smaller active context_length (e.g. 4096)."""
    ctx = _ollama_context_length(settings)
    if ctx is None or ctx >= 16_384:
        return LOCAL_WINDOW
    # Reserve ~1,500 tokens for instructions + JSON reply, and ~1.6 chars/token for CJK+EN subtitles.
    safe_chars = max(_MIN_LOCAL_CHARS, min(LOCAL_WINDOW.chars, int((ctx - 1_500) * 1.6)))
    if safe_chars >= LOCAL_WINDOW.chars:
        return LOCAL_WINDOW
    scale = safe_chars / LOCAL_WINDOW.chars
    scaled_seconds = max(60.0, round(LOCAL_WINDOW.seconds * scale, 1))
    scaled_overlap = max(3.0, round(LOCAL_WINDOW.overlap * scale, 1))
    return WindowSize(scaled_seconds, scaled_overlap, safe_chars, 'local')


def window_size() -> WindowSize:
    """LOCAL_WINDOW while a local model is the analysis model, CLOUD_WINDOW otherwise (or when unsure)."""
    try:
        from backend.core.llm_manager import get_llm_manager
        from backend.core.local_presets import is_local_model
        manager = get_llm_manager()
        manager.get_current_provider_info()  # picks up a model switched in settings since the last call
        if is_local_model(manager.settings):
            return _local_window_for_settings(manager.settings)
        return CLOUD_WINDOW
    except Exception as error:  # noqa: BLE001 - unknown provider: keep the established cloud windows
        logger.debug('Clip finder window size falls back to cloud: %s', error)
        return CLOUD_WINDOW


PROMPT = (
    '你是短视频主编，要从一段访谈/播客/演讲的完整字幕里，挑出所有值得单独发布成短视频的片段。\n'
    'rows 每行是「行号|开始时间|文本」，已按时间排序（字幕常被切成半句）。\n'
    '挑选标准：信息价值（独到见解、硬核信息）、情感共鸣（观点鲜明、引发强烈情绪）、传播潜力（金句、可讨论）、结构完整。\n'
    '切点规则（最重要）：每个片段是一个完整的问答或完整的观点——从问题或观点的第一句开始，到当前回答或观点真正收束的那一行才结束；'
    'end（含 end 行）必须是当前回答/观点的最后一句收尾行，严禁把主持人的下一个提问（即使没有问号，如「那个是哪一年…」「Do you expect…」）、'
    '新话题起手句（如「另外还有一个…」「Another version of this…」）或没说完的半句话选进 end。\n'
    '时长：每段 {min_sec}–{max_sec} 秒，最好 {target_lo}–{target_hi} 秒（片段实际结束于 end 行的结束时间，切勿把下一行选作 end）；'
    '一个回答讲完就立刻收尾，绝不要为了凑时长带进下一个问题或下一段开头；太长就在自然收束句处拆开。\n'
    '{long_rule}'
    '数量：这段字幕里挑 {count_lo}–{count_hi} 个，宁缺毋滥，片段之间不要重叠。\n'
    '每个片段给出：start / end（起止行号，含 end 行，end 即最后保留行）、title（无论原文是什么语言都用中文写爆款标题，≤20 字，忠于原文、不夸张不编造）、'
    'reason（中文推荐理由，15–30 字，点出最核心的亮点）、score（0.0–1.0，综合爆款潜力，0.7 以上才算值得发）。\n'
    '只返回 JSON：{{"clips":[{{"start":0,"end":0,"title":"...","reason":"...","score":0.0}}]}}'
)


MINIMAL_PROMPT = (
    '从字幕行(行号|时间|文本)选 {count_lo}-{count_hi} 个片段（{min_sec}-{max_sec} 秒）。\n'
    '{long_rule}'
    '只输出严格 JSON，不要其他文字：{{"clips":[{{"start":0,"end":10,"title":"中文标题","reason":"核心亮点","score":0.8}}]}}'
)


def _clock(sec: float) -> str:
    sec = int(sec)
    return f'{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}' if sec >= 3600 else f'{sec // 60}:{sec % 60:02d}'


def windows(rows: list[dict[str, Any]], size: WindowSize = CLOUD_WINDOW) -> list[tuple[int, int]]:
    """[first, last] row index ranges: ~size.seconds each, size.overlap shared, under size.chars."""
    if not rows:
        return []
    out, first = [], 0
    while first < len(rows):
        start, chars, last = rows[first]['start'], 0, first
        while last + 1 < len(rows) and rows[last + 1]['end'] - start <= size.seconds and chars + len(rows[last + 1]['text']) <= size.chars:
            last += 1
            chars += len(rows[last]['text'])
        out.append((first, last))
        if last + 1 >= len(rows):
            break
        back = last
        while back > first and rows[last]['end'] - rows[back]['start'] < size.overlap:
            back -= 1
        first = max(back, first + 1)
    return out


def _parse_row_index(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r'-?\d+(?:\.0+)?', text):
            return int(float(text))
    return None


def _window_is_cjk(rows: list[dict[str, Any]], first: int, last: int) -> bool:
    span = max(1, last - first + 1)
    cjk_rows = sum(1 for i in range(first, last + 1) if CJK.search(str(rows[i].get('text') or '')))
    return cjk_rows * 4 >= span


def _parse(raw: Any, first: int, last: int, rows, profile: DurationProfile) -> list[dict[str, Any]]:
    if isinstance(raw, str):
        from backend.pipeline.json_salvage import salvage_json_payload
        raw = salvage_json_payload(raw)
    items = (raw or {}).get('clips') if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError('response has no clips list')
    min_allowed = min(profile.min_clip_sec * 0.5, 20.0) if profile.min_clip_sec >= 20 else profile.min_clip_sec * 0.5
    clips = []
    soft_clips = []
    for item in items:
        if not isinstance(item, dict):
            continue
        start = _parse_row_index(item.get('start') if 'start' in item else (item.get('start_row') if 'start_row' in item else item.get('start_line')))
        end = _parse_row_index(item.get('end') if 'end' in item else (item.get('end_row') if 'end_row' in item else item.get('end_line')))
        title = re.sub(r'[*_`#]+', '', str(item.get('title') or '')).strip()
        if start is None or end is None or not title:
            continue
        if first - 2 <= start < first:
            start = first
        if last < end <= last + 2:
            end = last
        if not first <= start <= end <= last:
            continue
        length = rows[end]['end'] - rows[start]['start']
        try:
            score = max(0.0, min(1.0, float(item.get('score'))))
        except (TypeError, ValueError):
            score = 0.5
        row_clip = {'start_row': start, 'end_row': end, 'title': title[:60],
                    'reason': str(item.get('reason') or '').strip()[:120], 'score': score}
        if length < min_allowed or length > profile.max_clip_sec * 1.5:
            # Keep soft candidates (>= 5s) so valid LLM output is never discarded to empty.
            if length >= 5.0:
                soft_clips.append(row_clip)
            continue
        clips.append(row_clip)
    if not clips and soft_clips:
        clips = sorted(soft_clips, key=lambda c: c['score'], reverse=True)[:5]
    if items and not clips:
        raise ValueError('no valid clips in response')
    if clips and _window_is_cjk(rows, first, last) and sum(bool(CJK.search(c['title'])) for c in clips) < len(clips) / 2:
        raise ValueError('title 与 reason 必须用中文写')
    return clips


def _dedupe(clips: list[dict[str, Any]], rows) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for clip in sorted(clips, key=lambda c: c['score'], reverse=True):
        s, e = rows[clip['start_row']]['start'], rows[clip['end_row']]['end']
        duplicate = False
        for other in kept:
            os_, oe = rows[other['start_row']]['start'], rows[other['end_row']]['end']
            shared = min(e, oe) - max(s, os_)
            if shared > DUPLICATE_OVERLAP * min(e - s, oe - os_):
                duplicate = True
                break
        if not duplicate:
            kept.append(clip)
    return sorted(kept, key=lambda c: c['start_row'])


def _window_count(profile: DurationProfile, share: float) -> tuple[int, int]:
    lo, hi = profile.topics_hint
    return max(1, round(lo * share)), max(2, round(hi * share))


def _platform_rule(platform_min_sec: float | None, platform_min_label: str) -> str:
    """One sentence naming a long-form platform's hard minimum. Empty when no long platform was requested."""
    if not platform_min_sec:
        return ''
    label = platform_min_label or '长视频平台'
    return (
        f'平台时长：{label}要求至少一条片段不少于 {int(platform_min_sec)} 秒，且整段落在素材时长之内；'
        '其余片段仍按上面的短视频时长挑选，不要把所有片段都拉到这个长度。\n'
    )


def _wait_before_retry(seconds: float, stopped: threading.Event) -> None:
    """Observe user cancellation and the job cap even during a long Retry-After."""
    deadline = time.monotonic() + seconds
    while True:
        checkpoint()
        remaining = deadline - time.monotonic()
        if remaining <= 0 or stopped.wait(min(0.2, remaining)):
            return


def find_clips(srt_entries: list[dict[str, Any]], call, *, threshold: float, metadata_dir: Path | None = None,
               window: WindowSize | None = None, platform_min_sec: float | None = None,
               platform_min_label: str = '') -> list[dict[str, Any]]:
    """Titled clips (legacy `step4_titles.json` shape) from one pass over the transcript.

    `window` defaults to `window_size()` (smaller windows for local models)."""
    from .concurrency import map_chunks
    from . import shard_cache
    call, cache_route = shard_cache.pin_call_route(call)
    rows = [{'start': to_seconds(e['start_time']), 'end': to_seconds(e['end_time']), 'text': str(e.get('text') or '').strip()}
            for e in srt_entries if str(e.get('text') or '').strip()]
    if not rows:
        raise ClipFinderError('字幕为空')
    from backend.core.job_budget import adapt_clip_job_for_duration, touch_clip_job_progress
    profile = short_video_profile(profile_from_srt(srt_entries))
    total = max(rows[-1]['end'] - rows[0]['start'], 1.0)
    adapt_clip_job_for_duration(total)
    window = window or window_size()
    is_local_win = getattr(window, 'kind', 'cloud') == 'local'
    spans = windows(rows, window)
    max_local_windows = 12
    if is_local_win and len(spans) > max_local_windows:
        step = (len(spans) - 1) / float(max_local_windows - 1)
        sampled_indices = sorted({int(round(i * step)) for i in range(max_local_windows)})
        spans = [spans[idx] for idx in sampled_indices]
    span_index = {span: index for index, span in enumerate(spans)}
    stopped = threading.Event()
    failures: list[Exception] = []
    failure_lock = threading.Lock()
    local_retry_count = 0
    max_local_total_retries = 6

    multi_window = len(spans) > 1
    max_format_attempts = 1 if is_local_win else 2
    max_transport_retries = 1 if is_local_win else 3
    max_split_depth = 1 if is_local_win else 2
    max_context_split_depth = 2 if is_local_win else 4

    def _consume_local_retry_budget() -> bool:
        nonlocal local_retry_count
        if not is_local_win:
            return True
        with failure_lock:
            if local_retry_count >= max_local_total_retries:
                return False
            local_retry_count += 1
            return True
    _TRUNCATED_REASONS = frozenset({'length', 'max_tokens', 'max_output_tokens'})
    _CONTEXT_TOKENS = (
        'context length', 'maximum context', 'context_length_exceeded',
        'prompt is too long', 'request entity too large', 'request too large', 'payload too large',
        'token limit', 'too many tokens', 'exceeds the maximum', 'input is too long',
    )
    _MODERATION_TOKENS = (
        'data_inspection_failed', 'inappropriate content', 'content_filter',
        'content_policy', 'safety', 'recitation', 'blockreason', 'prohibited_content',
    )

    def _error_blob(error: BaseException) -> str:
        from backend.core.upstream_errors import http_error_parts
        _st, body = http_error_parts(error)
        return f'{error} {body}'.lower()

    def _is_context_too_long(error: BaseException, status: int | None) -> bool:
        if status == 413:
            return True
        if status in (400, None):
            blob = _error_blob(error)
            return any(tok in blob for tok in _CONTEXT_TOKENS)
        return False

    def _is_content_filtered(error: BaseException, status: int | None) -> bool:
        if status in (400, 200, None):
            blob = _error_blob(error)
            return any(tok in blob for tok in _MODERATION_TOKENS)
        return False

    def _split_and_run(first: int, last: int, depth: int):
        mid = (first + last) // 2
        if mid <= first or mid >= last:
            return None
        logger.info('Clip finder splitting window %s-%s into %s-%s and %s-%s (depth %d)', first, last, first, mid, mid + 1, last, depth + 1)
        left = run_window((first, mid), depth + 1)
        right = run_window((mid + 1, last), depth + 1)
        combined = [*(left or ()), *(right or ())]
        return combined or None

    def run_window(span, depth: int = 0):
        first, last = span
        share = min(1.0, (rows[last]['end'] - rows[first]['start']) / total)
        count_lo, count_hi = _window_count(profile, share)
        prompt = PROMPT.format(min_sec=profile.min_clip_sec, max_sec=profile.max_clip_sec, target_lo=profile.target_clip_sec[0],
                               target_hi=profile.target_clip_sec[1], count_lo=count_lo, count_hi=count_hi,
                               long_rule=_platform_rule(platform_min_sec, platform_min_label))
        minimal_prompt = MINIMAL_PROMPT.format(
            min_sec=profile.min_clip_sec,
            max_sec=profile.max_clip_sec,
            count_lo=count_lo,
            count_hi=count_hi,
            long_rule=_platform_rule(platform_min_sec, platform_min_label),
        )
        active_prompt = minimal_prompt if is_local_win else prompt
        payload = {'rows': '\n'.join(f"{i}|{_clock(rows[i]['start'])}|{rows[i]['text']}" for i in range(first, last + 1))}
        cache_generation = shard_cache.generation(metadata_dir) if metadata_dir is not None else None
        logical_key = shard_cache.make_key(
            engine='legacy_clip',
            engine_version=1,
            source=rows,
            prompt=active_prompt,
            payload=payload,
            window={
                'index': span_index.get(span, -1),
                'first_row': first,
                'last_row': last,
                'content_hash': shard_cache.digest(rows[first:last + 1]),
            },
            route=cache_route,
            generation=cache_generation,
        )

        def cached_validate(value):
            if not isinstance(value, list):
                raise ValueError('cached clip result is not a list')
            return _parse(
                json.dumps(value, ensure_ascii=False),
                first,
                last,
                rows,
                profile,
            )

        if metadata_dir is not None:
            cached_window = shard_cache.load(
                metadata_dir,
                logical_key,
                validate=cached_validate,
            )
            if cached_window is not None:
                touch_clip_job_progress()
                return cached_window
        format_attempts = 0
        transport_retries = 0
        while True:
            if stopped.is_set():
                raise failures[0]
            checkpoint()
            try:
                from backend.core import llm_usage
                from backend.core.llm_degrade import fail_fast_on_timeout
                llm_usage.set_last_finish_reason(None)
                with fail_fast_on_timeout(depth < max_split_depth and last - first >= 4):
                    raw = call(active_prompt, payload)
                try:
                    parsed_window = _parse(raw, first, last, rows, profile)
                    if metadata_dir is not None:
                        shard_cache.store(
                            metadata_dir,
                            logical_key,
                            parsed_window,
                            validate=cached_validate,
                        )
                    touch_clip_job_progress()
                    return parsed_window
                except ValueError as error:
                    raise ModelResponseInvalid(str(error)) from error
            except ModelResponseInvalid:
                from backend.core import llm_usage
                if (
                    llm_usage.last_finish_reason() in _TRUNCATED_REASONS
                    and depth < max_split_depth
                    and last - first >= 4
                    and _consume_local_retry_budget()
                ):
                    return _split_and_run(first, last, depth)
                format_attempts += 1
                logger.warning('Clip finder window %s-%s has invalid output (attempt %d)', first, last, format_attempts)
                if format_attempts >= max_format_attempts or not _consume_local_retry_budget():
                    return None
                # Retry with ultra-compact prompt so smaller local/relay models reliably emit valid JSON.
                active_prompt = minimal_prompt
                payload = {**payload, 'previous_error': '上一次返回不合格。请严格按格式、行号和中文标题要求重新返回。'}
            except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted):
                raise
            except Exception as error:
                # HTTP/transport failures never become format repairs or legacy fallback.
                # Keep the same error object so redacted request attribution survives.
                promote_if_budget_spent(error)
                info, status, retry_after = classify_for_retry(error)
                if _is_context_too_long(error, status):
                    if depth < max_context_split_depth and last - first >= 4 and _consume_local_retry_budget():
                        return _split_and_run(first, last, depth)
                    if multi_window or depth > 0 or is_local_win:
                        logger.warning('Clip finder window %s-%s exceeded context length after split budget exhausted; dropping window only', first, last)
                        with failure_lock:
                            transient_failures.append(error)
                        return None
                    raise
                if info.error_type.value == 'timeout' and depth < max_split_depth and last - first >= 4 and _consume_local_retry_budget():
                    logger.warning('Clip finder window %s-%s timed out; splitting into smaller halves', first, last)
                    return _split_and_run(first, last, depth)
                if _is_content_filtered(error, status) and (multi_window or depth > 0):
                    logger.warning('Clip finder window %s-%s blocked by content moderation; skipping window', first, last)
                    return None
                if not info.retryable:
                    raise
                if transport_retries >= max_transport_retries or not _consume_local_retry_budget():
                    if multi_window or depth > 0 or is_local_win:
                        logger.warning('Clip finder window %s-%s exhausted transient retries; dropping window only', first, last)
                        with failure_lock:
                            transient_failures.append(error)
                        return None
                    raise
                delay = backoff_seconds(retry_after, transport_retries)
                transport_retries += 1
                _wait_before_retry(clip_job_read_timeout(delay), stopped)

    transient_failures: list[Exception] = []

    def one(span):
        try:
            return run_window(span)
        except Exception as error:
            with failure_lock:
                if not failures:
                    failures.append(error)
                stopped.set()
            raise

    results = map_chunks(one, spans, stop_on_error=True)
    if all(r is None for r in results):
        if transient_failures:
            raise transient_failures[0]
        raise ClipFinderError('模型没有返回可用的片段')
    picked = _dedupe([clip for result in results if result for clip in result], rows)
    items = []
    for n, clip in enumerate(picked, 1):
        start, end = rows[clip['start_row']]['start'], rows[clip['end_row']]['end']
        items.append({'id': str(n), 'start_time': to_srt_time(start), 'end_time': to_srt_time(end),
                      'outline': clip['title'], 'content': [clip['reason']] if clip['reason'] else [],
                      'chunk_index': 0, 'final_score': clip['score'], 'recommend_reason': clip['reason'],
                      'generated_title': clip['title'], 'score_source': 'llm'})
    refined, report = refine_timeline(items, srt_entries, profile)
    if not refined and items and profile.min_clip_sec > SHORT_MIN_CLIP_SEC:
        relaxed = dataclasses.replace(profile, min_clip_sec=SHORT_MIN_CLIP_SEC)
        refined, report = refine_timeline(items, srt_entries, relaxed)
        if refined:
            report['relaxed_min_clip_sec'] = SHORT_MIN_CLIP_SEC
            logger.info('Clip finder relaxed min_clip_sec from %ss to %ss to preserve %d clips',
                        profile.min_clip_sec, SHORT_MIN_CLIP_SEC, len(refined))
    if not refined and items:
        # Soft-threshold Top-K fallback: never discard valid LLM clips when strict timeline refinement empties them.
        top_k = max(1, min(profile.max_clips, 5))
        refined = [
            {**it, 'selected_by': 'soft_threshold_fallback'}
            for it in sorted(items, key=lambda c: float(c.get('final_score') or 0.0), reverse=True)[:top_k]
        ]
        report['soft_threshold_fallback_used'] = True
        logger.warning(
            'Clip finder soft-threshold fallback preserved %d/%d valid LLM clips after strict refinement emptied results',
            len(refined),
            len(items),
        )
    chosen, selection = select_clips(refined, threshold, profile)
    if metadata_dir is not None:
        metadata_dir = Path(metadata_dir)
        save_profile(profile, metadata_dir)
        save_report({'clip_finder': {'windows': len(spans), 'window': window.kind, 'failed_windows': sum(r is None for r in results),
                                     'picked': len(picked), 'refine': report, 'selection': selection}}, metadata_dir)
        for name, data in (('step3_all_scored.json', refined), ('step4_titles.json', chosen)):
            (metadata_dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    if not chosen:
        raise ClipFinderError('没有片段通过评分筛选')
    logger.info('Clip finder: %d %s windows, %d picked, %d kept', len(spans), window.kind, len(picked), len(chosen))
    return chosen


CLIP_ENGINE_ENV = 'AUTOCLIP_CLIP_ENGINE'
_V1_ENGINE_ALIASES = frozenset({'v1', '1', 'legacy'})
_NON_TRANSPORT_V2_FALLBACK_ERRORS = (
    ClipFinderError,
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
    ImportError,
)


def resolve_clip_engine() -> str:
    """Resolve the active clip selection engine from ``AUTOCLIP_CLIP_ENGINE`` (default ``'v2'``)."""
    import os

    raw = os.environ.get(CLIP_ENGINE_ENV, 'v2').strip().lower()
    if raw in _V1_ENGINE_ALIASES:
        return 'v1'
    return 'v2'


def find_editorial_clips(
    srt_entries: list[dict[str, Any]],
    call,
    *,
    threshold: float = 0.7,
    video_path: str | Path | None = None,
    metadata_dir: Path | None = None,
    window: WindowSize | None = None,
    platform_min_sec: float | None = None,
    platform_min_label: str = '',
) -> list[dict[str, Any]]:
    """Thin compatibility shim forwarding to Editorial Clip Engine v2."""
    from .editorial_v2.engine import find_editorial_clips as _find_v2

    return _find_v2(
        srt_entries,
        call,
        threshold=threshold,
        video_path=video_path,
        metadata_dir=metadata_dir,
        window=window or window_size(),
        platform_min_sec=platform_min_sec,
        platform_min_label=platform_min_label,
    )


def find_clips_with_fallback(
    srt_entries: list[dict[str, Any]],
    call,
    *,
    threshold: float = 0.7,
    video_path: str | Path | None = None,
    metadata_dir: Path | None = None,
    window: WindowSize | None = None,
    platform_min_sec: float | None = None,
    platform_min_label: str = '',
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run Editorial Clip Engine v2 (default) or v1 (via ``AUTOCLIP_CLIP_ENGINE=v1``) with safe v2->v1 fallback.

    Only non-transport parse / alignment / empty-result failures trigger automatic v1 fallback;
    request/transport/auth/quota/budget/cancellation exceptions always propagate with their original cause.
    Returns ``(clips, {'clip_engine': 'v2' | 'v1', 'fallback_to_v1': bool})``.
    """
    selected = resolve_clip_engine()
    if selected == 'v1':
        clips = find_clips(
            srt_entries,
            call,
            threshold=threshold,
            metadata_dir=metadata_dir,
            window=window,
            platform_min_sec=platform_min_sec,
            platform_min_label=platform_min_label,
        )
        return clips, {'clip_engine': 'v1', 'fallback_to_v1': False}

    try:
        clips = find_editorial_clips(
            srt_entries,
            call,
            threshold=threshold,
            video_path=video_path,
            metadata_dir=metadata_dir,
            window=window,
            platform_min_sec=platform_min_sec,
            platform_min_label=platform_min_label,
        )
        if clips:
            return clips, {'clip_engine': 'v2', 'fallback_to_v1': False}
        logger.warning('Editorial Clip Engine v2 returned empty clips; falling back to v1')
    except _NON_TRANSPORT_V2_FALLBACK_ERRORS as error:
        logger.warning('Editorial Clip Engine v2 failed (%s: %s); falling back to v1', type(error).__name__, error)

    clips = find_clips(
        srt_entries,
        call,
        threshold=threshold,
        metadata_dir=metadata_dir,
        window=window,
        platform_min_sec=platform_min_sec,
        platform_min_label=platform_min_label,
    )
    return clips, {'clip_engine': 'v1', 'fallback_to_v1': True}

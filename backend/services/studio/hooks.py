"""Hook Studio v1: grounded 3-angle opening headlines + zero-hallucination highlight lead-in picker."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Literal, Sequence

from backend.core.failure_attribution import ModelResponseInvalid
from backend.services.studio import intelligence
from backend.services.studio.models import Draft, Scene

HookAngle = Literal['contrarian', 'result', 'question']
HOOK_ANGLES: tuple[HookAngle, ...] = ('contrarian', 'result', 'question')
ALLOWED_TITLE_STYLES: frozenset[str] = frozenset({'editorial', 'comic', 'neon', 'frosted', 'arena', 'plain'})

_CLICKBAIT_PREFIX_RE = re.compile(
    r'^(?:震惊[!！:：\s]*|太炸裂了[!！:：\s]*|一定要看[!！:：\s]*|千万别错过[!！:：\s]*|'
    r'SHOCKING[!:\s]*|MUST WATCH[!:\s]*|WAIT UNTIL THE END[!:\s]*)',
    re.IGNORECASE,
)

_MIN_HIGHLIGHT_SEC = 1.6
_MAX_HIGHLIGHT_SEC = 4.8
_MAX_CANDIDATES = 16


@dataclass(frozen=True)
class HighlightCandidate:
    id: str
    scene_id: str
    start: float
    end: float
    clip_start: float
    duration: float
    quote: str

    def to_dict(self, reason: str = '') -> dict[str, Any]:
        return {
            'id': self.id,
            'scene_id': self.scene_id,
            'start': round(self.start, 2),
            'end': round(self.end, 2),
            'clip_start': round(self.clip_start, 2),
            'duration': round(self.duration, 2),
            'quote': self.quote,
            'reason': reason,
        }


def _main_scenes(draft: Draft) -> list[Scene]:
    mains = [s for s in draft.scenes if s.role != 'hook']
    return mains if mains else list(draft.scenes)


def extract_highlight_candidates(
    draft: Draft,
    cues: Sequence[tuple[float, float, str]],
) -> list[HighlightCandidate]:
    """Slice real transcript cues in the latter 80% of the clip into atomic 1.6s–4.8s highlight candidates.

    LLM never invents raw timestamps; it only chooses from these verified candidate IDs.
    """
    scenes = _main_scenes(draft)
    if not scenes or not cues:
        return []

    total_dur = sum(max(0.1, float(s.end) - float(s.start)) for s in scenes)
    min_clip_offset = min(3.0, total_dur * 0.2) if total_dur >= 10.0 else min(2.0, total_dur * 0.15)

    # Project cues onto each main scene and group adjacent short lines up to ~4.5s.
    candidates: list[HighlightCandidate] = []
    clip_cursor = 0.0
    seq_num = 1

    for sc in scenes:
        sc_start = float(sc.start)
        sc_end = float(sc.end)
        sc_dur = max(0.1, sc_end - sc_start)
        in_scene: list[tuple[float, float, str]] = []
        for c_start, c_end, text in cues:
            cleaned = ' '.join((text or '').replace('\n', ' ').split()).strip()
            if not cleaned or c_end <= sc_start or c_start >= sc_end:
                continue
            a = max(sc_start, float(c_start))
            b = min(sc_end, float(c_end))
            if b - a >= 0.35:
                in_scene.append((a, b, cleaned))
        in_scene.sort(key=lambda item: item[0])

        idx = 0
        while idx < len(in_scene):
            g_start, g_end, first_text = in_scene[idx]
            parts = [first_text]
            j = idx + 1
            while j < len(in_scene) and (g_end - g_start) < 2.2:
                n_start, n_end, n_text = in_scene[j]
                if n_start - g_end > 0.65:
                    break
                if n_end - g_start > _MAX_HIGHLIGHT_SEC:
                    break
                g_end = n_end
                parts.append(n_text)
                j += 1

            dur = g_end - g_start
            c_offset = clip_cursor + (g_start - sc_start)
            quote = ' '.join(parts).strip()
            if (
                c_offset >= min_clip_offset
                and dur >= _MIN_HIGHLIGHT_SEC
                and len(quote) >= 6
            ):
                clamped_end = min(sc_end, g_start + min(dur, _MAX_HIGHLIGHT_SEC))
                candidates.append(HighlightCandidate(
                    id=f'H{seq_num}',
                    scene_id=sc.id,
                    start=g_start,
                    end=clamped_end,
                    clip_start=c_offset,
                    duration=clamped_end - g_start,
                    quote=quote[:140],
                ))
                seq_num += 1
            idx = j if j > idx + 1 else idx + 1

        clip_cursor += sc_dur

    if len(candidates) <= _MAX_CANDIDATES:
        return candidates
    # Evenly sample across the timeline so late punchlines are always represented.
    step = len(candidates) / _MAX_CANDIDATES
    return [candidates[min(len(candidates) - 1, int(i * step))] for i in range(_MAX_CANDIDATES)]


def _sanitize_hook_text(text: str) -> str:
    cleaned = ' '.join((text or '').replace('\n', ' ').split()).strip(' "\'“”‘’')
    cleaned = _CLICKBAIT_PREFIX_RE.sub('', cleaned).strip()
    return cleaned[:42]


def _default_style_for_angle(angle: HookAngle) -> str:
    return {
        'contrarian': 'editorial',
        'result': 'comic',
        'question': 'frosted',
    }[angle]


def _platform_tone_hint(strategy_id: str | None) -> str:
    if strategy_id in ('douyin', 'tiktok'):
        return '短视频节奏明快，适合强观点冲突或结果前置'
    if strategy_id == 'xiaohongshu':
        return '偏实用干货与反差经验，克制真诚，不油腻'
    if strategy_id in ('youtube_shorts', 'youtube_long', 'bilibili'):
        return '偏信息密度与悬念感，逻辑扎实不标题党'
    return '克制有信息量，直接切入主题'


def generate_hook_package(
    draft: Draft,
    cues: Sequence[tuple[float, float, str]],
    *,
    strategy_id: str | None = None,
    llm_fn: Callable[[str, dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Generate 3 orthogonal opening headline variants + up to 3 grounded highlight lead-in picks."""
    scenes = _main_scenes(draft)
    candidates = extract_highlight_candidates(draft, cues)
    candidate_map = {c.id: c for c in candidates}

    # Build grounded transcript summary limited to active main scenes.
    transcript_lines: list[str] = []
    for sc in scenes:
        for c_start, c_end, text in cues:
            if c_end > sc.start and c_start < sc.end:
                clean = ' '.join((text or '').split())
                if clean:
                    transcript_lines.append(clean)
    transcript = ' '.join(transcript_lines)[:2600]
    if not transcript:
        transcript = '；'.join(
            part for part in (draft.title, draft.hook, *[s.evidence for s in scenes if s.evidence]) if part
        )[:1200]

    lang_hint = '与原字幕/标题相同语言' if draft.language == 'source' else draft.language
    system_prompt = (
        '你是顶级短视频开场编辑。请根据给定的切片真实台词，输出前 3 秒优化方案。要求：\n'
        '1. 生成 3 版严格正交的开场大字，angle 必须分别覆盖 contrarian（反常识/观点冲突）、'
        'result（具体数字或结果冲击）、question（痛点/悬念提问）。\n'
        '2. 每条开场大字必须能在 0.8 秒内扫读完：中文 8-16 字，英文 4-9 词，严禁「震惊！」「一定要看！」等廉价标题党，'
        '所有主张和数字必须严格来自真实台词，严禁编造。\n'
        '3. recommended_style 仅限 editorial / comic / neon / frosted / arena / plain。\n'
        '4. 从 candidates 中挑选最多 3 个最适合剪到开头 0:00 先播 2-4 秒的高光原声 ID（highlights），'
        '严禁编造不存在的 ID 或时间戳。若 candidates 为空则返回空数组 []。\n'
        '严格返回 JSON 对象：'
        '{"variants":[{"angle":"contrarian|result|question","text":"...","recommended_style":"editorial"}],'
        '"highlights":[{"id":"H1","reason":"一句话说明为什么抓人"}]}'
    )
    payload = {
        'language': lang_hint,
        'platform_tone': _platform_tone_hint(strategy_id),
        'current_title': draft.title,
        'current_hook': draft.hook,
        'transcript': transcript,
        'candidates': [
            {'id': c.id, 'at_sec': round(c.clip_start, 1), 'duration_sec': round(c.duration, 1), 'quote': c.quote}
            for c in candidates
        ],
    }

    caller = llm_fn or intelligence.text_json
    raw = caller(system_prompt, payload)
    if not isinstance(raw, dict):
        raise ModelResponseInvalid('模型返回的开场方案格式无效，请重试')

    raw_variants = raw.get('variants')
    if not isinstance(raw_variants, list) or not raw_variants:
        raise ModelResponseInvalid('模型未返回有效的开场方案，请重试')

    by_angle: dict[HookAngle, dict[str, Any]] = {}
    overflow: list[dict[str, Any]] = []
    for item in raw_variants:
        if not isinstance(item, dict):
            continue
        text = _sanitize_hook_text(str(item.get('text') or ''))
        if len(text) < 2:
            continue
        angle_raw = str(item.get('angle') or '').strip().lower()
        style_raw = str(item.get('recommended_style') or '').strip().lower()
        entry = {
            'angle': angle_raw if angle_raw in HOOK_ANGLES else None,
            'text': text,
            'recommended_style': style_raw if style_raw in ALLOWED_TITLE_STYLES else None,
        }
        if entry['angle'] and entry['angle'] not in by_angle:
            by_angle[entry['angle']] = entry
        else:
            overflow.append(entry)

    variants_out: list[dict[str, Any]] = []
    for angle in HOOK_ANGLES:
        chosen = by_angle.get(angle) or (overflow.pop(0) if overflow else None)
        if not chosen:
            continue
        variants_out.append({
            'id': f'hook-{angle}',
            'angle': angle,
            'text': chosen['text'],
            'recommended_style': chosen['recommended_style'] or _default_style_for_angle(angle),
        })

    if not variants_out:
        raise ModelResponseInvalid('模型返回的开场文案为空，请重试')

    # Resolve grounded highlights strictly from candidate_map (zero hallucinated timecodes).
    highlights_out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    raw_hl = raw.get('highlights')
    if isinstance(raw_hl, list):
        for item in raw_hl:
            if isinstance(item, str):
                hid, reason = item.strip(), ''
            elif isinstance(item, dict):
                hid = str(item.get('id') or '').strip()
                reason = ' '.join(str(item.get('reason') or '').split())[:80]
            else:
                continue
            cand = candidate_map.get(hid)
            if cand and hid not in seen_ids:
                seen_ids.add(hid)
                highlights_out.append(cand.to_dict(reason=reason))
            if len(highlights_out) >= 3:
                break

    # Fallback: if we have valid real candidates but LLM returned none/invalid IDs, pick up to 3 evenly spaced.
    if not highlights_out and candidates:
        picks = [candidates[0]]
        if len(candidates) >= 3:
            picks.append(candidates[len(candidates) // 2])
            picks.append(candidates[-1])
        elif len(candidates) == 2:
            picks.append(candidates[1])
        highlights_out = [c.to_dict() for c in picks]

    return {
        'variants': variants_out,
        'highlights': highlights_out,
    }

"""Durable production checkpoint & local job_budget rescue (v1.7.0 Patch PR 1).

Eliminates two major product-failure clusters observed in PostHog:
1. ``service_restarted`` during long production runs (13.0%): persists ``base_drafts``
   and ``events`` atomically to ``<project>/metadata/production_checkpoint.json``
   immediately after LLM content analysis completes, so a restart during framing,
   packaging, or post-copy resumes with zero wasted LLM re-analysis.
2. ``job_budget`` on slow local LLMs like Ollama (7.6%): when ``JobDurationExceeded``
   fires during ``_auto_generate``, salvages any persisted checkpoint drafts first;
   otherwise falls back cleanly to local audio/SRT fallback slicing (delegating to
   ``local_fallback_slicer`` when available, or deterministic SRT/duration slicing)
   so the user receives editable, playable clips instead of an empty red error.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from backend.services.studio import pipeline_resume, store

logger = logging.getLogger(__name__)

CHECKPOINT_NAME = 'production_checkpoint.json'
FALLBACK_BADGE_LABEL = '快速保底成片 · 可编辑导出'
MIN_REAL_RESCUE_DURATION_SEC = 8.0


def _checkpoint_path(project_id: str) -> Path:
    return store.directory(project_id) / 'metadata' / CHECKPOINT_NAME


def _plan_key(plan: dict | None) -> dict[str, Any]:
    plan = plan if isinstance(plan, dict) else {}
    prefs = plan.get('preferences') if isinstance(plan.get('preferences'), dict) else {}
    return {
        'content_type': str(plan.get('content_type') or ''),
        'route': str(plan.get('recommended_analysis') or plan.get('confirmed_analysis') or ''),
        'goal': str(prefs.get('goal') or ''),
        'language': str(prefs.get('language') or ''),
    }


def save_production_checkpoint(
    project_id: str,
    video: Path,
    plan: dict | None,
    *,
    base_drafts: list[dict],
    events: list[dict] | None = None,
    coverage: dict | None = None,
) -> bool:
    """Atomically persist post-analysis drafts so restart or later budget expiry never loses them."""
    if not base_drafts:
        return False
    from backend.core.project_cancellation import checkpoint
    checkpoint(project_id)
    try:
        src_fp = pipeline_resume.source_fingerprint(Path(video))
    except OSError:
        # Never persist an unverified checkpoint when the source file cannot be stat()'d;
        # matching by basename alone could reuse stale drafts from an unrelated run.
        return False
    if not isinstance(src_fp, dict) or src_fp.get('size', -1) < 0:
        return False
    path = _checkpoint_path(project_id)
    with store.project_lock(project_id):
        checkpoint(project_id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                'schema_version': 1,
                'saved_at': store.now(),
                'source': src_fp,
                'plan_key': _plan_key(plan),
                'base_drafts': base_drafts,
                'events': list(events or []),
                'coverage': coverage,
            }
            tmp = path.with_name(f'{CHECKPOINT_NAME}.{uuid.uuid4().hex[:8]}.tmp')
            try:
                tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
                store._replace_state(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
            return True
        except OSError as exc:
            logger.debug('Skipped production checkpoint save for %s: %s', project_id, type(exc).__name__)
            return False


def load_production_checkpoint(
    project_id: str,
    video: Path,
    plan: dict | None,
) -> tuple[list[dict], list[dict], dict | None] | None:
    """Load saved base_drafts when the source fingerprint and plan route/goal match."""
    path = _checkpoint_path(project_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    saved_drafts = data.get('base_drafts')
    if not isinstance(saved_drafts, list) or not saved_drafts:
        return None
    if not all(isinstance(d, dict) and d.get('id') and d.get('scenes') for d in saved_drafts):
        return None
    saved_src = data.get('source') if isinstance(data.get('source'), dict) else None
    if not saved_src or saved_src.get('size', -1) < 0:
        return None
    if not pipeline_resume.source_matches({'source': saved_src}, Path(video)):
        return None
    if data.get('plan_key') != _plan_key(plan):
        return None
    events = data.get('events') if isinstance(data.get('events'), list) else []
    coverage = data.get('coverage') if isinstance(data.get('coverage'), dict) else None
    return saved_drafts, events, coverage


def clear_production_checkpoint(project_id: str) -> None:
    try:
        _checkpoint_path(project_id).unlink(missing_ok=True)
    except OSError:
        pass


def _find_srt(project_id: str, video: Path) -> Path | None:
    from backend.services.studio import source_resolver

    resolved = source_resolver.resolve_subtitle(project_id, video)
    if resolved is not None:
        return resolved
    candidates = [
        Path(video).parent / 'input.srt',
        store.directory(project_id) / 'raw' / 'input.srt',
        store.directory(project_id) / 'input.srt',
    ]
    for path in candidates:
        try:
            if path.is_file() and path.stat().st_size > 0:
                return path
        except OSError:
            continue
    return None


def _probe_real_duration(video: Path) -> float | None:
    video = Path(video)
    if not video.is_file():
        return None
    try:
        if video.stat().st_size < 256:
            return None
    except OSError:
        return None
    try:
        from backend.services.studio import intelligence
        raw = (intelligence._probe(video) or {}).get('duration')
        dur = float(raw) if raw else 0.0
        return dur if dur >= MIN_REAL_RESCUE_DURATION_SEC else None
    except Exception:  # noqa: BLE001
        return None


def _parse_srt_seconds(value: str) -> float:
    text = (value or '').strip().replace(',', '.')
    parts = text.split(':')
    if len(parts) != 3:
        return 0.0
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except ValueError:
        return 0.0


def _deterministic_srt_or_duration_drafts(
    video: Path,
    srt_path: Path | None,
    duration: float | None,
    *,
    max_clips: int = 3,
    target_sec: float = 45.0,
) -> list[dict]:
    """Zero-LLM deterministic fallback slicer using SRT pause breakpoints or uniform duration spans."""
    spans: list[tuple[float, float, str]] = []
    if srt_path is not None:
        try:
            from backend.utils.text_processor import TextProcessor
            rows = TextProcessor.parse_srt(srt_path)
        except Exception:  # noqa: BLE001
            rows = []
        if rows:
            seg_start = _parse_srt_seconds(rows[0].get('start_time', ''))
            seg_end = _parse_srt_seconds(rows[0].get('end_time', ''))
            seg_texts: list[str] = [str(rows[0].get('text') or '').strip()]
            for row in rows[1:]:
                r_start = _parse_srt_seconds(row.get('start_time', ''))
                r_end = _parse_srt_seconds(row.get('end_time', ''))
                r_text = str(row.get('text') or '').strip()
                gap = r_start - seg_end
                span_len = r_end - seg_start
                if (span_len >= target_sec and gap >= 0.6) or span_len >= max(target_sec * 1.35, 60.0):
                    if seg_end - seg_start >= 6.0:
                        title_seed = ' '.join(t for t in seg_texts if t)[:28].strip() or f'片段 {len(spans) + 1}'
                        spans.append((seg_start, seg_end, title_seed))
                        if len(spans) >= max_clips:
                            break
                    seg_start, seg_end, seg_texts = r_start, r_end, [r_text]
                else:
                    seg_end = max(seg_end, r_end)
                    if r_text and len(seg_texts) < 3:
                        seg_texts.append(r_text)
            if len(spans) < max_clips and seg_end - seg_start >= 6.0:
                title_seed = ' '.join(t for t in seg_texts if t)[:28].strip() or f'片段 {len(spans) + 1}'
                spans.append((seg_start, seg_end, title_seed))

    if not spans and duration and duration >= MIN_REAL_RESCUE_DURATION_SEC:
        count = min(max_clips, max(1, int(duration // target_sec) or 1))
        step = duration / count
        for idx in range(count):
            s = round(idx * step, 2)
            e = round(min(duration, s + min(target_sec, step)), 2)
            if e - s >= 5.0:
                spans.append((s, e, f'快速保底片段 {idx + 1}'))

    drafts: list[dict] = []
    for idx, (s, e, title) in enumerate(spans, start=1):
        drafts.append({
            'id': f'budget-rescue-{idx}-{uuid.uuid4().hex[:6]}',
            'title': title,
            'hook': '',
            'scenes': [{
                'id': f's{idx}',
                'label': title[:40],
                'start': round(max(0.0, s), 2),
                'end': round(max(s + 0.5, e), 2),
            }],
            'origin': 'local-budget-rescue',
            'subtitles': srt_path is not None,
        })
    return drafts


def build_budget_rescue_drafts(
    project_id: str,
    video: Path,
    plan: dict | None,
) -> tuple[list[dict], list[dict], dict | None, str | None]:
    """Salvage drafts on JobDurationExceeded: checkpoint first, then local fallback slicer."""
    saved = load_production_checkpoint(project_id, video, plan)
    if saved is not None:
        base_drafts, events, coverage = saved
        return base_drafts, events, coverage, 'checkpoint'

    srt_path = _find_srt(project_id, video)
    duration = _probe_real_duration(video)
    if srt_path is None and duration is None:
        return [], [], None, None

    # Delegate to the full audio-energy + subtitle local_fallback_slicer when SRT is available.
    if srt_path is not None:
        try:
            from backend.pipeline import local_fallback_slicer
            from backend.utils.text_processor import TextProcessor

            rows = TextProcessor.parse_srt(srt_path)
            if rows:
                clips = local_fallback_slicer.slice_locally(rows, video_path=Path(video))
                drafts: list[dict] = []
                for idx, clip in enumerate(clips or (), start=1):
                    s = _parse_srt_seconds(str(clip.get('start_time') or ''))
                    e = _parse_srt_seconds(str(clip.get('end_time') or ''))
                    if e - s < 2.0:
                        continue
                    title = str(clip.get('generated_title') or clip.get('outline') or f'快速保底片段 {idx}').strip()
                    drafts.append({
                        'id': f'budget-rescue-{idx}-{uuid.uuid4().hex[:6]}',
                        'title': title,
                        'hook': '',
                        'scenes': [{
                            'id': f's{idx}',
                            'label': title[:40],
                            'start': round(max(0.0, s), 2),
                            'end': round(max(s + 0.5, e), 2),
                        }],
                        'origin': 'local-budget-rescue',
                        'fallback_origin': 'local_quick_cut',
                        'subtitles': True,
                    })
                if drafts:
                    return drafts, [], None, 'local_fallback'
        except Exception:  # noqa: BLE001 - fall through to built-in deterministic slicer
            pass

    drafts = _deterministic_srt_or_duration_drafts(Path(video), srt_path, duration)
    if drafts:
        return drafts, [], None, 'local_fallback'
    return [], [], None, None

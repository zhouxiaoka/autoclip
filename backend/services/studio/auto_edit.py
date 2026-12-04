"""Auto Edit v1 single-video talking-head assembly (PR-3.5).

Differentiates ``workflow_mode='auto_edit'`` from ``workflow_mode='clip'``:
  - ``clip`` slices a long source into multiple independent highlight clips.
  - ``auto_edit`` keeps the full talking-head video as ONE tightened draft by
    trimming dead-air / breath silences via FFmpeg ``silencedetect`` and
    handing the assembled scenes to ``render_draft()`` -> Motion Spec v3.

Strict safety contracts:
  - Activated ONLY when ``studio_auto_edit_v1`` is True (default False, forced
    False in ``autoclip_safe_mode``) AND ``workflow_mode == 'auto_edit'``.
  - Zero external dependencies beyond FFmpeg. Any silence-detection error
    falls back cleanly to a single uncut Scene covering ``[0.0, duration]``.
"""
from __future__ import annotations

import logging
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any

from backend.services.studio.models import Draft, Preferences, Scene
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

_SILENCE_START_RE = re.compile(r'silence_start:\s*([0-9.]+)')
_SILENCE_END_RE = re.compile(r'silence_end:\s*([0-9.]+)')
MAX_AUTO_EDIT_SCENES = 30


def _merge_to_scene_limit(intervals: list[tuple[float, float]], max_scenes: int = MAX_AUTO_EDIT_SCENES) -> list[tuple[float, float]]:
    """Iteratively merge the pair with the smallest gap until len(intervals) <= max_scenes."""
    merged = list(intervals)
    while len(merged) > max_scenes:
        best_idx = 0
        best_gap = float('inf')
        for i in range(len(merged) - 1):
            gap = merged[i + 1][0] - merged[i][1]
            if gap < best_gap:
                best_gap = gap
                best_idx = i
        merged[best_idx] = (merged[best_idx][0], merged[best_idx + 1][1])
        merged.pop(best_idx + 1)
    return merged


def parse_silencedetect_log(
    stderr_text: str,
    duration: float,
    *,
    win_start: float = 0.0,
    win_end: float | None = None,
    pad_sec: float = 0.08,
    min_speech_sec: float = 0.35,
    max_scenes: int = MAX_AUTO_EDIT_SCENES,
) -> list[tuple[float, float]]:
    """Convert FFmpeg ``silencedetect`` stderr output into kept speech intervals."""
    lo = max(0.0, float(win_start))
    hi = min(float(duration), float(win_end)) if win_end is not None else float(duration)
    if hi - lo <= 0.2:
        return []
    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in (stderr_text or '').splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            cur_start = float(m_start.group(1))
            continue
        m_end = _SILENCE_END_RE.search(line)
        if m_end:
            s_end = float(m_end.group(1))
            s_start = cur_start if cur_start is not None else lo
            clamped_s = max(lo, s_start)
            clamped_e = min(hi, s_end)
            if clamped_e > clamped_s:
                silences.append((clamped_s, clamped_e))
            cur_start = None
    if cur_start is not None and cur_start < hi:
        clamped_s = max(lo, cur_start)
        if hi > clamped_s:
            silences.append((clamped_s, hi))

    if not silences:
        return [(round(lo, 3), round(hi, 3))]

    # Invert silences into speech segments with small natural breath padding
    kept: list[tuple[float, float]] = []
    cursor = lo
    for s0, s1 in sorted(silences):
        seg_end = min(hi, s0 + pad_sec)
        if seg_end - cursor >= min_speech_sec:
            kept.append((round(cursor, 3), round(seg_end, 3)))
        cursor = max(cursor, s1 - pad_sec)
    if hi - cursor >= min_speech_sec:
        kept.append((round(cursor, 3), round(hi, 3)))

    if not kept:
        return [(round(lo, 3), round(hi, 3))]

    # Merge adjacent/overlapping intervals after padding
    merged: list[tuple[float, float]] = [kept[0]]
    for a, b in kept[1:]:
        pa, pb = merged[-1]
        if a <= pb + 0.12:
            merged[-1] = (pa, max(pb, b))
        else:
            merged.append((a, b))
    return _merge_to_scene_limit(merged, max_scenes=max_scenes)


def detect_speech_scenes(
    video: Path,
    duration: float,
    *,
    window: dict[str, Any] | None = None,
    noise_db: float = -32.0,
    min_silence_sec: float = 0.45,
    pad_sec: float = 0.08,
) -> list[Scene]:
    """Run FFmpeg ``silencedetect`` and return contiguous speech Scenes for Auto Edit."""
    lo = max(0.0, float((window or {}).get('start') or 0.0))
    raw_end = (window or {}).get('end')
    hi = min(float(duration), float(raw_end)) if isinstance(raw_end, (int, float)) and raw_end > lo else float(duration)
    if hi - lo <= 0.2:
        return []
    fallback = [(round(lo, 3), round(hi, 3))]
    try:
        proc = subprocess.run(
            [
                get_ffmpeg_path(),
                '-hide_banner',
                '-nostats',
                '-i',
                str(video),
                '-af',
                f'silencedetect=noise={noise_db:.1f}dB:d={min_silence_sec:.2f}',
                '-f',
                'null',
                '-',
            ],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=max(30.0, min(180.0, duration * 1.5)),
            check=False,
        )
        if proc.returncode != 0:
            logger.warning('Auto Edit silencedetect exited %s; falling back to full window', proc.returncode)
            intervals = fallback
        else:
            intervals = parse_silencedetect_log(proc.stderr or '', duration, win_start=lo, win_end=hi, pad_sec=pad_sec)
    except Exception as exc:  # noqa: BLE001 — fail-safe to uncut clip
        logger.warning('Auto Edit silencedetect fell back to full clip: %s', exc)
        intervals = fallback

    return [Scene(id=f'ae-{idx + 1}', start=a, end=b) for idx, (a, b) in enumerate(intervals) if b - a >= 0.2]


def build_auto_edit_draft(
    project_id: str,
    video: Path,
    prefs: Preferences,
    *,
    source_duration: float,
    title: str = '',
    window: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build one silence-trimmed talking-head Draft for ``workflow_mode='auto_edit'``."""
    scenes = detect_speech_scenes(video, source_duration, window=window)
    if not scenes:
        lo = max(0.0, float((window or {}).get('start') or 0.0))
        raw_end = (window or {}).get('end')
        hi = min(float(source_duration), float(raw_end)) if isinstance(raw_end, (int, float)) and raw_end > lo else float(source_duration)
        if hi <= lo:
            lo, hi = 0.0, max(0.2, float(source_duration))
        scenes = [Scene(id='ae-1', start=round(lo, 3), end=round(hi, 3))]
    aspect = prefs.aspect if prefs.aspect in ('portrait', 'landscape', 'original') else 'portrait'
    draft = Draft(
        id=f'auto-edit-{uuid.uuid4().hex[:8]}',
        title=(title or video.stem or 'Auto Edit')[:120],
        hook='',
        aspect=aspect,
        layout='crop' if aspect == 'portrait' else 'fit',
        language=prefs.language,
        subtitles=True,
        original_audio=True,
        scenes=scenes,
        origin='auto-edit-v1',
    )
    return [draft.model_dump()]

"""Deterministic local fallback slicer ("Never Come Home Empty-Handed" — Axe 3B).

Invoked ONLY as the final safety net in Studio when LLM clip finding and legacy LLM steps
exhaust retries with invalid JSON / empty outlines / empty timelines (never on auth, quota,
network, budget, or user cancellation). Combines:
  1. Subtitle semantic pause boundaries + sentence-ending punctuation
  2. Speech-rate density + hook/engagement lexical signals
  3. Best-effort FFmpeg audio RMS energy scoring (gracefully skipped if FFmpeg/audio unavailable)

Outputs legacy `step4_titles.json` dicts marked with `score_source='local_fallback'` and
`fallback_origin='local_quick_cut'` so Studio renders editable, exportable drafts with a
clear badge instead of failing the user's job.
"""
from __future__ import annotations

import logging
import math
import re
import statistics
import subprocess
from pathlib import Path
from typing import Any

from .editorial_v2.contracts import envelope_for_genre
from .editorial_v2.discourse_index import build_discourse_document
from .quality import DurationProfile, profile_from_srt, to_seconds, to_srt_time

logger = logging.getLogger(__name__)

PAUSE_BOUNDARY_SEC = 1.2
_SENTENCE_END_RE = re.compile(r'[。！？؟۔।॥?!\.\u2026]\s*$')
_HOOK_SIGNAL_RE = re.compile(
    r'[?？!！]|\d+(?:[%％万亿kKmMbB]|年|倍|个|分钟|小时)'
    r'|其实|关键|核心|为什么|但是|然而|真相|秘密|一定|千万|建议|总结'
    r'|\b(?:actually|however|secret|key|why|never|always|important|truth|lesson)\b',
    re.IGNORECASE,
)
_CJK_RE = re.compile(r'[\u4e00-\u9fff]')
_RMS_TIME_RE = re.compile(r'pts_time:([0-9]+(?:\.[0-9]+)?)')
_RMS_LEVEL_RE = re.compile(r'lavfi\.astats\.Overall\.RMS_level=(-?[0-9]+(?:\.[0-9]+)?)')

_AUDIO_ENERGY_TIMEOUT_SEC = 10.0


def _clean_title(rows: list[dict[str, Any]], index: int) -> str:
    """Derive a concise, readable fallback title from the opening spoken text."""
    for row in rows[:4]:
        raw = str(row.get('text') or '').strip()
        cleaned = re.sub(r'\[[^\]]*\]|\([^\)]*\)|<[^>]*>', '', raw)
        cleaned = re.sub(r'\s+', ' ', cleaned).strip(' ，,。！？?!、:：;；"\'《》[]()-—')
        if len(cleaned) >= 4:
            # Take the first clause if long.
            clause = re.split(r'[，,。！？?!;；]', cleaned)[0].strip()
            candidate = clause if len(clause) >= 4 else cleaned
            return candidate[:24]
    return f'快速保底片段 {index}'


def _probe_audio_rms_timeline(video_path: Path | str | None) -> list[tuple[float, float]]:
    """Best-effort per-second RMS dB timeline via FFmpeg astats. Never raises."""
    if not video_path:
        return []
    path = Path(video_path)
    if not path.is_file():
        return []
    try:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path
        ffmpeg = get_ffmpeg_path()
        cmd = [
            ffmpeg,
            '-hide_banner',
            '-nostats',
            '-vn',
            '-i', str(path),
            '-af', 'asetnsamples=48000,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-',
            '-f', 'null',
            '-',
        ]
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_AUDIO_ENERGY_TIMEOUT_SEC,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return []
        samples: list[tuple[float, float]] = []
        current_time: float | None = None
        for line in proc.stdout.splitlines():
            t_match = _RMS_TIME_RE.search(line)
            if t_match:
                current_time = float(t_match.group(1))
                continue
            r_match = _RMS_LEVEL_RE.search(line)
            if r_match and current_time is not None:
                db = float(r_match.group(1))
                if math.isfinite(db):
                    samples.append((current_time, max(-60.0, min(0.0, db))))
        return samples
    except Exception as exc:  # noqa: BLE001 - strictly best-effort audio signal
        logger.debug('Local fallback audio energy probe skipped: %s', type(exc).__name__)
        return []


def _speech_density(seg_rows: list[dict[str, Any]]) -> float:
    if not seg_rows:
        return 0.0
    duration = max(1.0, seg_rows[-1]['end'] - seg_rows[0]['start'])
    units = 0.0
    for r in seg_rows:
        text = r['text']
        cjk = len(_CJK_RE.findall(text))
        words = len(re.findall(r'[A-Za-z0-9]+', text))
        units += cjk + words * 1.4
    return units / duration


def _segment_audio_energy(start: float, end: float, rms_samples: list[tuple[float, float]]) -> float | None:
    if not rms_samples:
        return None
    vals = [db for ts, db in rms_samples if start <= ts <= end]
    if not vals:
        return None
    return sum(vals) / len(vals)


def _segment_rows(
    rows: list[dict[str, Any]],
    *,
    min_sec: float,
    target_lo: float,
    target_hi: float,
    max_sec: float,
) -> list[tuple[int, int]]:
    """Partition transcript rows into natural segments bounded by pauses and sentence endings."""
    if not rows:
        return []
    total_dur = max(0.0, rows[-1]['end'] - rows[0]['start'])
    if total_dur <= max(min_sec * 1.35, target_lo):
        return [(0, len(rows) - 1)]

    target_mid = (target_lo + target_hi) / 2.0
    segments: list[tuple[int, int]] = []
    start_idx = 0
    n = len(rows)

    while start_idx < n:
        seg_start = rows[start_idx]['start']
        # If the remainder is shorter than min_sec * 1.3, merge or emit cleanly.
        rem_dur = rows[-1]['end'] - seg_start
        if rem_dur <= max_sec and (rem_dur <= target_hi or start_idx == 0):
            if segments and rem_dur < min_sec * 0.75:
                prev_s, _prev_e = segments[-1]
                if rows[-1]['end'] - rows[prev_s]['start'] <= max_sec * 1.15:
                    segments[-1] = (prev_s, n - 1)
                    break
            segments.append((start_idx, n - 1))
            break

        best_end: int | None = None
        best_boundary_score = -1e9
        idx = start_idx
        while idx < n:
            dur = rows[idx]['end'] - seg_start
            if dur >= min_sec:
                gap = (rows[idx + 1]['start'] - rows[idx]['end']) if idx + 1 < n else 2.0
                ends_sentence = bool(_SENTENCE_END_RE.search(rows[idx]['text']))
                next_is_turn = bool(idx + 1 < n and rows[idx + 1].get('is_turn_start'))
                # Score closeness to target_mid + pause/turn/sentence boundary bonus.
                dist_penalty = abs(dur - target_mid) / max(target_mid, 1.0)
                pause_bonus = 1.6 if gap >= PAUSE_BOUNDARY_SEC else (0.7 if gap >= 0.5 else 0.0)
                turn_bonus = 1.2 if next_is_turn else 0.0
                sent_bonus = 0.9 if ends_sentence else 0.0
                b_score = pause_bonus + turn_bonus + sent_bonus - dist_penalty
                if b_score > best_boundary_score:
                    best_boundary_score = b_score
                    best_end = idx
            if dur >= max_sec:
                break
            idx += 1

        if best_end is None:
            best_end = min(idx, n - 1)
        segments.append((start_idx, best_end))
        start_idx = best_end + 1

    return segments


def slice_locally(
    srt_entries: list[dict[str, Any]],
    *,
    video_path: Path | str | None = None,
    profile: DurationProfile | None = None,
    platform_min_sec: float | None = None,
    metadata_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Deterministically slice an SRT transcript into editable fallback clips.

    Returns an empty list only if `srt_entries` contains zero spoken lines.
    """
    rows = [
        {
            'raw_srt_index': raw_idx,
            'start': to_seconds(e['start_time']),
            'end': to_seconds(e['end_time']),
            'text': str(e.get('text') or '').strip(),
            'is_turn_start': False,
        }
        for raw_idx, e in enumerate(srt_entries or [])
        if str(e.get('text') or '').strip()
    ]
    if not rows:
        return []

    total_dur = max(1.0, rows[-1]['end'] - rows[0]['start'])
    doc = build_discourse_document(srt_entries, video_path=None)
    turn_start_raw_indices = {r.raw_srt_index for r in doc.rows if r.is_turn_start}
    for row in rows:
        row['is_turn_start'] = row['raw_srt_index'] in turn_start_raw_indices

    prof = profile or profile_from_srt(srt_entries)
    if profile is not None:
        min_sec = float(profile.min_clip_sec)
        target_lo, target_hi = float(profile.target_clip_sec[0]), float(profile.target_clip_sec[1])
        max_sec = float(profile.max_clip_sec)
    else:
        envelope = envelope_for_genre(doc.genre, total_dur)
        min_sec = float(envelope.soft_min_sec)
        target_lo, target_hi = float(envelope.sweet_spot_sec[0]), float(envelope.sweet_spot_sec[1])
        max_sec = float(envelope.safety_max_sec)
    if platform_min_sec and platform_min_sec <= total_dur * 0.9:
        min_sec = max(min_sec, float(platform_min_sec))
        target_lo = max(target_lo, min_sec)
        target_hi = max(target_hi, min_sec + 30.0)
        max_sec = max(max_sec, target_hi + 30.0)

    segments = _segment_rows(
        rows,
        min_sec=min_sec,
        target_lo=target_lo,
        target_hi=target_hi,
        max_sec=max_sec,
    )
    if not segments:
        segments = [(0, len(rows) - 1)]

    rms_samples = _probe_audio_rms_timeline(video_path)
    densities = [_speech_density(rows[s : e + 1]) for s, e in segments]
    med_density = statistics.median(densities) if densities else 1.0
    med_density = max(med_density, 0.5)

    energies = [
        _segment_audio_energy(rows[s]['start'], rows[e]['end'], rms_samples)
        for s, e in segments
    ]
    valid_energies = [v for v in energies if v is not None]
    med_energy = statistics.median(valid_energies) if valid_energies else None

    scored: list[tuple[float, int, int]] = []
    for idx, (s, e) in enumerate(segments):
        seg_rows = rows[s : e + 1]
        joined = ' '.join(r['text'] for r in seg_rows)
        density_ratio = min(2.0, densities[idx] / med_density)
        density_norm = max(0.0, min(1.0, density_ratio / 1.6))

        hooks = len(_HOOK_SIGNAL_RE.findall(joined))
        hook_norm = min(1.0, hooks / 4.0)

        energy_val = energies[idx]
        if energy_val is not None and med_energy is not None:
            # +6 dB above median -> 1.0, -6 dB below -> 0.0
            energy_norm = max(0.0, min(1.0, 0.5 + (energy_val - med_energy) / 12.0))
            raw_score = 0.45 * density_norm + 0.30 * energy_norm + 0.25 * hook_norm
        else:
            raw_score = 0.60 * density_norm + 0.40 * hook_norm

        # Keep scores in a sensible editable band [0.62, 0.88].
        final_score = round(0.62 + 0.26 * raw_score, 3)
        scored.append((final_score, s, e))

    max_clips = max(1, min(int(prof.max_clips or 8), 8))
    top = sorted(scored, key=lambda item: item[0], reverse=True)[:max_clips]
    # Restore chronological order for intuitive editing.
    top.sort(key=lambda item: item[1])

    reason = (
        '本地语速密度、音频能量与语义断点保底切片（可自由微调起止时间并导出）'
        if valid_energies
        else '本地语速密度与语义断点保底切片（可自由微调起止时间并导出）'
    )
    clips: list[dict[str, Any]] = []
    for n, (score, s, e) in enumerate(top, 1):
        seg_rows = rows[s : e + 1]
        title = _clean_title(seg_rows, n)
        clips.append({
            'id': str(n),
            'start_time': to_srt_time(rows[s]['start']),
            'end_time': to_srt_time(rows[e]['end']),
            'outline': title,
            'content': [reason],
            'chunk_index': 0,
            'final_score': score,
            'recommend_reason': reason,
            'generated_title': title,
            'score_source': 'local_fallback',
            'fallback_origin': 'local_quick_cut',
        })

    if metadata_dir is not None:
        import json
        meta = Path(metadata_dir)
        meta.mkdir(parents=True, exist_ok=True)
        for fname in ('step3_all_scored.json', 'step4_titles.json'):
            (meta / fname).write_text(json.dumps(clips, ensure_ascii=False, indent=2), encoding='utf-8')

    logger.warning(
        'Local fallback slicer produced %d quick-cut clips (audio_energy=%s)',
        len(clips),
        bool(valid_energies),
    )
    return clips

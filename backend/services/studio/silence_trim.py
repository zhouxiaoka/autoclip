"""Tight Cut (jump-cut silence removal) for Studio drafts.

Detects long silent pauses in the draft's scenes via FFmpeg ``silencedetect``,
protects spoken subtitle cues so soft speech is never clipped, and splits
scenes while rebasing per-scene ``crop_track`` keyframes cleanly.
"""
from __future__ import annotations

from typing import Callable, Iterable

from backend.services.studio import boundaries
from backend.services.studio.models import CropPoint, Draft, Scene

MAX_DRAFT_SCENES = 30
SPEECH_GUARD_SEC = 0.08
MIN_TOTAL_SAVED_SEC = 0.25


def _merge_intervals(intervals: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    ordered = sorted((a, b) for a, b in intervals if b > a)
    if not ordered:
        return []
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(
    intervals: list[tuple[float, float]],
    protected: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    if not intervals or not protected:
        return intervals
    out: list[tuple[float, float]] = []
    for a, b in intervals:
        pieces = [(a, b)]
        for pa, pb in protected:
            if pb <= a or pa >= b:
                continue
            next_pieces: list[tuple[float, float]] = []
            for sa, sb in pieces:
                if pb <= sa or pa >= sb:
                    next_pieces.append((sa, sb))
                    continue
                if pa > sa:
                    next_pieces.append((sa, pa))
                if pb < sb:
                    next_pieces.append((pb, sb))
            pieces = next_pieces
            if not pieces:
                break
        out.extend(pieces)
    return out


def _slice_crop_track(
    track: list[CropPoint] | None,
    scene_start: float,
    sub_start: float,
    sub_end: float,
) -> list[CropPoint] | None:
    if not track:
        return None
    offset = max(0.0, sub_start - scene_start)
    sub_len = max(0.0, sub_end - sub_start)
    ordered = sorted(track, key=lambda pt: pt.start)
    active = ordered[0]
    for pt in ordered:
        if pt.start <= offset + 1e-6:
            active = pt
        else:
            break
    rebased: list[CropPoint] = [
        CropPoint(start=0.0, crop_x=active.crop_x, mode=active.mode, ease=0.0),
    ]
    for pt in ordered:
        rel = pt.start - offset
        if rel <= 1e-4:
            continue
        if rel >= sub_len - 1e-4:
            break
        rebased.append(
            CropPoint(
                start=round(rel, 3),
                crop_x=pt.crop_x,
                mode=pt.mode,
                ease=pt.ease,
            )
        )
    return rebased


def _unique_scene_id(base_id: str, index: int, used: set[str]) -> str:
    prefix = base_id[:80] if base_id else 'scene'
    candidate = f'{prefix}_t{index}'
    while candidate in used:
        index += 1
        candidate = f'{prefix}_t{index}'
    used.add(candidate)
    return candidate


def trim_draft_silences(
    video,
    draft: Draft,
    *,
    silences_fn: Callable[[float, float], list[tuple[float, float]]] | None = None,
    extra_cues: list[tuple[float, float]] | None = None,
    noise_db: int = -32,
    min_silence_sec: float = 0.70,
    keep_pad_sec: float = 0.14,
    min_keep_sec: float = 0.35,
    max_scenes: int = MAX_DRAFT_SCENES,
) -> dict:
    """Compute a jump-cut scene list with long silent pauses trimmed out."""
    original_scenes = list(draft.scenes)
    original_duration = sum(max(0.0, s.end - s.start) for s in original_scenes)
    if not original_scenes or original_duration < 1.5:
        return {
            'scenes': [s.model_dump() for s in original_scenes],
            'removed_count': 0,
            'removed_sec': 0.0,
            'original_duration_sec': round(original_duration, 2),
            'new_duration_sec': round(original_duration, 2),
        }

    window_lo = min(s.start for s in original_scenes)
    window_hi = max(s.end for s in original_scenes)
    finder = silences_fn or boundaries.audio_silences(video, noise_db=noise_db, min_sec=min_silence_sec)
    raw_silences = _merge_intervals(finder(window_lo, window_hi) or [])

    # Protect spoken cues so quiet speech endings or whispers are never clipped.
    protected_raw: list[tuple[float, float]] = []
    if draft.packaging and draft.packaging.cues:
        for cue in draft.packaging.cues:
            if cue.end > cue.start:
                protected_raw.append((max(0.0, cue.start - SPEECH_GUARD_SEC), cue.end + SPEECH_GUARD_SEC))
    for cue_start, cue_end in extra_cues or ():
        if cue_end > cue_start:
            protected_raw.append((max(0.0, cue_start - SPEECH_GUARD_SEC), cue_end + SPEECH_GUARD_SEC))
    protected = _merge_intervals(protected_raw)

    safe_silences = [
        (a, b)
        for a, b in _subtract_intervals(raw_silences, protected)
        if (b - a) >= min_silence_sec
    ]

    # Collect candidate cuts per scene: (scene_idx, cut_start, cut_end, is_inner)
    candidates: list[tuple[int, float, float, bool]] = []
    for idx, scene in enumerate(original_scenes):
        for sa, sb in safe_silences:
            lo = max(scene.start, sa)
            hi = min(scene.end, sb)
            if hi - lo < min_silence_sec:
                continue
            cut_lo = lo + keep_pad_sec
            cut_hi = hi - keep_pad_sec
            if cut_hi - cut_lo < 0.25:
                continue
            is_inner = (cut_lo > scene.start + min_keep_sec) and (cut_hi < scene.end - min_keep_sec)
            candidates.append((idx, round(cut_lo, 3), round(cut_hi, 3), is_inner))

    if not candidates:
        return {
            'scenes': [s.model_dump() for s in original_scenes],
            'removed_count': 0,
            'removed_sec': 0.0,
            'original_duration_sec': round(original_duration, 2),
            'new_duration_sec': round(original_duration, 2),
        }

    # Respect max_scenes budget: inner cuts add +1 scene each; keep longest pauses first.
    split_budget = max(0, max_scenes - len(original_scenes))
    selected: list[tuple[int, float, float, bool]] = []
    for item in sorted(candidates, key=lambda row: row[2] - row[1], reverse=True):
        if item[3]:
            if split_budget <= 0:
                continue
            split_budget -= 1
        selected.append(item)

    cuts_by_scene: dict[int, list[tuple[float, float]]] = {}
    for idx, cut_lo, cut_hi, _ in selected:
        cuts_by_scene.setdefault(idx, []).append((cut_lo, cut_hi))

    new_scenes: list[Scene] = []
    used_ids: set[str] = set()
    removed_count = 0

    for idx, scene in enumerate(original_scenes):
        cuts = _merge_intervals(cuts_by_scene.get(idx, []))
        if not cuts:
            used_ids.add(scene.id)
            new_scenes.append(scene)
            continue
        cursor = scene.start
        pieces: list[tuple[float, float]] = []
        scene_removed = 0
        for cut_lo, cut_hi in cuts:
            if cut_lo - cursor >= min_keep_sec:
                pieces.append((round(cursor, 3), round(cut_lo, 3)))
            if cut_hi > cursor:
                scene_removed += 1
            cursor = max(cursor, cut_hi)
        if scene.end - cursor >= min_keep_sec:
            pieces.append((round(cursor, 3), round(scene.end, 3)))

        if not pieces:
            # Never erase an entire scene.
            used_ids.add(scene.id)
            new_scenes.append(scene)
            continue

        removed_count += scene_removed
        for part_idx, (sub_start, sub_end) in enumerate(pieces, start=1):
            if sub_end - sub_start < 0.1:
                continue
            if len(pieces) == 1 and scene.id not in used_ids:
                sid = scene.id
                used_ids.add(sid)
            else:
                sid = _unique_scene_id(scene.id, part_idx, used_ids)
            new_scenes.append(
                Scene(
                    id=sid,
                    label=scene.label,
                    start=sub_start,
                    end=sub_end,
                    evidence=scene.evidence,
                    crop_x=scene.crop_x,
                    crop_track=_slice_crop_track(scene.crop_track, scene.start, sub_start, sub_end),
                    framing_source=scene.framing_source,
                    framing_adjusted=scene.framing_adjusted,
                )
            )

    new_duration = sum(max(0.0, s.end - s.start) for s in new_scenes)
    removed_sec = max(0.0, original_duration - new_duration)
    if not new_scenes or new_duration < 1.0 or removed_sec < MIN_TOTAL_SAVED_SEC or len(new_scenes) > max_scenes:
        return {
            'scenes': [s.model_dump() for s in original_scenes],
            'removed_count': 0,
            'removed_sec': 0.0,
            'original_duration_sec': round(original_duration, 2),
            'new_duration_sec': round(original_duration, 2),
        }

    return {
        'scenes': [s.model_dump() for s in new_scenes],
        'removed_count': removed_count,
        'removed_sec': round(removed_sec, 2),
        'original_duration_sec': round(original_duration, 2),
        'new_duration_sec': round(new_duration, 2),
    }

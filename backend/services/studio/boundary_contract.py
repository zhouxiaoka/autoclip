"""Unified ClipBoundaryContract: read-only boundary verification + bounded local repair (v1.8.2 Phase 1B).

Separates *boundary verification* (fast, deterministic, zero LLM calls) from *re-editing* so
verified `editorial_v2` cuts keep zero drift when clean, while still catching & repairing
plain-SRT mid-sentence cutoffs, leading fragments, and post-platform-limit truncations.

Evidence hierarchy:
  - Tier 1 (`word_timestamps`): exact word-level timestamps + optional silence valleys.
  - Tier 2 (`srt_sentence` / `audio_silence`): plain SRT sentence/speaker boundaries +
    optional FFmpeg silence valley snapping (never blindly adding +2s into the next sentence).
  - Tier 3 (`unverified`): explicit honesty when neither words, punctuation, speaker turns,
    nor audio silences can confirm sentence completion (never silently faked as verified).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Sequence

from backend.services.studio import boundaries

BoundaryEvidence = Literal[
    "word_timestamps",
    "srt_sentence",
    "audio_silence",
    "verified_editorial",
    "unverified",
]

MAX_LOCAL_TAIL_EXTEND_SEC = 12.0
_EDGE_TOL_SEC = 0.15


@dataclass(frozen=True)
class BoundaryCheckResult:
    start: float
    end: float
    evidence: BoundaryEvidence
    changed: bool
    defects: tuple[str, ...] = ()


def _clamp_bounds(
    *,
    source_duration: float = 0.0,
    source_window: tuple[float, float] | None = None,
    neighbor_limits: tuple[float, float] | None = None,
) -> tuple[float, float | None]:
    lo = 0.0
    hi: float | None = float(source_duration) if source_duration and source_duration > 0 else None
    if source_window is not None:
        ws, we = float(source_window[0]), float(source_window[1])
        lo = max(lo, ws)
        hi = min(hi, we) if hi is not None else we
    if neighbor_limits is not None:
        ns, ne = float(neighbor_limits[0]), float(neighbor_limits[1])
        lo = max(lo, ns)
        hi = min(hi, ne) if hi is not None else ne
    return lo, hi


def _snap_end_to_silence(
    candidate: float,
    silences: Sequence[tuple[float, float]] | None,
    *,
    next_speech_start: float | None,
    max_end: float | None,
) -> tuple[float, bool]:
    """Snap `candidate` into a nearby silence valley without crossing into the next sentence."""
    if not silences:
        return candidate, False
    ceiling = candidate + 0.6
    if next_speech_start is not None:
        ceiling = min(ceiling, next_speech_start)
    if max_end is not None:
        ceiling = min(ceiling, max_end)
    floor = candidate - 0.15
    for s_start, s_end in silences:
        if s_end < floor or s_start > ceiling:
            continue
        mid = max(candidate, min(ceiling, 0.5 * (max(s_start, floor) + min(s_end, ceiling))))
        return round(mid, 3), True
    return candidate, False


def _extract_words(entries: Sequence[dict[str, Any]]) -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    for entry in entries or ():
        raw_words = entry.get("words") if isinstance(entry, dict) else None
        if not isinstance(raw_words, (list, tuple)):
            continue
        for w in raw_words:
            if not isinstance(w, dict):
                continue
            try:
                ws = float(w.get("start") if "start" in w else w["start_time"])
                we = float(w.get("end") if "end" in w else w["end_time"])
            except (KeyError, TypeError, ValueError):
                continue
            txt = str(w.get("word") if "word" in w else w.get("text") or "").strip()
            if txt and we > ws:
                out.append((ws, we, txt))
    out.sort(key=lambda item: item[0])
    return out


def _is_speaker_turn_row(text: str) -> bool:
    stripped = (text or "").lstrip()
    return stripped.startswith(">>")


def _detect_leading_fragment(rows: list[boundaries.Row], start: float, has_punct: bool) -> float | None:
    """Return a cleaner sentence start if `start` clearly lands mid-sentence inside a row."""
    for idx, (rs, re_t, text) in enumerate(rows):
        if not (rs <= start < re_t):
            continue
        # Check if `start` lands strictly inside a row that contains an inner sentence break.
        if start >= rs + 0.25 and start < re_t - 0.15:
            inner = boundaries._inner_ends(text)
            if inner:
                for off in inner:
                    t_break = boundaries._time_at((rs, re_t, text), off)
                    if t_break >= start - 0.15 and t_break < re_t - 0.1:
                        return round(t_break, 3)
            # No inner sentence break in this row: if this row itself ends a sentence and the next
            # row starts shortly after, advance cleanly to the next row start.
            if boundaries.ends_sentence(rows, idx, has_punct) and idx + 1 < len(rows):
                return round(rows[idx + 1][0], 3)
        break
    return None


def _last_overlapping_index(rows: list[boundaries.Row], start: float, end: float) -> int | None:
    last_idx: int | None = None
    for idx, (rs, re_t, _text) in enumerate(rows):
        if re_t <= start + 0.05:
            continue
        if rs >= end - 0.05:
            break
        last_idx = idx
    return last_idx


def _is_clean_sentence_end(rows: list[boundaries.Row], last_idx: int, end: float, has_punct: bool) -> bool:
    rs, re_t, text = rows[last_idx]
    if end >= re_t - _EDGE_TOL_SEC and boundaries.ends_sentence(rows, last_idx, has_punct):
        return True
    for off in boundaries._inner_ends(text):
        t_break = boundaries._time_at((rs, re_t, text), off)
        if abs(end - t_break) <= 0.25:
            return True
    return False


def verify_and_repair_boundary(
    start: float,
    end: float,
    entries: Sequence[dict[str, Any]] | None,
    *,
    silences: Sequence[tuple[float, float]] | None = None,
    source_duration: float = 0.0,
    source_window: tuple[float, float] | None = None,
    neighbor_limits: tuple[float, float] | None = None,
    editorial_verified: bool = False,
    allow_repair: bool = True,
) -> BoundaryCheckResult:
    """Verify a clip's [start, end] against Tier 1/2/3 evidence and locally repair concrete defects."""
    min_start, max_end = _clamp_bounds(
        source_duration=source_duration,
        source_window=source_window,
        neighbor_limits=neighbor_limits,
    )
    orig_start = max(min_start, float(start))
    orig_end = min(max_end, float(end)) if max_end is not None else float(end)
    if orig_end <= orig_start:
        return BoundaryCheckResult(
            start=orig_start,
            end=orig_end,
            evidence="unverified",
            changed=False,
            defects=("invalid_span",),
        )

    # No subtitle entries available: check audio silence or honestly mark unverified.
    if not entries:
        if editorial_verified:
            return BoundaryCheckResult(orig_start, orig_end, "verified_editorial", False, ())
        snapped_end, snapped = _snap_end_to_silence(orig_end, silences, next_speech_start=None, max_end=max_end)
        if snapped:
            return BoundaryCheckResult(orig_start, snapped_end, "audio_silence", abs(snapped_end - orig_end) > 1e-3, ())
        return BoundaryCheckResult(orig_start, orig_end, "unverified", False, ("no_evidence",))

    # Tier 1: Word-level timestamps
    words = _extract_words(entries)
    if words:
        new_start, new_end = orig_start, orig_end
        defects: list[str] = []
        # Avoid cutting mid-word at tail
        for idx, (ws, we, wtxt) in enumerate(words):
            if ws < new_end < we:
                defects.append("trailing_mid_word")
                if allow_repair:
                    candidate = we
                    if max_end is not None:
                        candidate = min(candidate, max_end)
                    new_end = max(new_end, candidate)
                break
        next_ws = next((ws for ws, _we, _t in words if ws >= new_end - 0.02), None)
        snapped_end, _ = _snap_end_to_silence(new_end, silences, next_speech_start=next_ws, max_end=max_end)
        if allow_repair and defects:
            new_end = snapped_end
        changed = abs(new_start - orig_start) > 1e-3 or abs(new_end - orig_end) > 1e-3
        return BoundaryCheckResult(
            start=round(new_start, 3),
            end=round(new_end, 3),
            evidence="word_timestamps",
            changed=changed,
            defects=tuple(defects),
        )

    # Tier 2: Plain SRT without word-level timestamps (+ optional audio silences)
    rows = boundaries.rows_from_entries(entries)
    if not rows:
        if editorial_verified:
            return BoundaryCheckResult(orig_start, orig_end, "verified_editorial", False, ())
        return BoundaryCheckResult(orig_start, orig_end, "unverified", False, ("no_evidence",))

    has_punct = boundaries.punctuated(rows)
    last_idx = _last_overlapping_index(rows, orig_start, orig_end)
    if last_idx is None:
        return BoundaryCheckResult(
            orig_start,
            orig_end,
            "verified_editorial" if editorial_verified else "unverified",
            False,
            () if editorial_verified else ("no_evidence",),
        )

    # Check if there is enough punctuation / turn / pause / silence evidence at all.
    has_pause_after = (
        last_idx + 1 >= len(rows)
        or (rows[last_idx + 1][0] - rows[last_idx][1] >= boundaries.PAUSE_SEC)
        or _is_speaker_turn_row(rows[last_idx + 1][2])
    )
    if not has_punct and not has_pause_after and not silences:
        # Unpunctuated continuous stream with no pauses and no audio silence evidence -> honest unverified!
        return BoundaryCheckResult(
            start=round(orig_start, 3),
            end=round(orig_end, 3),
            evidence="unverified",
            changed=False,
            defects=("no_evidence",),
        )

    new_start, new_end = orig_start, orig_end
    defects: list[str] = []
    snapped_silence = False

    # 1. Check leading fragment
    lead_fix = _detect_leading_fragment(rows, orig_start, has_punct)
    if lead_fix is not None and lead_fix < orig_end - 1.0:
        defects.append("leading_fragment")
        if allow_repair:
            new_start = max(min_start, lead_fix)

    # 2. Check trailing mid-sentence cutoff
    if not _is_clean_sentence_end(rows, last_idx, orig_end, has_punct):
        defects.append("trailing_mid_sentence")
        if allow_repair:
            end_idx, end_off = boundaries._end_cut(rows, last_idx, orig_end, has_punct)
            row_s, row_e, row_txt = rows[end_idx]
            candidate_end = boundaries._time_at((row_s, row_e, row_txt), end_off) if end_off < len(row_txt) else row_e
            # Never cross into the next speaker turn or exceed MAX_LOCAL_TAIL_EXTEND_SEC
            next_row_start = rows[end_idx + 1][0] if end_idx + 1 < len(rows) else None
            if candidate_end > orig_end and (candidate_end - orig_end) <= MAX_LOCAL_TAIL_EXTEND_SEC:
                if max_end is not None:
                    candidate_end = min(candidate_end, max_end)
                if next_row_start is not None:
                    candidate_end = min(candidate_end, next_row_start)
                snapped_end, snapped_silence = _snap_end_to_silence(
                    candidate_end,
                    silences,
                    next_speech_start=next_row_start,
                    max_end=max_end,
                )
                if snapped_end > orig_end:
                    new_end = snapped_end

    # Clamp final result to hard constraints
    new_start = max(min_start, new_start)
    if max_end is not None:
        new_end = min(max_end, new_end)
    if new_end <= new_start:
        new_start, new_end = orig_start, orig_end

    changed = abs(new_start - orig_start) > 1e-3 or abs(new_end - orig_end) > 1e-3
    if not defects and editorial_verified:
        evidence: BoundaryEvidence = "verified_editorial"
    elif snapped_silence:
        evidence = "audio_silence"
    elif has_punct or has_pause_after:
        evidence = "srt_sentence"
    else:
        evidence = "unverified"

    return BoundaryCheckResult(
        start=round(new_start, 3),
        end=round(new_end, 3),
        evidence=evidence,
        changed=changed,
        defects=tuple(defects),
    )


def recheck_trimmed_boundary(
    start: float,
    target_end: float,
    entries: Sequence[dict[str, Any]] | None,
    *,
    silences: Sequence[tuple[float, float]] | None = None,
    min_duration: float = 1.0,
) -> BoundaryCheckResult:
    """Re-verify a boundary shortened by `_fit_platform_limit`, snapping to the latest sentence end <= target_end."""
    floor = float(start) + max(0.5, float(min_duration))
    ceiling = float(target_end)
    if ceiling <= floor or not entries:
        return BoundaryCheckResult(
            start=round(float(start), 3),
            end=round(ceiling, 3),
            evidence="unverified",
            changed=False,
            defects=("platform_limit_trimmed", "no_evidence"),
        )

    rows = boundaries.rows_from_entries(entries)
    if not rows:
        from backend.pipeline.quality import to_seconds

        raw_ends: list[float] = []
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("end_time"):
                continue
            try:
                et = float(to_seconds(entry["end_time"]))
            except (TypeError, ValueError):
                continue
            if floor < et <= ceiling:
                raw_ends.append(et)
        fallback = max(raw_ends) if raw_ends else ceiling
        return BoundaryCheckResult(
            start=round(float(start), 3),
            end=round(fallback, 3),
            evidence="unverified",
            changed=abs(fallback - ceiling) > 1e-3,
            defects=("platform_limit_trimmed", "no_evidence"),
        )

    has_punct = boundaries.punctuated(rows)
    sentence_ends: list[tuple[float, float | None]] = []
    any_ends: list[float] = []
    for idx, (rs, re_t, text) in enumerate(rows):
        if re_t <= floor:
            continue
        if rs >= ceiling:
            break
        next_start = rows[idx + 1][0] if idx + 1 < len(rows) else None
        # Inner sentence endings inside the row
        for off in boundaries._inner_ends(text):
            t_break = boundaries._time_at((rs, re_t, text), off)
            if floor < t_break <= ceiling:
                sentence_ends.append((t_break, re_t))
        if floor < re_t <= ceiling:
            any_ends.append(re_t)
            if boundaries.ends_sentence(rows, idx, has_punct):
                sentence_ends.append((re_t, next_start))

    if sentence_ends:
        best_end, next_start = max(sentence_ends, key=lambda pair: pair[0])
        snapped_end, snapped = _snap_end_to_silence(
            best_end,
            silences,
            next_speech_start=next_start,
            max_end=ceiling,
        )
        return BoundaryCheckResult(
            start=round(float(start), 3),
            end=round(snapped_end, 3),
            evidence="audio_silence" if snapped else "srt_sentence",
            changed=True,
            defects=("platform_limit_trimmed",),
        )

    fallback_end = max(any_ends) if any_ends else ceiling
    return BoundaryCheckResult(
        start=round(float(start), 3),
        end=round(fallback_end, 3),
        evidence="unverified",
        changed=abs(fallback_end - ceiling) > 1e-3,
        defects=("platform_limit_trimmed", "no_evidence"),
    )

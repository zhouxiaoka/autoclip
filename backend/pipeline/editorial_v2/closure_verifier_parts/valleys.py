"""Sentence splitting, speaking-rate bounds, payoff matching, and O(log N) voice-valley snapping."""
from __future__ import annotations

import bisect
import re

from ..contracts import DiscourseDocument, DiscourseRow, VoiceValley
from ..discourse_rules import normalize_for_quote_match


def _cv():
    from .. import closure_verifier as m
    return m


def _split_sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Split ``text`` into ``(start_char, end_char, sentence_text)`` spans."""
    cv = _cv()
    if not text or not text.strip():
        return []
    spans: list[tuple[int, int, str]] = []
    pos = 0
    for match in cv._SENTENCE_BOUNDARY_RE.finditer(text):
        end_idx = match.end()
        raw_seg = text[pos:end_idx]
        stripped = raw_seg.strip()
        if stripped:
            # Trim trailing whitespace from span end so end_char_offset points right after punctuation
            seg_end = pos + len(raw_seg.rstrip())
            seg_start = pos + (len(raw_seg) - len(raw_seg.lstrip()))
            spans.append((seg_start, seg_end, stripped))
        pos = end_idx
    if pos < len(text):
        raw_tail = text[pos:]
        stripped = raw_tail.strip()
        if stripped:
            seg_start = pos + (len(raw_tail) - len(raw_tail.lstrip()))
            seg_end = pos + len(raw_tail.rstrip())
            spans.append((seg_start, seg_end, stripped))
    return spans


def _min_speaking_duration(text: str) -> float:
    """Lower-bound physical speaking duration using CJK (0.095s) and EN (0.048s) rates."""
    cv = _cv()
    if not text:
        return 0.0
    cjk_count = len(cv._CJK_CHAR_RE.findall(text))
    non_cjk = len(re.sub(r"[\s\u4e00-\u9fff\u3040-\u30ff]", "", text))
    return cjk_count * 0.095 + non_cjk * 0.048


def _char_speech_weight(text: str) -> float:
    """Relative speech-duration weight for proportional inner-row split estimation."""
    cv = _cv()
    if not text:
        return 0.0
    cjk_count = len(cv._CJK_CHAR_RE.findall(text))
    non_cjk = len(re.sub(r"[\s\u4e00-\u9fff\u3040-\u30ff]", "", text))
    return cjk_count * 2.0 + non_cjk * 1.0


def _span_text(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
    *,
    start_char_offset: int = 0,
    end_char_offset: int | None = None,
) -> str:
    if not doc.rows or start_row > end_row:
        return ""
    lo = max(0, start_row)
    hi = min(len(doc.rows) - 1, end_row)
    parts: list[str] = []
    for idx in range(lo, hi + 1):
        txt = doc.rows[idx].text
        if idx == lo and start_char_offset > 0:
            txt = txt[start_char_offset:]
        if idx == hi and end_char_offset is not None:
            cutoff = end_char_offset - (start_char_offset if idx == lo else 0)
            txt = txt[: max(0, cutoff)]
        txt = txt.strip()
        if txt:
            parts.append(txt)
    return " ".join(parts)


def _payoff_is_present(
    doc: DiscourseDocument,
    payoff_quote: str,
    start_row: int,
    end_row: int,
    *,
    start_char_offset: int = 0,
    end_char_offset: int | None = None,
) -> bool:
    cv = _cv()
    norm_payoff = normalize_for_quote_match(payoff_quote)
    if not norm_payoff or len(norm_payoff) < 4:
        return True
    span_norm = normalize_for_quote_match(
        cv._span_text(
            doc,
            start_row,
            end_row,
            start_char_offset=start_char_offset,
            end_char_offset=end_char_offset,
        )
    )
    if not span_norm:
        return False
    if norm_payoff in span_norm:
        return True
    # Allow partial match (>= 70% of payoff tokens/chars contiguous or prefix/suffix)
    probe_len = max(4, int(len(norm_payoff) * 0.7))
    return norm_payoff[:probe_len] in span_norm or norm_payoff[-probe_len:] in span_norm


def snap_to_voice_valleys(
    doc: DiscourseDocument,
    start_sec: float,
    end_sec: float,
    *,
    start_row: int | None = None,
    end_row: int | None = None,
    end_char_offset: int | None = None,
) -> tuple[float, float, list[str]]:
    """Snap ``(start_sec, end_sec)`` to pre-computed ``doc.valleys`` in O(log N).

    Uses ``bisect`` on ``doc.valleys`` with zero FFmpeg subprocess calls:
    - Head snap: snaps to the end of a preceding voice valley minus ``0.08s``
      to avoid prior-sentence bleed.
    - Tail snap: handles inner-row period cuts (using CJK/EN speaking-rate
      bounds) and row-boundary cuts by snapping to
      ``valley.start + min(0.26, 0.55 * valley.duration)``.
    """
    cv = _cv()
    ops: list[str] = []
    valleys = doc.valleys
    valley_starts = [v.start for v in valleys]
    valley_ends = [v.end for v in valleys]
    total_sec = max(doc.total_sec, end_sec)

    new_start = max(0.0, float(start_sec))
    new_end = max(new_start + 0.05, float(end_sec))

    # --- 1. Head valley snap ---
    if valleys:
        # Look for valleys ending near start_sec: [start_sec - 0.65, start_sec + 0.15]
        lo_idx = bisect.bisect_left(valley_ends, new_start - 0.65)
        best_head: VoiceValley | None = None
        best_dist = float("inf")
        idx = lo_idx
        while idx < len(valleys) and valleys[idx].start <= new_start + 0.15:
            v = valleys[idx]
            if v.end >= new_start - 0.65 and v.start <= new_start + 0.12:
                dist = abs(v.end - new_start)
                if dist < best_dist:
                    best_dist = dist
                    best_head = v
            idx += 1
        if best_head is not None:
            candidate_start = max(best_head.start, best_head.end - cv._HEAD_VALLEY_LEAD_SEC)
            # Do not chop into the first syllable or jump backward across a huge gap
            if new_start - 0.65 <= candidate_start <= new_start + 0.12 and candidate_start < new_end - 0.2:
                new_start = round(max(0.0, candidate_start), 3)
                ops.append("head_valley_snap")

    # --- 2. Tail valley snap (inner-row period cut vs row-boundary) ---
    row_obj: DiscourseRow | None = doc.row_at(end_row) if end_row is not None else None
    is_inner_cut = (
        row_obj is not None
        and end_char_offset is not None
        and 0 < end_char_offset < len(row_obj.text.rstrip())
    )

    if is_inner_cut and row_obj is not None and end_char_offset is not None:
        prefix = row_obj.text[:end_char_offset].strip()
        suffix = row_obj.text[end_char_offset:].strip()
        total_w = cv._char_speech_weight(prefix) + cv._char_speech_weight(suffix)
        frac = (cv._char_speech_weight(prefix) / total_w) if total_w > 0 else 0.5
        est_cut = row_obj.start + frac * row_obj.duration

        prefix_min = cv._min_speaking_duration(prefix)
        suffix_min = cv._min_speaking_duration(suffix)
        lo_b = max(row_obj.start + 0.12, min(est_cut - 0.35, row_obj.start + prefix_min))
        hi_b = min(row_obj.end - 0.05, max(est_cut + 0.45, row_obj.end - suffix_min))
        if lo_b > hi_b:
            lo_b = max(row_obj.start + 0.1, min(est_cut, row_obj.end - 0.05))
            hi_b = min(row_obj.end - 0.05, max(est_cut, lo_b))

        snapped_inner = False
        if valleys:
            pos = bisect.bisect_left(valley_starts, lo_b - 1.5)
            best_v: VoiceValley | None = None
            best_score = -1.0
            while pos < len(valleys) and valleys[pos].start <= hi_b:
                v = valleys[pos]
                if v.end >= lo_b and v.start <= hi_b and v.duration >= cv._MIN_INNER_VALLEY_SEC:
                    # Prefer valleys closest to est_cut with strong duration/contrast
                    dist_pen = abs(v.midpoint - est_cut)
                    score = v.duration * 2.0 + v.contrast_ratio * 0.15 - dist_pen * 0.5
                    if score > best_score:
                        best_score = score
                        best_v = v
                pos += 1
            if best_v is not None:
                pad = min(cv._TAIL_VALLEY_MAX_PAD_SEC, cv._TAIL_VALLEY_FRAC * best_v.duration)
                cand_end = min(row_obj.end, max(new_start + 0.2, best_v.start + pad))
                new_end = round(cand_end, 3)
                ops.append("inner_row_valley_snap")
                snapped_inner = True

        if not snapped_inner:
            new_end = round(max(new_start + 0.2, min(hi_b, max(lo_b, est_cut))), 3)
            ops.append("inner_row_char_cut")
    elif valleys:
        # Row-boundary tail snap: search [end_sec - 0.35, end_sec + 0.85]
        # Note: Whisper SRT cues often touch (next_row.start == end_sec) even when
        # a real acoustic voice valley exists, so trust best_tail.end as the true
        # speech-free ceiling rather than clamping to next_row.start.
        win_lo = max(new_start + 0.2, new_end - 0.35)
        win_hi = min(total_sec, new_end + 0.85)
        pos = bisect.bisect_left(valley_starts, win_lo - 1.5)
        best_tail: VoiceValley | None = None
        best_tail_dist = float("inf")
        while pos < len(valleys) and valleys[pos].start <= win_hi:
            v = valleys[pos]
            if v.end >= win_lo and v.start <= win_hi and v.duration >= cv._MIN_INNER_VALLEY_SEC:
                dist = abs(v.start - new_end)
                if dist < best_tail_dist:
                    best_tail_dist = dist
                    best_tail = v
            pos += 1
        if best_tail is not None:
            pad = min(cv._TAIL_VALLEY_MAX_PAD_SEC, cv._TAIL_VALLEY_FRAC * best_tail.duration)
            cand_end = min(total_sec, best_tail.end, best_tail.start + pad)
            if cand_end >= new_end - 0.30 and cand_end > new_start + 0.2:
                new_end = round(cand_end, 3)
                ops.append("valley_snap")

    if new_end <= new_start:
        new_end = round(new_start + 0.1, 3)
    return new_start, new_end, ops

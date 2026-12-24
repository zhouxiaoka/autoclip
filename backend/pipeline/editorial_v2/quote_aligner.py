"""Deterministic quote-to-row alignment for Editorial Clip Engine v2.

Eliminates LLM row-index drift (off-by-N and Python half-open-end mistakes) by
anchoring ``start_quote``, ``end_quote``, and ``payoff_quote`` against normalized
``DiscourseDocument`` rows with Traditional/Simplified Chinese and punctuation
invariance.
"""
from __future__ import annotations

from difflib import SequenceMatcher

from .contracts import AlignedCandidate, DiscourseDocument, NarrativeCandidate
from .discourse_rules import normalize_for_quote_match

DEFAULT_SEARCH_RADIUS = 8
MIN_FUZZY_COVERAGE = 0.72
_SHORT_QUOTE_EXACT_LEN = 3
_PAYOFF_END_EXPAND_ROWS = 3
_PAYOFF_START_EXPAND_ROWS = 2


def _normalize_row_with_char_map(text: str) -> tuple[str, list[int]]:
    """Normalize ``text`` char-by-char so every normalized char maps to its raw index."""
    norm_chars: list[str] = []
    raw_indices: list[int] = []
    for raw_idx, ch in enumerate(text):
        piece = normalize_for_quote_match(ch)
        if not piece:
            continue
        for out_ch in piece:
            norm_chars.append(out_ch)
            raw_indices.append(raw_idx)
    return "".join(norm_chars), raw_indices


def _build_window_index(
    doc: DiscourseDocument,
    lo: int,
    hi: int,
) -> tuple[str, list[tuple[int, int]]]:
    """Concatenate normalized row text in ``[lo, hi]`` with ``(row_id, raw_char_idx)`` map."""
    parts: list[str] = []
    char_map: list[tuple[int, int]] = []
    for r_id in range(lo, hi + 1):
        row = doc.rows[r_id]
        row_norm, raw_indices = _normalize_row_with_char_map(row.text)
        if not row_norm:
            continue
        parts.append(row_norm)
        for raw_idx in raw_indices:
            char_map.append((r_id, raw_idx))
    return "".join(parts), char_map


def _find_exact_matches(haystack: str, needle: str) -> list[tuple[int, int]]:
    matches: list[tuple[int, int]] = []
    if not needle or not haystack:
        return matches
    start = 0
    n_len = len(needle)
    while True:
        pos = haystack.find(needle, start)
        if pos < 0:
            break
        matches.append((pos, pos + n_len - 1))
        start = pos + 1
    return matches


def _best_fuzzy_span(
    haystack: str,
    needle: str,
    char_map: list[tuple[int, int]],
    target_row: int,
    is_end: bool,
) -> tuple[int, int, float] | None:
    """Find the highest-coverage compact fuzzy match of ``needle`` in ``haystack``.

    Returns ``(first_norm_idx, last_norm_idx, coverage)`` or ``None``.
    """
    n_len = len(needle)
    h_len = len(haystack)
    if n_len <= _SHORT_QUOTE_EXACT_LEN or h_len == 0:
        return None

    # Candidate windows around every row start (and sliding stride for long rows)
    row_starts: list[int] = []
    prev_row = -1
    for idx, (r_id, _raw_i) in enumerate(char_map):
        if r_id != prev_row:
            row_starts.append(idx)
            prev_row = r_id

    win_len = min(h_len, max(n_len, int(round(n_len * 1.25)) + 4))
    stride = max(4, n_len // 3)
    probe_starts: set[int] = set(row_starts)
    for pos in range(0, max(1, h_len - n_len + 1), stride):
        probe_starts.add(pos)

    best_score = 0.0
    best_dist = 10**9
    best_span: tuple[int, int] | None = None

    for w_start in sorted(probe_starts):
        w_end = min(h_len, w_start + win_len)
        if w_end - w_start < max(1, int(n_len * 0.6)):
            continue
        segment = haystack[w_start:w_end]
        matcher = SequenceMatcher(None, needle, segment, autojunk=False)
        blocks = [b for b in matcher.get_matching_blocks() if b.size > 0]
        if not blocks:
            continue

        matched_chars = sum(b.size for b in blocks)
        coverage = matched_chars / float(n_len)
        if coverage < MIN_FUZZY_COVERAGE:
            continue

        seg_first = w_start + blocks[0].b
        seg_last = w_start + blocks[-1].b + blocks[-1].size - 1
        span_len = seg_last - seg_first + 1
        # Reject matches scattered across an overly wide span
        if span_len > max(n_len * 1.75 + 6, n_len + 14):
            continue

        anchor_row = char_map[seg_last][0] if is_end else char_map[seg_first][0]
        dist = abs(anchor_row - target_row)
        if (coverage > best_score + 0.015) or (
            abs(coverage - best_score) <= 0.015 and dist < best_dist
        ):
            best_score = coverage
            best_dist = dist
            best_span = (seg_first, seg_last)

    if best_span is None:
        return None
    return best_span[0], best_span[1], round(min(1.0, best_score), 4)


def _locate_quote_in_range(
    doc: DiscourseDocument,
    lo: int,
    hi: int,
    target_row: int,
    quote: str,
    *,
    is_end: bool = False,
) -> tuple[int, int | None, float, bool]:
    """Locate ``quote`` inside inclusive row range ``[lo, hi]``.

    Returns ``(aligned_row_id, char_offset, confidence, matched)``.
    For ``is_end=False``, ``char_offset`` is the inclusive raw start index in ``aligned_row_id``.
    For ``is_end=True``, ``char_offset`` is the exclusive raw end index in ``aligned_row_id``.
    """
    n_rows = len(doc.rows)
    if n_rows == 0:
        return 0, None, 0.0, False

    clamped_lo = max(0, min(lo, n_rows - 1))
    clamped_hi = max(clamped_lo, min(hi, n_rows - 1))
    clamped_target = max(clamped_lo, min(target_row, clamped_hi))

    norm_q = normalize_for_quote_match(quote)
    if not norm_q:
        return clamped_target, None, 0.0, False

    haystack, char_map = _build_window_index(doc, clamped_lo, clamped_hi)
    if not haystack:
        return clamped_target, None, 0.0, False

    exact_hits = _find_exact_matches(haystack, norm_q)
    if exact_hits:
        best_hit = min(
            exact_hits,
            key=lambda span: abs((char_map[span[1]][0] if is_end else char_map[span[0]][0]) - clamped_target),
        )
        first_idx, last_idx = best_hit
        if is_end:
            row_id, raw_char = char_map[last_idx]
            return row_id, raw_char + 1, 1.0, True
        row_id, raw_char = char_map[first_idx]
        return row_id, raw_char, 1.0, True

    fuzzy = _best_fuzzy_span(haystack, norm_q, char_map, clamped_target, is_end)
    if fuzzy is not None:
        first_idx, last_idx, coverage = fuzzy
        if is_end:
            row_id, raw_char = char_map[last_idx]
            return row_id, raw_char + 1, coverage, True
        row_id, raw_char = char_map[first_idx]
        return row_id, raw_char, coverage, True

    return clamped_target, None, 0.0, False


def align_quote_to_row(
    doc: DiscourseDocument,
    target_row: int,
    quote: str,
    *,
    search_radius: int = DEFAULT_SEARCH_RADIUS,
    is_end: bool = False,
) -> tuple[int, float, bool]:
    """Align ``quote`` to the best matching row within ``±search_radius`` of ``target_row``.

    Uses ``normalize_for_quote_match`` for Traditional/Simplified Chinese and
    punctuation invariance.  Returns ``(aligned_row_id, match_confidence, matched)``.
    """
    n_rows = len(doc.rows)
    if n_rows == 0:
        return 0, 0.0, False
    clamped_target = max(0, min(int(target_row), n_rows - 1))
    radius = max(0, int(search_radius))
    lo = max(0, clamped_target - radius)
    hi = min(n_rows - 1, clamped_target + radius)
    row_id, _char_offset, confidence, matched = _locate_quote_in_range(
        doc,
        lo,
        hi,
        clamped_target,
        quote,
        is_end=is_end,
    )
    return row_id, confidence, matched


def _complete_split_payoff(
    doc: DiscourseDocument, start: int, end: int, normalized_quote: str,
) -> tuple[int, int]:
    """Only extend a fuzzy hit for a contiguous quote crossing a cut in the same turn."""
    lo = max(0, start - _PAYOFF_START_EXPAND_ROWS)
    hi = min(len(doc.rows) - 1, end + _PAYOFF_END_EXPAND_ROWS)
    text, char_map = _build_window_index(doc, lo, hi)
    for left, right in _find_exact_matches(text, normalized_quote):
        first, last = char_map[left][0], char_map[right][0]
        # A separate repetition outside the clip is not a continuation.
        if last < start or first > end:
            continue
        if doc.rows[first].turn_id == doc.rows[last].turn_id:
            return min(first, start), max(last, end)
    return start, end


def align_candidate(
    doc: DiscourseDocument,
    cand: NarrativeCandidate,
    *,
    search_radius: int = DEFAULT_SEARCH_RADIUS,
) -> AlignedCandidate:
    """Align ``start_quote``, ``end_quote``, and verify/cover ``payoff_quote``.

    Eliminates off-by-N row drift while staying within the same speaking turn when
    expanding modestly to capture a ``payoff_quote`` sitting 1-3 rows outside.
    """
    n_rows = len(doc.rows)
    if n_rows == 0:
        return AlignedCandidate(
            candidate=cand,
            aligned_start_row=0,
            aligned_end_row=0,
        )

    raw_start = max(0, min(int(cand.start_row), n_rows - 1))
    raw_end = max(raw_start, min(int(cand.end_row), n_rows - 1))
    radius = max(0, int(search_radius))
    ops: list[str] = []

    # 1. Align start_quote
    s_lo = max(0, raw_start - radius)
    s_hi = min(n_rows - 1, raw_start + radius)
    aligned_start, start_offset, start_cov, start_matched = _locate_quote_in_range(
        doc,
        s_lo,
        s_hi,
        raw_start,
        cand.start_quote,
        is_end=False,
    )
    if start_matched:
        if aligned_start != raw_start:
            ops.append("start_quote_aligned")
    else:
        aligned_start = raw_start
        start_offset = 0

    # 2. Align end_quote
    e_lo = max(0, raw_end - radius)
    e_hi = min(n_rows - 1, raw_end + radius)
    aligned_end, end_offset, end_cov, end_matched = _locate_quote_in_range(
        doc,
        e_lo,
        e_hi,
        raw_end,
        cand.end_quote,
        is_end=True,
    )
    if end_matched:
        if aligned_end != raw_end:
            ops.append("end_quote_aligned")
    else:
        aligned_end = raw_end
        end_offset = None

    # Guard against inverted alignment
    if aligned_start > aligned_end:
        if start_matched and not end_matched:
            aligned_end = max(aligned_start, raw_end)
            end_offset = None
        elif end_matched and not start_matched:
            aligned_start = min(raw_start, aligned_end)
            start_offset = 0
        else:
            aligned_start = raw_start
            aligned_end = raw_end
            start_offset = 0
            end_offset = None
            ops.append("alignment_inversion_reverted")

    # 3. Verify payoff_quote coverage (and expand modestly within the same turn if 1-3 rows outside)
    payoff_covered = True
    norm_payoff = normalize_for_quote_match(cand.payoff_quote)
    if norm_payoff:
        _, _, coverage, payoff_covered = _locate_quote_in_range(
            doc,
            aligned_start,
            aligned_end,
            aligned_end,
            cand.payoff_quote,
            is_end=True,
        )
        if payoff_covered and coverage < 1.0:
            # A fuzzy hit can omit the last word (or the opening) of a split quote.
            first, last = _complete_split_payoff(doc, aligned_start, aligned_end, norm_payoff)
            if last > aligned_end:
                aligned_end = last
                end_offset = None
                ops.append("payoff_expanded_end")
            if first < aligned_start:
                aligned_start = first
                start_offset = 0
                ops.append("payoff_expanded_start")
        elif not payoff_covered:
            # Try modest forward expansion within the same turn as aligned_end
            end_turn_id = doc.rows[aligned_end].turn_id
            fwd_hi = aligned_end
            while (
                fwd_hi + 1 < n_rows
                and fwd_hi + 1 <= aligned_end + _PAYOFF_END_EXPAND_ROWS
                and doc.rows[fwd_hi + 1].turn_id == end_turn_id
            ):
                fwd_hi += 1

            if fwd_hi > aligned_end:
                p_end_row, _p_off2, _p_cov2, fwd_matched = _locate_quote_in_range(
                    doc,
                    max(aligned_start, aligned_end - 1),
                    fwd_hi,
                    aligned_end,
                    cand.payoff_quote,
                    is_end=True,
                )
                if fwd_matched and p_end_row > aligned_end:
                    aligned_end = p_end_row
                    end_offset = None
                    payoff_covered = True
                    ops.append("payoff_expanded_end")

            # If still uncovered, try modest backward expansion within the same turn as aligned_start
            if not payoff_covered:
                start_turn_id = doc.rows[aligned_start].turn_id
                bwd_lo = aligned_start
                while (
                    bwd_lo - 1 >= 0
                    and bwd_lo - 1 >= aligned_start - _PAYOFF_START_EXPAND_ROWS
                    and doc.rows[bwd_lo - 1].turn_id == start_turn_id
                ):
                    bwd_lo -= 1
                if bwd_lo < aligned_start:
                    p_start_row, _p_off3, _p_cov3, bwd_matched = _locate_quote_in_range(
                        doc,
                        bwd_lo,
                        min(aligned_end, aligned_start + 1),
                        aligned_start,
                        cand.payoff_quote,
                        is_end=False,
                    )
                    if bwd_matched and p_start_row < aligned_start:
                        aligned_start = p_start_row
                        start_offset = 0
                        payoff_covered = True
                        ops.append("payoff_expanded_start")

    start_sec = doc.rows[aligned_start].start
    end_sec = doc.rows[aligned_end].end
    if end_sec < start_sec:
        end_sec = start_sec

    return AlignedCandidate(
        candidate=cand,
        aligned_start_row=aligned_start,
        aligned_end_row=aligned_end,
        start_char_offset=int(start_offset or 0),
        end_char_offset=end_offset,
        start_sec=start_sec,
        end_sec=end_sec,
        start_quote_coverage=round(float(start_cov), 4),
        end_quote_coverage=round(float(end_cov), 4),
        payoff_covered=payoff_covered,
        alignment_ops=tuple(ops),
    )


__all__ = [
    "DEFAULT_SEARCH_RADIUS",
    "MIN_FUZZY_COVERAGE",
    "align_candidate",
    "align_quote_to_row",
]

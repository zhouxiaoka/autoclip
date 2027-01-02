"""Unified SpeechUnit kernel for clip boundary verification, cross-cut caption trimming,
and English phrase-level caption paging.

Single source of truth shared across CLI, Desktop Studio, overlay_fill, packaging,
publish_export, and platform-limit trimming:
1. ``ClipBoundaryContract`` / ``verify_clip_boundary``: verifies or locally snaps
   clip start/end to sentence/silence boundaries, honoring pre-verified ``editorial_v2``
   cuts without extra model calls and degrading explicitly to ``unverified`` when
   transcript evidence is insufficient (never hard-blocking delivery).
2. ``trim_cue_to_scenes``: trims cross-cut subtitle text (word-level timestamps first,
   proportional word/clause fallback second) and skips tiny leftover fragments so
   first/last-frame captions match heard audio across both SRT export and HTML overlays.
3. ``latin_paging_limits`` / ``coalesce_latin_phrases``: gives Latin/English captions
   a readable phrase-level budget (6-10 words / ~34-44 chars per screen) without
   altering CJK pacing or safe-zone bounds.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from backend.services.studio.caption_layout import (
    _CLAUSE_END_PUNCT,
    trim_caption_to_window,
    width,
)

BoundaryStatus = Literal["verified", "adjusted", "unverified"]

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
_HARD_SENTENCE_SPLIT_RE = re.compile(r"[。！？!?]+")
_CLAUSE_SPLIT_RE = re.compile(r"[，。、！？：；,.!?]+")
_MIN_CROSS_CUT_OVERLAP_SEC = 0.12
_MIN_LEFT_OVER_LATIN_CHARS = 3
_BOUNDARY_EDGE_TOL_SEC = 0.25


@dataclass(frozen=True)
class SpeechUnit:
    """Normalized spoken cue unit on the source timeline."""

    start: float
    end: float
    text: str
    words: tuple[dict[str, Any], ...] = ()

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class ClipBoundaryContract:
    """Explicit boundary verification result for a clip span."""

    start: float
    end: float
    original_start: float
    original_end: float
    status: BoundaryStatus
    reason: str
    adjusted_start: bool = False
    adjusted_end: bool = False


def is_latin_dominant(text: str) -> bool:
    """Return True when ``text`` is primarily Latin/English rather than CJK."""
    non_space = re.sub(r"\s+", "", text or "")
    if not non_space or not _LATIN_LETTER_RE.search(non_space):
        return False
    return (len(_CJK_CHAR_RE.findall(non_space)) / len(non_space)) < 0.25


def _is_tiny_fragment(trimmed: str, original: str, overlap_sec: float) -> bool:
    """Return True when cross-cut trimming left only an unreadable sliver."""
    clean = (trimmed or "").strip()
    if not clean:
        return True
    if overlap_sec < _MIN_CROSS_CUT_OVERLAP_SEC:
        return True
    if clean == (original or "").strip():
        return False
    if is_latin_dominant(clean):
        alpha_len = len(re.findall(r"[A-Za-z0-9]", clean))
        if alpha_len < _MIN_LEFT_OVER_LATIN_CHARS and len(clean.split()) <= 1 and overlap_sec < 0.25:
            return True
    return False


def trim_cue_to_window(
    text: str,
    cue_start: float,
    cue_end: float,
    win_start: float,
    win_end: float,
    *,
    words: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
) -> str:
    """Trim a cue crossing ``[win_start, win_end]`` and drop unreadable slivers."""
    lo = max(float(cue_start), float(win_start))
    hi = min(float(cue_end), float(win_end))
    overlap = hi - lo
    if overlap <= 0:
        return ""
    trimmed = trim_caption_to_window(
        text,
        float(cue_start),
        float(cue_end),
        float(win_start),
        float(win_end),
        words=words,
    )
    if _is_tiny_fragment(trimmed, text, overlap):
        return ""
    return trimmed


def trim_cue_to_scenes(
    text: str,
    cue_start: float,
    cue_end: float,
    scenes: list[Any] | tuple[Any, ...] | None,
    *,
    words: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
) -> tuple[str, float, float]:
    """Trim a cue against ``scenes`` when it crosses a scene edge.

    Returns ``(trimmed_text, kept_start, kept_end)``. Non-crossing cues are returned
    unchanged. Cues that fall outside all scenes or trim down to an unreadable sliver
    return ``("", cue_start, cue_end)``.
    """
    if not text or not scenes or cue_end <= cue_start:
        return text, float(cue_start), float(cue_end)

    def _scene_bounds(scene: Any) -> tuple[float, float]:
        if isinstance(scene, dict):
            return float(scene.get("start", 0.0) or 0.0), float(scene.get("end", 0.0) or 0.0)
        return float(getattr(scene, "start", 0.0) or 0.0), float(getattr(scene, "end", 0.0) or 0.0)

    overlaps: list[tuple[float, float, float, float]] = []
    for scene in scenes:
        s0, s1 = _scene_bounds(scene)
        if s1 <= s0:
            continue
        lo, hi = max(float(cue_start), s0), min(float(cue_end), s1)
        if hi > lo:
            overlaps.append((lo, hi, s0, s1))

    if not overlaps:
        return "", float(cue_start), float(cue_end)

    # Single-scene overlap: trim directly against that scene window if crossing an edge.
    if len(overlaps) == 1:
        lo, hi, s0, s1 = overlaps[0]
        if float(cue_start) >= s0 - 1e-3 and float(cue_end) <= s1 + 1e-3:
            return text, float(cue_start), float(cue_end)
        trimmed = trim_cue_to_window(text, cue_start, cue_end, s0, s1, words=words)
        return trimmed, lo, hi

    # Multi-scene overlap (e.g. cold-open jump cut): leave to _once_per_clip / cue_lines
    # unless the outer bounds cross outside all kept scenes.
    return text, float(cue_start), float(cue_end)


def latin_paging_limits(
    text: str,
    *,
    line_limit: int | None,
    layout: Any,
    base_phrase_limit: float,
    base_group_limit: float,
    base_hold_limit: float,
) -> tuple[float, float, float]:
    """Compute phrase/group/hold width limits in CJK units.

    CJK text keeps exact template limits unchanged. Latin-dominant text gets a
    phrase-level readable budget (~34-44 Latin chars, 6-10 words per screen) so
    templates like ``street`` and ``editorial`` never flash 2-3 word fragments.
    """
    if not is_latin_dominant(text):
        return base_phrase_limit, base_group_limit, base_hold_limit

    paging_mode = getattr(layout, "paging_mode", None) if layout else None
    screen_chars = getattr(layout, "screen_chars", None) if layout else None
    hold_slack = float(getattr(layout, "hold_slack", 0) or 0) if layout else 0.0

    # Latin chars measure 0.55 CJK units each:
    # - grouped_screen templates (editorial, screen_chars=8) use 21.0 CJK units (~38 chars, ~6-8 words)
    #   so 2 lines at 52px stay comfortably inside the 960px safe text box.
    # - cinema (phrase mode, compact 38-40px font with 2-row centered letterbox slot) uses 34.0 CJK units
    #   (~60 Latin chars, ~10-12 words) so natural English clauses stay together on 2 balanced lines.
    # - street and other punchy phrase templates (font_px >= 48) keep 23.5 CJK units (~42 chars).
    font_px = int(getattr(layout, "font_px", 0) or 0) if layout else 0
    if paging_mode == "grouped_screen" and screen_chars is not None:
        target = 21.0
    elif paging_mode == "phrase" and 0 < font_px <= 42:
        target = 34.0
    else:
        target = 23.5

    latin_limit = max(float(line_limit or 10), target)
    if paging_mode in ("grouped_screen", "phrase"):
        latin_group = latin_limit
    else:
        latin_group = latin_limit * 10**6
    latin_hold = latin_limit + max(hold_slack, 4.0)
    return latin_limit, latin_group, latin_hold


def _join_latin(left: str, right: str, sep: str = " ") -> str:
    left_s = left.strip()
    right_s = right.strip()
    if not left_s:
        return right_s
    if not right_s:
        return left_s
    return f"{left_s}{sep}{right_s}"


_EN_SHORT_INTERJECTIONS = frozenset({
    "yeah", "yes", "yep", "yup", "no", "nope", "right", "sure", "ok", "okay",
    "well", "so", "oh", "uh", "um", "mm", "hmm", "mhm", "uh-huh", "wow",
    "hey", "hi", "thanks", "indeed", "exactly", "totally", "absolutely",
    "true", "literally", "wait", "look", "listen", "like", "actually",
})


def coalesce_short_latin_cues(
    cues: list[Any],
    *,
    max_words: int = 2,
    max_duration: float = 0.78,
    max_gap: float = 0.36,
    max_combined_width: float = 34.0,
) -> list[Any]:
    """Absorb fleeting 1-2 word Latin interjections/lead-ins (e.g. 'Yeah.', 'Elon Musk,')
    into an adjacent multi-word cue.

    Never merges across conflicting explicit speaker labels, never merges cues carrying
    explicit ``emoji`` or ``emphasis`` metadata, never merges bare single-word content nouns,
    and only merges when the combined cue stays comfortably within ``max_combined_width``.
    """
    if len(cues) < 2:
        return list(cues)

    def _get(obj: Any, key: str, default: Any = None) -> Any:
        return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)

    def _has_explicit_meta(item: Any) -> bool:
        return bool(_get(item, "emoji")) or bool(_get(item, "emphasis")) or bool(_get(item, "paired_screens"))

    def _clone(obj: Any, **updates: Any) -> Any:
        if isinstance(obj, dict):
            return {**obj, **updates}
        if hasattr(obj, "model_copy"):
            return obj.model_copy(update=updates)
        return obj

    def _is_short_latin(item: Any) -> bool:
        if _has_explicit_meta(item):
            return False
        text = str(_get(item, "text", "") or "").strip()
        if not text or not is_latin_dominant(text):
            return False
        words = text.split()
        if not (1 <= len(words) <= max_words):
            return False
        start = float(_get(item, "start", 0.0) or 0.0)
        end = float(_get(item, "end", 0.0) or 0.0)
        if not (0.0 < (end - start) <= max_duration + 1e-6):
            return False
        # Only coalesce genuine comma lead-ins ("Elon Musk,"), conversational backchannels
        # ("Yeah.", "Right."), or punctuated 2-word fragments ("Of course."). Never coalesce
        # bare single-word content nouns (e.g. "warning", "risk", "revenue").
        if text.endswith(","):
            return True
        bare = text.rstrip(".,!?;:\"'").lower()
        if bare in _EN_SHORT_INTERJECTIONS:
            return True
        return len(words) == 2 and text.endswith(".")

    def _can_absorb_into(neighbor: Any, neighbor_text: str) -> bool:
        if _has_explicit_meta(neighbor):
            return False
        if not is_latin_dominant(neighbor_text):
            return False
        return len(neighbor_text.split()) >= 2

    def _same_speaker(a: Any, b: Any) -> bool:
        sa = str(_get(a, "speaker", "") or "").strip()
        sb = str(_get(b, "speaker", "") or "").strip()
        return (not sa or not sb) or (sa == sb)

    def _join_text(a_text: str, b_text: str) -> str:
        return f"{a_text.strip()} {b_text.strip()}".strip()

    def _merge_updates(left_item: Any, right_item: Any, combined_text: str, *, backward: bool) -> dict[str, Any]:
        l_start = float(_get(left_item, "start", 0.0) or 0.0)
        l_end = float(_get(left_item, "end", 0.0) or 0.0)
        r_start = float(_get(right_item, "start", 0.0) or 0.0)
        r_end = float(_get(right_item, "end", 0.0) or 0.0)
        updates: dict[str, Any] = (
            {"end": max(l_end, r_end), "text": combined_text}
            if backward
            else {"start": min(l_start, r_start), "text": combined_text}
        )
        l_orig = str(_get(left_item, "original", "") or "").strip()
        r_orig = str(_get(right_item, "original", "") or "").strip()
        if l_orig or r_orig:
            updates["original"] = _join_text(l_orig, r_orig)
        l_src = str(_get(left_item, "source_text", "") or "").strip()
        r_src = str(_get(right_item, "source_text", "") or "").strip()
        if l_src or r_src:
            updates["source_text"] = _join_text(l_src or l_orig, r_src or r_orig)
        l_sec = str(_get(left_item, "secondary", "") or "").strip()
        r_sec = str(_get(right_item, "secondary", "") or "").strip()
        if l_sec or r_sec:
            updates["secondary"] = _join_text(l_sec, r_sec)
        l_spk = str(_get(left_item, "speaker", "") or "").strip()
        r_spk = str(_get(right_item, "speaker", "") or "").strip()
        if l_spk or r_spk:
            updates["speaker"] = l_spk or r_spk
        return updates

    items = list(cues)
    out: list[Any] = []
    i = 0
    while i < len(items):
        cur = items[i]
        if _is_short_latin(cur):
            cur_text = str(_get(cur, "text", "") or "").strip()
            cur_start = float(_get(cur, "start", 0.0) or 0.0)
            cur_end = float(_get(cur, "end", 0.0) or 0.0)

            # Comma lead-ins ("Elon Musk,") prefer merging forward; sentence-ending interjections
            # ("Yeah.") prefer merging backward when the previous cue is closer and fits.
            merged = False
            prefer_prev = cur_text.endswith(".") and bool(out)
            if prefer_prev:
                prev = out[-1]
                prev_text = str(_get(prev, "text", "") or "").strip()
                prev_end = float(_get(prev, "end", 0.0) or 0.0)
                gap_prev = max(0.0, cur_start - prev_end)
                if (
                    gap_prev <= max_gap + 1e-6
                    and _can_absorb_into(prev, prev_text)
                    and _same_speaker(prev, cur)
                    and not prev_text.endswith(("?", "!"))
                ):
                    combined = _join_text(prev_text, cur_text)
                    if width(combined) <= max_combined_width + 1e-6:
                        out[-1] = _clone(prev, **_merge_updates(prev, cur, combined, backward=True))
                        merged = True
            if not merged and i + 1 < len(items):
                nxt = items[i + 1]
                nxt_text = str(_get(nxt, "text", "") or "").strip()
                nxt_start = float(_get(nxt, "start", 0.0) or 0.0)
                gap_next = max(0.0, nxt_start - cur_end)
                if (
                    gap_next <= max_gap + 1e-6
                    and _can_absorb_into(nxt, nxt_text)
                    and _same_speaker(cur, nxt)
                    and not cur_text.endswith(("?", "!"))
                ):
                    combined = _join_text(cur_text, nxt_text)
                    if width(combined) <= max_combined_width + 1e-6:
                        items[i + 1] = _clone(nxt, **_merge_updates(cur, nxt, combined, backward=False))
                        merged = True
            if not merged and out:
                prev = out[-1]
                prev_text = str(_get(prev, "text", "") or "").strip()
                prev_end = float(_get(prev, "end", 0.0) or 0.0)
                gap_prev = max(0.0, cur_start - prev_end)
                if (
                    gap_prev <= max_gap + 1e-6
                    and _can_absorb_into(prev, prev_text)
                    and _same_speaker(prev, cur)
                    and not prev_text.endswith(("?", "!"))
                ):
                    combined = _join_text(prev_text, cur_text)
                    if width(combined) <= max_combined_width + 1e-6:
                        out[-1] = _clone(prev, **_merge_updates(prev, cur, combined, backward=True))
                        merged = True
            if not merged:
                out.append(cur)
        else:
            out.append(cur)
        i += 1
    return out


def coalesce_latin_clauses(cleaned: str, limit: float) -> list[str]:
    """Split Latin text into clauses while keeping short comma lead-ins attached.

    Prevents commas like ``"For me, I would say..."`` or ``"Like, there's a huge..."``
    from creating 1-2 word orphan screens when the combined phrase fits the budget.
    Preserves internal ``?`` and ``!`` on non-final sentences so two adjacent sentences
    in one SRT row never lose their boundary punctuation.
    """
    # Split on hard sentence punctuation (. ! ?), preserving internal ? / ! on non-final sentences.
    raw_sentences = [
        m.group(0).strip()
        for m in re.finditer(r"[^。！？!?]+[。！？!?]*", cleaned)
        if m.group(0).strip()
    ]
    if not raw_sentences:
        return [cleaned] if cleaned.strip() else []

    out: list[str] = []
    for idx, raw_sent in enumerate(raw_sentences):
        is_last = idx == len(raw_sentences) - 1
        trail_mark = ""
        if not is_last:
            m_mark = re.search(r"[!?！？]+$", raw_sent)
            if m_mark:
                trail_mark = m_mark.group(0)[0]
        sentence = raw_sent.rstrip("。！？!?").strip()
        if not sentence:
            continue
        if width(sentence + trail_mark) <= limit + 1e-6:
            out.append(sentence + trail_mark)
            continue
        clauses = [c.strip() for c in re.split(r"[,;:]+", sentence) if c.strip()]
        if not clauses:
            continue
        merged: list[str] = []
        for clause in clauses:
            if not merged:
                merged.append(clause)
                continue
            prev = merged[-1]
            prev_words = len(prev.split())
            cur_words = len(clause.split())
            combined = _join_latin(prev, clause, " ")
            # Always coalesce short comma fragments (<= 3 words) or clauses that fit together.
            if width(combined) <= limit + 1e-6:
                merged[-1] = combined
            elif prev_words <= 3 and width(combined) <= limit * 1.15 + 1e-6:
                merged[-1] = combined
            elif cur_words <= 2 and width(combined) <= limit * 1.15 + 1e-6:
                merged[-1] = combined
            else:
                merged.append(clause)
        if trail_mark and merged:
            merged[-1] = merged[-1] + trail_mark
        out.extend(merged)
    return out


def rebalance_latin_pieces(pieces: list[str], limit: float) -> list[str]:
    """Eliminate tiny 1-3 word Latin orphan screens after wrapping.

    Merges adjacent tiny pieces when they fit within ``limit``, or borrows words from a
    longer neighbour so no screen flashes 1-2 words unless the entire cue is that short.
    Strictly respects tight explicit line limits (``limit < 10``).
    """
    items = [p.strip() for p in pieces if p and p.strip()]
    if len(items) <= 1:
        return items

    # Pass 1: merge consecutive pieces only when at least one side is a short fragment (<= 3 words)
    # so two complete sentences (>= 4 words each) are never glued together without punctuation.
    merged: list[str] = [items[0]]
    for piece in items[1:]:
        combined = _join_latin(merged[-1], piece)
        short_side = min(len(merged[-1].split()), len(piece.split())) <= 3
        if short_side and width(combined) <= limit + 1e-6:
            merged[-1] = combined
        else:
            merged.append(piece)

    if limit < 10.0:
        return merged

    # Pass 2: if a tiny fragment (<= 2 words) remains, merge if slightly within slack
    # or steal 1-2 words from a longer neighbour (>= 6 words) so both screens read naturally.
    i = 0
    while i < len(merged) and len(merged) > 1:
        words = merged[i].split()
        if len(words) > 2:
            i += 1
            continue
        # Try merging with previous or next within 12% slack
        if i > 0:
            cand_prev = _join_latin(merged[i - 1], merged[i])
            if width(cand_prev) <= limit * 1.12 + 1e-6:
                merged[i - 1] = cand_prev
                merged.pop(i)
                continue
        if i + 1 < len(merged):
            cand_next = _join_latin(merged[i], merged[i + 1])
            if width(cand_next) <= limit * 1.12 + 1e-6:
                merged[i] = cand_next
                merged.pop(i + 1)
                continue
        # Otherwise rebalance words with the longer neighbour
        if i > 0 and len(merged[i - 1].split()) >= 5:
            prev_w = merged[i - 1].split()
            take = min(2, len(prev_w) - 3)
            new_prev = " ".join(prev_w[:-take])
            new_cur = " ".join(prev_w[-take:] + words)
            if width(new_cur) <= limit * 1.12 + 1e-6:
                merged[i - 1] = new_prev
                merged[i] = new_cur
                i += 1
                continue
        if i + 1 < len(merged) and len(merged[i + 1].split()) >= 5:
            next_w = merged[i + 1].split()
            take = min(2, len(next_w) - 3)
            new_cur = " ".join(words + next_w[:take])
            new_next = " ".join(next_w[take:])
            if width(new_cur) <= limit * 1.12 + 1e-6:
                merged[i] = new_cur
                merged[i + 1] = new_next
                i += 1
                continue
        i += 1
    return merged


def _sentence_end_candidates(
    rows: list[tuple[float, float, str]],
    min_end: float,
    max_end: float,
) -> list[float]:
    """Return sorted timestamps of complete sentence ends inside ``(min_end, max_end]``."""
    from backend.services.studio import boundaries

    has_punct = boundaries.punctuated(rows)
    candidates: list[float] = []
    for idx, (s, e, text) in enumerate(rows):
        if s > max_end:
            break
        if e <= min_end:
            continue
        # Inner sentence boundaries inside the row
        for offset in boundaries._inner_ends(text):
            t_inner = boundaries._time_at((s, e, text), offset)
            if min_end < t_inner <= max_end:
                candidates.append(t_inner)
        if boundaries.ends_sentence(rows, idx, has_punct) and min_end < e <= max_end:
            candidates.append(e)
    return sorted(set(candidates))


def _row_starts_cleanly(rows: list[tuple[float, float, str]], start: float) -> bool:
    """Return True if ``start`` is not cutting through the middle of a spoken row."""
    from backend.services.studio import boundaries

    for idx, (s, e, text) in enumerate(rows):
        if s + _BOUNDARY_EDGE_TOL_SEC < start < e - _BOUNDARY_EDGE_TOL_SEC:
            # Mid-row cut is clean only if it lands right after an inner sentence end.
            for offset in boundaries._inner_ends(text):
                if abs(boundaries._time_at((s, e, text), offset) - start) <= _BOUNDARY_EDGE_TOL_SEC:
                    return True
            return False
    return True


def _row_ends_cleanly(rows: list[tuple[float, float, str]], end: float) -> bool:
    """Return True if ``end`` lands at a complete sentence boundary."""
    from backend.services.studio import boundaries

    has_punct = boundaries.punctuated(rows)
    last_idx: int | None = None
    for idx, (s, e, text) in enumerate(rows):
        if s + _BOUNDARY_EDGE_TOL_SEC < end < e - _BOUNDARY_EDGE_TOL_SEC:
            for offset in boundaries._inner_ends(text):
                if abs(boundaries._time_at((s, e, text), offset) - end) <= _BOUNDARY_EDGE_TOL_SEC:
                    return True
            return False
        if s < end:
            last_idx = idx
    if last_idx is None:
        return True
    return boundaries.ends_sentence(rows, last_idx, has_punct)


def verify_clip_boundary(
    start: float,
    end: float,
    rows: list[tuple[float, float, str]] | None,
    silences: list[tuple[float, float]] | None = None,
    *,
    max_duration: float | None = None,
    pre_verified: bool = False,
) -> ClipBoundaryContract:
    """Verify or locally snap a clip boundary against transcript & silence evidence.

    Contract:
    - ``pre_verified=True`` with no ``max_duration`` cap keeps the exact cut
      (preserving ``editorial_v2`` verified boundaries with zero extra work).
    - Missing/empty ``rows`` returns ``status='unverified'`` while still delivering
      a valid span (clamped to ``max_duration`` if specified).
    - When ``max_duration`` caps the clip (e.g. YouTube Shorts), prefers the latest
      complete sentence end ``<= start + max_duration`` (within a 15s floor), falling
      back to the latest cue end, or explicit ``unverified`` at the hard cap.
    - When ``max_duration`` is None, intact cuts stay exact (``verified``) and broken
      cuts snap locally via ``boundaries.sentence_bounds`` (``adjusted``).
    """
    orig_start, orig_end = float(start), float(end)
    if orig_end <= orig_start:
        return ClipBoundaryContract(
            start=orig_start,
            end=orig_end,
            original_start=orig_start,
            original_end=orig_end,
            status="unverified",
            reason="empty_span",
        )

    exceeds_cap = max_duration is not None and (orig_end - orig_start) > float(max_duration) + 1e-6

    if pre_verified and not exceeds_cap:
        return ClipBoundaryContract(
            start=orig_start,
            end=orig_end,
            original_start=orig_start,
            original_end=orig_end,
            status="verified",
            reason="pre_verified",
        )

    if not rows:
        capped_end = min(orig_end, orig_start + float(max_duration)) if exceeds_cap else orig_end
        return ClipBoundaryContract(
            start=orig_start,
            end=capped_end,
            original_start=orig_start,
            original_end=orig_end,
            status="unverified",
            reason="insufficient_transcript_evidence",
            adjusted_end=abs(capped_end - orig_end) > 1e-4,
        )

    # Platform hard-limit mode (e.g. YouTube Shorts <= 60s)
    if exceeds_cap and max_duration is not None:
        target = orig_start + float(max_duration)
        min_sentence_end = max(orig_start + 1.0, target - min(15.0, float(max_duration) * 0.4))
        sentence_ends = _sentence_end_candidates(rows, min_sentence_end, target)
        if sentence_ends:
            chosen = sentence_ends[-1]
            return ClipBoundaryContract(
                start=orig_start,
                end=chosen,
                original_start=orig_start,
                original_end=orig_end,
                status="adjusted",
                reason="platform_limit_sentence_end",
                adjusted_end=True,
            )
        cue_ends = sorted(e for _s, e, _t in rows if orig_start + 1.0 < e <= target)
        if cue_ends:
            return ClipBoundaryContract(
                start=orig_start,
                end=cue_ends[-1],
                original_start=orig_start,
                original_end=orig_end,
                status="unverified",
                reason="platform_limit_cue_fallback",
                adjusted_end=True,
            )
        return ClipBoundaryContract(
            start=orig_start,
            end=target,
            original_start=orig_start,
            original_end=orig_end,
            status="unverified",
            reason="platform_limit_hard_cut",
            adjusted_end=True,
        )

    # Normal boundary verification: keep intact cuts exact, snap broken cuts locally.
    start_clean = _row_starts_cleanly(rows, orig_start)
    end_clean = _row_ends_cleanly(rows, orig_end)
    if start_clean and end_clean:
        return ClipBoundaryContract(
            start=orig_start,
            end=orig_end,
            original_start=orig_start,
            original_end=orig_end,
            status="verified",
            reason="intact_speech_unit",
        )

    from backend.services.studio import boundaries

    snapped_start, snapped_end = boundaries.sentence_bounds(rows, orig_start, orig_end, silences)
    if snapped_end <= snapped_start:
        return ClipBoundaryContract(
            start=orig_start,
            end=orig_end,
            original_start=orig_start,
            original_end=orig_end,
            status="unverified",
            reason="snap_collapsed",
        )
    adj_s = abs(snapped_start - orig_start) > 1e-3
    adj_e = abs(snapped_end - orig_end) > 1e-3
    return ClipBoundaryContract(
        start=snapped_start,
        end=snapped_end,
        original_start=orig_start,
        original_end=orig_end,
        status="adjusted" if (adj_s or adj_e) else "verified",
        reason="local_sentence_snap" if (adj_s or adj_e) else "intact_speech_unit",
        adjusted_start=adj_s,
        adjusted_end=adj_e,
    )

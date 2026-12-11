"""Layer 3: Thesis-grounded closure verifier, voice-valley snapper, and non-overlap solver.

Replaces legacy blind-stretching ``quality.refine_timeline`` and top-N-only
``boundaries.refine_with_model`` with a single deterministic + optional batched
LLM verification stage that covers 100% of selected candidates:

1. ``shift_to_answer``: Rescues candidates stuck on a fat host preamble/question
   by trimming the setup to the crisp core question (<= 15s before guest starts)
   and extending through the guest's complete substantive answer (up to
   ``safety_max_sec``, never mechanically chopping 3-5 min answers).
2. ``rollback_trailing_leak``: Uses ``discourse_rules`` to strip trailing
   unanswered questions (including multi-row unpunctuated ZH questions and
   compound EN questions), trailing topic pivots, and dangling EOF clauses —
   including inner-row sentence boundary cuts.
3. ``keep_or_polish``: Optional batched LLM verification (up to 4 candidates per
   round-trip with ``[-30s, +45s]`` discourse context) with strict guards so an
   LLM shift cannot drop ``payoff_quote``, exceed ``safety_max_sec``, or leak
   trailing questions.
4. ``reject``: Eliminates host-only/unanswered clips, show intro/outro
   monologues, and noise fragments, automatically promoting buffer candidates.
"""
from __future__ import annotations

import bisect
import json
import logging
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, fields, replace
from pathlib import Path
from typing import Any

from .contracts import (
    AlignedCandidate,
    DiscourseDocument,
    DiscourseRow,
    DiscourseTurn,
    EditorialClip,
    VerificationVerdict,
    VerifierAction,
    VoiceValley,
)
from .discourse_index import format_discourse_rows
from .discourse_rules import (
    is_backchannel_utterance,
    is_dangling_eof_clause,
    is_intro_outro_monologue,
    is_question_clause,
    is_topic_pivot_opener,
    normalize_for_quote_match,
)

logger = logging.getLogger(__name__)

_VERIFY_BATCH_SIZE = 4
_CTX_BEFORE_SEC = 30.0
_CTX_AFTER_SEC = 45.0
_MAX_SETUP_BEFORE_ANSWER_SEC = 15.0
_MAX_QUESTION_ROW_LEAD_SEC = 18.0
_PREAMBLE_RATIO_TRIGGER = 0.70
_MIN_SUBSTANTIVE_ANSWER_SEC = 10.0
_MAX_GAP_TO_FOLLOWING_ANSWER_SEC = 20.0
_HEAD_VALLEY_LEAD_SEC = 0.08
_TAIL_VALLEY_MAX_PAD_SEC = 0.26
_TAIL_VALLEY_FRAC = 0.55
_MIN_INNER_VALLEY_SEC = 0.18
_DEFAULT_OVERLAP_DROP_RATIO = 0.35

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")
_SENTENCE_BOUNDARY_RE = re.compile(r"(?:[.?!][\"'”」』]*\s+|[。？！][\"'”」』]*\s*)")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

CLOSURE_VERIFY_PROMPT = """You are a senior video editor verifying candidate clip boundaries for narrative completeness.

For each candidate in `candidates`, inspect its `thesis`, `payoff_quote`, current `[start_row, end_row]`, and the surrounding transcript `context` (formatted with `[T<id> <speaker> <role>]` turn headers and `[pXs]` pause tags).

Choose exactly ONE `action` per candidate:
- `keep_or_polish`: Narrative arc is complete; optionally polish `start_row`/`end_row` to clean sentence and pause boundaries while keeping `payoff_quote` intact.
- `shift_to_answer`: Candidate sits on a host preamble/question without the guest's answer, and the guest's substantive answer immediately follows. Slide `start_row` to the crisp core question (<= 15s before guest starts) and `end_row` to the end of the guest's complete answer.
- `rollback_trailing_leak`: Candidate leaks a trailing unanswered question, topic pivot opener, or truncated clause; roll `end_row` back to the natural conclusion.
- `reject`: Pure intro/outro monologue, host-only preamble with no following answer, or noise/CTA with no standalone insight.

Rules:
- NEVER chop a complete 3-5 minute answer short just to reduce duration (respect `safety_max_sec`).
- NEVER stretch across unrelated topics to meet a minimum length.
- NEVER drop `payoff_quote` when using `keep_or_polish` or `rollback_trailing_leak`.

Return strict JSON only:
{
  "verdicts": [
    {
      "candidate_id": 0,
      "action": "keep_or_polish|shift_to_answer|rollback_trailing_leak|reject",
      "start_row": 100,
      "end_row": 120,
      "thesis": "optional updated thesis",
      "payoff_quote": "optional updated payoff quote",
      "reason": "brief reason"
    }
  ]
}
"""


# ---------------------------------------------------------------------------
# Sentence splitting & speaking-rate helpers
# ---------------------------------------------------------------------------

def _split_sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Split ``text`` into ``(start_char, end_char, sentence_text)`` spans."""
    if not text or not text.strip():
        return []
    spans: list[tuple[int, int, str]] = []
    pos = 0
    for match in _SENTENCE_BOUNDARY_RE.finditer(text):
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
    if not text:
        return 0.0
    cjk_count = len(_CJK_CHAR_RE.findall(text))
    non_cjk = len(re.sub(r"[\s\u4e00-\u9fff\u3040-\u30ff]", "", text))
    return cjk_count * 0.095 + non_cjk * 0.048


def _char_speech_weight(text: str) -> float:
    """Relative speech-duration weight for proportional inner-row split estimation."""
    if not text:
        return 0.0
    cjk_count = len(_CJK_CHAR_RE.findall(text))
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
    norm_payoff = normalize_for_quote_match(payoff_quote)
    if not norm_payoff or len(norm_payoff) < 4:
        return True
    span_norm = normalize_for_quote_match(
        _span_text(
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


# ---------------------------------------------------------------------------
# O(log N) Pre-Computed Voice-Valley Snapping
# ---------------------------------------------------------------------------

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
            candidate_start = max(best_head.start, best_head.end - _HEAD_VALLEY_LEAD_SEC)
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
        total_w = _char_speech_weight(prefix) + _char_speech_weight(suffix)
        frac = (_char_speech_weight(prefix) / total_w) if total_w > 0 else 0.5
        est_cut = row_obj.start + frac * row_obj.duration

        prefix_min = _min_speaking_duration(prefix)
        suffix_min = _min_speaking_duration(suffix)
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
                if v.end >= lo_b and v.start <= hi_b and v.duration >= _MIN_INNER_VALLEY_SEC:
                    # Prefer valleys closest to est_cut with strong duration/contrast
                    dist_pen = abs(v.midpoint - est_cut)
                    score = v.duration * 2.0 + v.contrast_ratio * 0.15 - dist_pen * 0.5
                    if score > best_score:
                        best_score = score
                        best_v = v
                pos += 1
            if best_v is not None:
                pad = min(_TAIL_VALLEY_MAX_PAD_SEC, _TAIL_VALLEY_FRAC * best_v.duration)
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
            if v.end >= win_lo and v.start <= win_hi and v.duration >= _MIN_INNER_VALLEY_SEC:
                dist = abs(v.start - new_end)
                if dist < best_tail_dist:
                    best_tail_dist = dist
                    best_tail = v
            pos += 1
        if best_tail is not None:
            pad = min(_TAIL_VALLEY_MAX_PAD_SEC, _TAIL_VALLEY_FRAC * best_tail.duration)
            cand_end = min(total_sec, best_tail.end, best_tail.start + pad)
            if cand_end >= new_end - 0.30 and cand_end > new_start + 0.2:
                new_end = round(cand_end, 3)
                ops.append("valley_snap")

    if new_end <= new_start:
        new_end = round(new_start + 0.1, 3)
    return new_start, new_end, ops


# ---------------------------------------------------------------------------
# Topology diagnostics & 4 deterministic verifier actions
# ---------------------------------------------------------------------------

def _turn_role_for_row(doc: DiscourseDocument, row: DiscourseRow) -> str:
    turn = doc.turn_for_row(row.row_id)
    if turn is not None:
        return turn.role
    tag_map = {
        "Q": "question_turn",
        "Q-SETUP": "preamble_question_turn",
        "ANS": "substantive_speech_turn",
        "INTRO": "intro_outro_monologue",
        "NOISE": "backchannel_or_noise",
    }
    return tag_map.get(row.turn_role, "substantive_speech_turn")


def _analyze_span_topology(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
) -> dict[str, float]:
    """Compute preamble/question, substantive, and intro/noise durations for a row span."""
    if not doc.rows or start_row > end_row:
        return {
            "total_sec": 0.0,
            "preamble_q_sec": 0.0,
            "substantive_sec": 0.0,
            "intro_noise_sec": 0.0,
            "preamble_ratio": 0.0,
            "intro_noise_ratio": 0.0,
            "answer_after_last_q_sec": 0.0,
        }

    lo = max(0, start_row)
    hi = min(len(doc.rows) - 1, end_row)
    total_sec = max(0.01, doc.rows[hi].end - doc.rows[lo].start)

    preamble_q_sec = 0.0
    substantive_sec = 0.0
    intro_noise_sec = 0.0
    last_q_idx = -1

    for idx in range(lo, hi + 1):
        row = doc.rows[idx]
        dur = max(0.01, row.duration)
        role = _turn_role_for_row(doc, row)
        if role in ("question_turn", "preamble_question_turn"):
            preamble_q_sec += dur
            last_q_idx = idx
        elif role in ("intro_outro_monologue", "backchannel_or_noise"):
            intro_noise_sec += dur
        else:
            substantive_sec += dur
            if is_question_clause(row.text):
                last_q_idx = idx

    answer_after_last_q_sec = 0.0
    if last_q_idx >= lo:
        for idx in range(last_q_idx + 1, hi + 1):
            row = doc.rows[idx]
            if _turn_role_for_row(doc, row) == "substantive_speech_turn":
                answer_after_last_q_sec += max(0.01, row.duration)
    else:
        answer_after_last_q_sec = substantive_sec

    return {
        "total_sec": total_sec,
        "preamble_q_sec": preamble_q_sec,
        "substantive_sec": substantive_sec,
        "intro_noise_sec": intro_noise_sec,
        "preamble_ratio": preamble_q_sec / total_sec,
        "intro_noise_ratio": intro_noise_sec / total_sec,
        "answer_after_last_q_sec": answer_after_last_q_sec,
    }


def _find_following_substantive_turn(
    doc: DiscourseDocument,
    end_row: int,
) -> DiscourseTurn | None:
    """Find the immediate substantive answer turn following ``end_row``."""
    if not doc.turns or not doc.rows:
        return None
    end_row = max(0, min(len(doc.rows) - 1, end_row))
    end_time = doc.rows[end_row].end
    curr_turn = doc.turn_for_row(end_row)
    curr_turn_id = curr_turn.turn_id if curr_turn is not None else -1

    # Check subsequent turns within a short gap
    skipped_turns = 0
    for turn in doc.turns:
        if turn.turn_id <= curr_turn_id:
            continue
        gap = turn.start - end_time
        if gap > _MAX_GAP_TO_FOLLOWING_ANSWER_SEC:
            break
        if turn.role == "substantive_speech_turn":
            if turn.duration >= 8.0:
                return turn
            # Short substantive fragment — allow looking one turn further if same speaker
            skipped_turns += 1
            if skipped_turns > 2:
                break
            continue
        if turn.role in ("backchannel_or_noise", "question_turn", "preamble_question_turn"):
            # Host might finish a second short question or listener says "yeah"
            skipped_turns += 1
            if skipped_turns > 2:
                break
            continue
        # Hit intro/outro -> no following substantive answer
        break
    return None


def _select_crisp_question_start(
    doc: DiscourseDocument,
    orig_start_row: int,
    ans_turn: DiscourseTurn,
) -> int:
    """Trim a bloated host preamble down to the crisp core question (<= 15s before answer)."""
    ans_start_row = ans_turn.start_row
    ans_start_sec = ans_turn.start
    if ans_start_row <= 0:
        return 0

    prev_turn = doc.turn_for_row(ans_start_row - 1)
    q_search_lo = max(0, prev_turn.start_row if prev_turn is not None else orig_start_row)
    q_search_hi = ans_start_row - 1

    # 1. Prefer explicit question_row on the preceding turn if it is crisp
    if prev_turn is not None and prev_turn.question_row is not None:
        q_row = max(q_search_lo, min(q_search_hi, prev_turn.question_row))
        lead_to_ans = ans_start_sec - doc.rows[q_row].start
        lead_to_q_end = prev_turn.end - doc.rows[q_row].start
        if lead_to_q_end <= _MAX_SETUP_BEFORE_ANSWER_SEC or lead_to_ans <= _MAX_QUESTION_ROW_LEAD_SEC:
            return q_row

    # 2. Scan backwards from ans_start_row - 1 for the earliest question row within <= 15s of q_end
    q_end_sec = doc.rows[q_search_hi].end
    best_q_row: int | None = None
    for idx in range(q_search_hi, q_search_lo - 1, -1):
        row = doc.rows[idx]
        if q_end_sec - row.start > _MAX_SETUP_BEFORE_ANSWER_SEC and ans_start_sec - row.start > _MAX_QUESTION_ROW_LEAD_SEC:
            break
        if is_question_clause(row.text):
            best_q_row = idx

    if best_q_row is not None:
        return best_q_row

    # 3. Fallback: pick the earliest row in the setup turn within 15s of ans_start_sec
    chosen = q_search_hi
    for idx in range(q_search_hi, q_search_lo - 1, -1):
        if ans_start_sec - doc.rows[idx].start <= _MAX_SETUP_BEFORE_ANSWER_SEC:
            chosen = idx
        else:
            break
    return chosen


def _trim_to_safety_max(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
) -> tuple[int, bool]:
    """If span exceeds ``doc.envelope.safety_max_sec``, trim to natural boundary inside cap."""
    safety_max = doc.envelope.safety_max_sec
    start_sec = doc.rows[start_row].start
    if doc.rows[end_row].end - start_sec <= safety_max:
        return end_row, False

    cap_sec = start_sec + safety_max
    # Find latest row ending <= cap_sec
    best = start_row
    for idx in range(start_row, end_row + 1):
        if doc.rows[idx].end <= cap_sec:
            best = idx
        else:
            break
    # Prefer a natural pause or turn boundary within the last 25s of the cap
    preferred = best
    for idx in range(best, start_row, -1):
        if doc.rows[best].end - doc.rows[idx].end > 25.0:
            break
        if doc.rows[idx].pause_after_sec >= 0.65 or (
            idx + 1 < len(doc.rows) and doc.rows[idx + 1].is_turn_start
        ):
            preferred = idx
            break
    return preferred, True


def rollback_trailing_leak(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
    *,
    end_char_offset: int | None = None,
    payoff_quote: str = "",
) -> tuple[int, int | None, list[str]]:
    """Roll back trailing unanswered questions, topic pivots, or dangling EOF clauses.

    Handles:
    - Inner-row sentence boundary cuts (e.g. ``"It totally is a miracle. Another version..."``)
    - Multi-row unpunctuated ZH questions (e.g. ``"那个是哪一年"`` / ``"开始写这个剧"``)
    - Compound EN questions and trailing question/preamble/noise turns
    - Dangling EOF clauses (prepositions, conjunctions, ellipses)
    """
    if not doc.rows or start_row >= end_row:
        if doc.rows and 0 <= end_row < len(doc.rows):
            inner_off, inner_op = _rollback_inner_row(doc.rows[end_row].text, end_char_offset)
            if inner_op:
                return end_row, inner_off, [inner_op]
        return end_row, end_char_offset, []

    curr_end = min(len(doc.rows) - 1, end_row)
    curr_offset = end_char_offset
    ops: list[str] = []

    # Check if the span contains substantive speech before rolling back trailing question turns
    has_substantive_body = any(
        _turn_role_for_row(doc, doc.rows[i]) == "substantive_speech_turn"
        for i in range(start_row, curr_end + 1)
    )

    max_steps = min(12, curr_end - start_row + 1)
    for _ in range(max_steps):
        if curr_end < start_row:
            break
        row = doc.rows[curr_end]
        active_text = row.text[:curr_offset] if curr_offset is not None else row.text

        # 1. Inner-row sentence split check (e.g. "Complete sentence. Another version of this...")
        new_off, inner_op = _rollback_inner_row(active_text, curr_offset)
        if inner_op:
            if not payoff_quote or _payoff_is_present(
                doc, payoff_quote, start_row, curr_end, end_char_offset=new_off
            ):
                curr_offset = new_off
                ops.append(inner_op)
                # After clean inner-row trim, re-verify the remaining prefix isn't also a leak
                continue

        if curr_end <= start_row:
            break

        role = _turn_role_for_row(doc, row)

        # 2. Trailing question/preamble/intro/noise turn after a substantive answer
        if has_substantive_body and role in (
            "question_turn",
            "preamble_question_turn",
            "intro_outro_monologue",
            "backchannel_or_noise",
        ):
            if (
                role in ("question_turn", "preamble_question_turn")
                and not is_question_clause(active_text)
                and not is_topic_pivot_opener(active_text)
                and not is_dangling_eof_clause(active_text)
                and payoff_quote
                and not _payoff_is_present(doc, payoff_quote, start_row, curr_end - 1)
            ):
                break
            curr_end -= 1
            curr_offset = None
            ops.append("rollback_trailing_turn")
            continue

        # 3. Direct trailing question clause, topic pivot opener, or dangling EOF clause
        if is_question_clause(active_text):
            curr_end -= 1
            curr_offset = None
            ops.append("rollback_trailing_question")
            continue

        if is_topic_pivot_opener(active_text):
            curr_end -= 1
            curr_offset = None
            ops.append("rollback_trailing_pivot")
            continue

        # 4. Multi-row unpunctuated question continuation (e.g. "那个是哪一年" + "开始写这个剧")
        q_anchor = _find_trailing_multirow_question_start(doc, start_row, curr_end)
        if q_anchor is not None and q_anchor > start_row:
            curr_end = q_anchor - 1
            curr_offset = None
            ops.append("rollback_multirow_question")
            continue

        if is_dangling_eof_clause(active_text):
            # Only roll back dangling EOF if doing so doesn't drop the payoff_quote
            if not payoff_quote or _payoff_is_present(doc, payoff_quote, start_row, curr_end - 1):
                curr_end -= 1
                curr_offset = None
                ops.append("rollback_dangling_eof")
                continue

        break

    return curr_end, curr_offset, ops


def _rollback_inner_row(
    text: str,
    current_offset: int | None,
) -> tuple[int | None, str | None]:
    """If ``text`` contains multiple sentences and the trailing sentence is a leak, return its cut offset."""
    spans = _split_sentence_spans(text)
    if len(spans) < 2:
        return current_offset, None

    last_start, _last_end, last_sent = spans[-1]
    prev_end = spans[-2][1]
    if prev_end <= 0:
        return current_offset, None

    if is_topic_pivot_opener(last_sent):
        return prev_end, "rollback_inner_pivot"
    if is_question_clause(last_sent):
        return prev_end, "rollback_inner_question"
    if is_dangling_eof_clause(last_sent):
        return prev_end, "rollback_inner_dangling"
    return current_offset, None


def _find_trailing_multirow_question_start(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
) -> int | None:
    """Detect a trailing 2-3 row unpunctuated question whose first row has the question cue.

    Example (Whisper ZH with zero punctuation):
      row k-1: ``"那个是哪一年"``  (``is_question_clause == True``)
      row k:   ``"开始写这个剧"``  (continuation of the question, < 8s after row k-1)
    """
    end_row_obj = doc.rows[end_row]
    lookback_lo = max(start_row + 1, end_row - 2)
    for idx in range(end_row - 1, lookback_lo - 1, -1):
        cand_row = doc.rows[idx]
        # Must be close in time (< 8.5s total tail)
        if end_row_obj.end - cand_row.start > 8.5:
            break
        # Must not cross a speaker/turn boundary into a substantive answer
        if cand_row.turn_id != end_row_obj.turn_id:
            end_role = _turn_role_for_row(doc, end_row_obj)
            if end_role == "substantive_speech_turn" and end_row_obj.duration >= 4.0:
                continue
        if is_question_clause(cand_row.text) or is_topic_pivot_opener(cand_row.text):
            return idx
    return None


def _trim_leading_noise_or_intro(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
) -> tuple[int, list[str]]:
    """Trim leading pure backchannel/noise or intro rows while preserving substantive body."""
    curr = start_row
    ops: list[str] = []
    while curr < end_row:
        row = doc.rows[curr]
        role = _turn_role_for_row(doc, row)
        if role == "backchannel_or_noise" or is_backchannel_utterance(row.text, row.duration):
            curr += 1
            ops.append("trim_leading_noise")
            continue
        if role == "intro_outro_monologue":
            # Only trim if substantive content follows
            remaining_sub = _analyze_span_topology(doc, curr + 1, end_row)["substantive_sec"]
            if remaining_sub >= _MIN_SUBSTANTIVE_ANSWER_SEC:
                curr += 1
                ops.append("trim_leading_intro")
                continue
        break
    return curr, ops


def _verify_candidate_deterministic(
    doc: DiscourseDocument,
    aligned: AlignedCandidate,
) -> VerificationVerdict:
    """Deterministic Layer 3 closure verification for one ``AlignedCandidate``."""
    cand = aligned.candidate
    if not doc.rows:
        return VerificationVerdict(
            action="reject",
            start_row=0,
            end_row=0,
            start_sec=0.0,
            end_sec=0.0,
            reason="empty_document",
        )

    n = len(doc.rows)
    start_row = max(0, min(n - 1, aligned.aligned_start_row))
    end_row = max(start_row, min(n - 1, aligned.aligned_end_row))
    start_char_offset = aligned.start_char_offset
    end_char_offset = aligned.end_char_offset
    ops: list[str] = list(aligned.alignment_ops)

    topo = _analyze_span_topology(doc, start_row, end_row)
    span_txt = _span_text(doc, start_row, end_row)
    lead_txt = _span_text(doc, start_row, min(end_row, start_row + 8))
    span_sec = max(0.0, doc.rows[end_row].end - doc.rows[start_row].start)
    is_show_opening_intro = (
        doc.rows[start_row].start <= 180.0
        and span_sec <= 90.0
        and is_intro_outro_monologue(lead_txt)
    )

    # 1. Pure intro/outro monologue or noise -> reject
    if (
        is_show_opening_intro
        or (topo["intro_noise_ratio"] > 0.65 and topo["substantive_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC)
        or (
            topo["substantive_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC
            and topo["preamble_q_sec"] < 4.0
            and is_intro_outro_monologue(span_txt)
        )
    ):
        return VerificationVerdict(
            action="reject",
            start_row=start_row,
            end_row=end_row,
            start_sec=doc.rows[start_row].start,
            end_sec=doc.rows[end_row].end,
            thesis=cand.thesis,
            payoff_quote=cand.payoff_quote,
            start_quote=cand.start_quote,
            end_quote=cand.end_quote,
            standalone_score=cand.standalone_score,
            has_substantive_answer=False,
            reason="rejected_intro_or_noise",
            ops=tuple(ops + ["reject_intro_or_noise"]),
            verified_by="deterministic",
        )

    # 2. Check if candidate sits on a fat preamble/question turn without substantive answer -> shift_to_answer or reject
    needs_shift = (
        aligned.needs_answer_shift
        or (
            topo["preamble_ratio"] > _PREAMBLE_RATIO_TRIGGER
            and topo["substantive_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC
        )
        or (
            cand.arc_type == "qa_exchange"
            and (
                not cand.has_substantive_answer
                or (topo["preamble_ratio"] > 0.55 and topo["answer_after_last_q_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC)
            )
        )
    )

    if needs_shift:
        ans_turn = _find_following_substantive_turn(doc, end_row)
        if ans_turn is None:
            return VerificationVerdict(
                action="reject",
                start_row=start_row,
                end_row=end_row,
                start_sec=doc.rows[start_row].start,
                end_sec=doc.rows[end_row].end,
                thesis=cand.thesis,
                payoff_quote=cand.payoff_quote,
                start_quote=cand.start_quote,
                end_quote=cand.end_quote,
                standalone_score=cand.standalone_score,
                has_substantive_answer=False,
                reason="rejected_unanswered_host_preamble",
                ops=tuple(ops + ["reject_unanswered_preamble"]),
                verified_by="deterministic",
            )

        new_start = _select_crisp_question_start(doc, start_row, ans_turn)
        new_end = ans_turn.end_row
        new_end, trimmed_cap = _trim_to_safety_max(doc, new_start, new_end)
        if trimmed_cap:
            ops.append("safety_max_trim")

        # Clean any trailing leak on the shifted answer
        new_end, new_end_off, rb_ops = rollback_trailing_leak(doc, new_start, new_end)
        ops.extend(["shift_to_answer", *rb_ops])

        shifted_topo = _analyze_span_topology(doc, new_start, new_end)
        shifted_dur = doc.rows[new_end].end - doc.rows[new_start].start
        if shifted_dur < doc.envelope.soft_min_sec or shifted_topo["substantive_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC:
            return VerificationVerdict(
                action="reject",
                start_row=new_start,
                end_row=new_end,
                start_sec=doc.rows[new_start].start,
                end_sec=doc.rows[new_end].end,
                thesis=cand.thesis,
                payoff_quote=cand.payoff_quote,
                start_quote=cand.start_quote,
                end_quote=cand.end_quote,
                standalone_score=cand.standalone_score,
                has_substantive_answer=False,
                reason="rejected_shifted_answer_too_short",
                ops=tuple(ops + ["reject_short_after_shift"]),
                verified_by="deterministic",
            )

        new_start_quote = doc.rows[new_start].text[:80].strip()
        end_row_txt = doc.rows[new_end].text[:new_end_off] if new_end_off is not None else doc.rows[new_end].text
        new_end_quote = end_row_txt[-80:].strip()
        return VerificationVerdict(
            action="shift_to_answer",
            start_row=new_start,
            end_row=new_end,
            start_sec=doc.rows[new_start].start,
            end_sec=doc.rows[new_end].end,
            start_char_offset=0,
            end_char_offset=new_end_off,
            thesis=cand.thesis,
            payoff_quote=cand.payoff_quote,
            start_quote=new_start_quote or cand.start_quote,
            end_quote=new_end_quote or cand.end_quote,
            standalone_score=cand.standalone_score,
            has_substantive_answer=True,
            reason=cand.reason,
            ops=tuple(ops),
            verified_by="deterministic",
        )

    # 3. Trim leading noise/intro rows
    start_row, head_ops = _trim_leading_noise_or_intro(doc, start_row, end_row)
    if head_ops:
        start_char_offset = 0
        ops.extend(head_ops)

    # 4. Roll back trailing leaks (unanswered questions, topic pivots, dangling EOF, inner-row splits)
    new_end_row, new_end_off, rb_ops = rollback_trailing_leak(
        doc,
        start_row,
        end_row,
        end_char_offset=end_char_offset,
        payoff_quote=cand.payoff_quote,
    )
    ops.extend(rb_ops)

    # 5. Respect safety_max_sec (480s / 360s) — never chop 3-5 min answers!
    new_end_row, trimmed_cap = _trim_to_safety_max(doc, start_row, new_end_row)
    if trimmed_cap:
        new_end_off = None
        ops.append("safety_max_trim")

    # 6. Post-rollback sanity: check we did not collapse to host-only or below soft_min
    post_topo = _analyze_span_topology(doc, start_row, new_end_row)
    end_sec = doc.rows[new_end_row].end
    if new_end_off is not None and 0 < new_end_off < len(doc.rows[new_end_row].text.rstrip()):
        # Approximate duration for soft_min check; exact snap happens in snap_to_voice_valleys
        row_obj = doc.rows[new_end_row]
        prefix = row_obj.text[:new_end_off]
        suffix = row_obj.text[new_end_off:]
        tot_w = _char_speech_weight(prefix) + _char_speech_weight(suffix)
        frac = (_char_speech_weight(prefix) / tot_w) if tot_w > 0 else 0.5
        end_sec = row_obj.start + frac * row_obj.duration

    dur_sec = end_sec - doc.rows[start_row].start
    if dur_sec < doc.envelope.soft_min_sec:
        return VerificationVerdict(
            action="reject",
            start_row=start_row,
            end_row=new_end_row,
            start_sec=doc.rows[start_row].start,
            end_sec=end_sec,
            thesis=cand.thesis,
            payoff_quote=cand.payoff_quote,
            start_quote=cand.start_quote,
            end_quote=cand.end_quote,
            standalone_score=cand.standalone_score,
            has_substantive_answer=False,
            reason="rejected_below_soft_min",
            ops=tuple(ops + ["reject_below_soft_min"]),
            verified_by="deterministic",
        )

    if post_topo["preamble_ratio"] > _PREAMBLE_RATIO_TRIGGER and post_topo["substantive_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC:
        return VerificationVerdict(
            action="reject",
            start_row=start_row,
            end_row=new_end_row,
            start_sec=doc.rows[start_row].start,
            end_sec=end_sec,
            thesis=cand.thesis,
            payoff_quote=cand.payoff_quote,
            start_quote=cand.start_quote,
            end_quote=cand.end_quote,
            standalone_score=cand.standalone_score,
            has_substantive_answer=False,
            reason="rejected_collapsed_to_preamble",
            ops=tuple(ops + ["reject_collapsed_preamble"]),
            verified_by="deterministic",
        )

    action: VerifierAction = "rollback_trailing_leak" if rb_ops else "keep_or_polish"
    end_txt = (
        doc.rows[new_end_row].text[:new_end_off].strip()
        if new_end_off is not None
        else doc.rows[new_end_row].text.strip()
    )
    return VerificationVerdict(
        action=action,
        start_row=start_row,
        end_row=new_end_row,
        start_sec=doc.rows[start_row].start,
        end_sec=end_sec,
        start_char_offset=start_char_offset,
        end_char_offset=new_end_off,
        thesis=cand.thesis,
        payoff_quote=cand.payoff_quote,
        start_quote=cand.start_quote or doc.rows[start_row].text[:80].strip(),
        end_quote=end_txt[-80:] if rb_ops else (cand.end_quote or end_txt[-80:]),
        standalone_score=cand.standalone_score,
        has_substantive_answer=post_topo["substantive_sec"] >= _MIN_SUBSTANTIVE_ANSWER_SEC or cand.has_substantive_answer,
        reason=cand.reason,
        ops=tuple(ops),
        verified_by="deterministic",
    )


# ---------------------------------------------------------------------------
# Optional Batched LLM Verification (up to 4 candidates per batch)
# ---------------------------------------------------------------------------

def _context_row_bounds(
    doc: DiscourseDocument,
    start_sec: float,
    end_sec: float,
) -> tuple[int, int]:
    """Return ``(ctx_start_row, ctx_end_row)`` covering ``[-30s, +45s]`` around the span."""
    if not doc.rows:
        return 0, 0
    row_starts = [r.start for r in doc.rows]
    lo_sec = max(0.0, start_sec - _CTX_BEFORE_SEC)
    hi_sec = min(doc.total_sec, end_sec + _CTX_AFTER_SEC)
    lo_idx = max(0, bisect.bisect_left(row_starts, lo_sec) - 1)
    hi_idx = min(len(doc.rows), bisect.bisect_right(row_starts, hi_sec) + 1)
    return lo_idx, hi_idx


def _parse_llm_verdicts(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        verdicts = raw.get("verdicts")
        return verdicts if isinstance(verdicts, list) else []
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if not isinstance(raw, str):
        return []
    text = raw.strip()
    m = _JSON_FENCE_RE.search(text)
    if m:
        text = m.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, dict) and isinstance(parsed.get("verdicts"), list):
        return [item for item in parsed["verdicts"] if isinstance(item, dict)]
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    return []


def _apply_llm_verdict(
    doc: DiscourseDocument,
    base: VerificationVerdict,
    raw_verdict: dict[str, Any],
) -> VerificationVerdict:
    """Validate and apply an LLM verdict over ``base``, enforcing payoff & safety guards."""
    action = str(raw_verdict.get("action") or "").strip()
    if action not in ("keep_or_polish", "shift_to_answer", "rollback_trailing_leak", "reject"):
        return base

    if action == "reject":
        return replace(
            base,
            action="reject",
            has_substantive_answer=False,
            reason=str(raw_verdict.get("reason") or base.reason or "llm_rejected"),
            ops=base.ops + ("llm_reject",),
            verified_by="llm",
        )

    n = len(doc.rows)
    try:
        new_start = int(raw_verdict.get("start_row", base.start_row))
        new_end = int(raw_verdict.get("end_row", base.end_row))
    except (TypeError, ValueError):
        return base

    if not (0 <= new_start <= new_end < n):
        return base

    new_dur = doc.rows[new_end].end - doc.rows[new_start].start
    if new_dur < doc.envelope.soft_min_sec or new_dur > doc.envelope.safety_max_sec:
        return base

    new_thesis = str(raw_verdict.get("thesis") or "").strip() or base.thesis
    new_payoff = str(raw_verdict.get("payoff_quote") or "").strip() or base.payoff_quote

    # Payoff-quote guard: LLM shift cannot drop an existing payoff_quote
    if action != "shift_to_answer" and base.payoff_quote:
        if _payoff_is_present(doc, base.payoff_quote, base.start_row, base.end_row):
            if not _payoff_is_present(doc, base.payoff_quote, new_start, new_end):
                return base

    # Preamble-only guard: LLM cannot move the span into a host-only preamble or intro
    topo = _analyze_span_topology(doc, new_start, new_end)
    if topo["preamble_ratio"] > _PREAMBLE_RATIO_TRIGGER and topo["substantive_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC:
        return base
    if topo["intro_noise_ratio"] > 0.65 and topo["substantive_sec"] < _MIN_SUBSTANTIVE_ANSWER_SEC:
        return base

    # Re-run deterministic trailing leak guard on the LLM's end_row
    end_off = base.end_char_offset if new_end == base.end_row else None
    guarded_end, guarded_off, rb_ops = rollback_trailing_leak(
        doc,
        new_start,
        new_end,
        end_char_offset=end_off,
        payoff_quote=new_payoff,
    )
    if doc.rows[guarded_end].end - doc.rows[new_start].start < doc.envelope.soft_min_sec:
        return base

    ops = list(base.ops)
    if new_start != base.start_row or guarded_end != base.end_row:
        ops.append(f"llm_{action}")
    else:
        ops.append("llm_verified")
    ops.extend(rb_ops)

    final_action: VerifierAction = action  # type: ignore[assignment]
    if rb_ops and final_action == "keep_or_polish":
        final_action = "rollback_trailing_leak"

    end_txt = (
        doc.rows[guarded_end].text[:guarded_off].strip()
        if guarded_off is not None
        else doc.rows[guarded_end].text.strip()
    )
    return VerificationVerdict(
        action=final_action,
        start_row=new_start,
        end_row=guarded_end,
        start_sec=doc.rows[new_start].start,
        end_sec=doc.rows[guarded_end].end,
        start_char_offset=0 if new_start != base.start_row else base.start_char_offset,
        end_char_offset=guarded_off,
        thesis=new_thesis,
        payoff_quote=new_payoff,
        start_quote=doc.rows[new_start].text[:80].strip() if new_start != base.start_row else base.start_quote,
        end_quote=end_txt[-80:] if guarded_end != base.end_row or guarded_off is not None else base.end_quote,
        standalone_score=base.standalone_score,
        has_substantive_answer=True,
        reason=str(raw_verdict.get("reason") or base.reason),
        ops=tuple(ops),
        verified_by="llm",
    )


def _run_batched_llm_verification(
    doc: DiscourseDocument,
    items: list[tuple[AlignedCandidate, VerificationVerdict]],
    call: Callable[[str, dict[str, Any]], Any],
    *,
    metadata_dir: Path | None = None,
) -> tuple[list[VerificationVerdict], int]:
    """Verify all surviving candidates in batches of up to 4 with ``[-30s, +45s]`` context."""
    updated = [verdict for _, verdict in items]
    batches_run = 0
    cache_route = None
    if metadata_dir is not None:
        from backend.pipeline import shard_cache

        cache_route = shard_cache.route_identity()

    for batch_start in range(0, len(items), _VERIFY_BATCH_SIZE):
        batch = items[batch_start : batch_start + _VERIFY_BATCH_SIZE]
        batch_payload_items: list[dict[str, Any]] = []
        for offset, (aligned, verdict) in enumerate(batch):
            ctx_lo, ctx_hi = _context_row_bounds(doc, verdict.start_sec, verdict.end_sec)
            batch_payload_items.append(
                {
                    "candidate_id": offset,
                    "start_row": verdict.start_row,
                    "end_row": verdict.end_row,
                    "start_sec": round(verdict.start_sec, 2),
                    "end_sec": round(verdict.end_sec, 2),
                    "arc_type": aligned.candidate.arc_type,
                    "thesis": verdict.thesis,
                    "payoff_quote": verdict.payoff_quote,
                    "start_quote": verdict.start_quote,
                    "end_quote": verdict.end_quote,
                    "standalone_score": round(verdict.standalone_score, 4),
                    "context": format_discourse_rows(doc, ctx_lo, ctx_hi),
                }
            )

        payload = {
            "genre": doc.genre,
            "soft_min_sec": doc.envelope.soft_min_sec,
            "safety_max_sec": doc.envelope.safety_max_sec,
            "candidates": batch_payload_items,
        }
        logical_key = None

        def verdicts_from_cache(value):
            if not isinstance(value, list) or len(value) != len(batch):
                raise ValueError("cached verifier batch size mismatch")
            required = {field.name for field in fields(VerificationVerdict)}
            valid_actions = {
                "keep_or_polish",
                "shift_to_answer",
                "rollback_trailing_leak",
                "reject",
            }
            out: list[VerificationVerdict] = []
            for raw_verdict in value:
                if not isinstance(raw_verdict, dict) or set(raw_verdict) != required:
                    raise ValueError("cached verifier item is not an object")
                item = dict(raw_verdict)
                item["ops"] = tuple(item.get("ops") or ())
                if (
                    item['action'] not in valid_actions
                    or type(item['start_row']) is not int
                    or type(item['end_row']) is not int
                    or type(item['start_char_offset']) is not int
                    or (
                        item['end_char_offset'] is not None
                        and type(item['end_char_offset']) is not int
                    )
                    or not isinstance(item['start_sec'], (int, float))
                    or isinstance(item['start_sec'], bool)
                    or not math.isfinite(float(item['start_sec']))
                    or not isinstance(item['end_sec'], (int, float))
                    or isinstance(item['end_sec'], bool)
                    or not math.isfinite(float(item['end_sec']))
                    or item['end_sec'] < item['start_sec']
                    or item['end_row'] < item['start_row']
                    or item['start_row'] < 0
                    or item['end_row'] >= len(doc.rows)
                    or not isinstance(item['standalone_score'], (int, float))
                    or isinstance(item['standalone_score'], bool)
                    or not math.isfinite(float(item['standalone_score']))
                    or type(item['has_substantive_answer']) is not bool
                    or item['verified_by'] not in {'llm', 'deterministic'}
                    or not all(
                        isinstance(item[name], str)
                        for name in ('thesis', 'payoff_quote', 'start_quote', 'end_quote', 'reason')
                    )
                    or not isinstance(item['ops'], tuple)
                    or not all(isinstance(op, str) for op in item['ops'])
                ):
                    raise ValueError("cached verifier fields are invalid")
                verdict = VerificationVerdict(**item)
                if verdict.end_row < verdict.start_row:
                    raise ValueError("cached verifier row range is reversed")
                out.append(verdict)
            return out

        if metadata_dir is not None:
            from backend.pipeline import shard_cache

            cache_generation = shard_cache.generation(metadata_dir)
            logical_key = shard_cache.make_key(
                engine='editorial_v2_verify',
                engine_version=1,
                source=[asdict(row) for row in doc.rows],
                prompt=CLOSURE_VERIFY_PROMPT,
                payload=payload,
                window={
                    'batch_index': batch_start // _VERIFY_BATCH_SIZE,
                    'candidate_count': len(batch),
                    'content_hash': shard_cache.digest(batch_payload_items),
                },
                route=cache_route,
                generation=cache_generation,
            )
            cached_verdicts = shard_cache.load(
                metadata_dir,
                logical_key,
                validate=verdicts_from_cache,
            )
            if cached_verdicts is not None:
                for offset, verdict in enumerate(cached_verdicts):
                    updated[batch_start + offset] = verdict
                continue
        try:
            raw = call(CLOSURE_VERIFY_PROMPT, payload)
            batches_run += 1
        except Exception as exc:  # noqa: BLE001
            # Re-raise job-control / cancellation exceptions if present
            exc_name = type(exc).__name__
            if exc_name in ("JobDurationExceeded", "JobStopped", "ProjectDeleted", "ServiceRestarted"):
                raise
            logger.warning("editorial_v2 closure verifier batch %d failed (%s); keeping deterministic verdicts", batches_run, exc)
            continue

        parsed_list = _parse_llm_verdicts(raw)
        by_cid: dict[int, dict[str, Any]] = {}
        for item in parsed_list:
            try:
                cid = int(item.get("candidate_id"))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
            if 0 <= cid < len(batch):
                by_cid[cid] = item

        for offset, (_aligned, base_verdict) in enumerate(batch):
            if offset in by_cid:
                updated[batch_start + offset] = _apply_llm_verdict(doc, base_verdict, by_cid[offset])
        if metadata_dir is not None and logical_key is not None:
            from backend.pipeline import shard_cache

            batch_result = [
                {**asdict(updated[batch_start + offset]), "ops": list(updated[batch_start + offset].ops)}
                for offset in range(len(batch))
            ]
            verdicts_from_cache(batch_result)
            shard_cache.store(metadata_dir, logical_key, batch_result)

    return updated, batches_run


# ---------------------------------------------------------------------------
# Priority-Ordered Global Non-Overlap Solver
# ---------------------------------------------------------------------------

def _row_for_time(doc: DiscourseDocument, t_sec: float, *, side: str) -> int:
    if not doc.rows:
        return 0
    if side == "start":
        starts = [r.start for r in doc.rows]
        idx = bisect.bisect_left(starts, t_sec)
        return max(0, min(len(doc.rows) - 1, idx))
    ends = [r.end for r in doc.rows]
    idx = bisect.bisect_right(ends, t_sec) - 1
    return max(0, min(len(doc.rows) - 1, idx))


def _snap_boundary_outside(
    doc: DiscourseDocument,
    limit_sec: float,
    *,
    direction: str,
) -> float:
    """Snap a shrunk boundary to the nearest voice valley outside ``limit_sec``."""
    valleys = doc.valleys
    if not valleys:
        return round(limit_sec, 3)

    if direction == "left":
        # Need end_sec <= limit_sec
        starts = [v.start for v in valleys]
        pos = bisect.bisect_right(starts, limit_sec) - 1
        while pos >= 0:
            v = valleys[pos]
            if v.start <= limit_sec and limit_sec - v.start <= 6.0:
                pad = min(_TAIL_VALLEY_MAX_PAD_SEC, _TAIL_VALLEY_FRAC * v.duration)
                return round(min(limit_sec, v.start + pad), 3)
            if limit_sec - v.start > 6.0:
                break
            pos -= 1
        return round(limit_sec, 3)

    # direction == "right": need start_sec >= limit_sec
    ends = [v.end for v in valleys]
    pos = bisect.bisect_left(ends, limit_sec)
    while pos < len(valleys):
        v = valleys[pos]
        if v.end >= limit_sec and v.end - limit_sec <= 6.0:
            cand = max(limit_sec, v.end - _HEAD_VALLEY_LEAD_SEC)
            return round(cand, 3)
        if v.end - limit_sec > 6.0:
            break
        pos += 1
    return round(limit_sec, 3)


def resolve_non_overlapping_spans(
    doc: DiscourseDocument,
    clips: Sequence[EditorialClip],
    *,
    max_overlap_ratio: float = _DEFAULT_OVERLAP_DROP_RATIO,
) -> tuple[list[EditorialClip], dict[str, int]]:
    """Priority-ordered global non-overlap solver (ZERO cross-topic merging).

    Iterates verified clips descending by ``standalone_score``:
    - Drops duplicate highlights with ``overlap_ratio > max_overlap_ratio`` (0.35).
    - Shrinks minor edge overlaps (``<= 0.35``) to the nearest non-overlapping
      valley boundary if ``>= soft_min_sec`` and ``payoff_quote`` remains intact.
    - Guarantees strict ``clip[i].end_sec <= clip[i+1].start_sec``.
    """
    ranked = sorted(
        clips,
        key=lambda c: (-float(c.standalone_score), -float(c.duration_sec), float(c.start_sec)),
    )

    accepted: list[EditorialClip] = []
    dropped = 0
    shrunk = 0

    for cand in ranked:
        curr = cand
        valid = True

        # Check against all already-locked higher-priority clips
        for acc in accepted:
            ov_start = max(curr.start_sec, acc.start_sec)
            ov_end = min(curr.end_sec, acc.end_sec)
            if ov_end <= ov_start:
                continue

            ov_dur = ov_end - ov_start
            shorter = max(0.01, min(curr.duration_sec, acc.duration_sec))
            ratio = ov_dur / shorter
            if ratio > max_overlap_ratio:
                valid = False
                break

            # Minor edge overlap: shrink curr away from acc
            if curr.start_sec < acc.start_sec and curr.end_sec <= acc.end_sec:
                new_end = _snap_boundary_outside(doc, acc.start_sec, direction="left")
                new_end = min(new_end, acc.start_sec)
                new_start = curr.start_sec
            elif curr.start_sec >= acc.start_sec and curr.end_sec > acc.end_sec:
                new_start = _snap_boundary_outside(doc, acc.end_sec, direction="right")
                new_start = max(new_start, acc.end_sec)
                new_end = curr.end_sec
            else:
                # One fully contains the other -> drop lower-priority clip
                valid = False
                break

            if new_end - new_start < doc.envelope.soft_min_sec:
                valid = False
                break

            new_s_row = _row_for_time(doc, new_start, side="start")
            new_e_row = _row_for_time(doc, new_end, side="end")
            if new_s_row > new_e_row:
                valid = False
                break

            if curr.payoff_quote and not _payoff_is_present(doc, curr.payoff_quote, new_s_row, new_e_row):
                valid = False
                break

            curr = replace(
                curr,
                start_sec=round(new_start, 3),
                end_sec=round(new_end, 3),
                start_row=new_s_row,
                end_row=new_e_row,
                ops=curr.ops + ("overlap_shrink",),
            )

        if not valid:
            dropped += 1
            continue

        # Final invariant check against all accepted clips after any shrink
        still_overlaps = any(
            min(curr.end_sec, acc.end_sec) > max(curr.start_sec, acc.start_sec)
            for acc in accepted
        )
        if still_overlaps:
            dropped += 1
            continue

        if curr is not cand:
            shrunk += 1
        accepted.append(curr)

    # Sort chronologically and assign clean sequential IDs
    accepted.sort(key=lambda c: (c.start_sec, c.end_sec))
    numbered = [replace(c, clip_id=str(idx)) for idx, c in enumerate(accepted, 1)]
    return numbered, {"overlap_dropped": dropped, "overlap_shrunk": shrunk}


# ---------------------------------------------------------------------------
# Main Layer 3 Entry Point
# ---------------------------------------------------------------------------

def verify_and_close_candidates(
    doc: DiscourseDocument,
    candidates: list[AlignedCandidate],
    call: Callable[[str, dict[str, Any]], Any] | None = None,
    *,
    max_clips: int | None = None,
    threshold: float = 0.7,
    metadata_dir: Path | None = None,
) -> tuple[list[EditorialClip], dict[str, Any]]:
    """Verify, shift/rollback/reject, valley-snap, and non-overlap solve all candidates."""
    if not candidates or not doc.rows:
        return [], {
            "input_candidates": len(candidates),
            "kept_or_polished": 0,
            "shifted_to_answer": 0,
            "rolled_back": 0,
            "rejected": len(candidates),
            "overlap_dropped": 0,
            "overlap_shrunk": 0,
            "llm_batches": 0,
            "llm_verified": 0,
            "deterministic_verified": 0,
            "final_count": 0,
            "all_verified_clips": [],
        }

    # Process highest-scoring candidates first so buffer promotion is natural
    ordered = sorted(
        candidates,
        key=lambda a: (-float(a.candidate.standalone_score), float(a.start_sec)),
    )

    surviving: list[tuple[AlignedCandidate, VerificationVerdict]] = []
    rejected_count = 0

    for aligned in ordered:
        verdict = _verify_candidate_deterministic(doc, aligned)
        if verdict.action == "reject":
            rejected_count += 1
            continue
        surviving.append((aligned, verdict))

    llm_batches = 0
    if call is not None and surviving:
        updated_verdicts, llm_batches = _run_batched_llm_verification(
            doc, surviving, call, metadata_dir=metadata_dir
        )
        next_surviving: list[tuple[AlignedCandidate, VerificationVerdict]] = []
        for (aligned, _old_v), new_v in zip(surviving, updated_verdicts):
            if new_v.action == "reject":
                rejected_count += 1
                continue
            next_surviving.append((aligned, new_v))
        surviving = next_surviving

    # Build valley-snapped EditorialClips
    kept_or_polished = 0
    shifted_to_answer = 0
    rolled_back = 0
    llm_verified = 0
    det_verified = 0
    built_clips: list[EditorialClip] = []

    for idx, (aligned, verdict) in enumerate(surviving, 1):
        snapped_s, snapped_e, snap_ops = snap_to_voice_valleys(
            doc,
            verdict.start_sec,
            verdict.end_sec,
            start_row=verdict.start_row,
            end_row=verdict.end_row,
            end_char_offset=verdict.end_char_offset,
        )
        if snapped_e - snapped_s < doc.envelope.soft_min_sec:
            rejected_count += 1
            continue

        if verdict.action == "shift_to_answer":
            shifted_to_answer += 1
        elif verdict.action == "rollback_trailing_leak":
            rolled_back += 1
        else:
            kept_or_polished += 1

        if verdict.verified_by == "llm":
            llm_verified += 1
        else:
            det_verified += 1

        cand = aligned.candidate
        all_ops = tuple(dict.fromkeys([*verdict.ops, *snap_ops]))
        built_clips.append(
            EditorialClip(
                clip_id=str(idx),
                start_sec=snapped_s,
                end_sec=snapped_e,
                start_row=verdict.start_row,
                end_row=verdict.end_row,
                title=cand.title,
                reason=verdict.reason or cand.reason,
                thesis=verdict.thesis or cand.thesis,
                payoff_quote=verdict.payoff_quote or cand.payoff_quote,
                start_quote=verdict.start_quote or cand.start_quote,
                end_quote=verdict.end_quote or cand.end_quote,
                arc_type=cand.arc_type,
                genre=doc.genre,
                standalone_score=verdict.standalone_score,
                has_substantive_answer=verdict.has_substantive_answer,
                verifier_action=verdict.action,
                verified=True,
                score_source="llm",
                selected_by="threshold",
                chunk_index=cand.window_index,
                original_start_sec=aligned.start_sec,
                original_end_sec=aligned.end_sec,
                ops=all_ops,
                is_long_only=cand.is_long_only,
            )
        )

    # Priority-ordered global non-overlap resolution
    non_overlapping, overlap_stats = resolve_non_overlapping_spans(doc, built_clips)

    # Threshold selection with automatic buffer promotion
    min_keep = min(2, len(non_overlapping))
    ranked = sorted(
        non_overlapping,
        key=lambda c: (-float(c.standalone_score), float(c.start_sec)),
    )
    selected: list[EditorialClip] = []
    for clip in ranked:
        if clip.standalone_score >= threshold:
            selected.append(replace(clip, selected_by="threshold"))

    if len(selected) < min_keep:
        chosen_ids = {c.clip_id for c in selected}
        for clip in ranked:
            if len(selected) >= min_keep:
                break
            if clip.clip_id in chosen_ids:
                continue
            selected.append(replace(clip, selected_by="fallback"))
            chosen_ids.add(clip.clip_id)

    if max_clips is not None and max_clips > 0 and len(selected) > max_clips:
        selected = sorted(
            selected,
            key=lambda c: (-float(c.standalone_score), float(c.start_sec)),
        )[:max_clips]

    selected.sort(key=lambda c: (c.start_sec, c.end_sec))
    final_clips = [replace(c, clip_id=str(idx)) for idx, c in enumerate(selected, 1)]

    report: dict[str, Any] = {
        "input_candidates": len(candidates),
        "kept_or_polished": kept_or_polished,
        "shifted_to_answer": shifted_to_answer,
        "rolled_back": rolled_back,
        "rejected": rejected_count,
        "overlap_dropped": overlap_stats["overlap_dropped"],
        "overlap_shrunk": overlap_stats["overlap_shrunk"],
        "llm_batches": llm_batches,
        "llm_verified": llm_verified,
        "deterministic_verified": det_verified,
        "all_verified_count": len(non_overlapping),
        "final_count": len(final_clips),
        "all_verified_clips": non_overlapping,
    }
    return final_clips, report


__all__ = [
    "CLOSURE_VERIFY_PROMPT",
    "resolve_non_overlapping_spans",
    "rollback_trailing_leak",
    "snap_to_voice_valleys",
    "verify_and_close_candidates",
]

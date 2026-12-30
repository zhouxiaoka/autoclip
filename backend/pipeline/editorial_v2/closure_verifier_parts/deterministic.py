"""Span topology analysis, trailing leak rollback, and deterministic closure verification."""
from __future__ import annotations

from ..contracts import (
    AlignedCandidate,
    DiscourseDocument,
    DiscourseRow,
    DiscourseTurn,
    VerificationVerdict,
    VerifierAction,
)
from ..discourse_rules import (
    is_answered_question,
    is_backchannel_utterance,
    is_dangling_eof_clause,
    is_intro_outro_monologue,
    is_question_clause,
    is_topic_pivot_opener,
)


def _cv():
    from .. import closure_verifier as m
    return m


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
    cv = _cv()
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
        role = cv._turn_role_for_row(doc, row)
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
            if cv._turn_role_for_row(doc, row) == "substantive_speech_turn":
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
    cv = _cv()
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
        if gap > cv._MAX_GAP_TO_FOLLOWING_ANSWER_SEC:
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
    cv = _cv()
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
        if lead_to_q_end <= cv._MAX_SETUP_BEFORE_ANSWER_SEC or lead_to_ans <= cv._MAX_QUESTION_ROW_LEAD_SEC:
            return q_row

    # 2. Scan backwards from ans_start_row - 1 for the earliest question row within <= 15s of q_end
    q_end_sec = doc.rows[q_search_hi].end
    best_q_row: int | None = None
    for idx in range(q_search_hi, q_search_lo - 1, -1):
        row = doc.rows[idx]
        if q_end_sec - row.start > cv._MAX_SETUP_BEFORE_ANSWER_SEC and ans_start_sec - row.start > cv._MAX_QUESTION_ROW_LEAD_SEC:
            break
        if is_question_clause(row.text):
            best_q_row = idx

    if best_q_row is not None:
        return best_q_row

    # 3. Fallback: pick the earliest row in the setup turn within 15s of ans_start_sec
    chosen = q_search_hi
    for idx in range(q_search_hi, q_search_lo - 1, -1):
        if ans_start_sec - doc.rows[idx].start <= cv._MAX_SETUP_BEFORE_ANSWER_SEC:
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
    cv = _cv()
    if not doc.rows or start_row >= end_row:
        if doc.rows and 0 <= end_row < len(doc.rows):
            inner_off, inner_op = cv._rollback_inner_row(doc.rows[end_row].text, end_char_offset)
            if inner_op:
                return end_row, inner_off, [inner_op]
        return end_row, end_char_offset, []

    curr_end = min(len(doc.rows) - 1, end_row)
    curr_offset = end_char_offset
    ops: list[str] = []

    # Check if the span contains substantive speech before rolling back trailing question turns
    has_substantive_body = any(
        cv._turn_role_for_row(doc, doc.rows[i]) == "substantive_speech_turn"
        for i in range(start_row, curr_end + 1)
    )

    max_steps = min(12, curr_end - start_row + 1)
    for _ in range(max_steps):
        if curr_end < start_row:
            break
        row = doc.rows[curr_end]
        active_text = row.text[:curr_offset] if curr_offset is not None else row.text

        # 1. Inner-row sentence split check (e.g. "Complete sentence. Another version of this...")
        new_off, inner_op = cv._rollback_inner_row(active_text, curr_offset)
        if inner_op:
            if not payoff_quote or cv._payoff_is_present(
                doc, payoff_quote, start_row, curr_end, end_char_offset=new_off
            ):
                curr_offset = new_off
                ops.append(inner_op)
                # After clean inner-row trim, re-verify the remaining prefix isn't also a leak
                continue

        if curr_end <= start_row:
            break

        role = cv._turn_role_for_row(doc, row)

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
                and not cv._payoff_is_present(doc, payoff_quote, start_row, curr_end - 1)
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
        q_anchor = cv._find_trailing_multirow_question_start(doc, start_row, curr_end, active_text)
        if q_anchor is not None and q_anchor > start_row:
            curr_end = q_anchor - 1
            curr_offset = None
            ops.append("rollback_multirow_question")
            continue

        if is_dangling_eof_clause(active_text):
            # Only roll back dangling EOF if doing so doesn't drop the payoff_quote
            if not payoff_quote or cv._payoff_is_present(doc, payoff_quote, start_row, curr_end - 1):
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
    cv = _cv()
    spans = cv._split_sentence_spans(text)
    if len(spans) < 2:
        return current_offset, None

    _last_start, _last_end, last_sent = spans[-1]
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
    end_text: str,
) -> int | None:
    """Detect a trailing 2-3 row unpunctuated question whose first row has the question cue.

    ``end_text`` is the part of ``end_row`` that the clip keeps.

    Example (Whisper ZH with zero punctuation):
      row k-1: ``"那个是哪一年"``  (``is_question_clause == True``)
      row k:   ``"开始写这个剧"``  (continuation of the question, < 8s after row k-1)
    """
    cv = _cv()
    end_row_obj = doc.rows[end_row]
    lookback_lo = max(start_row + 1, end_row - 2)
    for idx in range(end_row - 1, lookback_lo - 1, -1):
        cand_row = doc.rows[idx]
        # Must be close in time (< 8.5s total tail)
        if end_row_obj.end - cand_row.start > 8.5:
            break
        # Must not cross a speaker/turn boundary into a substantive answer
        if cand_row.turn_id != end_row_obj.turn_id:
            end_role = cv._turn_role_for_row(doc, end_row_obj)
            if end_role == "substantive_speech_turn" and (
                end_row_obj.duration >= 4.0 or is_answered_question(cand_row.text, end_text)
            ):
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
    cv = _cv()
    curr = start_row
    ops: list[str] = []
    while curr < end_row:
        row = doc.rows[curr]
        role = cv._turn_role_for_row(doc, row)
        if role == "backchannel_or_noise" or is_backchannel_utterance(row.text, row.duration):
            curr += 1
            ops.append("trim_leading_noise")
            continue
        if role == "intro_outro_monologue":
            # Only trim if substantive content follows
            remaining_sub = cv._analyze_span_topology(doc, curr + 1, end_row)["substantive_sec"]
            if remaining_sub >= cv._MIN_SUBSTANTIVE_ANSWER_SEC:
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
    cv = _cv()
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

    topo = cv._analyze_span_topology(doc, start_row, end_row)
    span_txt = cv._span_text(doc, start_row, end_row)
    lead_txt = cv._span_text(doc, start_row, min(end_row, start_row + 8))
    span_sec = max(0.0, doc.rows[end_row].end - doc.rows[start_row].start)
    is_show_opening_intro = (
        doc.rows[start_row].start <= 180.0
        and span_sec <= 90.0
        and is_intro_outro_monologue(lead_txt)
    )

    # 1. Pure intro/outro monologue or noise -> reject
    if (
        is_show_opening_intro
        or (topo["intro_noise_ratio"] > 0.65 and topo["substantive_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC)
        or (
            topo["substantive_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC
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
            topo["preamble_ratio"] > cv._PREAMBLE_RATIO_TRIGGER
            and topo["substantive_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC
        )
        or (
            cand.arc_type == "qa_exchange"
            and (
                not cand.has_substantive_answer
                or (topo["preamble_ratio"] > 0.55 and topo["answer_after_last_q_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC)
            )
        )
    )

    if needs_shift:
        ans_turn = cv._find_following_substantive_turn(doc, end_row)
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

        new_start = cv._select_crisp_question_start(doc, start_row, ans_turn)
        new_end = ans_turn.end_row
        new_end, trimmed_cap = cv._trim_to_safety_max(doc, new_start, new_end)
        if trimmed_cap:
            ops.append("safety_max_trim")

        # Clean any trailing leak on the shifted answer
        new_end, new_end_off, rb_ops = cv.rollback_trailing_leak(doc, new_start, new_end)
        ops.extend(["shift_to_answer", *rb_ops])

        shifted_topo = cv._analyze_span_topology(doc, new_start, new_end)
        shifted_dur = doc.rows[new_end].end - doc.rows[new_start].start
        if shifted_dur < doc.envelope.soft_min_sec or shifted_topo["substantive_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC:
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
    start_row, head_ops = cv._trim_leading_noise_or_intro(doc, start_row, end_row)
    if head_ops:
        start_char_offset = 0
        ops.extend(head_ops)

    # 4. Roll back trailing leaks (unanswered questions, topic pivots, dangling EOF, inner-row splits)
    new_end_row, new_end_off, rb_ops = cv.rollback_trailing_leak(
        doc,
        start_row,
        end_row,
        end_char_offset=end_char_offset,
        payoff_quote=cand.payoff_quote,
    )
    ops.extend(rb_ops)

    # 5. Respect safety_max_sec (480s / 360s) — never chop 3-5 min answers!
    new_end_row, trimmed_cap = cv._trim_to_safety_max(doc, start_row, new_end_row)
    if trimmed_cap:
        new_end_off = None
        ops.append("safety_max_trim")

    # 6. Post-rollback sanity: check we did not collapse to host-only or below soft_min
    post_topo = cv._analyze_span_topology(doc, start_row, new_end_row)
    end_sec = doc.rows[new_end_row].end
    if new_end_off is not None and 0 < new_end_off < len(doc.rows[new_end_row].text.rstrip()):
        # Approximate duration for soft_min check; exact snap happens in snap_to_voice_valleys
        row_obj = doc.rows[new_end_row]
        prefix = row_obj.text[:new_end_off]
        suffix = row_obj.text[new_end_off:]
        tot_w = cv._char_speech_weight(prefix) + cv._char_speech_weight(suffix)
        frac = (cv._char_speech_weight(prefix) / tot_w) if tot_w > 0 else 0.5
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

    if post_topo["preamble_ratio"] > cv._PREAMBLE_RATIO_TRIGGER and post_topo["substantive_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC:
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
        has_substantive_answer=post_topo["substantive_sec"] >= cv._MIN_SUBSTANTIVE_ANSWER_SEC or cand.has_substantive_answer,
        reason=cand.reason,
        ops=tuple(ops),
        verified_by="deterministic",
    )

"""Layer 2: Content-completeness-first narrative candidate discovery.

Replaces raw row-index discovery and mechanical 60-second stretching with:
- Turn- and pause-aware transcript windowing (``turn_aware_windows``)
- Dual-tier isomorphic Cloud / Local prompts
- Deterministic quote-to-row alignment (``quote_aligner.align_candidate``)
- Level-1 deterministic host-preamble / intro-outro / noise gate
- Multi-window parallel discovery, recursive splitting, and deduplication
"""
from __future__ import annotations

import dataclasses
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.job_budget import (
    JobDurationExceeded,
    adapt_clip_job_for_duration,
    clip_job_read_timeout,
    promote_if_budget_spent,
    touch_clip_job_progress,
)
from backend.core.llm_retry import classify_for_retry
from backend.core.project_cancellation import (
    JobStopped,
    ProjectDeleted,
    ServiceRestarted,
)
from backend.pipeline import clip_finder
from backend.pipeline.clip_finder import CLOUD_WINDOW, ClipFinderError

from .contracts import (
    AlignedCandidate,
    ArcType,
    DiscourseDocument,
    NarrativeCandidate,
)
from .discourse_index import format_discourse_rows
from .discourse_rules import is_intro_outro_monologue, is_question_clause
from .prompts import build_compact_discovery_prompt, build_discovery_prompt
from .quote_aligner import align_candidate

logger = logging.getLogger(__name__)

_WINDOW_BOUNDARY_PAUSE_SEC = 0.8
_DUPLICATE_OVERLAP_RATIO = 0.5
_FOLLOWING_ANSWER_LOOKAHEAD_SEC = 90.0
_PREAMBLE_RATIO_THRESHOLD = 0.70
_MIN_SUBSTANTIVE_SEC = 10.0
_MIN_ANSWER_AFTER_Q_SEC = 12.0
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_VALID_ARC_TYPES: frozenset[str] = frozenset(
    {
        "qa_exchange",
        "standalone_thesis",
        "story_anecdote",
        "debate_clash",
        "irl_encounter",
    }
)

_TRUNCATED_REASONS = frozenset({"length", "max_tokens", "max_output_tokens"})
_CONTEXT_TOKENS = (
    "context length",
    "maximum context",
    "context_length_exceeded",
    "prompt is too long",
    "request entity too large",
    "request too large",
    "payload too large",
    "token limit",
    "too many tokens",
    "exceeds the maximum",
    "input is too long",
)
_MODERATION_TOKENS = (
    "data_inspection_failed",
    "inappropriate content",
    "content_filter",
    "content_policy",
    "safety",
    "recitation",
    "blockreason",
    "prohibited_content",
)


def _row_line_chars(doc: DiscourseDocument, row_idx: int) -> int:
    row = doc.rows[row_idx]
    overhead = 24 if row.is_turn_start else 12
    return len(row.text) + overhead


def turn_aware_windows(
    doc: DiscourseDocument,
    size: Any = None,
) -> list[tuple[int, int]]:
    """Split ``doc`` into inclusive ``(first_row, last_row)`` spans on turn/pause boundaries.

    Respects ``size.seconds``, ``size.overlap``, and ``size.chars`` while snapping
    window edges and overlap restarts to ``[turn]`` starts or ``>= 0.8s`` pauses so
    a speaking turn or Q&A exchange is not sliced mid-answer.
    """
    rows = doc.rows
    n = len(rows)
    if n == 0:
        return []

    win = size or CLOUD_WINDOW
    max_sec = float(getattr(win, "seconds", CLOUD_WINDOW.seconds))
    overlap_sec = float(getattr(win, "overlap", CLOUD_WINDOW.overlap))
    max_chars = int(getattr(win, "chars", CLOUD_WINDOW.chars))

    out: list[tuple[int, int]] = []
    first = 0
    while first < n:
        start_t = rows[first].start
        chars = _row_line_chars(doc, first)
        last = first
        while last + 1 < n:
            next_row = rows[last + 1]
            next_chars = _row_line_chars(doc, last + 1)
            if next_row.end - start_t > max_sec or chars + next_chars > max_chars:
                break
            last += 1
            chars += next_chars

        # Snap window end to a turn boundary or >= 0.8s pause when more rows remain
        if last + 1 < n and last > first:
            already_clean = (
                rows[last + 1].is_turn_start
                or rows[last].pause_after_sec >= _WINDOW_BOUNDARY_PAUSE_SEC
            )
            if not already_clean:
                min_snap = first + max(1, int((last - first) * 0.55))
                snapped_turn: int | None = None
                snapped_pause: int | None = None
                for r in range(last, min_snap - 1, -1):
                    if rows[r + 1].is_turn_start:
                        snapped_turn = r
                        break
                    if snapped_pause is None and rows[r].pause_after_sec >= _WINDOW_BOUNDARY_PAUSE_SEC:
                        snapped_pause = r
                if snapped_turn is not None:
                    last = snapped_turn
                elif snapped_pause is not None:
                    last = snapped_pause

        out.append((first, last))
        if last + 1 >= n:
            break

        # Compute overlap restart and snap to nearest turn start or >= 0.8s pause
        back = last
        while back > first and rows[last].end - rows[back].start < overlap_sec:
            back -= 1
        back = max(first + 1, back)

        search_lo = max(first + 1, back - 12)
        search_hi = min(last, back + 12)
        best_turn: int | None = None
        best_turn_dist = 10**9
        best_pause: int | None = None
        best_pause_dist = 10**9
        for r in range(search_lo, search_hi + 1):
            dist = abs(r - back)
            if rows[r].is_turn_start and dist < best_turn_dist:
                best_turn = r
                best_turn_dist = dist
            elif r > 0 and rows[r - 1].pause_after_sec >= _WINDOW_BOUNDARY_PAUSE_SEC and dist < best_pause_dist:
                best_pause = r
                best_pause_dist = dist

        if best_turn is not None:
            back = best_turn
        elif best_pause is not None:
            back = best_pause

        first = max(back, first + 1)

    return out


def _has_following_substantive_turn(
    doc: DiscourseDocument,
    end_row: int,
    *,
    lookahead_sec: float = _FOLLOWING_ANSWER_LOOKAHEAD_SEC,
) -> bool:
    """Return True if a ``substantive_speech_turn`` starts shortly after ``end_row``."""
    if not doc.rows or not doc.turns:
        return False
    clamped_end = max(0, min(end_row, len(doc.rows) - 1))
    end_sec = doc.rows[clamped_end].end
    end_turn_id = doc.rows[clamped_end].turn_id

    for turn in doc.turns:
        if turn.turn_id <= end_turn_id:
            continue
        if turn.start - end_sec > lookahead_sec:
            break
        if turn.role == "substantive_speech_turn" and turn.duration >= 6.0:
            return True
        # Stop scanning if we run into another full preamble or intro
        if turn.role in ("preamble_question_turn", "intro_outro_monologue") and turn.start > end_sec + 5.0:
            break
    return False


def diagnose_candidate_topology(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
    *,
    arc_type: str = "",
    has_substantive_answer: bool = True,
) -> tuple[bool, str, bool, float, float]:
    """Inspect turn-role topology over ``[start_row, end_row]``.

    Returns ``(flagged, reason, needs_answer_shift, host_preamble_ratio, answer_after_question_sec)``.
    """
    n_rows = len(doc.rows)
    if n_rows == 0:
        return True, "empty_document", False, 0.0, 0.0

    lo = max(0, min(int(start_row), n_rows - 1))
    hi = max(lo, min(int(end_row), n_rows - 1))

    intro_dur = 0.0
    noise_dur = 0.0
    q_setup_dur = 0.0
    substantive_dur = 0.0
    total_dur = 0.0
    last_q_row: int | None = None

    for r_id in range(lo, hi + 1):
        row = doc.rows[r_id]
        dur = max(0.05, row.duration)
        total_dur += dur
        turn = doc.turn_for_row(r_id)
        role = turn.role if turn is not None else "substantive_speech_turn"

        if role == "intro_outro_monologue":
            intro_dur += dur
        elif role == "backchannel_or_noise":
            noise_dur += dur
        elif role in ("preamble_question_turn", "question_turn"):
            q_setup_dur += dur
            last_q_row = r_id
        else:
            substantive_dur += dur
            if is_question_clause(row.text):
                last_q_row = r_id

    total_dur = max(total_dur, 0.1)
    if last_q_row is None:
        answer_after_q_sec = substantive_dur
    else:
        answer_after_q_sec = 0.0
        for r_id in range(last_q_row + 1, hi + 1):
            turn = doc.turn_for_row(r_id)
            role = turn.role if turn is not None else "substantive_speech_turn"
            if role == "substantive_speech_turn":
                answer_after_q_sec += max(0.05, doc.rows[r_id].duration)

    host_preamble_ratio = round(min(1.0, (q_setup_dur + intro_dur) / total_dur), 4)
    answer_after_q_rounded = round(answer_after_q_sec, 3)

    # 0. Show-opening welcome intro span (welcome + guest bio <= 90s within first 180s)
    lead_text = " ".join(
        doc.rows[r].text for r in range(lo, min(hi, lo + 8) + 1) if doc.rows[r].text
    )
    span_sec = max(0.0, doc.rows[hi].end - doc.rows[lo].start)
    if (
        doc.rows[lo].start <= 180.0
        and span_sec <= 90.0
        and is_intro_outro_monologue(lead_text)
    ):
        return True, "intro_outro_only", False, host_preamble_ratio, answer_after_q_rounded

    # 1. Pure intro/outro or backchannel/noise -> outright reject
    if (intro_dur + noise_dur) / total_dur > _PREAMBLE_RATIO_THRESHOLD and substantive_dur < _MIN_SUBSTANTIVE_SEC:
        reason = "intro_outro_only" if intro_dur >= noise_dur else "backchannel_or_noise_only"
        return True, reason, False, host_preamble_ratio, answer_after_q_rounded

    # 2. Dominant host preamble / question turn without substantive answer
    q_ratio = q_setup_dur / total_dur
    is_preamble_dominant = (
        (host_preamble_ratio > _PREAMBLE_RATIO_THRESHOLD and substantive_dur < _MIN_SUBSTANTIVE_SEC)
        or (q_ratio > _PREAMBLE_RATIO_THRESHOLD and answer_after_q_sec < _MIN_ANSWER_AFTER_Q_SEC)
    )
    is_unanswered_qa = arc_type == "qa_exchange" and not has_substantive_answer

    if is_preamble_dominant or is_unanswered_qa:
        if _has_following_substantive_turn(doc, hi):
            return True, "preamble_needs_answer_shift", True, host_preamble_ratio, answer_after_q_rounded
        return True, "preamble_or_question_only", False, host_preamble_ratio, answer_after_q_rounded

    return False, "", False, host_preamble_ratio, answer_after_q_rounded


def is_host_preamble_or_intro_only(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
) -> tuple[bool, str]:
    """Level-1 deterministic filter for host-preamble, intro/outro, or noise-only spans.

    Flags spans that are ``> 70%`` ``preamble_question_turn`` / ``question_turn`` /
    ``intro_outro_monologue`` / ``backchannel_or_noise`` with ``< 10s`` of
    ``substantive_speech_turn`` (or ``< 12s`` of answer after the trailing question).

    Returns ``(flagged, reason)`` where ``reason`` is one of:
    - ``""`` (not flagged)
    - ``"intro_outro_only"`` (outright reject)
    - ``"backchannel_or_noise_only"`` (outright reject)
    - ``"preamble_needs_answer_shift"`` (flag ``needs_answer_shift=True`` for Layer 3)
    - ``"preamble_or_question_only"`` (outright reject; no following answer)
    """
    flagged, reason, _shift, _ratio, _ans = diagnose_candidate_topology(doc, start_row, end_row)
    return flagged, reason


def _parse_row_index(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"-?\d+(?:\.0+)?", text):
            return int(float(text))
    return None


def _parse_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lower = value.strip().lower()
        if lower in ("true", "1", "yes"):
            return True
        if lower in ("false", "0", "no"):
            return False
    return default


def _window_is_cjk(doc: DiscourseDocument, first: int, last: int) -> bool:
    span = max(1, last - first + 1)
    cjk_rows = sum(1 for i in range(first, last + 1) if _CJK_RE.search(doc.rows[i].text))
    return cjk_rows * 4 >= span


def _window_count_hint(doc: DiscourseDocument, share: float) -> tuple[int, int]:
    lo, hi = doc.envelope.topics_hint
    return max(1, round(lo * share)), max(2, round(hi * share))


def _parse_window_candidates(
    raw: Any,
    first: int,
    last: int,
    doc: DiscourseDocument,
    *,
    window_index: int,
    platform_min_sec: float | None = None,
) -> list[NarrativeCandidate]:
    if isinstance(raw, str):
        from backend.pipeline.json_salvage import salvage_json_payload
        raw = salvage_json_payload(raw)

    items = (raw or {}).get("clips") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError("response has no clips list")

    min_allowed = max(5.0, doc.envelope.soft_min_sec * 0.5)
    max_allowed = max(doc.envelope.safety_max_sec * 1.25, (platform_min_sec or 0.0) * 1.5)

    parsed: list[NarrativeCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        start = _parse_row_index(
            item.get("start")
            if "start" in item
            else (item.get("start_row") if "start_row" in item else item.get("start_line"))
        )
        end = _parse_row_index(
            item.get("end")
            if "end" in item
            else (item.get("end_row") if "end_row" in item else item.get("end_line"))
        )
        title = re.sub(r"[*_`#]+", "", str(item.get("title") or "")).strip()
        thesis = str(item.get("thesis") or "").strip()
        if start is None or end is None:
            continue
        if not title:
            title = thesis[:20].strip()
        if not title:
            continue

        # Clamp slight window-edge drift (±2 rows)
        if first - 2 <= start < first:
            start = first
        if last < end <= last + 2:
            end = last
        if not first <= start <= end <= last:
            continue

        span_dur = max(0.0, doc.rows[end].end - doc.rows[start].start)
        if span_dur < min_allowed or span_dur > max_allowed:
            continue

        raw_arc = str(item.get("arc_type") or "").strip().lower()
        arc_type: ArcType = raw_arc if raw_arc in _VALID_ARC_TYPES else "standalone_thesis"  # type: ignore[assignment]

        raw_score = item.get("standalone_score") if "standalone_score" in item else item.get("score")
        try:
            score = max(0.0, min(1.0, float(raw_score)))
        except (TypeError, ValueError):
            score = 0.65

        has_answer = _parse_bool(item.get("has_substantive_answer"), default=True)
        start_quote = str(item.get("start_quote") or "").strip()[:160]
        end_quote = str(item.get("end_quote") or "").strip()[:160]
        payoff_quote = str(item.get("payoff_quote") or "").strip()[:200]
        reason = str(item.get("reason") or "").strip()[:160]

        parsed.append(
            NarrativeCandidate(
                start_row=start,
                end_row=end,
                start_quote=start_quote,
                end_quote=end_quote,
                arc_type=arc_type,
                thesis=thesis[:200],
                payoff_quote=payoff_quote,
                standalone_score=round(score, 4),
                has_substantive_answer=has_answer,
                title=title[:60],
                reason=reason,
                window_index=window_index,
                is_long_only=bool(
                    platform_min_sec
                    and span_dur >= platform_min_sec
                    and span_dur > doc.envelope.sweet_spot_sec[1]
                ),
            )
        )

    if items and not parsed:
        raise ValueError("no valid clips in response")
    if (
        parsed
        and _window_is_cjk(doc, first, last)
        and sum(bool(_CJK_RE.search(c.title)) for c in parsed) < len(parsed) / 2
    ):
        raise ValueError("title 与 reason 必须用中文写")
    return parsed


def dedupe_aligned_candidates(
    candidates: list[AlignedCandidate],
    *,
    overlap_ratio: float = _DUPLICATE_OVERLAP_RATIO,
) -> list[AlignedCandidate]:
    """Deduplicate overlapping candidates across adjacent windows, keeping the strongest."""
    kept: list[AlignedCandidate] = []
    ranked = sorted(
        candidates,
        key=lambda a: (
            a.candidate.standalone_score,
            a.start_quote_coverage + a.end_quote_coverage,
            1 if a.payoff_covered else 0,
            -a.aligned_start_row,
        ),
        reverse=True,
    )
    for item in ranked:
        s, e = item.start_sec, item.end_sec
        dur = max(0.01, e - s)
        duplicate = False
        for other in kept:
            os_, oe = other.start_sec, other.end_sec
            shared = min(e, oe) - max(s, os_)
            if shared > overlap_ratio * min(dur, max(0.01, oe - os_)):
                duplicate = True
                break
        if not duplicate:
            kept.append(item)
    return sorted(kept, key=lambda a: (a.aligned_start_row, a.aligned_end_row))


def _choose_split_point(doc: DiscourseDocument, first: int, last: int) -> int:
    mid = (first + last) // 2
    lo = first + 2
    hi = last - 2
    if lo > hi:
        return mid
    best_turn: int | None = None
    best_turn_dist = 10**9
    best_pause: int | None = None
    best_pause_dist = 10**9
    for r in range(lo, hi + 1):
        dist = abs(r - mid)
        if doc.rows[r + 1].is_turn_start and dist < best_turn_dist:
            best_turn = r
            best_turn_dist = dist
        elif doc.rows[r].pause_after_sec >= _WINDOW_BOUNDARY_PAUSE_SEC and dist < best_pause_dist:
            best_pause = r
            best_pause_dist = dist
    if best_turn is not None:
        return best_turn
    if best_pause is not None:
        return best_pause
    return mid


def _wait_before_retry(seconds: float, stopped: threading.Event) -> None:
    deadline = time.monotonic() + seconds
    while True:
        clip_finder.checkpoint()
        remaining = deadline - time.monotonic()
        if remaining <= 0 or stopped.wait(min(0.2, remaining)):
            return


def _error_blob(error: BaseException) -> str:
    from backend.core.upstream_errors import http_error_parts

    _st, body = http_error_parts(error)
    return f"{error} {body}".lower()


def _is_context_too_long(error: BaseException, status: int | None) -> bool:
    if status == 413:
        return True
    if status in (400, None):
        blob = _error_blob(error)
        return any(tok in blob for tok in _CONTEXT_TOKENS)
    return False


def _is_content_filtered(error: BaseException, status: int | None) -> bool:
    if status in (400, 200, None):
        blob = _error_blob(error)
        return any(tok in blob for tok in _MODERATION_TOKENS)
    return False


def discover_narrative_candidates(
    doc: DiscourseDocument,
    call: Callable[[str, dict[str, Any]], Any],
    *,
    metadata_dir: Path | None = None,
    window: Any = None,
    platform_min_sec: float | None = None,
    platform_min_label: str = "",
    exclude_ranges: list[tuple[float, float]] | tuple[tuple[float, float], ...] | None = None,
    angle_hint: str = "",
) -> tuple[list[AlignedCandidate], dict[str, Any]]:
    """Run Layer 2 narrative discovery across turn-aware windows and return aligned candidates.

    Handles parallel window execution via ``map_chunks``, recursive splitting on
    timeout / context-length / output-truncation errors, cancellation via
    ``checkpoint()``, quote-to-row alignment, Level-1 preamble/intro filtering,
    and cross-window deduplication.

    Raises ``ClipFinderError`` only when zero valid candidates are discovered.
    """
    from backend.pipeline.concurrency import map_chunks
    from backend.pipeline import shard_cache
    call, cache_route = shard_cache.pin_call_route(call)

    if not doc.rows:
        raise ClipFinderError("字幕为空")

    t0 = time.monotonic()
    total = max(doc.total_sec, doc.rows[-1].end - doc.rows[0].start, 1.0)
    adapt_clip_job_for_duration(total)

    win = window or clip_finder.window_size()
    win_kind = str(getattr(win, "kind", "cloud"))
    win_chars = int(getattr(win, "chars", CLOUD_WINDOW.chars))
    is_local_win = win_kind == "local"
    search_radius = 22 if is_local_win else 10
    # Local models (Ollama / LM Studio) perform significantly better on compact prompts.
    prefer_compact_first = is_local_win

    spans = turn_aware_windows(doc, win)
    # Cap local-model windows evenly across long videos to prevent 40-80 tiny window storms.
    max_local_windows = 12
    if is_local_win and len(spans) > max_local_windows:
        step = (len(spans) - 1) / float(max_local_windows - 1)
        sampled_indices = sorted({int(round(i * step)) for i in range(max_local_windows)})
        spans = [spans[idx] for idx in sampled_indices]
    span_index = {span: index for index, span in enumerate(spans)}
    multi_window = len(spans) > 1

    stopped = threading.Event()
    failures: list[Exception] = []
    transient_failures: list[Exception] = []
    lock = threading.Lock()
    llm_calls = 0
    local_retry_count = 0
    max_local_total_retries = 6

    max_format_attempts = 1 if is_local_win else 2
    max_transport_retries = 1 if is_local_win else 3
    max_split_depth = 1 if is_local_win else 2
    max_context_split_depth = 2 if is_local_win else 4

    def _consume_local_retry_budget() -> bool:
        nonlocal local_retry_count
        if not is_local_win:
            return True
        with lock:
            if local_retry_count >= max_local_total_retries:
                return False
            local_retry_count += 1
            return True

    def _split_and_run(first: int, last: int, win_idx: int, depth: int) -> list[NarrativeCandidate] | None:
        mid = _choose_split_point(doc, first, last)
        if mid <= first or mid >= last:
            return None
        logger.info(
            "Editorial v2 splitting window %s-%s at %s (depth %d)",
            first,
            last,
            mid,
            depth + 1,
        )
        left = run_window((first, mid), win_idx, depth + 1)
        right = run_window((mid + 1, last), win_idx, depth + 1)
        combined = [*(left or ()), *(right or ())]
        return combined or None

    def run_window(span: tuple[int, int], win_idx: int, depth: int = 0) -> list[NarrativeCandidate] | None:
        nonlocal llm_calls
        first, last = span
        share = min(1.0, max(0.05, (doc.rows[last].end - doc.rows[first].start) / total))
        count_lo, count_hi = _window_count_hint(doc, share)

        full_prompt = build_discovery_prompt(
            doc.genre,
            doc.envelope,
            count_lo=count_lo,
            count_hi=count_hi,
            platform_min_sec=platform_min_sec,
            platform_min_label=platform_min_label,
            exclude_ranges=exclude_ranges,
            angle_hint=angle_hint,
        )
        compact_prompt = build_compact_discovery_prompt(
            doc.genre,
            doc.envelope,
            count_lo=count_lo,
            count_hi=count_hi,
            platform_min_sec=platform_min_sec,
            platform_min_label=platform_min_label,
            exclude_ranges=exclude_ranges,
            angle_hint=angle_hint,
        )
        active_prompt = compact_prompt if prefer_compact_first else full_prompt
        payload: dict[str, Any] = {"rows": format_discourse_rows(doc, first, last + 1)}
        cache_generation = shard_cache.generation(metadata_dir) if metadata_dir is not None else None
        window_key = {
            'index': win_idx,
            'span_index': span_index.get(span, -1),
            'first_row': first,
            'last_row': last,
            'content_hash': shard_cache.digest([
                dataclasses.asdict(row) for row in doc.rows[first:last + 1]
            ]),
        }
        if exclude_ranges:
            window_key['exclude_ranges'] = [
                (round(float(s), 2), round(float(e), 2)) for s, e in exclude_ranges
            ]
        if angle_hint:
            window_key['angle_hint'] = str(angle_hint).strip()
        logical_key = shard_cache.make_key(
            engine='editorial_v2_discovery',
            engine_version=1,
            source=[dataclasses.asdict(row) for row in doc.rows],
            prompt=active_prompt,
            payload=payload,
            window=window_key,
            route=cache_route,
            generation=cache_generation,
        )

        def cached_validate(value):
            if not isinstance(value, list):
                raise ValueError('cached narrative result is not a list')
            required = {field.name for field in dataclasses.fields(NarrativeCandidate)}
            out: list[NarrativeCandidate] = []
            for item in value:
                if not isinstance(item, dict) or set(item) != required:
                    raise ValueError('cached narrative item is not an object')
                if (
                    type(item['start_row']) is not int
                    or type(item['end_row']) is not int
                    or type(item['window_index']) is not int
                    or type(item['has_substantive_answer']) is not bool
                    or type(item['is_long_only']) is not bool
                    or item['arc_type'] not in _VALID_ARC_TYPES
                    or not all(
                        isinstance(item[name], str)
                        for name in (
                            'start_quote', 'end_quote', 'thesis', 'payoff_quote',
                            'title', 'reason',
                        )
                    )
                    or isinstance(item['standalone_score'], bool)
                    or not isinstance(item['standalone_score'], (int, float))
                    or not math.isfinite(float(item['standalone_score']))
                ):
                    raise ValueError('cached narrative fields are invalid')
                candidate = NarrativeCandidate(**item)
                if (
                    candidate.window_index != win_idx
                    or candidate.start_row < first
                    or candidate.end_row > last
                    or candidate.start_row > candidate.end_row
                ):
                    raise ValueError('cached narrative window mismatch')
                out.append(candidate)
            return out

        if metadata_dir is not None:
            cached_result = shard_cache.load(
                metadata_dir,
                logical_key,
                validate=cached_validate,
            )
            if cached_result is not None:
                touch_clip_job_progress()
                return cached_result

        format_attempts = 0
        transport_retries = 0
        while True:
            if stopped.is_set():
                raise failures[0]
            clip_finder.checkpoint()
            try:
                from backend.core import llm_usage
                from backend.core.llm_degrade import fail_fast_on_timeout

                llm_usage.set_last_finish_reason(None)
                with lock:
                    llm_calls += 1
                with fail_fast_on_timeout(depth < max_split_depth and last - first >= 4):
                    raw = call(active_prompt, payload)
                try:
                    parsed = _parse_window_candidates(
                        raw,
                        first,
                        last,
                        doc,
                        window_index=win_idx,
                        platform_min_sec=platform_min_sec,
                    )
                    if metadata_dir is not None:
                        cached_validate([dataclasses.asdict(item) for item in parsed])
                        shard_cache.store(
                            metadata_dir,
                            logical_key,
                            [dataclasses.asdict(item) for item in parsed],
                        )
                    touch_clip_job_progress()
                    return parsed
                except ValueError as error:
                    raise ModelResponseInvalid(str(error)) from error
            except ModelResponseInvalid:
                from backend.core import llm_usage

                if (
                    llm_usage.last_finish_reason() in _TRUNCATED_REASONS
                    and depth < max_split_depth
                    and last - first >= 4
                    and _consume_local_retry_budget()
                ):
                    return _split_and_run(first, last, win_idx, depth)
                format_attempts += 1
                logger.warning(
                    "Editorial v2 window %s-%s returned invalid output (attempt %d)",
                    first,
                    last,
                    format_attempts,
                )
                if format_attempts >= max_format_attempts or not _consume_local_retry_budget():
                    return None
                active_prompt = compact_prompt
                payload = {
                    **payload,
                    "previous_error": "上一次输出格式不合格。请严格按 JSON 字段、行号区间与中文标题要求重新返回。",
                }
            except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted):
                raise
            except Exception as error:
                promote_if_budget_spent(error)
                info, status, retry_after = classify_for_retry(error)
                if _is_context_too_long(error, status):
                    if depth < max_context_split_depth and last - first >= 4 and _consume_local_retry_budget():
                        return _split_and_run(first, last, win_idx, depth)
                    if multi_window or depth > 0 or is_local_win:
                        logger.warning(
                            "Editorial v2 window %s-%s exceeded context length after split budget exhausted; dropping window",
                            first,
                            last,
                        )
                        with lock:
                            transient_failures.append(error)
                        return None
                    raise
                if (
                    info.error_type.value == "timeout"
                    and depth < max_split_depth
                    and last - first >= 4
                    and _consume_local_retry_budget()
                ):
                    logger.warning(
                        "Editorial v2 window %s-%s timed out; splitting on turn boundary",
                        first,
                        last,
                    )
                    return _split_and_run(first, last, win_idx, depth)
                if _is_content_filtered(error, status) and (multi_window or depth > 0):
                    logger.warning(
                        "Editorial v2 window %s-%s blocked by content moderation; skipping window",
                        first,
                        last,
                    )
                    return None
                if not info.retryable:
                    raise
                if transport_retries >= max_transport_retries or not _consume_local_retry_budget():
                    if multi_window or depth > 0 or is_local_win:
                        logger.warning(
                            "Editorial v2 window %s-%s exhausted transient retries; dropping window",
                            first,
                            last,
                        )
                        with lock:
                            transient_failures.append(error)
                        return None
                    raise
                delay = clip_finder.backoff_seconds(retry_after, transport_retries)
                transport_retries += 1
                _wait_before_retry(clip_job_read_timeout(delay), stopped)

    def one(indexed_span: tuple[int, tuple[int, int]]) -> list[NarrativeCandidate] | None:
        win_idx, span = indexed_span
        try:
            return run_window(span, win_idx)
        except Exception as error:
            with lock:
                if not failures:
                    failures.append(error)
                stopped.set()
            raise

    results = map_chunks(one, list(enumerate(spans)), stop_on_error=True)
    failed_windows = sum(1 for r in results if r is None)

    if all(r is None for r in results):
        if transient_failures:
            raise transient_failures[0]
        raise ClipFinderError("模型没有返回可用的片段")

    raw_candidates = [cand for res in results if res for cand in res]
    min_aligned_dur = max(5.0, doc.envelope.soft_min_sec * 0.5)

    aligned_list: list[AlignedCandidate] = []
    rejected_preamble_count = 0
    flagged_answer_shift_count = 0

    for cand in raw_candidates:
        aligned = align_candidate(doc, cand, search_radius=search_radius)
        flagged, reason, needs_shift, preamble_ratio, ans_after_q = diagnose_candidate_topology(
            doc,
            aligned.aligned_start_row,
            aligned.aligned_end_row,
            arc_type=cand.arc_type,
            has_substantive_answer=cand.has_substantive_answer,
        )

        if flagged and not needs_shift:
            rejected_preamble_count += 1
            logger.debug(
                "Editorial v2 Level-1 rejected candidate rows %d-%d (%s)",
                aligned.aligned_start_row,
                aligned.aligned_end_row,
                reason,
            )
            continue

        if aligned.duration < min_aligned_dur and not needs_shift:
            continue

        ops = list(aligned.alignment_ops)
        if needs_shift:
            flagged_answer_shift_count += 1
            ops.append("flagged_needs_answer_shift")

        aligned_with_diag = dataclasses.replace(
            aligned,
            needs_answer_shift=needs_shift,
            host_preamble_ratio=preamble_ratio,
            answer_after_question_sec=ans_after_q,
            alignment_ops=tuple(ops),
        )
        aligned_list.append(aligned_with_diag)

    deduped = dedupe_aligned_candidates(aligned_list)
    elapsed = round(time.monotonic() - t0, 4)

    if not deduped:
        raise ClipFinderError("未发现有效叙事片段")

    report: dict[str, Any] = {
        "genre": doc.genre,
        "envelope": doc.envelope.to_dict(),
        "window_count": len(spans),
        "window_kind": win_kind,
        "failed_windows": failed_windows,
        "llm_calls": llm_calls,
        "raw_candidate_count": len(raw_candidates),
        "aligned_candidate_count": len(aligned_list),
        "rejected_preamble_count": rejected_preamble_count,
        "flagged_answer_shift_count": flagged_answer_shift_count,
        "deduped_count": len(deduped),
        "discovery_elapsed_sec": elapsed,
    }
    return deduped, report


__all__ = [
    "dedupe_aligned_candidates",
    "diagnose_candidate_topology",
    "discover_narrative_candidates",
    "is_host_preamble_or_intro_only",
    "turn_aware_windows",
]

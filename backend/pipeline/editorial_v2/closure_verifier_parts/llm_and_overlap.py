"""Batched LLM verification, global non-overlap solver, and verify_and_close_candidates entrypoint."""
from __future__ import annotations

import bisect
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import asdict, fields, replace
from pathlib import Path
from typing import Any

from ..contracts import (
    AlignedCandidate,
    DiscourseDocument,
    EditorialClip,
    VerificationVerdict,
    VerifierAction,
)
from ..discourse_index import format_discourse_rows


def _cv():
    from .. import closure_verifier as m
    return m


def _context_row_bounds(
    doc: DiscourseDocument,
    start_sec: float,
    end_sec: float,
) -> tuple[int, int]:
    """Return ``(ctx_start_row, ctx_end_row)`` covering ``[-30s, +45s]`` around the span."""
    cv = _cv()
    if not doc.rows:
        return 0, 0
    row_starts = [r.start for r in doc.rows]
    lo_sec = max(0.0, start_sec - cv._CTX_BEFORE_SEC)
    hi_sec = min(doc.total_sec, end_sec + cv._CTX_AFTER_SEC)
    lo_idx = max(0, bisect.bisect_left(row_starts, lo_sec) - 1)
    hi_idx = min(len(doc.rows), bisect.bisect_right(row_starts, hi_sec) + 1)
    return lo_idx, hi_idx


def _parse_llm_verdicts(raw: Any) -> list[dict[str, Any]]:
    cv = _cv()
    if isinstance(raw, dict):
        verdicts = raw.get("verdicts")
        return verdicts if isinstance(verdicts, list) else []
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if not isinstance(raw, str):
        return []
    text = raw.strip()
    m = cv._JSON_FENCE_RE.search(text)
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
    cv = _cv()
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
        if cv._payoff_is_present(doc, base.payoff_quote, base.start_row, base.end_row):
            if not cv._payoff_is_present(doc, base.payoff_quote, new_start, new_end):
                return base

    # Preamble-only guard: LLM cannot move the span into a host-only preamble or intro
    topo = cv._analyze_span_topology(doc, new_start, new_end)
    if topo["preamble_ratio"] > cv._PREAMBLE_RATIO_TRIGGER and topo["substantive_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC:
        return base
    if topo["intro_noise_ratio"] > 0.65 and topo["substantive_sec"] < cv._MIN_SUBSTANTIVE_ANSWER_SEC:
        return base

    # Re-run deterministic trailing leak guard on the LLM's end_row
    end_off = base.end_char_offset if new_end == base.end_row else None
    guarded_end, guarded_off, rb_ops = cv.rollback_trailing_leak(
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
    cv = _cv()
    updated = [verdict for _, verdict in items]
    batches_run = 0
    cache_route = None
    if metadata_dir is not None:
        from backend.pipeline import shard_cache

        cache_route = shard_cache.route_identity()

    for batch_start in range(0, len(items), cv._VERIFY_BATCH_SIZE):
        batch = items[batch_start : batch_start + cv._VERIFY_BATCH_SIZE]
        batch_payload_items: list[dict[str, Any]] = []
        for offset, (aligned, verdict) in enumerate(batch):
            ctx_lo, ctx_hi = cv._context_row_bounds(doc, verdict.start_sec, verdict.end_sec)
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
                prompt=cv.CLOSURE_VERIFY_PROMPT,
                payload=payload,
                window={
                    'batch_index': batch_start // cv._VERIFY_BATCH_SIZE,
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
            raw = call(cv.CLOSURE_VERIFY_PROMPT, payload)
            batches_run += 1
        except Exception as exc:  # noqa: BLE001
            # Re-raise job-control / cancellation exceptions if present
            exc_name = type(exc).__name__
            if exc_name in ("JobDurationExceeded", "JobStopped", "ProjectDeleted", "ServiceRestarted"):
                raise
            cv.logger.warning("editorial_v2 closure verifier batch %d failed (%s); keeping deterministic verdicts", batches_run, exc)
            continue

        parsed_list = cv._parse_llm_verdicts(raw)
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
                updated[batch_start + offset] = cv._apply_llm_verdict(doc, base_verdict, by_cid[offset])
        if metadata_dir is not None and logical_key is not None:
            from backend.pipeline import shard_cache

            batch_result = [
                {**asdict(updated[batch_start + offset]), "ops": list(updated[batch_start + offset].ops)}
                for offset in range(len(batch))
            ]
            verdicts_from_cache(batch_result)
            shard_cache.store(metadata_dir, logical_key, batch_result)

    return updated, batches_run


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
    cv = _cv()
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
                pad = min(cv._TAIL_VALLEY_MAX_PAD_SEC, cv._TAIL_VALLEY_FRAC * v.duration)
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
            cand = max(limit_sec, v.end - cv._HEAD_VALLEY_LEAD_SEC)
            return round(cand, 3)
        if v.end - limit_sec > 6.0:
            break
        pos += 1
    return round(limit_sec, 3)


def resolve_non_overlapping_spans(
    doc: DiscourseDocument,
    clips: Sequence[EditorialClip],
    *,
    max_overlap_ratio: float | None = None,
) -> tuple[list[EditorialClip], dict[str, int]]:
    """Priority-ordered global non-overlap solver (ZERO cross-topic merging).

    Iterates verified clips descending by ``standalone_score``:
    - Drops duplicate highlights with ``overlap_ratio > max_overlap_ratio`` (0.35).
    - Shrinks minor edge overlaps (``<= 0.35``) to the nearest non-overlapping
      valley boundary if ``>= soft_min_sec`` and ``payoff_quote`` remains intact.
    - Guarantees strict ``clip[i].end_sec <= clip[i+1].start_sec``.
    """
    cv = _cv()
    if max_overlap_ratio is None:
        max_overlap_ratio = cv._DEFAULT_OVERLAP_DROP_RATIO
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
                new_end = cv._snap_boundary_outside(doc, acc.start_sec, direction="left")
                new_end = min(new_end, acc.start_sec)
                new_start = curr.start_sec
            elif curr.start_sec >= acc.start_sec and curr.end_sec > acc.end_sec:
                new_start = cv._snap_boundary_outside(doc, acc.end_sec, direction="right")
                new_start = max(new_start, acc.end_sec)
                new_end = curr.end_sec
            else:
                # One fully contains the other -> drop lower-priority clip
                valid = False
                break

            if new_end - new_start < doc.envelope.soft_min_sec:
                valid = False
                break

            new_s_row = cv._row_for_time(doc, new_start, side="start")
            new_e_row = cv._row_for_time(doc, new_end, side="end")
            if new_s_row > new_e_row:
                valid = False
                break

            if curr.payoff_quote and not cv._payoff_is_present(doc, curr.payoff_quote, new_s_row, new_e_row):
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
    cv = _cv()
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
        verdict = cv._verify_candidate_deterministic(doc, aligned)
        if verdict.action == "reject":
            rejected_count += 1
            continue
        surviving.append((aligned, verdict))

    llm_batches = 0
    if call is not None and surviving:
        updated_verdicts, llm_batches = cv._run_batched_llm_verification(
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
        snapped_s, snapped_e, snap_ops = cv.snap_to_voice_valleys(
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

    soft_threshold_fallback_used = False
    if not built_clips and ordered:
        # Soft-threshold Top-K fallback (v1.7.9 Native SR breakthrough):
        # When the LLM produced valid in-range candidates (retry_count=0) but strict
        # deterministic/LLM verifier or duration thresholds rejected all of them,
        # preserve the Top-K highest-scored valid native clips rather than discarding
        # the LLM's work and dropping into mechanical local_quick_cut.
        top_k = max(1, min(max_clips or 5, 5))
        valid_soft = [
            a for a in ordered
            if float(a.end_sec) > float(a.start_sec)
            and (float(a.end_sec) - float(a.start_sec)) >= 5.0
        ]
        if valid_soft:
            soft_threshold_fallback_used = True
            for idx, aligned in enumerate(valid_soft[:top_k], 1):
                cand = aligned.candidate
                built_clips.append(
                    EditorialClip(
                        clip_id=str(idx),
                        start_sec=float(aligned.start_sec),
                        end_sec=float(aligned.end_sec),
                        start_row=int(aligned.aligned_start_row),
                        end_row=int(aligned.aligned_end_row),
                        title=cand.title,
                        reason=cand.reason,
                        thesis=cand.thesis,
                        payoff_quote=cand.payoff_quote,
                        start_quote=cand.start_quote,
                        end_quote=cand.end_quote,
                        arc_type=cand.arc_type,
                        genre=doc.genre,
                        standalone_score=float(cand.standalone_score),
                        has_substantive_answer=True,
                        verifier_action="keep",
                        verified=True,
                        score_source="llm",
                        selected_by="soft_threshold_fallback",
                        chunk_index=cand.window_index,
                        original_start_sec=float(aligned.start_sec),
                        original_end_sec=float(aligned.end_sec),
                        ops=("soft_threshold_fallback",),
                        is_long_only=cand.is_long_only,
                    )
                )
            cv.logger.warning(
                "Editorial v2 soft-threshold fallback preserved %d/%d valid native LLM clips after strict verification emptied results",
                len(built_clips),
                len(ordered),
            )

    from ..hook_scorer import apply_hook_first_ranking, hook_priority_score

    # Hook-first scoring (first 2-3s opening strength) & Chinese natural headline polish
    built_clips = apply_hook_first_ranking(doc, built_clips)

    # Priority-ordered global non-overlap resolution
    non_overlapping, overlap_stats = cv.resolve_non_overlapping_spans(doc, built_clips)

    # Threshold selection with automatic buffer promotion (hook-first tie-breaking & priority)
    min_keep = min(2, len(non_overlapping))
    ranked = sorted(
        non_overlapping,
        key=lambda c: (-hook_priority_score(doc, c), float(c.start_sec)),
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
            key=lambda c: (-hook_priority_score(doc, c), float(c.start_sec)),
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
        "soft_threshold_fallback_used": soft_threshold_fallback_used,
        "all_verified_clips": non_overlapping,
    }
    return final_clips, report

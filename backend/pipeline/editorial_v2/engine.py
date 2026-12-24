"""Top-level orchestrator for AutoClip Editorial Clip Engine v2.

Wires Layer 1 (``discourse_index``), Layer 2 (``narrative_finder``, lazily
imported so Layer 3 and ``engine.py`` can be tested independently), and
Layer 3 (``closure_verifier``), serializing verified ``EditorialClip`` objects
into 100% backward-compatible ``step3_all_scored.json`` / ``step4_titles.json``
payloads with nested ``editorial_v2`` metadata.
"""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend.pipeline.clip_finder import ClipFinderError
from backend.pipeline.quality import profile_for, save_profile, save_report

from .closure_verifier import verify_and_close_candidates
from .contracts import AlignedCandidate, DiscourseDocument, EditorialRunReport
from .discourse_index import build_discourse_document

logger = logging.getLogger(__name__)


def _overlap_ratio(a: tuple[float, float], b: tuple[float, float]) -> float:
    shared = min(a[1], b[1]) - max(a[0], b[0])
    shorter = min(a[1] - a[0], b[1] - b[0])
    return (shared / shorter) if (shared > 0 and shorter > 0) else 0.0


def _discover_candidates(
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
    """Lazily invoke Layer 2 ``discover_narrative_candidates``."""
    from .narrative_finder import discover_narrative_candidates

    return discover_narrative_candidates(
        doc,
        call,
        metadata_dir=metadata_dir,
        window=window,
        platform_min_sec=platform_min_sec,
        platform_min_label=platform_min_label,
        exclude_ranges=exclude_ranges,
        angle_hint=angle_hint,
    )


def find_editorial_clips(
    srt_entries: list[dict[str, Any]],
    call: Callable[[str, dict[str, Any]], Any],
    *,
    threshold: float = 0.7,
    video_path: str | Path | None = None,
    metadata_dir: Path | None = None,
    window: Any = None,
    platform_min_sec: float | None = None,
    platform_min_label: str = "",
    verify_call: Callable[[str, dict[str, Any]], Any] | None = None,
    exclude_ranges: list[tuple[float, float]] | tuple[tuple[float, float], ...] | None = None,
    angle_hint: str = "",
) -> list[dict[str, Any]]:
    """Run the full 3-layer Editorial Clip Engine v2 pipeline.

    Returns a list of 100% backward-compatible ``step4_titles.json`` clip dicts,
    each carrying a nested ``"editorial_v2"`` diagnostic object with
    ``"verified": True``.
    """
    t0 = time.monotonic()
    doc = build_discourse_document(srt_entries, video_path=video_path)
    index_elapsed = round(time.monotonic() - t0, 3)

    if not doc.rows:
        raise ClipFinderError("没有可用字幕行")

    t1 = time.monotonic()
    clean_excludes = [
        (float(s), float(e))
        for s, e in (exclude_ranges or ())
        if float(e) > float(s) >= 0.0
    ]
    discover_kwargs: dict[str, Any] = {
        "metadata_dir": metadata_dir,
        "window": window,
        "platform_min_sec": platform_min_sec,
        "platform_min_label": platform_min_label,
    }
    if clean_excludes:
        discover_kwargs["exclude_ranges"] = clean_excludes
    if angle_hint:
        discover_kwargs["angle_hint"] = angle_hint
    aligned_candidates, discovery_report = _discover_candidates(
        doc,
        call,
        **discover_kwargs,
    )
    if clean_excludes and aligned_candidates:
        fresh_candidates = [
            cand
            for cand in aligned_candidates
            if all(_overlap_ratio((cand.start_sec, cand.end_sec), ex) <= 0.45 for ex in clean_excludes)
        ]
        if fresh_candidates:
            aligned_candidates = fresh_candidates
    discovery_elapsed = round(time.monotonic() - t1, 3)

    profile = profile_for(doc.total_sec)
    max_clips = max(profile.max_clips, doc.envelope.topics_hint[1])

    t2 = time.monotonic()
    verified_clips, verify_report = verify_and_close_candidates(
        doc,
        aligned_candidates,
        call=verify_call,
        max_clips=max_clips,
        threshold=threshold,
        metadata_dir=metadata_dir,
    )
    verification_elapsed = round(time.monotonic() - t2, 3)

    if clean_excludes and verified_clips:
        post_filtered = [
            clip
            for clip in verified_clips
            if all(
                _overlap_ratio(
                    (float(getattr(clip, "start_sec", 0.0)), float(getattr(clip, "end_sec", 0.0))),
                    ex,
                )
                <= 0.45
                for ex in clean_excludes
            )
        ]
        if post_filtered:
            verified_clips = post_filtered

    all_verified = verify_report.get("all_verified_clips") or verified_clips
    step3_dicts = [clip.to_legacy_dict() for clip in all_verified]
    step4_dicts = [clip.to_legacy_dict() for clip in verified_clips]

    # Build JSON-safe verification summary (omit dataclass list)
    verify_summary = {k: v for k, v in verify_report.items() if k != "all_verified_clips"}

    disc_report = discovery_report if isinstance(discovery_report, dict) else {}
    run_report = EditorialRunReport(
        genre=doc.genre,
        language=doc.language,
        total_sec=doc.total_sec,
        row_count=len(doc.rows),
        turn_count=len(doc.turns),
        valley_count=len(doc.valleys),
        has_bgm_bed=doc.has_bgm_bed,
        bgm_bed_ratio=doc.bgm_bed_ratio,
        window_count=int(disc_report.get("windows", 0) or 0),
        raw_candidate_count=int(disc_report.get("raw_candidates", len(aligned_candidates)) or 0),
        aligned_candidate_count=len(aligned_candidates),
        rejected_preamble_count=int(disc_report.get("rejected_preamble_count", 0) or 0),
        shifted_to_answer_count=int(verify_summary.get("shifted_to_answer", 0) or 0),
        rolled_back_count=int(verify_summary.get("rolled_back", 0) or 0),
        rejected_verifier_count=int(verify_summary.get("rejected", 0) or 0),
        final_clip_count=len(step4_dicts),
        index_elapsed_sec=index_elapsed,
        discovery_elapsed_sec=discovery_elapsed,
        verification_elapsed_sec=verification_elapsed,
        llm_calls=int(disc_report.get("llm_calls", 0) or 0) + int(verify_summary.get("llm_batches", 0) or 0),
        fallback_used=bool(disc_report.get("fallback_used", False)),
    )

    if metadata_dir is not None:
        meta_path = Path(metadata_dir)
        meta_path.mkdir(parents=True, exist_ok=True)
        save_profile(profile, meta_path)
        save_report(
            {
                "editorial_v2": {
                    "version": 2,
                    "genre": doc.genre,
                    "envelope": doc.envelope.to_dict(),
                    "run_report": run_report.to_dict(),
                    "discovery": disc_report,
                    "verification": verify_summary,
                }
            },
            meta_path,
        )
        for filename, payload in (
            ("step3_all_scored.json", step3_dicts),
            ("step4_titles.json", step4_dicts),
        ):
            (meta_path / filename).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    if not step4_dicts:
        raise ClipFinderError("没有片段通过校验与筛选")

    logger.info(
        "Editorial v2: genre=%s, aligned=%d, shifted=%d, rolled_back=%d, rejected=%d, final=%d",
        doc.genre,
        len(aligned_candidates),
        run_report.shifted_to_answer_count,
        run_report.rolled_back_count,
        run_report.rejected_verifier_count,
        len(step4_dicts),
    )
    return step4_dicts


__all__ = ["find_editorial_clips"]

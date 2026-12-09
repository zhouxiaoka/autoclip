"""Three-Loop Self-Iteration Engine (Inner Patch Compiler, Middle Memory/Immunizer, Outer Raw Benchmark)."""
from __future__ import annotations

from backend.services.studio.automotion.evolution.exemplar_bank import (
    MIN_EXEMPLAR_SCORE,
    ExemplarBank,
    anonymize_design_rationale,
    infer_domain_from_text,
    resolve_memory_db_path,
)
from backend.services.studio.automotion.evolution.patch_compiler import (
    MAX_REPAIR_ROUNDS,
    MIN_DIMENSION_SCORE_PASS,
    MIN_TOTAL_SCORE_PASS,
    RUBRIC_WEIGHTS,
    apply_deterministic_html_patch,
    compile_diagnostic_patch,
    compute_weighted_rubric_score,
    is_gate_approved,
    should_clean_drop,
)
from backend.services.studio.automotion.evolution.raw_benchmark import (
    audit_chopped_native_subtitles,
    audit_face_framing_integrity,
    audit_narrative_closure,
    audit_srt_captions,
    audit_timeline_bundle,
    audit_wide_graphic_zones,
    check_head_tail_waveform,
    render_12frame_timeline_sheet,
)
from backend.services.studio.automotion.evolution.rule_immunizer import (
    PROMOTION_STRIKE_THRESHOLD,
    RuleImmunizer,
    compute_compact_patch_diff,
    normalize_pattern_signature,
)

__all__ = [
    "MAX_REPAIR_ROUNDS",
    "MIN_DIMENSION_SCORE_PASS",
    "MIN_EXEMPLAR_SCORE",
    "MIN_TOTAL_SCORE_PASS",
    "PROMOTION_STRIKE_THRESHOLD",
    "RUBRIC_WEIGHTS",
    "ExemplarBank",
    "RuleImmunizer",
    "anonymize_design_rationale",
    "apply_deterministic_html_patch",
    "audit_chopped_native_subtitles",
    "audit_face_framing_integrity",
    "audit_narrative_closure",
    "audit_srt_captions",
    "audit_timeline_bundle",
    "audit_wide_graphic_zones",
    "check_head_tail_waveform",
    "compile_diagnostic_patch",
    "compute_compact_patch_diff",
    "compute_weighted_rubric_score",
    "infer_domain_from_text",
    "is_gate_approved",
    "normalize_pattern_signature",
    "render_12frame_timeline_sheet",
    "resolve_memory_db_path",
    "should_clean_drop",
]

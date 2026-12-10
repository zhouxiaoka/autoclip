"""Unit tests for AutoMotion v10.3 Semantic B-Roll Director (3 Iron Rules)."""
from __future__ import annotations

from pathlib import Path

import backend.services.studio.automotion.v10.blocks  # noqa: F401
from backend.services.studio.automotion.v10 import (
    AsrCue,
    AutoMotionOrchestrator,
    BlockSpec,
    ProfileRegistry,
    TimelineSignals,
    build_grounded_data_motion_spec,
    extract_spoken_metrics,
    has_banned_abstract_cliche,
    infer_lighting_profile,
    propose_semantic_broll,
)


def test_iron_rule_1_spoken_metrics_and_banned_abstract_cliche_filter() -> None:
    cues = [
        AsrCue(start=0.5, end=4.0, text="If you want a $1M business at $40/mo, you need 2,000 customers."),
        AsrCue(start=4.5, end=8.5, text="If your monthly churn rate is 10%, you lose 200 customers every month."),
    ]
    metrics = extract_spoken_metrics(cues)
    displays = [m.display_value for m in metrics]
    assert "$1M" in displays
    assert "$40/mo" in displays
    assert "2,000" in displays
    assert "10%" in displays

    # data_motion uses ONLY real spoken numbers (never fabricated 88%)
    spec = build_grounded_data_motion_spec(cues, start=10.0, end=14.0, title="Subscription Math")
    assert spec is not None
    assert spec.kind == "data_motion"
    assert spec.params["hero_display"] == "$1M"
    assert "metric_value" not in spec.params
    bar_labels = [b["label"] for b in spec.params["bars"]]
    bar_displays = [b["display"] for b in spec.params["bars"]]
    assert "$1M" in bar_labels
    assert "$1M" in bar_displays
    assert "88%" not in bar_labels
    assert "88%" not in bar_displays

    # No numbers spoken -> returns None ("宁缺毋滥")
    assert build_grounded_data_motion_spec([AsrCue(start=0.0, end=3.0, text="Just talking about feelings.")], start=1.0, end=4.0) is None

    # Banned abstract clichés rejected
    assert has_banned_abstract_cliche("Glowing obsidian monolith in darkroom") is True
    assert has_banned_abstract_cliche("暗房光门和悬浮方块") is True
    assert has_banned_abstract_cliche("Bright daylight wooden table with water pitcher and metal bucket") is False


def test_iron_rule_2_interview_profile_disables_generative_broll_by_default(tmp_path: Path) -> None:
    reg = ProfileRegistry()
    interview = reg.get("interview")
    explainer = reg.get("explainer")
    assert interview.allow_generative_broll is False
    assert interview.broll_max_share == 0.0
    assert explainer.allow_generative_broll is True

    # Semantic director refuses to propose B-Roll for interview
    lighting = infer_lighting_profile(mean_luma=90.0, warmth_bias=10.0)
    cue = AsrCue(start=5.0, end=9.0, text="Our churn rate is 10% every month.")
    assert propose_semantic_broll(cue, lighting, aspect="16:9", profile=interview) is None

    # Orchestrator hard-blocks dynamic_broll even if explicitly proposed for interview
    fake_broll = tmp_path / "broll.mp4"
    fake_broll.write_bytes(b"mp4")
    signals = TimelineSignals(duration_sec=30.0, width=1920, height=1080, fps=30.0, source_mean_luma=90.0)
    plan = AutoMotionOrchestrator().plan(
        interview,
        signals,
        [BlockSpec(kind="dynamic_broll", start=4.0, end=8.0, params={"broll_path": str(fake_broll)})],
        aspect="16:9",
    )
    assert plan.accepted_specs == []
    assert any(e["action"] == "skipped_profile_broll_disabled" for e in plan.guardrail_log)


def test_iron_rule_3_lighting_inheritance_and_visualizability_confidence_gate() -> None:
    explainer = ProfileRegistry().get("explainer")

    # Bright daylight whiteboard source -> bright natural daylight prompt + concrete churn metaphor
    bright = infer_lighting_profile(mean_luma=165.0, warmth_bias=2.0)
    assert bright.mood == "bright_daylight"
    churn_cue = AsrCue(start=6.0, end=10.0, text="If your churn rate is 10%, you lose 200 customers every month.")
    prop = propose_semantic_broll(churn_cue, bright, aspect="9:16", profile=explainer)
    assert prop is not None
    assert prop.concept_tag == "subscription_churn"
    assert prop.confidence >= 0.65
    assert "daylight" in prop.prompt.lower()
    assert "no black borders" in prop.prompt.lower()
    assert has_banned_abstract_cliche(prop.prompt) is False

    # Purely conversational / non-visualizable cue -> returns None ("宁缺毋滥")
    vague_cue = AsrCue(start=1.0, end=4.0, text="I think it really depends on how you feel about it.")
    assert propose_semantic_broll(vague_cue, bright, aspect="9:16", profile=explainer) is None


def test_coderabbit_edge_cases_signs_magnitudes_fractions_and_word_boundaries() -> None:
    explainer = ProfileRegistry().get("explainer")
    bright = infer_lighting_profile(mean_luma=160.0)

    # 1. Preserve negative signs
    signed = extract_spoken_metrics([AsrCue(start=0.0, end=3.0, text="Revenue was -10% and then +20%.")])
    assert [m.display_value for m in signed] == ["-10%", "+20%"]
    assert signed[0].numeric_value == -10.0
    assert signed[1].numeric_value == 20.0

    # 2. Normalize magnitude suffixes ($1M > $500k)
    mag_cues = [AsrCue(start=0.0, end=4.0, text="Comparing $1M versus $500k in ARR.")]
    mag_spec = build_grounded_data_motion_spec(mag_cues, start=1.0, end=5.0)
    assert mag_spec is not None
    assert mag_spec.params["bars"][0]["display"] == "$1M"
    assert mag_spec.params["bars"][1]["display"] == "$500k"
    assert mag_spec.params["bars"][0]["value"] > mag_spec.params["bars"][1]["value"]

    # 3. Preserve fractional metrics without clamping to 1.0
    frac_cues = [AsrCue(start=0.0, end=4.0, text="Conversion rose from 0.2% to 0.8%.")]
    frac_spec = build_grounded_data_motion_spec(frac_cues, start=1.0, end=5.0)
    assert frac_spec is not None
    assert frac_spec.params["bars"][0]["value"] == 0.2
    assert frac_spec.params["bars"][1]["value"] == 0.8

    # 4. "200 customers" must NOT match history_archive; should match recurring_revenue_math
    cust_cue = AsrCue(start=0.0, end=4.0, text="We lose 200 customers every month.")
    cust_prop = propose_semantic_broll(cust_cue, bright, aspect="9:16", profile=explainer)
    assert cust_prop is not None
    assert cust_prop.concept_tag == "recurring_revenue_math"

    # 5. Word-boundary English matching: "capacity" must NOT match "city"
    cap_cue = AsrCue(start=0.0, end=4.0, text="We need more capacity before next quarter.")
    assert propose_semantic_broll(cap_cue, bright, aspect="9:16", profile=explainer) is None

"""Synthetic exchange fixtures only. No user footage or model calls."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.services.studio.automotion.director import Exchange, prepare_beta
from backend.services.studio.composition_protocol import normalize_occupied_rects


@pytest.fixture
def example():
    return json.loads(
        (Path(__file__).parent / "fixtures/automotion/cutaway.json").read_text(
            encoding="utf-8"
        )
    )


def compile_example(example, refs=frozenset({"approved_streamlines"})):
    request = {k: example[k] for k in ("protocol", "context", "kit", "plan")}
    return prepare_beta(**request, approved_refs=refs)


def test_cutaway_without_matte_and_measured_occupancy(example):
    context = example["context"]
    context["fps_num"], context["fps_den"] = 30000, 1001
    context["capabilities"] = ["live", "cutaway"]
    assert context["matte_ref"] is None
    before = compile_example(example)
    assert [(a.mode, a.start, a.end) for a in before.plan.actions] == [
        ("live", 0, 30),
        ("cutaway", 30, 180),
        ("live", 180, 210),
    ]
    assert "receipt" not in before.model_dump()
    report = normalize_occupied_rects(
        [
            {
                "x": 192,
                "y": 810,
                "w": 384,
                "h": 108,
                "kind": "caption",
                "slot": "subtitle",
            }
        ],
        canvas_w=1920,
        canvas_h=1080,
        has_rendered_layers=True,
    )
    example["checks"][0]["occupied"] = report.to_dict()
    assert Exchange.model_validate(example).receipt.outcome == "applied"


def change(data, path, value):
    *parts, key = path.split(".")
    for part in parts:
        data = data[int(part) if part.isdigit() else part]
    data[key] = value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("context.shots.0.manual", True),
        ("context.shots.0.narrative_role", "demo"),
        ("context.shots.0.narrative_role", "reaction"),
        ("context.shots.0.protected_regions.0.kind", "nameplate_lower_third"),
        ("context.shots.0.protected_regions.0.kind", "slide_or_demo"),
        ("context.shots.0.protected_regions.0.source", "manual"),
        ("context.shots.0.protection_known", False),
        ("context.capabilities", ["live"]),
        ("context.stage", "packaged"),
        ("context.motion_allowed", False),
        ("kit.motion_policy", "self_contained"),
        ("plan.actions.1.mode", "shared"),
        ("plan.actions.1.mode", "overlay"),
    ],
)
def test_preserve_without_touching_original_plan(example, field, value):
    change(example, field, value)
    snapshot = json.dumps(example)
    result = compile_example(example)
    assert all(
        action.mode == "live" and action.asset is None for action in result.plan.actions
    )
    assert json.dumps(example) == snapshot
    example["receipt"]["outcome"] = "preserved"
    Exchange(**result.model_dump(), checks=[], receipt=example["receipt"])


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("protocol", "autoclip.motion/1.0", "literal_error"),
        ("context.revision", "r2", "stale_input"),
        ("kit.digest", "b" * 64, "stale_input"),
        ("kit.assets.0.ref", "../other", "string_pattern_mismatch"),
        ("context.locked_template", "classic", "manual_style"),
        ("plan.actions.1.params.rate", 1.5, "parameter_out_of_range"),
        ("plan.actions.1.params.rate", float("nan"), "finite_number"),
        ("plan.actions.1.start", 31, "gap_or_overlap"),
        ("plan.actions.1.start", 30.0, "int_type"),
        ("plan.actions.1.asset", "unknown", "asset_mismatch"),
        ("plan.actions.1.code", "no", "extra_forbidden"),
        ("plan.actions.1.cue", "q2", "missing_evidence"),
        ("context.cues.0.end", 30, "missing_evidence"),
        ("plan.receipt", {}, "extra_forbidden"),
    ],
)
def test_bad_plan(example, field, value, reason):
    change(example, field, value)
    with pytest.raises(ValueError, match=reason):
        compile_example(example)


def test_id_in_kit_does_not_imply_installed_renderer(example):
    with pytest.raises(ValueError, match="unregistered_asset"):
        compile_example(example, frozenset())


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("checks.0.occupied.status", "unsupported", "unknown_occupancy"),
        ("checks.0.occupied.status", "empty_unverified", "unknown_occupancy"),
        ("checks.0.occupied.rects", [], "unknown_occupancy"),
        ("checks.0.end", 179, "missing_checks"),
        ("checks.0.effect_bounds.0.y", 0.72, "collision"),
        ("checks.0.effect_bounds.0.x", 0.12, "collision"),
        ("receipt.caption_owner", "classic_burn", "false_success"),
        ("receipt.outcome", "preserved", "false_success"),
        ("receipt.outcome", "failed", "missing_output"),
    ],
)
def test_reject_false_success(example, field, value, reason):
    change(example, field, value)
    with pytest.raises(ValidationError, match=reason):
        Exchange.model_validate(example)

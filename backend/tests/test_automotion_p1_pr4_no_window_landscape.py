"""Regression tests for AutoMotion Phase 1 PR 4 (no_window governance + landscape unlock + Phase 2 Mode 2 contract)."""

from __future__ import annotations

import hashlib

import pytest
from pydantic import ValidationError

from backend.services.studio.automotion import infographic as am
from backend.services.studio.automotion import ink_bridge, ink_context
from backend.services.studio.automotion.contracts import InFrameOverlaySpec
from backend.services.studio.framing_parts.shot_solver import _infer_box_kind


def _make_clip_context(
    *,
    aspect: str = "landscape",
    template_id: str = "editorial_landscape",
    duration: float = 14.0,
    shot_states: list[dict],
    source_cues: list[dict],
    protected_regions: list[dict] | None = None,
    has_demo_slide: bool = False,
) -> dict:
    width, height = (1920, 1080) if aspect == "landscape" else (1080, 1920)
    fps = 30
    frames = int(round(duration * fps))
    return {
        "base": {
            "revision": "rev_pr4_test",
            "aspect": aspect,
            "width": width,
            "height": height,
            "fps_num": fps,
            "fps_den": 1,
            "frames": frames,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "plate_pr4",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": template_id,
            "timing": "cue",
        },
        "scenes": [
            {
                "start": 0.0,
                "end": duration,
                "shot_states": shot_states,
                "has_demo_slide": has_demo_slide,
                **({"protected_regions": protected_regions} if protected_regions else {}),
            }
        ],
        "source_cues": source_cues,
        "template_id": template_id,
        "template_digest": hashlib.sha256(template_id.encode("utf-8")).hexdigest(),
        "language": "en",
        "clip_title": "Test clip",
        "llm_policy": {"max_calls": 1, "timeout_s": 25.0, "allow_cloud_llm": True},
    }


def _standard_cues() -> list[dict]:
    return [
        {"start": 0.5, "end": 3.5, "text": "Revenue doubled in one quarter."},
        {"start": 4.0, "end": 8.0, "text": "Latency dropped from 191s to 35s."},
        {"start": 8.5, "end": 12.5, "text": "Users finished five times faster."},
    ]


def test_landscape_solo_talking_head_without_lip_motion_unlocks_windows():
    """16:9 solo talking head labeled reaction/establishing due to missed lip motion must unlock windows."""
    raw = _make_clip_context(
        aspect="landscape",
        template_id="editorial_landscape",
        shot_states=[
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "solo",
                "shot_scale": "wide",
                "narrative_role": "establishing",
                "speaker_confidence": "unknown",
                "protected_regions": [],
            }
        ],
        source_cues=_standard_cues(),
    )
    ctx, blocked = ink_context.freeze(ink_context.ClipContext.model_validate(raw))
    assert ctx.shots[0].narrative_role == "speaking"
    assert ctx.shots[0].primary_subject == "face"
    windows = am._windows(ctx, context_only=blocked)
    assert len(windows) >= 1


def test_landscape_duo_podcast_establishing_with_speech_unlocks_windows():
    """16:9 duo podcast wide shot with continuous speech and zero protected regions unlocks windows."""
    raw = _make_clip_context(
        aspect="landscape",
        template_id="editorial_landscape",
        shot_states=[
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "duo",
                "shot_scale": "wide",
                "narrative_role": "establishing",
                "speaker_confidence": "unknown",
                "protected_regions": [],
            }
        ],
        source_cues=_standard_cues(),
    )
    ctx, blocked = ink_context.freeze(ink_context.ClipContext.model_validate(raw))
    assert ctx.shots[0].narrative_role == "speaking"
    windows = am._windows(ctx, context_only=blocked)
    assert len(windows) >= 1


def test_landscape_wide_nameplate_and_edge_watermark_are_benign():
    """Wide landscape lower-third nameplate (w=0.52) & tiny edge channel watermark do not block windows."""
    # Tiny edge watermark inferred as nameplate_lower_third, not slide_or_demo
    assert _infer_box_kind(0.02, 0.30, 0.16, 0.37) == "nameplate_lower_third"
    # Large center slide still strictly inferred as slide_or_demo
    assert _infer_box_kind(0.10, 0.15, 0.85, 0.70) == "slide_or_demo"

    raw = _make_clip_context(
        aspect="landscape",
        template_id="editorial_landscape",
        shot_states=[
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "solo",
                "shot_scale": "medium",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "protected_regions": [
                    {"kind": "nameplate_lower_third", "x": 0.05, "y": 0.76, "w": 0.52, "h": 0.10},
                    {"kind": "nameplate_lower_third", "x": 0.02, "y": 0.30, "w": 0.14, "h": 0.07},
                ],
            }
        ],
        source_cues=_standard_cues(),
    )
    ctx, blocked = ink_context.freeze(ink_context.ClipContext.model_validate(raw))
    assert ctx.shots[0].protected_regions == []
    assert len(am._windows(ctx, context_only=blocked)) >= 1


def test_adjacent_identical_speaker_micro_cuts_coalesce_to_prevent_no_window():
    """Consecutive same-speaker 2.5s micro-cut shots inside one scene coalesce into a valid window."""
    raw = _make_clip_context(
        aspect="portrait",
        template_id="editorial",
        duration=10.0,
        shot_states=[
            {
                "shot_start": 0.0,
                "shot_end": 2.5,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "active_speaker": "spk_a",
                "protected_regions": [],
            },
            {
                "shot_start": 2.5,
                "shot_end": 5.0,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "active_speaker": "spk_a",
                "protected_regions": [],
            },
            {
                "shot_start": 5.0,
                "shot_end": 7.5,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "active_speaker": "spk_a",
                "protected_regions": [],
            },
            {
                "shot_start": 7.5,
                "shot_end": 10.0,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "active_speaker": "spk_a",
                "protected_regions": [],
            },
        ],
        source_cues=[
            {"start": 1.0, "end": 4.0, "text": "Throughput jumped 5x after smart splice."},
            {"start": 4.2, "end": 8.5, "text": "Latency fell from 191s to 35s."},
        ],
    )
    ctx, blocked = ink_context.freeze(ink_context.ClipContext.model_validate(raw))
    assert len(ctx.shots) == 1
    assert ctx.shots[0].start == 0 and ctx.shots[0].end == 300
    assert len(am._windows(ctx, context_only=blocked)) >= 1


@pytest.mark.parametrize(
    "case_name,shot_state,has_demo_slide",
    [
        (
            "case16_cursor_demo_slide",
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "solo",
                "shot_scale": "wide",
                "narrative_role": "demo_slide",
                "protected_regions": [
                    {"kind": "slide_or_demo", "x": 0.05, "y": 0.10, "w": 0.85, "h": 0.70}
                ],
            },
            True,
        ),
        (
            "case09_ppt_slide",
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "solo",
                "shot_scale": "wide",
                "narrative_role": "establishing",
                "protected_regions": [
                    {"kind": "slide_or_demo", "x": 0.10, "y": 0.12, "w": 0.80, "h": 0.65}
                ],
            },
            False,
        ),
        (
            "burned_caption",
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "solo",
                "shot_scale": "medium",
                "narrative_role": "establishing",
                "protected_regions": [
                    {"kind": "burned_caption", "x": 0.15, "y": 0.80, "w": 0.70, "h": 0.10}
                ],
            },
            False,
        ),
        (
            "manual_shot",
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "solo",
                "shot_scale": "medium",
                "narrative_role": "establishing",
                "manual": True,
                "protected_regions": [],
            },
            False,
        ),
        (
            "screen_no_person",
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "none",
                "shot_scale": "wide",
                "narrative_role": "establishing",
                "protected_regions": [],
            },
            False,
        ),
    ],
)
def test_demo_burned_caption_and_manual_guardrails_stay_strict(case_name, shot_state, has_demo_slide):
    """Case 16 Cursor, Case 09 PPT, burned_caption, manual, and no-person shots must NEVER be promoted."""
    raw = _make_clip_context(
        aspect="landscape",
        template_id="editorial_landscape",
        shot_states=[shot_state],
        source_cues=_standard_cues(),
        has_demo_slide=has_demo_slide,
    )
    frozen_ctx, _ = ink_context.freeze(ink_context.ClipContext.model_validate(raw))
    assert frozen_ctx.shots[0].narrative_role != "speaking", f"{case_name} must not be promoted to speaking"

    llm_calls = []
    plan = ink_bridge.prepare_ink_cutaways(
        raw,
        None,
        lambda prompt, data, *, timeout_s=25.0: llm_calls.append(1) or {},
    )
    assert llm_calls == [], f"{case_name} must not call LLM"
    assert plan.receipt.status == "kept_live"
    assert plan.receipt.reason in ("demo_preserved", "manual_preserved", "no_window")


def test_coalesce_rejects_low_confidence_and_missing_speaker_id():
    """Never coalesce across low-confidence boundaries or unidentified (None) speaker_ids."""
    raw_low = _make_clip_context(
        aspect="portrait",
        template_id="editorial",
        duration=10.0,
        shot_states=[
            {
                "shot_start": 0.0,
                "shot_end": 5.0,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "active_speaker": "spk_a",
                "protected_regions": [],
            },
            {
                "shot_start": 5.0,
                "shot_end": 10.0,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "low",
                "active_speaker": "spk_a",
                "protected_regions": [],
            },
        ],
        source_cues=[{"start": 1.0, "end": 8.0, "text": "Hello world."}],
    )
    ctx_low, _ = ink_context.freeze(ink_context.ClipContext.model_validate(raw_low))
    assert len(ctx_low.shots) == 2
    assert ctx_low.shots[1].protection_known is False

    raw_none = _make_clip_context(
        aspect="portrait",
        template_id="editorial",
        duration=10.0,
        shot_states=[
            {
                "shot_start": 0.0,
                "shot_end": 5.0,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "active_speaker": None,
                "protected_regions": [],
            },
            {
                "shot_start": 5.0,
                "shot_end": 10.0,
                "person_count": "solo",
                "shot_scale": "closeup",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "active_speaker": None,
                "protected_regions": [],
            },
        ],
        source_cues=[{"start": 1.0, "end": 8.0, "text": "Hello world."}],
    )
    ctx_none, _ = ink_context.freeze(ink_context.ClipContext.model_validate(raw_none))
    assert len(ctx_none.shots) == 2


def test_base_cues_with_validated_cue_models_do_not_raise():
    """Validated Cue objects inside base['cues'] must be normalized cleanly during promotion."""
    from backend.services.studio.automotion.director import Cue

    raw = _make_clip_context(
        aspect="landscape",
        template_id="editorial_landscape",
        shot_states=[
            {
                "shot_start": 0.0,
                "shot_end": 14.0,
                "person_count": "solo",
                "shot_scale": "wide",
                "narrative_role": "establishing",
                "speaker_confidence": "unknown",
                "protected_regions": [],
            }
        ],
        source_cues=_standard_cues(),
    )
    raw["source_cues"] = None
    raw["base"]["cues"] = [Cue(id="q0", start=15, end=375, text="Revenue doubled.")]
    ctx, _ = ink_context.freeze(ink_context.ClipContext.model_validate(raw))
    assert ctx.shots[0].narrative_role == "speaking"


def test_in_frame_overlay_spec_phase2_reservation():
    """Phase 2 Mode 2 InFrameOverlaySpec validates bounds and non-negative frame span."""
    spec = InFrameOverlaySpec(
        anchor="top_right",
        normalized_rect=(0.58, 0.08, 0.36, 0.30),
        start_frame=90,
        end_frame=210,
    )
    assert spec.anchor == "top_right"
    assert spec.avoid_face_collision is True

    with pytest.raises(ValidationError):
        InFrameOverlaySpec(normalized_rect=(0.8, 0.1, 0.3, 0.2), start_frame=0, end_frame=60)
    with pytest.raises(ValidationError):
        InFrameOverlaySpec(normalized_rect=(0.5, 0.1, 0.3, 0.2), start_frame=120, end_frame=60)
    with pytest.raises(ValidationError):
        InFrameOverlaySpec(start_frame=-90, end_frame=-1)

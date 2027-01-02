"""Regression tests for Customer #0 Bad Case 19:
1. English syntactic breakpoint penalties (no dangling articles/prepositions/conjunctions)
   and cinema 2-row balanced English caption paging + short interjection coalescing.
2. Safe portrait blur/fit duo wide-shot zoom with strict guardrails for 0-face, demo_slide,
   Cursor IDE PiP, and edge protected regions.
"""
from __future__ import annotations

import re

from backend.services.publish_export import _layout_filters
from backend.services.studio import packaging_render
from backend.services.studio.framing_parts.shot_solver import (
    classify_shot_state,
    compute_safe_duo_wide_zoom,
)
from backend.services.studio.models import Draft, PackagingCue, Scene
from backend.services.studio.overlay_fill import build_fill
from backend.services.studio.overlay_fill_parts.text_wrapping import _EN_NO_LINE_END, _wrap_units
from backend.services.studio.speech_unit import coalesce_short_latin_cues


CASE19_SENTENCE_CUES = [
    {"start": 19.44, "end": 21.50, "text": "So on that Christmasy note,"},
    {"start": 21.50, "end": 23.35, "text": "I have one last question."},
    {"start": 23.55, "end": 24.30, "text": "Yeah."},
    {"start": 24.54, "end": 25.30, "text": "Elon Musk,"},
    {"start": 25.30, "end": 27.40, "text": "what do you want for Christmas?"},
    {"start": 28.16, "end": 30.10, "text": "Well, I've never wanted anything for Christmas,"},
    {"start": 30.18, "end": 32.60, "text": "at least since I was a small child."},
    {"start": 33.24, "end": 36.24, "text": "But if you say like, what if I could have a wish,"},
    {"start": 36.26, "end": 37.15, "text": "what would that wish be?"},
    {"start": 37.24, "end": 41.50, "text": "Then I'd say I'd wish for a bright future for humanity"},
    {"start": 41.50, "end": 43.60, "text": "and one where we are out there among the stars"},
    {"start": 43.60, "end": 49.30, "text": "and in spaceships and exploring the universe."},
]


def _last_latin_word(text: str) -> str:
    tokens = text.strip().split()
    if not tokens:
        return ""
    return re.sub(r"[^A-Za-z']+", "", tokens[-1]).lower()


def test_wrap_units_avoids_dangling_english_articles_prepositions_and_conjunctions():
    """Tight English wrapping must never leave 'a', 'out', 'and', or 'for' dangling at line end."""
    cases = [
        ("Then I'd say I'd wish for a bright future for humanity", 20.0),
        ("and one where we are out there among the stars", 18.0),
        ("and in spaceships and exploring the universe", 18.0),
    ]
    for sentence, limit in cases:
        chunks = _wrap_units(sentence, limit)
        assert len(chunks) >= 2
        for non_final in chunks[:-1]:
            assert _last_latin_word(non_final) not in _EN_NO_LINE_END, (
                f"dangling function word in {non_final!r} (all chunks={chunks!r})"
            )


def test_case19_cinema_portrait_keeps_complete_english_sentences_and_absorbs_short_interjection():
    """Case 19 sentence-level SRT on cinema portrait must keep natural sentences whole and never flash 'Yeah' alone."""
    pkg = {
        "captions_enabled": True,
        "audience_language": "en",
        "cues": CASE19_SENTENCE_CUES,
        "title": "Elon Musk: what do you want for Christmas?",
    }
    fill = build_fill(
        pkg,
        30.05,
        fps=30,
        safe_area="youtube_shorts",
        scenes=[Scene(id="s1", start=19.55, end=49.6)],
        template="cinema",
    )
    screens = [p["s"] for m in fill["moments"] for p in (m.get("zh") or [])]
    # 1. Complete natural sentences stay intact on one balanced 2-row cinema screen
    assert "Well, I've never wanted anything for Christmas" in screens
    assert "Then I'd say I'd wish for a bright future for humanity" in screens
    assert "and one where we are out there among the stars" in screens
    assert "and in spaceships and exploring the universe" in screens
    assert "Elon Musk, what do you want for Christmas" in screens
    # 2. Fleeting single-word "Yeah" does not flash alone on its own screen
    assert "Yeah" not in screens
    assert "Yeah." not in screens
    # 3. Zero dangling function words on any screen
    for s in screens:
        assert _last_latin_word(s) not in {"a", "an", "the", "for", "out", "and", "of", "to"}


def test_coalesce_short_latin_cues_respects_speaker_boundaries():
    """Different explicit speakers must never be merged together even if short and adjacent."""
    cues = [
        {"start": 1.0, "end": 3.0, "text": "One last question.", "speaker": "Host"},
        {"start": 3.1, "end": 3.6, "text": "Yeah.", "speaker": "Elon"},
        {"start": 3.7, "end": 5.5, "text": "What do you want for Christmas?", "speaker": "Host"},
    ]
    out = coalesce_short_latin_cues(cues)
    assert len(out) == 3
    assert out[1]["text"] == "Yeah."


def test_coalesce_short_latin_cues_preserves_emoji_emphasis_and_bare_nouns():
    """Never swallow cues carrying explicit emoji/emphasis metadata or bare content nouns."""
    cues = [
        {"start": 0.0, "end": 0.7, "text": "warning", "emoji": "🎯"},
        {"start": 0.7, "end": 1.55, "text": "risk"},
        {"start": 1.6, "end": 2.9, "text": "revenue"},
    ]
    out = coalesce_short_latin_cues(cues)
    assert [c["text"] for c in out] == ["warning", "risk", "revenue"]
    assert out[0]["emoji"] == "🎯"

    # Even a known interjection must not be merged if it or its neighbor has explicit emoji/emphasis
    meta_cues = [
        {"start": 0.0, "end": 2.0, "text": "Big news today.", "emphasis": "Big"},
        {"start": 2.1, "end": 2.6, "text": "Yeah."},
        {"start": 2.7, "end": 4.5, "text": "Huge launch coming.", "emoji": "🚀"},
    ]
    meta_out = coalesce_short_latin_cues(meta_cues)
    assert len(meta_out) == 3
    assert meta_out[1]["text"] == "Yeah."

    # Merging preserves bilingual secondary text, explicit speaker, and monotonic end time
    bilingual = [
        {"start": 1.0, "end": 3.5, "text": "One last question.", "secondary": "最后一个问题。", "speaker": "Host"},
        {"start": 3.2, "end": 3.4, "text": "Yeah.", "secondary": "嗯。"},
    ]
    bi_out = coalesce_short_latin_cues(bilingual)
    assert len(bi_out) == 1
    assert bi_out[0]["end"] == 3.5  # max(prev_end, cur_end) — never moves backward
    assert bi_out[0]["secondary"] == "最后一个问题。 嗯。"
    assert bi_out[0]["speaker"] == "Host"


def test_coalesce_short_latin_cues_preserves_packaging_cue_source_text():
    """Merging short Latin PackagingCue objects preserves bilingual source_text in both directions."""
    backward = [
        PackagingCue(start=1.0, end=3.5, text="One last question.", source_text="最后一个问题。"),
        PackagingCue(start=3.5, end=3.9, text="Yeah.", source_text="嗯。"),
    ]
    back_out = coalesce_short_latin_cues(backward)
    assert len(back_out) == 1
    assert back_out[0].text == "One last question. Yeah."
    assert back_out[0].source_text == "最后一个问题。 嗯。"

    forward = [
        PackagingCue(start=0.0, end=0.5, text="Elon Musk,", source_text="埃隆·马斯克，"),
        PackagingCue(start=0.6, end=2.5, text="launched a new rocket.", source_text="发射了新火箭。"),
    ]
    fwd_out = coalesce_short_latin_cues(forward)
    assert len(fwd_out) == 1
    assert fwd_out[0].text == "Elon Musk, launched a new rocket."
    assert fwd_out[0].source_text == "埃隆·马斯克， 发射了新火箭。"

    # Mixed-field cues: if only one side sets source_text, fall back to the other side's original
    mixed = [
        PackagingCue(start=1.0, end=3.5, text="One last question.", original="最后一个问题。"),
        PackagingCue(start=3.5, end=3.9, text="Yeah.", original="嗯。", source_text="嗯。"),
    ]
    mixed_out = coalesce_short_latin_cues(mixed)
    assert len(mixed_out) == 1
    assert mixed_out[0].text == "One last question. Yeah."
    assert mixed_out[0].original == "最后一个问题。 嗯。"
    assert mixed_out[0].source_text == "最后一个问题。 嗯。"


def test_classify_shot_state_records_subject_union_and_duo_wide_safe_zoom():
    """Two-person wide studio shot (like Case 19) computes safe ~1.25-1.50x zoom keeping both speakers inside."""
    samples = [
        {
            "t": t,
            "frontal": [
                {"x": 0.25, "y": 0.50, "w": 0.04, "h": 0.08, "motion": 0.02},
                {"x": 0.72, "y": 0.50, "w": 0.04, "h": 0.08, "motion": 0.05},
            ],
            "turned": [],
            "wide": [],
        }
        for t in (1.0, 3.0, 5.0, 8.0, 12.0, 16.0)
    ]
    st = classify_shot_state(samples, 0.0, 20.0, fraction=0.316)
    assert st.person_count == "duo"
    assert st.shot_scale == "wide"
    assert st.subject_union is not None
    assert st.subject_union["left"] < 0.25 and st.subject_union["right"] > 0.72

    scene = Scene(id="s1", start=0.0, end=20.0, shot_states=[st.to_dict()])
    z = compute_safe_duo_wide_zoom(scene, layout="blur", w=1080, h=1920)
    assert z["applied"] is True
    assert 1.12 <= z["zoom"] <= 1.50
    # Verify both faces + shoulder margin stay 100% inside the zoomed crop window
    half = 0.5 / z["zoom"]
    win_l, win_r = z["center_x"] - half, z["center_x"] + half
    assert win_l <= st.subject_union["left"] - 0.10
    assert win_r >= st.subject_union["right"] + 0.10

    # Verify packaging_render.picture_only wires the safe horizontal crop into blur filtergraph
    draft = Draft(id="d1", title="Case 19", aspect="portrait", layout="blur", scenes=[scene])
    graph, label = packaging_render.picture_only(draft, scene, 1080, 1920, src_w=1920, src_h=1080)
    assert label == "base"
    assert "crop=w='trunc(min(iw,max(iw/" in graph
    assert "scale=1080:1920:force_original_aspect_ratio=decrease" in graph

    # Portrait 1080x1920 duo source on blur layout MUST stay 1.0x (never crop horizontally and clip top/bottom!)
    z_portrait = compute_safe_duo_wide_zoom(
        scene, layout="blur", w=1080, h=1920, src_w=1080, src_h=1920,
    )
    assert z_portrait["zoom"] == 1.0
    assert z_portrait["applied"] is False
    graph_portrait, _ = packaging_render.picture_only(draft, scene, 1080, 1920, src_w=1080, src_h=1920)
    assert "[fg]crop=" not in graph_portrait

    # Even if _layout_filters is called with zoom=1.5 directly, the FFmpeg crop expression
    # clamps crop width >= ih*w/h and scale uses force_original_aspect_ratio=decrease so
    # a 1080x1920 portrait source never produces a >1920px tall foreground.
    forced_blur = ";".join(_layout_filters("blur", 1080, 1920, zoom=1.5, center_x=0.5))
    assert "max(iw/1.5000,ih*1080/1920)" in forced_blur
    assert "scale=1080:1920:force_original_aspect_ratio=decrease" in forced_blur


def test_safe_duo_wide_zoom_strictly_disabled_for_demo_0face_and_edge_protected_regions():
    """Case 09 / Case 16 guardrails: 0-face, demo_slide, and edge protected regions MUST stay 1.0x."""
    # 1. Demo / Cursor IDE PiP -> strictly 1.0x
    demo_scene = Scene(
        id="s-demo",
        start=0.0,
        end=20.0,
        shot_states=[
            {
                "person_count": "solo",
                "shot_scale": "wide",
                "narrative_role": "demo_slide",
                "speaker_confidence": "low",
                "shot_start": 0.0,
                "shot_end": 20.0,
                "subject_union": {"left": 0.80, "top": 0.75, "right": 0.92, "bottom": 0.92},
                "protected_regions": [{"kind": "slide_or_demo", "x": 0.0, "y": 0.0, "w": 0.95, "h": 0.95}],
            }
        ],
    )
    assert compute_safe_duo_wide_zoom(demo_scene, layout="blur", w=1080, h=1920)["zoom"] == 1.0

    # 2. 0-face slide -> strictly 1.0x
    zero_scene = Scene(
        id="s-zero",
        start=0.0,
        end=20.0,
        shot_states=[
            {
                "person_count": "none",
                "shot_scale": "wide",
                "narrative_role": "establishing",
                "speaker_confidence": "unknown",
                "shot_start": 0.0,
                "shot_end": 20.0,
            }
        ],
    )
    assert compute_safe_duo_wide_zoom(zero_scene, layout="blur", w=1080, h=1920)["zoom"] == 1.0

    # 3. Duo wide shot with protected lower-third + burned caption near edges -> shrinks back to 1.0x + diagnostic note
    edge_protected = Scene(
        id="s-edge",
        start=0.0,
        end=20.0,
        shot_states=[
            {
                "person_count": "duo",
                "shot_scale": "wide",
                "narrative_role": "speaking",
                "speaker_confidence": "medium",
                "shot_start": 0.0,
                "shot_end": 20.0,
                "subject_union": {"left": 0.25, "top": 0.45, "right": 0.75, "bottom": 0.58},
                "protected_regions": [
                    {"kind": "nameplate_lower_third", "x": 0.02, "y": 0.78, "w": 0.20, "h": 0.08},
                    {"kind": "burned_caption", "x": 0.10, "y": 0.85, "w": 0.85, "h": 0.10},
                ],
            }
        ],
    )
    res = compute_safe_duo_wide_zoom(edge_protected, layout="blur", w=1080, h=1920)
    assert res["zoom"] == 1.0
    assert res["applied"] is False
    assert res["note"] == "wide_duo_subjects_small"

    # 3b. Small top-left channel watermark (like Tablet bug in Case 19) is cleanly cropped past, not half-sliced
    watermark_scene = Scene(
        id="s-wm",
        start=0.0,
        end=20.0,
        shot_states=[
            {
                "person_count": "duo",
                "shot_scale": "wide",
                "narrative_role": "speaking",
                "speaker_confidence": "high",
                "shot_start": 0.0,
                "shot_end": 20.0,
                "subject_union": {"left": 0.223, "top": 0.463, "right": 0.744, "bottom": 0.549},
                "protected_regions": [
                    {"kind": "nameplate_lower_third", "x": 0.0229, "y": 0.0519, "w": 0.125, "h": 0.0407},
                ],
            }
        ],
    )
    wm_res = compute_safe_duo_wide_zoom(watermark_scene, layout="blur", w=1080, h=1920)
    assert wm_res["applied"] is True
    assert 1.30 <= wm_res["zoom"] <= 1.50
    crop_left = wm_res["center_x"] - 0.5 / wm_res["zoom"]
    assert crop_left >= 0.1479, f"Top-left watermark was half-sliced at crop_left={crop_left}"

    # 3c. classify_shot_state populates subject_union from detection.py's real top/bottom schema (including wide faces)
    real_schema_state = classify_shot_state(
        [
            {
                "t": 1.0,
                "frontal": [{"x": 0.24, "w": 0.04, "top": 0.46, "bottom": 0.55, "motion": 0.02}],
                "turned": [],
                "wide": [{"x": 0.73, "w": 0.04, "top": 0.47, "bottom": 0.55, "motion": 0.0}],
            }
        ],
        0.0,
        8.0,
        9.0 / 16.0,
    )
    assert real_schema_state.subject_union is not None
    assert real_schema_state.subject_union["left"] == 0.22
    assert real_schema_state.subject_union["right"] == 0.75
    assert real_schema_state.subject_union["top"] == 0.46
    assert real_schema_state.subject_union["bottom"] == 0.55

    # 4. _layout_filters with default zoom=1.0 is 100% unchanged (no foreground crop)
    default_blur = ";".join(_layout_filters("blur", 1080, 1920))
    assert "[fg]crop=" not in default_blur
    assert "[fg]scale=1080:-2[fg2]" in default_blur
    assert _layout_filters("blur", 1080, 1920, zoom=1.0) == _layout_filters("blur", 1080, 1920)

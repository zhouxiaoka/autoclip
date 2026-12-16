from dataclasses import replace

import pytest

from backend.services.studio.automotion.motion_document import (
    MotionDocument,
    Window,
    compile_motion,
    plan_motion,
    render_motion_html,
)
from backend.services.studio.automotion.v11.engine import select_style_kit
from backend.services.studio.automotion.v11.html_overlay import SubtitleCue
from backend.services.studio.templates.cloner import StyleBlueprint
from backend.services.studio.templates.cloner_parts.style_document import StyleDocument


@pytest.fixture
def style():
    return StyleDocument.from_blueprint(StyleBlueprint(accent_color="#FF3366"))


def test_round_trip_and_source_binding(style):
    cues = (
        SubtitleCue(0.8, 2, "Completion reached 72%."),
        SubtitleCue(5, 7, "The <key> is trust.", ("trust",)),
    )
    doc = plan_motion(cues, duration_ms=10000, style=style)
    saved = MotionDocument.model_validate_json(doc.model_dump_json())
    assert saved == doc
    beats = compile_motion(saved, cues)
    assert [b.kind for b in beats] == ["kpi_counter", "kinetic_quote"]
    assert beats[0].payload["target_value"] == 72
    with pytest.raises(ValueError, match="Source changed"):
        compile_motion(
            saved, (replace(cues[0], text="Completion reached 71%."), cues[1])
        )
    kit = select_style_kit()
    tokens = kit.css_tokens.copy()
    for aspect in ("9:16", "16:9"):
        html = render_motion_html(saved, cues, kit, aspect=aspect, gsap_src="local.js")
        assert "&lt;key&gt;" in html and "--ac-accent: #FF3366;" in html
    assert kit.css_tokens == tokens
    edit = saved.model_dump()
    edit["events"][0]["enabled"] = False
    assert compile_motion(MotionDocument.model_validate(edit), cues) == beats[1:]


@pytest.mark.parametrize(
    "text", ["10.5%", "- 10%", "50% vs 30%", "2026 and 20%", "109%", "100K", "plain"]
)
def test_no_invented_counters(text, style):
    cues = (SubtitleCue(0, 4, text),)
    doc = plan_motion(cues, duration_ms=5000, style=style)
    assert not doc.events
    assert (
        render_motion_html(
            doc, cues, select_style_kit(), aspect="9:16", gsap_src="local.js"
        )
        is None
    )


def test_reserved_time_and_edit_guards(style):
    cues = (
        SubtitleCue(0, 1, "21%"),
        SubtitleCue(3.5, 4, "42%"),
        SubtitleCue(7.8, 8, "34%"),
    )
    doc = plan_motion(
        cues, duration_ms=8000, style=style, reserved=(Window(start_ms=0, end_ms=3500),)
    )
    assert [b.beat_id for b in compile_motion(doc, cues)] == ["cue_1"]
    edit = doc.model_dump()
    edit["events"][0]["start_ms"] = 3499
    with pytest.raises(ValueError, match="Overlapping"):
        MotionDocument.model_validate(edit)
    edit = doc.model_dump()
    edit["events"][0]["end_ms"] = 3700
    with pytest.raises(ValueError, match="reading"):
        compile_motion(MotionDocument.model_validate(edit), cues)
    with pytest.raises(ValueError, match="clip-aligned"):
        plan_motion((SubtitleCue(15, 16, "42%"),), duration_ms=8000, style=style)


def test_studio_recuts_do_not_move_evidence_across_cuts(style):
    from backend.services.studio.automotion.motion_document import plan_studio_motion
    from backend.services.studio.models import PackagingCue, Scene

    scenes = [
        Scene(id=str(i), start=t, end=t + 5, label="shot")
        for i, t in enumerate([20, 5, 20])
    ]
    source = [
        PackagingCue(start=4, end=6, text="Partial 92%"),
        PackagingCue(start=6, end=7, text="Focus on clarity", emphasis="clarity"),
        PackagingCue(start=21, end=22, text="Completion 74%"),
        PackagingCue(start=24, end=25, text="Late 51%"),
    ]
    doc, cues = plan_studio_motion(scenes, source, style=style)
    assert doc.cuts_ms == (5000, 10000)
    assert [c.start for c in cues] == [1, 4, 6, 11, 14]
    assert [b.start for b in compile_motion(doc, cues)] == [1, 6, 11]
    changed = doc.model_dump()
    changed["events"][0]["end_ms"] = 5100
    with pytest.raises(ValueError, match="crosses"):
        MotionDocument.model_validate(changed)

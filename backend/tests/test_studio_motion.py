import pytest

from backend.services.studio.automotion.motion_document import Window, _percentage
from backend.services.studio.automotion.v11.engine import select_style_kit
from backend.services.studio.models import Draft, Packaging, PackagingCue, Scene
from backend.services.studio.templates.cloner import StyleBlueprint
from backend.services.studio.templates.cloner_parts.style_document import StyleDocument


@pytest.mark.parametrize(
    "text",
    [
        "over 50% but your",
        "at least 70%",
        "约 20％",
        "≤35%",
        "50%+",
        "nearly 42%",
        "低于10%",
        "50%–",
        "up to 25%",
        "Is it 40%?",
        "增长了50%吗？",
    ],
)
def test_uncertain_numbers(text):
    assert _percentage(text) is None


def inputs(**extra):
    cues = [
        PackagingCue(start=11, end=12, text="Completion reached 72%."),
        PackagingCue(start=15, end=16, text="Watch the timing", emphasis="timing"),
    ]
    draft = Draft(
        id="demo",
        title="Demo",
        aspect="portrait",
        scenes=[Scene(id="s", start=10, end=20)],
        packaging=Packaging(
            template=extra.pop("template", "podcast_en"),
            audience_language="en",
            cues=cues,
            **extra,
        ),
    )
    return {
        "draft": draft,
        "style": StyleDocument.from_blueprint(StyleBlueprint(accent_color="#FF3366")),
        "kit": select_style_kit(),
        "source_revision": "media-a",
    }


def test_revision_and_replay():
    from backend.services.studio.automotion.studio_motion import (
        StudioMotionPlan,
        compile_plan,
        prepare_motion,
    )

    kw = inputs()
    saved = prepare_motion(**kw).model_dump_json()
    plan = StudioMotionPlan.model_validate_json(saved)
    result = compile_plan(plan, **kw)
    assert result.html == compile_plan(plan, **kw).html
    assert result.width == 720 and result.height == 1280
    assert "beat_cue_0" in result.html and "beat_cue_1" in result.html
    assert "Completion reached" in result.html
    for change in [
        {"source_revision": "media-b"},
        {"style": StyleDocument.from_blueprint(StyleBlueprint(accent_color="#112233"))},
    ]:
        with pytest.raises(ValueError, match="replan"):
            compile_plan(plan, **{**kw, **change})
    draft = kw["draft"]
    draft.scenes[0].crop_x = 0.25
    with pytest.raises(ValueError, match="replan"):
        compile_plan(plan, **kw)
    draft.scenes[0].crop_x = None
    draft.revision += 1
    with pytest.raises(ValueError, match="replan"):
        compile_plan(plan, **kw)


def test_reservations_and_edits():
    from backend.services.studio.automotion.studio_motion import (
        StudioMotionPlan,
        compile_plan,
        prepare_motion,
    )

    kw = inputs(speakers=[{"at": 10, "name": "Speaker"}])
    plan = prepare_motion(**kw)
    assert plan.document.reserved == (Window(start_ms=0, end_ms=3200),)
    assert len(plan.document.events) == 1
    edit = plan.model_dump()
    edit["document"]["events"][0]["enabled"] = False
    assert compile_plan(StudioMotionPlan.model_validate(edit), **kw).html is None
    edit["document"]["reserved"] = ()
    with pytest.raises(ValueError, match="replan"):
        compile_plan(StudioMotionPlan.model_validate(edit), **kw)
    kw = inputs()
    kw["draft"].packaging.cues[1].emphasis = ""
    plan = prepare_motion(**kw)
    edit = plan.model_dump()
    edit["document"]["events"][0].update(
        kind="kinetic_quote", cue_index=1, start_ms=5000, end_ms=9000
    )
    with pytest.raises(ValueError, match="evidence"):
        compile_plan(StudioMotionPlan.model_validate(edit), **kw)


def test_fill_and_half_open_boundary():
    from backend.services.studio.automotion.studio_motion import prepare_motion

    kw = inputs()
    fill = {
        "fps": 30,
        "gloss": [{"start_frame": 0, "end_frame": 30}],
        "number": {"start_frame": 100, "end_frame": 110, "hold_frame": 150},
    }
    plan = prepare_motion(**kw, fill=fill)
    assert [e.start_ms for e in plan.document.events] == [5000]
    fill["number"]["hold_frame"] = 151
    assert not prepare_motion(**kw, fill=fill).document.events


def test_question_from_adjacent_pages_only():
    from backend.services.studio.automotion.studio_motion import (
        compile_plan,
        prepare_motion,
    )

    kw = inputs()
    a, b = kw["draft"].packaging.cues
    a.text = "Are you buying"
    b.start = 12
    b.end = 13
    b.text = "or selling?"
    b.emphasis = ""
    assert not prepare_motion(**kw).document.events
    kw["questions"] = True
    html = compile_plan(prepare_motion(**kw), **kw).html
    assert 'data-at="1.0">Are you buying</span>' in html
    assert 'data-at="2.0">or selling?</span>' in html
    b.speaker = "other"
    assert not prepare_motion(**kw).document.events
    b.speaker = ""
    b.start = 12.8
    assert not prepare_motion(**kw).document.events
    b.start = 12
    kw["draft"].scenes = [
        Scene(id="a", start=10, end=12),
        Scene(id="b", start=12, end=20),
    ]
    assert not prepare_motion(**kw).document.events


def test_disable_or_delay_question_and_reject_stale_fill():
    from backend.services.studio.automotion.studio_motion import (
        StudioMotionPlan,
        compile_plan,
        prepare_motion,
    )

    kw = inputs()
    kw.update(questions=True, fill={"fps": 30, "gloss": []})
    draft = kw["draft"]
    draft.aspect = "landscape"
    a, b = draft.packaging.cues
    a.text = "Can it really be"
    b.text = "a full 70%?"
    b.start = 12
    b.end = 13
    b.emphasis = ""
    plan = prepare_motion(**kw)
    assert plan.document.events[0].kind == "kinetic_quote"
    edit = plan.model_dump()
    edit["document"]["events"][0].update(start_ms=1250, end_ms=6000)
    layer = compile_plan(StudioMotionPlan.model_validate(edit), **kw)
    assert (layer.width, layer.height) == (1280, 720)
    assert "quote-page" in layer.html
    kw["fill"]["gloss"].append({"start_frame": 0, "end_frame": 90})
    with pytest.raises(ValueError, match="replan"):
        compile_plan(plan, **kw)


def test_html_template_reserves_its_own_gloss_without_supplied_fill():
    from backend.services.studio.automotion.studio_motion import prepare_motion

    kw = inputs(version=2, template="editorial", gloss=[{"at": 0, "title": "Footnote"}])
    plan = prepare_motion(**kw)
    assert Window(start_ms=0, end_ms=2400) in plan.document.reserved
    assert [e.cue_index for e in plan.document.events] == [1]

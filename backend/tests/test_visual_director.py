import pytest
from pydantic import ValidationError

from backend.services.studio.automotion.direction import Shot
from backend.services.studio.automotion.direction_render import frame_at
from backend.services.studio.automotion.studio_motion import prepare_motion
from backend.services.studio.automotion.v11.engine import select_style_kit
from backend.services.studio.automotion.visual_director import visual_direction
from backend.services.studio.models import Draft
from backend.services.studio.templates.cloner import StyleBlueprint
from backend.services.studio.templates.cloner_parts.style_document import StyleDocument


def run(
    action="converge",
    *,
    focus=(0.56, 0.4),
    text="Everything connects.",
    side="left",
    extra=None,
    stale=False,
):
    draft = Draft(
        id="t",
        title="private draft",
        aspect="landscape",
        scenes=[{"id": "a", "start": 0, "end": 8}],
        packaging={
            "template": "podcast_en",
            "audience_language": "en",
            "cues": [{"text": text, "start": 0.5, "end": 2}],
        },
    )
    kw = {
        "draft": draft,
        "style": StyleDocument.from_blueprint(StyleBlueprint()),
        "kit": select_style_kit(),
        "source_revision": "s",
    }
    plan = prepare_motion(**kw)
    if stale:
        draft.revision += 1

    def call(content):
        assert not stale
        assert "private draft" not in str(content) and content[1]["type"] == "image_url"
        decision = {
            "cue": 0,
            "action": action,
            "reason": "test",
            "side": side,
            "color": "#F49831",
            **(extra or {}),
        }
        return {"decisions": [decision] if action else [], "note": "test"}

    return visual_direction(
        plan, shots=(Shot(0, 8, focus),), frames=[(1, b"\xff\xd8test")], call=call, **kw
    )


@pytest.mark.parametrize("action", ["pulse", "diverge", "converge", "push", "pull"])
def test_seek(action):
    Image = pytest.importorskip("PIL.Image")
    p = run(action)
    plate = Image.new("RGB", (640, 360), "#16141f")
    plate.paste("#a85325", (300, 70, 440, 230))
    a = frame_at(p, plate, 2.75)
    assert frame_at(p, plate, 7) is plate
    assert frame_at(p, plate, 2.75).tobytes() == a.tobytes() != plate.tobytes()
    if action not in ("push", "pull"):
        assert (
            a.crop((260, 0, 640, 360)).tobytes()
            == plate.crop((260, 0, 640, 360)).tobytes()
        )


def test_rejection():
    assert not run(None).moves
    assert not run(focus=None).moves
    assert not run(focus=(0.25, 0.35)).moves
    assert not run(extra={"cue": 4}).moves
    assert not run("diagram", side="inset").moves
    assert run("diagram", side="inset", text="It was 32%.").moves[0].graphic.values == (
        32.0,
    )
    with pytest.raises(ValidationError):
        run(extra={"html": "script"})
    with pytest.raises(ValidationError):
        run(extra={"color": "url(x)"})
    with pytest.raises(ValueError):
        run(stale=True)

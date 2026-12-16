import numpy as np
import pytest
from PIL import Image

from backend.services.studio.automotion.cutaway_direction import apply_direction
from backend.services.studio.automotion.free_scene import Film
from backend.services.studio.automotion.texture import finish


def plan():
    scene = {
        "start": 1,
        "end": 4,
        "takeover": True,
        "reason": "insight",
        "svg": "<rect id='r' width='720' height='1280' fill='#ABCDEF'/>",
        "moves": [{"id": "r", "at": 0, "duration": 1, "x": 1}],
    }
    return {"events": [scene], "intent": "test"}


def test_cutaway_replay_keeps_unrelated_art():
    raw = plan()
    raw["events"].append({**raw["events"][0], "start": 5, "end": 8, "takeover": False})
    source = Film.model_validate(raw)
    result = apply_direction(source, plan(), [], 10)
    assert result.events[0].macro
    assert not source.events[0].macro
    assert result.events[1] == source.events[1]
    assert result == Film.model_validate_json(result.model_dump_json())


@pytest.mark.parametrize(
    "change",
    [{"start": 0.9}, {"takeover": False}, {"svg": "<text id='r'>Headline</text>"}],
)
def test_locked_direction(change):
    response = plan()
    response["events"][0].update(change)
    with pytest.raises(ValueError):
        apply_direction(Film.model_validate(plan()), response, [], 6)


def test_deterministic_paper():
    frame = Image.new("RGBA", (720, 1280), (210, 190, 110, 255))
    a = np.asarray(finish(frame, 1, 3))
    assert np.array_equal(a, np.asarray(finish(frame, 1, 3)))
    assert a[1100, :, :3].mean() < a[480, :, :3].mean()
    assert np.asarray(finish(frame, 0, 3))[:, :, 3].max() == 0


def test_complexity_budget_is_specific_to_fullscreen():
    from backend.services.studio.automotion.free_scene import checked_tree

    with pytest.raises(ValueError):
        checked_tree("<g/>" * 151)
    checked_tree("<g/>" * 240, takeover=True)
    with pytest.raises(ValueError):
        checked_tree("<g/>" * 241, takeover=True)

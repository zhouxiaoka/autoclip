from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.services.studio.automotion.direction import Shot
from backend.services.studio.automotion.scene_edit import (
    Edit,
    Pair,
    Reel,
    ScenePainter,
    compile_reel,
    reframe,
    request_reel,
    reveal,
)

shots = [Shot(0, 2), Shot(2, 4), Shot(4, 6)]


def edit(**changes):
    return Edit.model_validate(
        {
            "shot": 1,
            "evidence": "wheel",
            "purpose": "detail",
            "start": (0.2, 0.4),
            "end": (0.8, 0.4),
            "scale": 1.4,
            "landing": (0.5, 0.5),
            "join": "left",
        }
        | changes
    )


def reel(**changes):
    return Reel(logic="restore", edits=[edit(**changes)])


def pair(i=0, j=1):
    return Pair(
        prior=i,
        current=j,
        prior_y=0.4,
        current_y=0.65,
        share=0.4,
        reason="before/after",
    )


def test_guards():
    assert compile_reel(reel(), shots) == reel()
    assert not compile_reel(reel(), shots, burned=True).edits
    assert not compile_reel(reel(), shots, cuts=[2.2]).edits
    assert compile_reel(reel(), shots, cuts=[2]).edits[0].join == "cut"
    assert compile_reel(reel(), shots, reserved=[(1.8, 1.95)]).edits[0].join == "cut"
    assert not compile_reel(reel(), shots, reserved=[(3, 4)]).edits
    assert not compile_reel(reel(shot=5), shots).edits
    assert not compile_reel(reel(), [shots[0], Shot(2, 4, (0.5, 0.5))]).edits


def test_compare_never_spoils_a_later_shot():
    r = Reel(logic="", edits=[edit()], pairs=[pair(), pair(2, 1)])
    assert compile_reel(r, shots).pairs == [pair()]
    assert not compile_reel(r, shots).edits
    assert not compile_reel(r, shots, burned=True).pairs
    assert not compile_reel(r, shots, reserved=[(0.5, 1)]).pairs
    assert not compile_reel(r, shots, cuts=[1.1]).pairs


@pytest.mark.parametrize(
    "fields",
    [
        {"scale": 2},
        {"start": [-1, 1]},
        {"join": "custom"},
        {"javascript": "alert"},
        {"scale": float("nan")},
    ],
)
def test_invalid(fields):
    with pytest.raises(ValidationError):
        edit(**fields)


@pytest.mark.parametrize("direction", ["up", "down", "left", "right"])
def test_transition_endpoints(direction):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    a = np.full((160, 90, 3), 60, np.uint8)
    b = np.full_like(a, 200)
    assert reveal(a, b, 0, direction) is a
    assert reveal(a, b, 1, direction) is b
    image = reveal(a, b, 0.5, direction)
    assert (
        image.shape == a.shape
        and image.min() > 0
        and image.max() > 180
        and image.min() < 80
    )


def test_dynamic_crop_travels_without_borders():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    a = np.full((160, 90, 3), 90, np.uint8)
    a[:, 43:47] = 255
    first, last = [reframe(a, edit(), t) for t in (0, 1)]
    assert first.min() > 0 and last.min() > 0
    assert first[0, :, 0].argmax() > last[0, :, 0].argmax()


def test_real_handles_and_context(tmp_path):
    np = pytest.importorskip("numpy")
    cv2 = pytest.importorskip("cv2")
    path = tmp_path / "live.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 24, (90, 160))
    assert writer.isOpened()
    for i in range(144):
        writer.write(np.full((160, 90, 3), i + 20, np.uint8))
    writer.release()
    calls = []

    def call(content):
        calls.append(content)
        return (
            reel().model_dump() if len(calls) == 1 else {"pairs": [pair().model_dump()]}
        )

    plan = request_reel(
        path,
        shots,
        [SimpleNamespace(start=0, end=1, text="wheel")],
        call=call,
        pair_pass=True,
    )
    assert len(calls) == 2 and calls[0][1:] == calls[1][1:]
    a = np.full((160, 90, 3), 110, np.uint8)
    result = ScenePainter(path, shots, compile_reel(plan, shots))
    assert result.paint(a, 1)[0] is a
    dual = result.paint(a, 2.8)[0]
    assert dual[0].mean() < 70 and dual[-1].mean() == 110
    assert result.paint(a, 4.1)[0] is a
    small = ScenePainter(path, shots, compile_reel(plan, shots))
    small.CACHE_BYTES = 90 * 160 * 3
    for t in (2.55, 3.37, 2.85):
        assert np.array_equal(small.paint(a, t)[0], result.paint(a, t)[0])
    transition = ScenePainter(path, shots, compile_reel(reel(), shots))
    assert transition.paint(a, 2)[0].shape == a.shape

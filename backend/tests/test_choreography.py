from types import SimpleNamespace as NS

import pytest
from pydantic import ValidationError

from backend.services.studio.automotion.choreography import (
    Layer,
    Painter,
    Passage,
    Score,
    bounds,
    compile_score,
    request_score,
)


def score():
    layer = Layer(
        path=[[-0.3, 0], [0, 0.05], [0.3, 0]],
        width=0.03,
        ink="#fff000",
        keys=[[1, 0.5, 0.5, 1, 0, 1, 0], [4, 0.5, 0.5, 1, 0, 1, 1]],
        copies=2,
        turn=25,
        delay=0.1,
    )
    p = Passage(
        cue=0,
        intent="two needles",
        layers=[layer],
        camera=[[1, 0.5, 0.5, 1], [2.5, 0.55, 0.47, 1.1], [4, 0.5, 0.5, 1]],
    )
    return Score(concept="clock", passages=[p])


def compiled(s, **kw):
    return compile_score(
        s,
        [NS(start=1)],
        [NS(start=0, end=6, focus=(0.5, 0.5))],
        burned=kw.pop("burned", False),
        **kw,
    )


def test_motion_guards():
    s = score()
    assert bounds(s.passages[0]) == (1, 4.1)
    assert compiled(s) == s
    assert not compiled(s, burned=True).passages[0].camera
    assert not compiled(s, cuts=[4.05]).passages
    assert not compiled(s, reserved=[(0.5, 1.1)]).passages
    assert len(compiled(Score(concept="", passages=s.passages * 2)).passages) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"script": "bad"},
        {"ink": "url(x)"},
        {"copies": 100},
        {"keys": [[1, 0.5, 0.5, 1, 0, 1, 1]] * 2},
        {"width": float("nan")},
    ],
)
def test_untrusted_vectors(change):
    with pytest.raises(ValidationError):
        Layer.model_validate(score().passages[0].layers[0].model_dump() | change)


def test_people_occlude_actual_ink():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    rgb = np.zeros((100, 180, 3), np.uint8)
    p = Painter(
        compiled(score(), burned=True),
        burned=True,
        segment=lambda f: np.ones((32, 32), np.float32),
    )
    out, total, seen = p.paint(rgb, 2.8)
    assert total > 0 and seen == 0 and not out.any()
    p.segment = lambda f: np.zeros((32, 32), np.float32)
    out, _, seen = p.paint(rgb, 2.8)
    assert seen > 0 and out.any() and not out[79:].any()
    assert not p.paint(rgb, 0.2)[0].any()


def test_lens_interpolation():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    s = score()
    p = Painter(
        Score(concept="", passages=[s.passages[0].model_copy(update={"layers": []})]),
        burned=False,
    )
    rgb = np.zeros((128, 128, 3), np.uint8)
    rgb[:, 20:23] = 255
    assert np.array_equal(p.paint(rgb, 1)[0], rgb)
    assert not np.array_equal(p.paint(rgb, 2.5)[0], rgb)


def test_contract_round_trip():
    s = score()

    def call(content):
        assert len(content) == 2 and "camera_allowed" in content[0]["text"]
        return s.model_dump(mode="json")

    assert (
        request_score(
            [NS(start=1, end=4, text="tick")],
            [(1, b"\xff\xd8")],
            [],
            portrait=False,
            burned=False,
            call=call,
        )
        == s
    )


def test_lens_window_continuity():
    shot = NS(start=0, end=8, focus=None)
    left = NS(start=0, end=2, focus=(0.5, 0.5))
    right = NS(start=2, end=6, focus=(0.52, 0.5))

    def accepted(*windows):
        return (
            compile_score(score(), [NS(start=1)], [shot], windows=windows, burned=False)
            .passages[0]
            .camera
        )

    assert accepted(left, right)
    assert not accepted(left)
    right.start = 2.2
    assert not accepted(left, right)
    right.start = 2
    right.focus = (0.85, 0.5)
    assert not accepted(left, right)


def test_lens_pass_is_text_only_and_rechecks_reservations():
    from backend.services.studio.automotion.choreography import request_lenses

    s = score()
    proposal = s.passages[0].model_copy(update={"layers": []})

    def call(parts):
        assert len(parts) == 1 and parts[0]["type"] == "text"
        return Score(concept="", passages=[proposal]).model_dump(mode="json")

    windows = [NS(start=0, end=6, focus=(0.5, 0.5))]
    cues = [NS(start=1, text="one")]
    result = request_lenses(
        Score(concept="keep", passages=[]), cues, windows, call=call
    )
    assert result.concept == "keep" and result.passages == [proposal]
    assert not compiled(result, reserved=[(2, 3)]).passages
    assert request_lenses(s, cues, windows, call=None) == s

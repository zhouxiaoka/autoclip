import pytest
from PIL import Image

from backend.services.studio.automotion.visual_selection import select, shortlist

CUES = [(i, i + 5, "There is a pump.") for i in range(0, 200, 5)]
PICK = {
    "row": 0,
    "first": 0,
    "last": 5,
    "anchor": "pump",
    "changes": ["fill", "drain"],
    "missing": "level",
}


def frame(t):
    assert 0 < t < 200
    return Image.new("RGB", (8, 4))


def test_selection():
    def ask(prompt, sheet):
        assert sheet.size == (1024, 576)
        assert "pump" in prompt
        return PICK

    clip, choice = select(CUES, frame, ask)
    assert clip == CUES[:6] and choice.anchor == "pump"
    assert select(CUES, frame, lambda *_: {"skip": True}) is None
    assert select(CUES[:3], None, None) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"row": 8},
        {"last": 10},
        {"last": 1},
        {"first": -1},
        {"first": 7},
        {"row": True},
    ],
)
def test_bad_bounds(bad):
    with pytest.raises(ValueError):
        select(CUES, frame, lambda *_: {**PICK, **bad})


def test_source():
    with pytest.raises(ValueError):
        shortlist(CUES + CUES)
    assert not shortlist([(0, 24, "One."), (40, 65, "Two.")])
    late = CUES[:20] + [
        (
            i,
            i + 5,
            "Water flows from a pump into another pump because pressure increases.",
        )
        for i in range(100, 200, 5)
    ]
    start, stop = shortlist(late)[0]
    assert start <= 20 < stop  # first complete window spanning the transition

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from backend.services.studio.automotion import tracking
from backend.services.studio.automotion.detail import Details, refine
from backend.services.studio.automotion.evidence import Panel
from backend.services.studio.automotion.graphics import diagram, source_palette
from backend.services.studio.automotion.staging import Direction
from backend.services.studio.automotion.visual_search import descriptor, diversify


def test_real_motion_and_occlusion():
    rng = np.random.default_rng(42)
    object_pixels = rng.integers(0, 255, size=(64, 64), dtype=np.uint8)
    frames = []
    for i in range(55):
        im = np.zeros((120, 240), np.uint8)
        if i < 44:
            im[30:94, 20 + 2 * i : 84 + 2 * i] = object_pixels
        frames.append(im)
    track = tracking.follow(frames, 20, (92, 62))
    assert 0 in track and 40 in track and 44 not in track
    assert max(abs(x - 52 - 2 * i) for i, (x, y) in track.items()) < 1
    assert not tracking.follow(frames, 50, (92, 62))


def test_only_verified_free_insert():
    stage = {"events": [{"start": 1, "end": 5}]}
    result = Details(
        landmarks=[], use_inserts=["x", "forged", "y"], rationale="evidence"
    )
    verified = [
        {"scene": "x", "output": 4.8, "duration": 2},
        {"scene": "y", "output": 6, "duration": 1.5},
    ]
    refine(stage, Direction(framing=[], decisions=[]), verified, result)
    assert stage["events"][1:] == [
        {"scene": "y", "start": 6, "end": 7.5, "use": "insert", "side": "below"}
    ]


def test_colors_and_safe_marks():
    one = np.full((96, 96, 3), (40, 60, 150), np.uint8)
    two = one[:, :, ::-1].copy()
    assert source_palette(one) != source_palette(two)
    assert descriptor(one) @ descriptor(two) < 0.3
    raw = {
        "scene": "beat",
        "reason": "show shape",
        "lettering": "serif",
        "marks": [
            {
                "kind": "dot",
                "points": [[90, 90]],
                "size": 10,
                "color": "#88ABFF",
                "at": 0,
            }
        ],
    }
    p = Panel.model_validate(raw)
    assert diagram(p, 1).getpixel((90, 90)) == (136, 171, 255)
    raw["marks"][0]["color"] = "url(foo)"
    with pytest.raises(ValueError):
        Panel.model_validate(raw)


def test_visual_only_candidates_exclude_source(monkeypatch):
    class Video:
        def isOpened(self):
            return True

        def set(self, prop, t):
            self.t = t

        def read(self):
            f = np.full((80, 128, 3), (180, 20, 30), np.uint8)
            f[:, : 20 + int(self.t / 1000) % 80] = (20, 20, 200)
            return True, f

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", lambda _: Video())
    found = diversify(
        "test",
        SimpleNamespace(scenes=[SimpleNamespace(id="x", start=5, end=16)]),
        90,
        [],
    )
    assert found and all(
        x["origin"] == "visual" and (x["start"] + 2.4 <= 5 or x["start"] >= 16)
        for x in found
    )


@pytest.mark.parametrize("selected", [None, 99, 0])
def test_grounding_requires_a_confirmed_feature(selected):
    gray = np.zeros((100, 180), np.uint8)
    cv2.rectangle(gray, (74, 40), (95, 60), 255, -1)
    item = SimpleNamespace(x=0.5, y=0.5, label="edge", reason="center")
    record = {}
    assert tracking.locate(gray, item, None, record) is None
    point = tracking.locate(
        gray, item, lambda content: {"point": selected, "reason": "review"}, record
    )
    assert record["grounding"]["point"] == selected
    if selected == 0:
        assert 74 <= point[0] <= 95 and 40 <= point[1] <= 60
    else:
        assert point is None

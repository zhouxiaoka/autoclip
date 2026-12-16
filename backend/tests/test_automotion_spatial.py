from types import SimpleNamespace

import pytest
from PIL import Image

from backend.services.studio.automotion.spatial import alloy, block, camera


def shot():
    return {"start": 0, "end": 3, "baked": False}


def test_synchronous_pair():
    frame = shot()
    block(
        {"frames": [frame], "events": []},
        SimpleNamespace(scenes=[]),
        {"pairs": [{"id": 0, "upper": 0.25, "lower": 0.75, "why": "two parts"}]},
    )
    v = Image.new("RGB", (720, 404), "red")
    v.paste("blue", (360, 0, 720, 404))
    for t in (0, 1, 2.9):
        result = camera(v, frame, t)
        assert result.size == (720, 1280)
        assert result.getpixel((360, 320)) == (255, 0, 0)
        assert result.getpixel((360, 960)) == (0, 0, 255)


def test_preserve_baked_track_and_fast_shot():
    frames = [shot(), shot(), shot()]
    frames[0]["baked"] = True
    frames[2]["end"] = 0.3
    block(
        {"frames": frames, "events": [{"shot": 1, "use": "detail"}]},
        SimpleNamespace(scenes=[]),
        {
            "moves": [
                {"id": i, "start": 0.3, "end": 0.6, "why": "pan"} for i in range(3)
            ]
        },
    )
    assert all("camera" not in f for f in frames)


@pytest.mark.parametrize("spoken", ["25%", "125%", "-25%", "0.25%", "unknown"])
def test_fraction_requires_exact_spoken_share(spoken):
    e = {"scene": "a", "title": {"hero": "25%", "context": "of sales"}}
    d = SimpleNamespace(scenes=[SimpleNamespace(id="a", evidence=spoken)])
    block(
        {"frames": [], "events": [e]}, d, {"shares": [{"scene": "a", "value": "25%"}]}
    )
    assert e.get("fraction") == (0.25 if spoken == "25%" else None)


def test_ring_is_open_and_lit():
    a = alloy(0.25, 0)
    assert a.getpixel((135, 135))[3] == 0
    assert a.getpixel((235, 135))[3] == 255
    assert a.tobytes() != alloy(0.25, 0.8).tobytes()

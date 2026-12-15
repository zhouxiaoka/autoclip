from types import SimpleNamespace

import pytest
from PIL import Image

from backend.services.studio.automotion.photo import apply_plan
from backend.services.studio.automotion.staging import composite


def setup_shot():
    frame = {"start": 0, "end": 5, "left": 0, "right": 1, "baked": False}
    return {"frames": [frame], "events": [], "photographic": True}


@pytest.mark.parametrize("hero", ["80%", "50%", "50%\nX"])
def test_titles_only_in_approved_windows(hero):
    stage = setup_shot()
    stage["events"] = [
        {"scene": "a", "use": "diagram", "start": 0, "end": 4, "side": "above"}
    ]
    draft = SimpleNamespace(scenes=[SimpleNamespace(id="a", evidence="50% of sales")])
    title = {
        "scene": "a",
        "hero": hero,
        "context": "of sales",
        "placement": "top",
        "align": "left",
        "face": "display",
    }
    apply_plan(stage, draft, {"shots": [], "titles": [title]})
    assert ("title" in stage["events"][0]) == (hero == "50%")
    assert composite(Image.new("RGB", (720, 404)), stage, None, 2, [], []).size == (
        720,
        1280,
    )


def test_protected_and_invalid_crops():
    stage = setup_shot()
    frame = stage["frames"][0]
    plan = {"shots": [{"id": 0, "left": 0.2, "right": 0.5, "focus": 0.3}], "titles": []}
    draft = SimpleNamespace(scenes=[])
    frame["baked"] = True
    apply_plan(stage, draft, plan)
    assert "crop" not in frame
    frame["baked"] = False
    plan["shots"][0]["focus"] = 0.9
    apply_plan(stage, draft, plan)
    assert "crop" not in frame
    plan["shots"][0]["focus"] = 0.4
    apply_plan(stage, draft, plan)
    assert frame["crop"]["focus"] == 0.4


def test_photographic_insert_and_tracked_zoom():
    stage = setup_shot()
    stage["events"] = [{"use": "insert", "start": 0, "end": 2}]
    video = Image.new("RGB", (720, 404), "red")
    data = Image.new("RGB", video.size, "blue").tobytes()
    assert composite(video, stage, None, 0, [], [(0, data)]).getpixel((360, 640)) == (
        0,
        0,
        255,
    )
    video.paste((255, 255, 255), (100, 160, 170, 244))
    stage["events"] = [
        {"use": "detail", "start": 0, "end": 2, "points": [[0.19, 0.5]] * 50}
    ]
    assert composite(video, stage, None, 1, [], []).getpixel((360, 640)) == (
        255,
        255,
        255,
    )


def test_director_sees_three_views_and_only_selected_windows(monkeypatch):
    import base64
    import io

    import numpy as np

    from backend.services.studio.automotion import photo

    class Stream:
        def set(self, prop, n):
            self.n = n

        def read(self):
            return True, np.full((120, 160, 3), self.n, np.uint8)

        def release(self):
            pass

    stage = setup_shot()
    stage["events"] = [
        {"use": "insert", "scene": "unused"},
        {"use": "diagram", "scene": "selected", "start": 0, "end": 3},
    ]
    monkeypatch.setattr(photo.cv2, "VideoCapture", lambda path: Stream())

    def inspect(content):
        assert "selected" in content[0]["text"] and "unused" not in content[0]["text"]
        raw = base64.b64decode(content[1]["image_url"]["url"].split(",")[1])
        img = Image.open(io.BytesIO(raw))
        assert img.size == (960, 180)
        assert (
            img.getpixel((100, 100))
            < img.getpixel((420, 100))
            < img.getpixel((740, 100))
        )
        return {"shots": [], "titles": []}

    assert (
        photo.direct("test", stage, SimpleNamespace(scenes=[]), [], inspect)["titles"]
        == []
    )

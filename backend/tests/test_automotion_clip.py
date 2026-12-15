import json
import shutil
import subprocess

import pytest

from backend.services.studio.automotion.clip_design import Cue, validate_design
from backend.services.studio.automotion.clip_package import package
from backend.services.studio.automotion.clip_render import caption_pages


@pytest.fixture
def design():
    return {
        "title": ["Title"],
        "deck": "",
        "rationale": "",
        "framing": "wide",
        "center": 0.5,
        "ink": "#ffffff",
        "accent": "#ffffff",
        "caption_font": "sans",
        "scenes": [
            {
                "start": 0,
                "end": 3,
                "reason": "",
                "zone": "top",
                "layers": [
                    {
                        "text": "10 people",
                        "x": 0.5,
                        "y": 0.5,
                        "size": 60,
                        "font": "sans",
                        "color": "#ffffff",
                        "delay": 0,
                        "dx": 0,
                        "dy": 0,
                    }
                ],
            }
        ],
    }


def test_local_number_and_bounds(design):
    cues = [Cue(start=0, end=3, text="10"), Cue(start=3, end=4, text="11")]
    assert validate_design(design, cues, 4).scenes
    layer = design["scenes"][0]["layers"][0]
    for field, value in [
        ("text", "11"),
        ("x", float("nan")),
        ("y", 2),
        ("html", "<b>"),
        ("color", "red"),
    ]:
        old = layer.copy()
        layer[field] = value
        with pytest.raises(ValueError):
            validate_design(design, cues, 4)
        layer.clear()
        layer.update(old)
    design["scenes"] *= 2
    with pytest.raises(ValueError):
        validate_design(design, cues, 6)


def test_cue_overlap():
    pages = caption_pages(
        [Cue(start=0, end=2, text="one"), Cue(start=1.92, end=3, text="two")]
    )
    assert pages[0][1] == pages[1][0] == 1.92


def test_explicit_consent(tmp_path):
    with pytest.raises(ValueError, match="exactly one"):
        package(None, None, tmp_path)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
@pytest.mark.parametrize("framing", ["wide", "portrait"])
def test_replay(tmp_path, design, framing, monkeypatch):
    from backend.services.studio import intelligence

    monkeypatch.setattr(
        intelligence,
        "vision_call",
        lambda *a, **kw: pytest.fail("unexpected cloud call"),
    )
    src = tmp_path / "input.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=320x180:r=5:d=3",
            "-c:v",
            "libx264",
            str(src),
        ],
        check=True,
    )
    captions = tmp_path / "speech.json"
    captions.write_text(json.dumps([{"start": 0, "end": 3, "text": "10 people"}]))
    plan = tmp_path / "design.json"
    design["framing"] = framing
    plan.write_text(json.dumps(design))
    result = package(src, captions, tmp_path / "out", replay=plan)
    import cv2

    video = cv2.VideoCapture(str(result))
    try:
        assert video.get(7) == 15
        video.set(1, 6)
        ok, frame = video.read()
        assert ok and frame.shape == (1280, 720, 3) and frame[:390].max() > 160
    finally:
        video.release()

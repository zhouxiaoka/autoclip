import json
import shutil
import subprocess

import cv2
import numpy as np
import pytest

from backend.services.studio.automotion.clip_camera import (
    Shot,
    compose,
    pose,
    validate_shots,
)
from backend.services.studio.automotion.clip_package import package


def shot(x, start=0, **extra):
    return Shot(
        start=start,
        reason="Follow the speaker",
        path=[(0, x, 0.5, 1), (1, x, 0.5, 1)],
        caption_y=0.75,
        **extra,
    )


def test_camera_cut_and_two_up():
    frame = np.zeros((180, 320, 3), np.uint8)
    frame[:, :160] = 255
    shots = [shot(0.2), shot(0.8, 1), shot(0.2, 2, secondary=shot(0.8).path)]
    validate_shots(shots, 3)
    assert compose(frame, shots, 0.999, 3)[0].min() == 255
    assert compose(frame, shots, 1, 3)[0].max() == 0
    image, caption = compose(frame, shots, 2, 3)
    assert image.shape == (1280, 720, 3) and caption == 960
    assert image[320, 360, 0] == 255 and image[960, 360, 0] == 0


def test_path_interpolation_and_rejection():
    keys = [(0, 0.2, 0.4, 1), (0.5, 0.6, 0.5, 0.7), (1, 0.6, 0.5, 0.7)]
    assert pose(keys, 0.25) == pytest.approx((0.4, 0.45, 0.85))
    assert pose(keys, 0.5) == pose(keys, 1)
    for path in [
        keys[1:],
        keys[:-1],
        keys[::-1],
        keys[:2] + keys[1:],
        [keys[0], (1, 0.2, 0.4, float("nan"))],
    ]:
        with pytest.raises(ValueError):
            Shot.model_validate({**shot(0.5).model_dump(), "path": path})
    for shots in [
        [shot(0.5, 0.1)],
        [shot(0.5), shot(0.5, 0.39)],
        [shot(0.5), shot(0.2, 2.8)],
    ]:
        with pytest.raises(ValueError):
            validate_shots(shots, 3)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_camera_pipeline(tmp_path, monkeypatch):
    from backend.services.studio import intelligence

    src = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=320x180:r=10:d=3,drawbox=w=160:h=180:color=white:t=fill",
            "-c:v",
            "libx264",
            str(src),
        ],
        check=True,
    )
    captions = tmp_path / "speech.json"
    captions.write_text(json.dumps([{"start": 0, "end": 3, "text": "Hello"}]))

    def direct(content, *, allow_frame_stepdown):
        assert not allow_frame_stepdown and "Hello" in content[0]["text"]
        assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        return {
            "title": ["Demo"],
            "deck": "x" * 43,
            "rationale": "Switch sides",
            "ink": "#FFFFFF",
            "accent": "#FFFFFF",
            "caption_font": "sans",
            "framing": "portrait",
            "center": 0.5,
            "scenes": [],
            "shots": [shot(0.2).model_dump(), shot(0.8, 1.5).model_dump()],
        }

    monkeypatch.setattr(intelligence, "vision_call", direct)
    output = package(src, captions, tmp_path / "out", send_to_model=True)
    cap = cv2.VideoCapture(str(output))
    try:
        assert cap.get(7) == 30
        assert cap.read()[1][300, 360, 0] > 230
        cap.set(1, 15)
        assert cap.read()[1][300, 360, 0] < 20
    finally:
        cap.release()

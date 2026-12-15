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


def test_protected_crop_is_retained_through_pan():
    from backend.services.studio.automotion.clip_camera import projected_frame

    frame = np.zeros((180, 320, 3), np.uint8)
    frame[45:55, 32:40] = 255
    s = Shot(
        start=0,
        reason="Label",
        caption_y=0.75,
        protect=(0.1, 0.25, 0.85, 0.5),
        path=[(0, 0.1, 0.3, 0.7), (1, 0.9, 0.7, 0.95)],
    )
    for t in (0, 0.8, 1.9):
        out, _, project = projected_frame(frame, [s], t, 2)
        x, y = project(36 / 320, 50 / 180)
        assert out[round(y), round(x), 0] > 220
        assert 0 < project(0.85, 0.5)[0] < 720
    with pytest.raises(ValueError):
        shot(0.2, protect=(0.8, 0.1, 0.2, 0.5))
    with pytest.raises(ValueError):
        shot(0.2, protect=(0.1, 0.1, 0.2, 0.5), secondary=shot(0.7).path)


def test_continuity_respects_large_changes():
    from backend.services.studio.automotion.clip_camera import continuous_shots

    shots = [shot(0.4), shot(0.41, 1), shot(0.8, 2)]
    joined = continuous_shots(shots)
    assert joined[1].path[0][1] == 0.4 and joined[2].path[0][1] == 0.8
    assert shots[1].path[0][1] == 0.41


def test_source_path_moves_with_lens():
    from backend.services.studio.automotion.clip_camera import projected_frame
    from backend.services.studio.automotion.clip_design import Stroke, validate_design
    from backend.services.studio.automotion.clip_render import animated_points, paint

    s = Shot(
        start=0,
        reason="pan",
        caption_y=0.78,
        path=[(0, 0.45, 0.5, 1), (1, 0.55, 0.5, 1)],
    )
    stroke = Stroke(
        points=[(0.5, 0.36), (0.5, 0.5)],
        target=[(0.5, 0.36), (0.5, 0.6)],
        delay=0,
        width=7,
        color="#FFFFFF",
    )
    assert animated_points(stroke, 2.8, 3)[1] == (0.5, 0.6)
    with pytest.raises(ValueError):
        Stroke.model_validate({**stroke.model_dump(), "fill": True})
    with pytest.raises(ValueError):
        Stroke.model_validate({**stroke.model_dump(), "target": [(0.1, 0.1)] * 3})
    raw = {
        "title": ["Title"],
        "deck": "",
        "rationale": "",
        "ink": "#FFFFFF",
        "accent": "#FFFFFF",
        "caption_font": "sans",
        "framing": "portrait",
        "center": 0.5,
        "shots": [s.model_dump()],
        "scenes": [
            {
                "start": 0,
                "end": 3,
                "zone": "source",
                "reason": "test",
                "layers": [
                    {
                        "text": "a",
                        "x": 0.5,
                        "y": 0.2,
                        "font": "sans",
                        "size": 30,
                        "delay": 0,
                        "dx": 0,
                        "dy": 0,
                        "color": "#FFFFFF",
                    }
                ],
                "paths": [stroke.model_dump()],
            }
        ],
    }
    plan = validate_design(raw, [], 3)
    for t in (1, 2):
        frame, cy, project = projected_frame(
            np.zeros((180, 320, 3), np.uint8), plan.shots, t, 3
        )
        pixels = np.frombuffer(
            paint(frame, t, plan, [], cy, project), dtype=np.uint8
        ).reshape(frame.shape)
        x, y = project(0.5, 0.42)
        assert pixels[round(y), round(x), 0] > 200 and pixels[round(y), 360, 0] == 0
    raw["shots"].append(shot(0.8, 2).model_dump())
    with pytest.raises(ValueError, match="continuous"):
        validate_design(raw, [], 3)

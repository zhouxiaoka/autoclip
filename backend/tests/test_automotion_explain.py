import pytest

from backend.services.studio.automotion.clip_package import package
from backend.services.studio.automotion.free_scene import Film


def decision(native, events=None):
    return Film.model_validate(
        {"intent": "story", "native": native, "events": events or []}
    ).check([], 10)


def test_existing_dialogue_has_one_caption_track():
    film = decision([[0, 3], [6, 10]])
    assert film.uses_native(0) and film.uses_native(2.99)
    assert not film.uses_native(3)
    assert film.uses_native(6)
    assert not Film(intent="original", events=[]).uses_native(0)


@pytest.mark.parametrize("native", [[[0, 0]], [[0, 2], [1, 4]], [[4, 11]], [[3, 1]]])
def test_invalid_native_ranges(native):
    with pytest.raises(ValueError):
        decision(native)


def test_cutaway_boundaries():
    event = {
        "start": 2,
        "end": 5,
        "takeover": True,
        "reason": "motion",
        "svg": "<circle id='p' r='20'/>",
        "moves": [{"id": "p", "at": 0, "duration": 1, "x": 200}],
    }
    film = decision([[0, 2], [5, 10]], [event])
    assert film.takes_over(2) and not film.takes_over(5)
    with pytest.raises(ValueError):
        decision([[1, 3]], [event])


def test_explain_requires_explicit_mode():
    with pytest.raises(ValueError):
        package(None, None, None, replay=True, explain=True, free_design=True)


def test_explain_hides_only_matching_spans(tmp_path, monkeypatch):
    import json
    import shutil
    import subprocess

    import cv2

    from backend.services.studio import intelligence

    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    src = tmp_path / "input.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=320x180:r=10:d=3",
            "-c:v",
            "libx264",
            str(src),
        ],
        check=True,
    )
    cues = tmp_path / "cues.json"
    cues.write_text(json.dumps([{"start": 0, "end": 3, "text": "speaker"}]))
    plan = tmp_path / "camera.json"
    plan.write_text(
        json.dumps(
            {
                "title": ["Test"],
                "deck": "",
                "rationale": "",
                "framing": "wide",
                "center": 0.5,
                "ink": "#ffffff",
                "accent": "#ffffff",
                "caption_font": "sans",
                "scenes": [],
                "shots": [
                    {
                        "start": 0,
                        "reason": "test",
                        "caption_y": 0.8,
                        "path": [[0, 0.5, 0.5, 1.2], [1, 0.5, 0.5, 1.2]],
                    }
                ],
            }
        )
    )
    calls = []

    def respond(content, *, allow_frame_stepdown):
        assert not allow_frame_stepdown and len(content) == 3
        assert all(
            s["image_url"]["url"].startswith("data:image/jpeg") for s in content[1:]
        )
        calls.append(True)
        return {"intent": "listen", "native": [[0, 1.5]], "events": []}

    monkeypatch.setattr(intelligence, "vision_call", respond)
    result = package(src, cues, tmp_path / "out", replay=plan, explain=True)
    again = package(
        src,
        cues,
        tmp_path / "local",
        replay=plan,
        free_replay=result.parent / "free.json",
    )
    assert calls == [True]
    for p in [result, again]:
        c = cv2.VideoCapture(str(p))
        try:
            for i, caption in [(6, False), (22, True)]:
                c.set(1, i)
                ok, f = c.read()
                assert ok and bool(f.max() > 150) == caption
        finally:
            c.release()


def test_approved_never_obscures_dialogue():
    event = {
        "start": 2,
        "end": 5,
        "reason": "motion",
        "svg": "<circle id='p' r='20'/>",
        "moves": [{"id": "p", "at": 0, "duration": 1, "x": 200}],
    }
    old = decision([], [event])
    assert decision([[0, 4]]).retain(old, [], 10).events == []
    assert old.retain(old, [], 10).events == old.events
    assert decision([]).retain(old, [], 10).events == old.events


def test_chart_separator():
    import numpy as np

    from backend.services.studio.automotion.panels import boundary, stack

    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    assert boundary(frame) is None
    frame[:, 288:] = 240
    split = boundary(frame)
    assert split is not None and abs(split - 288) < 6
    result = stack(frame, split)
    assert result.shape == (1280, 720, 3)
    assert result[:560].max() == 0
    assert result[600:680].max() < 30
    assert result[800:, 100:].min() > 200

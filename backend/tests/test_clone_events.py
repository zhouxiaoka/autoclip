from backend.services.studio.templates.cloner_parts import reference_motion


def test_long_sheet_covers_late_transition(tmp_path):
    import io
    import subprocess

    from PIL import Image

    video = tmp_path / "transition.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=120x200:r=10:d=6",
            "-vf",
            "drawbox=color=yellow:t=fill:enable='gte(t,4)'",
            str(video),
        ],
        check=True,
    )
    sheet = Image.open(io.BytesIO(reference_motion.timing_sheet(video)))
    assert sheet.size == (2400, 1440)
    assert sheet.getpixel((120, 1320))[0] > 200


def test_observations_require_independent_events():
    from backend.services.studio.templates.cloner_parts.rhythm import temporal_profile

    event = {"line": 5, "onset": 7, "side": "above", "height": 0.08}
    pop = {"start": 2, "settled": 4}
    result = temporal_profile(
        {"icons": [event, event, {"line": 60, "onset": 61}], "pops": [pop, pop]}
    )
    assert not result.get("emoji_height")
    assert result["emoji_delay_ms"] == result["word_pop_ms"] == 0
    icons = [
        {**event, "line": i, "onset": i + 2, "side": s}
        for i, s in zip([5, 20, 35, 49], ["above", "below"] * 2)
    ]
    observed = temporal_profile(
        {"icons": icons, "pops": [pop, {"start": 42, "settled": 44}]}
    )
    assert observed["emoji_sides"] == ["above", "below"]
    assert observed["emoji_height"] == 0.08
    assert observed["emoji_delay_ms"] == observed["word_pop_ms"] == 200


def test_only_persistent_heading_survives(tmp_path, monkeypatch):
    from PIL import Image, ImageDraw

    from backend.services.studio.templates import cloner

    paths = []
    for i in range(6):
        frame = Image.new("RGB", (135, 240))
        if i == 0:
            ImageDraw.Draw(frame).rectangle((15, 21, 100, 26), fill="#66FF00")
        paths.append(tmp_path / f"{i}.png")
        frame.save(paths[-1])
    monkeypatch.setattr(reference_motion, "timing_sheet", lambda _: b"sheet")
    monkeypatch.setattr(reference_motion, "analyze", lambda *_: [])
    raw = {
        "layers": [
            {
                "role": "title",
                "color": "#66FF00",
                "y": 0.1,
                "width_scale": 0.7,
                "track_em": 0.02,
                "uppercase": True,
            },
            {"role": "kicker", "y": 0.15},
        ],
        "caption_italic": True,
        "depth_enabled": True,
    }

    def infer():
        return cloner.infer_blueprint(
            frames=paths, reference_video=tmp_path / "ref", vision_caller=lambda _: raw
        )

    bp = infer()
    assert not bp.layers and not bp.depth_enabled
    paths[1] = paths[0]
    raw["depth_frames"] = [2, 4]
    bp = infer()
    assert len(bp.layers) == 2 and bp.depth_enabled and bp.caption_spec.font.italic
    assert bp.layers[0].track_em == 0.02 and bp.layers[0].width_scale == 0.7


def test_benchmark_does_not_leak_creators_or_reposts():
    import pytest

    from scripts.benchmark_style_clone import verify_groups

    cases = {"a": "dev", "b": "holdout"}
    a = {
        "creator": "alice",
        "source": "vid1",
        "edit_family": "talk",
        "used_for_tuning": True,
    }
    b = {
        "creator": "bob",
        "source": "vid2",
        "edit_family": "essay",
        "used_for_tuning": False,
    }
    verify_groups(cases, {"a": a, "b": b})
    for key, value in a.items():
        with pytest.raises(ValueError):
            verify_groups(cases, {"a": a, "b": {**b, key: value}})

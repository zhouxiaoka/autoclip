"""Unit & ffmpeg integration tests for pre-caption `layered` cutaway hook (v1.8.3 Beta)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.services.studio.automotion.studio_bridge import (
    CutawayInterval,
    LayeredFrameClock,
    apply_layered_cutaway_before_captions,
)
from backend.services.studio.jobs import apply_layered_cutaway_hook


def _ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _make_color_clip(path: Path, color: str, *, duration: float, fps: int = 30, with_audio: bool = False) -> None:
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=320x180:r={fps}:d={duration}",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps)]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)


def _probe_streams(path: Path) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        text=True,
    )
    return json.loads(out)


def _sample_rgb_at(path: Path, t_sec: float) -> tuple[int, int, int]:
    raw = subprocess.check_output(
        [
            "ffmpeg", "-v", "error", "-ss", f"{t_sec:.3f}", "-i", str(path),
            "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
    )
    assert len(raw) >= 3
    return raw[0], raw[1], raw[2]


@pytest.mark.skipif(not _ffmpeg_available(), reason="ffmpeg/ffprobe not installed")
def test_live_cutaway_live_exact_frame_splice_preserves_audio_duration_and_single_caption_pass(tmp_path):
    live_plate = tmp_path / "live_plate.mp4"
    cutaway_clip = tmp_path / "cutaway.mp4"
    substituted = tmp_path / "substituted_plate.mp4"
    final_out = tmp_path / "final_captioned.mp4"

    _make_color_clip(live_plate, "blue", duration=3.0, fps=30, with_audio=True)
    _make_color_clip(cutaway_clip, "green", duration=1.0, fps=30, with_audio=False)
    orig_bytes = live_plate.read_bytes()

    caption_calls: list[tuple[Path, Path]] = []

    def fake_single_caption_pass(in_plate: Path, out_mp4: Path):
        caption_calls.append((in_plate, out_mp4))
        shutil.copy2(in_plate, out_mp4)

    res = apply_layered_cutaway_hook(
        live_plate_path=live_plate,
        output_path=substituted,
        final_output_path=final_out,
        intervals=[{"start": 30, "end": 60, "video_path": str(cutaway_clip), "shot": "s1", "asset_ref": "approved_streamlines"}],
        clock={"fps_num": 30, "fps_den": 1, "frames": 90, "width": 320, "height": 180},
        stage="layered",
        caption_owner="html_template",
        enabled=True,
        caption_pass_fn=fake_single_caption_pass,
    )

    assert res.outcome == "applied"
    assert res.stage == "layered"
    assert res.caption_owner == "html_template"
    assert res.output_path == substituted
    assert res.original_plate_path == live_plate
    assert len(res.applied_intervals) == 1
    assert res.to_receipt_meta()["automotion_fallback"] is False

    # Original unenhanced live plate must remain completely untouched
    assert live_plate.read_bytes() == orig_bytes

    # Unique caption_owner pass invoked exactly once on the substituted plate
    assert caption_calls == [(substituted, final_out)]
    assert final_out.is_file()

    # Probe exact video+audio preservation
    info = _probe_streams(final_out)
    v_streams = [s for s in info["streams"] if s["codec_type"] == "video"]
    a_streams = [s for s in info["streams"] if s["codec_type"] == "audio"]
    assert len(v_streams) == 1
    assert len(a_streams) == 1
    dur = float(info["format"]["duration"])
    assert 2.85 <= dur <= 3.15

    # Verify live (blue) -> cutaway (green) -> live (blue) frame boundaries
    r0, g0, b0 = _sample_rgb_at(final_out, 0.5)
    r1, g1, b1 = _sample_rgb_at(final_out, 1.5)
    r2, g2, b2 = _sample_rgb_at(final_out, 2.5)
    assert b0 > 180 and g0 < 80, (r0, g0, b0)
    assert g1 > 100 and b1 < 80, (r1, g1, b1)
    assert b2 > 180 and g2 < 80, (r2, g2, b2)


def test_packaged_stage_rejects_cutaway_and_stays_live(tmp_path):
    live_plate = tmp_path / "flat_packaged.mp4"
    live_plate.write_bytes(b"fake-flat-mp4")
    cutaway = tmp_path / "cutaway.mp4"
    cutaway.write_bytes(b"fake-cutaway")

    res = apply_layered_cutaway_hook(
        live_plate_path=live_plate,
        output_path=tmp_path / "out.mp4",
        intervals=[{"start": 10, "end": 40, "video_path": str(cutaway)}],
        clock={"fps_num": 30, "fps_den": 1, "frames": 90, "width": 1920, "height": 1080},
        stage="packaged",
        enabled=True,
    )
    assert res.outcome == "preserved"
    assert res.stage == "packaged"
    assert res.reason == "packaged_stage_live_only"
    assert res.output_path == live_plate
    assert res.applied_intervals == ()


def test_disabled_flag_is_noop_zero_behavior_change(tmp_path):
    live_plate = tmp_path / "live.mp4"
    live_plate.write_bytes(b"live")
    res = apply_layered_cutaway_hook(
        live_plate_path=live_plate,
        output_path=tmp_path / "out.mp4",
        intervals=[{"start": 10, "end": 40, "video_path": str(tmp_path / "missing.mp4")}],
        clock={"fps_num": 30, "fps_den": 1, "frames": 90, "width": 1920, "height": 1080},
        stage="layered",
        enabled=False,
    )
    assert res.outcome == "preserved"
    assert res.reason == "disabled"
    assert res.output_path == live_plate


def test_missing_asset_and_invalid_bounds_and_ffmpeg_error_silently_fallback(tmp_path):
    live_plate = tmp_path / "live.mp4"
    live_plate.write_bytes(b"live-bytes")
    clock = LayeredFrameClock(fps_num=30, fps_den=1, frames=90, width=320, height=180)

    # 1. Missing cutaway asset -> fallback
    r_missing = apply_layered_cutaway_before_captions(
        live_plate_path=live_plate,
        output_path=tmp_path / "out1.mp4",
        intervals=[CutawayInterval(start_frame=10, end_frame=40, video_path=tmp_path / "nope.mp4")],
        clock=clock,
        stage="layered",
        enabled=True,
    )
    assert r_missing.outcome == "fallback"
    assert r_missing.reason == "missing_cutaway_asset"
    assert r_missing.output_path == live_plate
    assert r_missing.to_receipt_meta()["automotion_fallback"] is True

    # 2. Overlapping intervals -> fallback
    c1 = tmp_path / "c1.mp4"
    c1.write_bytes(b"not-a-valid-mp4")
    r_overlap = apply_layered_cutaway_before_captions(
        live_plate_path=live_plate,
        output_path=tmp_path / "out2.mp4",
        intervals=[
            CutawayInterval(start_frame=10, end_frame=40, video_path=c1),
            CutawayInterval(start_frame=35, end_frame=60, video_path=c1),
        ],
        clock=clock,
        stage="layered",
        enabled=True,
    )
    assert r_overlap.outcome == "fallback"
    assert r_overlap.reason == "invalid_interval_bounds"

    # 3. Corrupted mp4 causing ffmpeg failure -> silent fallback + single caption pass still runs on live_plate
    caption_inputs: list[Path] = []
    r_err = apply_layered_cutaway_hook(
        live_plate_path=live_plate,
        output_path=tmp_path / "out3.mp4",
        final_output_path=tmp_path / "final3.mp4",
        intervals=[{"start": 10, "end": 40, "video_path": str(c1)}],
        clock=clock,
        stage="layered",
        enabled=True,
        caption_pass_fn=lambda inp, _out: caption_inputs.append(inp),
    )
    assert r_err.outcome == "fallback"
    assert r_err.output_path == live_plate
    assert caption_inputs == [live_plate]

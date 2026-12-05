"""v1.6.9 PR-6 (D#805 / D#804 / #787): Preserve source framerate (24/25/30/50/60fps) and scale bitrate proportionally."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.services import output_branding, publish_export, video_encoder as ve
from backend.services.studio import render, store
from backend.services.studio.models import Draft, Scene


@pytest.mark.parametrize(
    ("source_fps", "expected"),
    [
        (23.976, 24),
        (24.0, 24),
        (25.0, 25),
        (29.97, 30),
        (30.0, 30),
        (48.0, 50),
        (50.0, 50),
        (59.94, 60),
        (60.0, 60),
        (120.0, 60),
        (0.0, 30),
        (-10.0, 30),
        (None, 30),
        (float("nan"), 30),
        (5.0, 30),
    ],
)
def test_resolve_target_fps_snaps_to_standard_rates_and_caps_at_60(source_fps, expected):
    assert ve.resolve_target_fps(source_fps) == expected


def test_video_encoder_scales_bitrate_proportionally_with_fps():
    hw30 = ve.h264_args(1080, 1920, "h264_videotoolbox", fps=30)
    hw60 = ve.h264_args(1080, 1920, "h264_videotoolbox", fps=60)
    rate30 = int(hw30[hw30.index("-b:v") + 1])
    rate60 = int(hw60[hw60.index("-b:v") + 1])
    assert rate30 == int(1080 * 1920 * 30 * 0.13)
    assert rate60 == int(1080 * 1920 * 60 * 0.13)
    assert rate60 == rate30 * 2

    street30 = ve.packaging_h264_args(1080, 1920, visual="street", packaging="interview_zh", name="libx264", fps=30)
    street60 = ve.packaging_h264_args(1080, 1920, visual="street", packaging="interview_zh", name="libx264", fps=60)
    street24 = ve.packaging_h264_args(1080, 1920, visual="street", packaging="interview_zh", name="libx264", fps=24)
    assert int(street30[street30.index("-b:v") + 1]) == ve.STREET_INTERVIEW_BITRATE
    assert int(street60[street60.index("-b:v") + 1]) == ve.STREET_INTERVIEW_BITRATE * 2
    assert int(street24[street24.index("-b:v") + 1]) == ve.STREET_INTERVIEW_BITRATE


def _make_video(path: Path, *, fps: int, duration: float = 2.0, width: int = 640, height: int = 360) -> None:
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    subprocess.check_call(
        [
            get_ffmpeg_path(),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={width}x{height}:rate={fps}:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ]
    )


def test_render_preserves_60fps_source_with_outro_and_passes_decoded_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_VIDEO_ENCODER", "x264")
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    monkeypatch.setattr(output_branding, "OUTRO_DIR", tmp_path / "no-outro-asset")

    pid = "fps60"
    raw_dir = tmp_path / "projects" / pid / "raw"
    raw_dir.mkdir(parents=True)
    video = raw_dir / "input.mp4"
    _make_video(video, fps=60, duration=2.5)

    draft = Draft(
        id="d60",
        title="60fps clip",
        scenes=[Scene(id="s1", label="action", start=0.0, end=2.0)],
        aspect="portrait",
        layout="fit",
        subtitles=False,
    )
    result = render.render_draft(pid, video, draft, "job60", lambda _p: None, brand_outro=True)
    out = store.directory(pid) / "output" / "studio" / "job60.mp4"
    probed = publish_export._probe(out)
    assert result["outro_applied"] is True
    assert 58.0 <= probed["fps"] <= 62.0, probed


def test_render_60fps_main_track_composites_30fps_html_overlay_without_dropping_to_30fps(tmp_path, monkeypatch):
    from backend.services.studio import packaging_html
    from backend.services.studio.packaging_html import OverlayJob
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_VIDEO_ENCODER", "x264")
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")

    pid = "fps60_html"
    raw_dir = tmp_path / "projects" / pid / "raw"
    raw_dir.mkdir(parents=True)
    video = raw_dir / "input.mp4"
    _make_video(video, fps=60, duration=2.5)

    # Simulate a 30fps Playwright-captured RGBA overlay movie overlaid on a 60fps main video
    overlay_mov = tmp_path / "overlay30.mov"
    subprocess.check_call(
        [
            get_ffmpeg_path(),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x00000000:s=1080x1920:r=30:d=2.2,format=rgba",
            "-c:v",
            "qtrle",
            str(overlay_mov),
        ]
    )

    monkeypatch.setattr(
        packaging_html,
        "prepare_overlay",
        lambda *_a, **_k: OverlayJob(
            overlay_mov, "street", False, None, None, "ok", requested_template="street"
        ),
    )

    draft = Draft(
        id="d60_html",
        title="60fps html overlay clip",
        scenes=[Scene(id="s1", label="action", start=0.0, end=2.0)],
        aspect="portrait",
        layout="fit",
        subtitles=False,
    )
    render.render_draft(
        pid,
        video,
        draft,
        "job60_html",
        lambda _p: None,
        brand_outro=False,
        html_template="street",
    )
    out = store.directory(pid) / "output" / "studio" / "job60_html.mp4"
    probed = publish_export._probe(out)
    assert 58.0 <= probed["fps"] <= 62.0, probed


def test_render_preserves_24fps_source_without_upsampling_to_30(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_VIDEO_ENCODER", "x264")
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")

    pid = "fps24"
    raw_dir = tmp_path / "projects" / pid / "raw"
    raw_dir.mkdir(parents=True)
    video = raw_dir / "input.mp4"
    _make_video(video, fps=24, duration=2.5)

    draft = Draft(
        id="d24",
        title="24fps clip",
        scenes=[Scene(id="s1", label="cinema", start=0.0, end=2.0)],
        aspect="original",
        layout="fit",
        subtitles=False,
    )
    render.render_draft(pid, video, draft, "job24", lambda _p: None, brand_outro=False)
    out = store.directory(pid) / "output" / "studio" / "job24.mp4"
    probed = publish_export._probe(out)
    assert 23.0 <= probed["fps"] <= 25.0, probed


def test_creator_pack_base_graph_preserves_60fps_and_30fps_event_timing():
    from backend.services.studio import creator_pack as cp_mod

    plan = cp_mod.resolve_render_plan(
        theme_id="wasted",
        layout_id="full",
        duration_frames=90,  # 3.0s at 30fps pack clock
        events=[{"type": "crash", "frame": 30, "source": "manual", "confidence": 1.0}],
    )
    graph, label = cp_mod.build_base_video_graph(
        plan,
        1920,
        1080,
        scene_start=0.0,
        scene_end=3.0,
        scene_offset=0.0,
        fps=60,
    )
    assert label == "base"
    assert "fps=60" in graph
    assert ":r=60:" in graph
    assert "fps=30" not in graph
    # impact-hold at frame 30 (enter=3, hold=15 on 30fps overlay clock) => [1.000s, 1.600s]
    assert "between(t,1.000,1.600)" in graph


def test_render_creator_pack_60fps_passes_target_fps_to_base_graph(tmp_path, monkeypatch):
    import shutil

    from backend.services.studio import creator_pack as cp_mod, packaging_html
    from backend.services.studio.packaging_html import OverlayJob
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    data_dir = tmp_path / "data"
    catalog_dir = Path(__file__).resolve().parents[2] / "templates-catalog" / "gta_wasted"
    shutil.copytree(catalog_dir, data_dir / "templates" / "gta_wasted")

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOCLIP_VIDEO_ENCODER", "x264")
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")

    pid = "fps60_cp"
    raw_dir = tmp_path / "projects" / pid / "raw"
    raw_dir.mkdir(parents=True)
    video = raw_dir / "input.mp4"
    _make_video(video, fps=60, duration=2.5)

    overlay_mov = tmp_path / "cp_overlay30.mov"
    subprocess.check_call(
        [
            get_ffmpeg_path(),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x00000000:s=1080x1920:r=30:d=2.2,format=rgba",
            "-c:v",
            "qtrle",
            str(overlay_mov),
        ]
    )

    monkeypatch.setattr(
        packaging_html,
        "prepare_overlay",
        lambda *_a, **_k: OverlayJob(
            overlay_mov, "gta_wasted", False, None, None, "ok", requested_template="gta_wasted"
        ),
    )

    captured_fps: list[int] = []
    real_build = cp_mod.build_base_video_graph

    def spy_build(*args, **kwargs):
        captured_fps.append(kwargs.get("fps", cp_mod.FPS))
        return real_build(*args, **kwargs)

    monkeypatch.setattr(cp_mod, "build_base_video_graph", spy_build)

    draft = Draft(
        id="d60_cp",
        title="60fps creator pack clip",
        scenes=[Scene(id="s1", label="clutch", start=0.0, end=2.0)],
        aspect="portrait",
        layout="fit",
        subtitles=False,
    )
    render.render_draft(
        pid,
        video,
        draft,
        "job60_cp",
        lambda _p: None,
        brand_outro=False,
        html_template="gta_wasted",
    )
    assert captured_fps == [60]
    out = store.directory(pid) / "output" / "studio" / "job60_cp.mp4"
    probed = publish_export._probe(out)
    assert 58.0 <= probed["fps"] <= 62.0, probed


def test_render_24fps_single_and_multi_scene_with_designed_outro_passes_validation(tmp_path, monkeypatch):
    """Regression for smoke-windows-x64 failure on 23.976/24fps sources with designed brand outro.

    At 24fps, Matroska 1ms clip quantization + AAC priming (~21ms = 0.504 frame) caused
    non-monotonic DTS collisions under default CFR null-muxer validation, and multi-scene
    fractional splices exploded ffprobe r_frame_rate (e.g. 120/1) in output_branding._stream_params.
    """
    from backend.core.failure_codes import UserFacingError

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_VIDEO_ENCODER", "x264")
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    monkeypatch.setattr(output_branding, "_cache_dir", lambda: tmp_path / "outro-cache")

    pid = "fps24_outro"
    raw_dir = tmp_path / "projects" / pid / "raw"
    raw_dir.mkdir(parents=True)
    video = raw_dir / "input_23976.mp4"
    _make_video(video, fps="24000/1001", duration=5.0)

    # 1. Single-scene 23.976fps -> 24fps with designed outro
    single = Draft(
        id="d24_single",
        title="24fps single",
        scenes=[Scene(id="s1", label="intro", start=0.0, end=2.23)],
        aspect="portrait",
        layout="crop",
        subtitles=False,
    )
    res1 = render.render_draft(pid, video, single, "job24_single", lambda _p: None, brand_outro=True)
    out1 = store.directory(pid) / "output" / "studio" / "job24_single.mp4"
    assert res1["outro_applied"] is True
    assert 23.0 <= publish_export._probe(out1)["fps"] <= 25.0

    # 2. Multi-scene fractional durations (triggers r_frame_rate=120/1 on intermediate partial)
    multi = Draft(
        id="d24_multi",
        title="24fps multi",
        scenes=[
            Scene(id="s1", label="part1", start=0.0, end=1.37),
            Scene(id="s2", label="part2", start=2.13, end=3.69),
        ],
        aspect="portrait",
        layout="crop",
        subtitles=False,
    )
    res2 = render.render_draft(pid, video, multi, "job24_multi", lambda _p: None, brand_outro=True)
    out2 = store.directory(pid) / "output" / "studio" / "job24_multi.mp4"
    assert res2["outro_applied"] is True
    assert 23.0 <= publish_export._probe(out2)["fps"] <= 25.0

    # 3. Corrupted MP4 is still strictly rejected under passthrough + enc_time_base -1 validation
    corrupt = tmp_path / "corrupt_24.mp4"
    buf = bytearray(out2.read_bytes())
    mid = len(buf) // 2
    for idx in range(mid, min(len(buf), mid + 4096)):
        buf[idx] ^= 0xFF
    corrupt.write_bytes(bytes(buf))
    with pytest.raises(UserFacingError):
        render._decoded_video_seconds(corrupt, 24, res2["duration"])


def test_output_branding_stream_params_ignores_exploded_r_frame_rate(tmp_path, monkeypatch):
    payload = (
        '{"streams": [{"codec_type": "video", "time_base": "1/16000", '
        '"r_frame_rate": "120/1", "avg_frame_rate": "71000/2949"}, '
        '{"codec_type": "audio", "sample_rate": "48000", "channels": 2}]}'
    )

    class _Done:
        stdout = payload

    monkeypatch.setattr(output_branding, "_ffmpeg", lambda *_a, **_k: _Done())
    params = output_branding._stream_params(tmp_path / "fake.mp4")
    assert params["fps"] == "24/1"
    assert params["timescale"] == "16000"

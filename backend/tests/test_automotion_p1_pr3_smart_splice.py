"""Real FFmpeg regression tests for AutoMotion Phase 1 PR 3 (Native-FPS GOP Smart Splice)."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from backend.core.event_catalog import validate_event
from backend.services.studio.automotion.smart_splice import (
    SpliceCutaway,
    plan_gop_splice_segments,
    probe_keyframes,
    probe_source_stream,
    smart_splice_cutaways,
)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_synthetic_clip(
    dest: Path,
    *,
    width: int = 320,
    height: int = 180,
    fps: int = 30,
    duration: float = 20.0,
    color: str = "blue",
    gop_seconds: int = 4,
    with_audio: bool = True,
) -> Path:
    """Create a real CFR H.264 + AAC synthetic clip with deterministic keyframes."""
    assert FFMPEG is not None
    gop = max(1, fps * gop_seconds)
    cmd = [
        FFMPEG,
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s={width}x{height}:r={fps}:d={duration}",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={duration}"])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-g",
            str(gop),
            "-keyint_min",
            str(gop),
            "-sc_threshold",
            "0",
        ]
    )
    if with_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "96k", "-shortest"])
    else:
        cmd.append("-an")
    cmd.append(str(dest))
    subprocess.run(cmd, stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=60)
    return dest


def _sample_center_rgb(video: Path, timestamp_sec: float) -> tuple[int, int, int]:
    """Decode one frame at `timestamp_sec` and return the center pixel's (R, G, B)."""
    assert FFMPEG is not None
    cmd = [
        FFMPEG,
        "-v",
        "error",
        "-ss",
        f"{timestamp_sec:.3f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-vf",
        "scale=1:1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30)
    raw = proc.stdout
    assert len(raw) >= 3
    return int(raw[0]), int(raw[1]), int(raw[2])


def test_plan_gop_splice_segments_merges_and_protects_outro(tmp_path: Path):
    cut1 = SpliceCutaway(start_sec=5.0, end_sec=8.0, video_path=tmp_path / "c1.mp4")
    cut2 = SpliceCutaway(start_sec=9.0, end_sec=11.0, video_path=tmp_path / "c2.mp4")
    # Keyframes every 4s: cut1 sits in [4, 8], cut2 sits in [8, 12] -> adjacent bridges merge into [4, 12].
    segs = plan_gop_splice_segments(
        keyframes=[0.0, 4.0, 8.0, 12.0, 16.0, 20.0],
        duration=21.8,
        cutaways=[cut1, cut2],
        outro_seconds=1.8,
    )
    assert [(s.kind, round(s.start_sec, 2), round(s.end_sec, 2)) for s in segs] == [
        ("copy", 0.0, 4.0),
        ("bridge", 4.0, 12.0),
        ("copy", 12.0, 21.8),
    ]
    assert len(segs[1].cutaways) == 2

    # Cutaway attempting to bleed into 1.8s outro gets clamped to body_end=20.0.
    late_cut = SpliceCutaway(start_sec=17.0, end_sec=21.5, video_path=tmp_path / "late.mp4")
    segs_late = plan_gop_splice_segments(
        keyframes=[0.0, 4.0, 8.0, 12.0, 16.0, 20.0],
        duration=21.8,
        cutaways=[late_cut],
        outro_seconds=1.8,
    )
    assert segs_late[-1].kind == "copy"
    assert round(segs_late[-1].start_sec, 2) == 20.0
    assert round(segs_late[-1].end_sec, 2) == 21.8


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg/ffprobe required")
def test_smart_splice_24fps_with_outro_preserves_fps_audio_and_outro(tmp_path: Path):
    # Build 24fps clip: 20s blue body + 1.8s green outro = 21.8s total.
    body = _make_synthetic_clip(tmp_path / "body.mp4", fps=24, duration=20.0, color="blue", gop_seconds=4)
    outro = _make_synthetic_clip(tmp_path / "outro.mp4", fps=24, duration=1.8, color="green", gop_seconds=2)
    concat_txt = tmp_path / "concat_orig.txt"
    concat_txt.write_text(
        f"file '{body.as_posix()}'\nfile '{outro.as_posix()}'\n",
        encoding="utf-8",
    )
    orig_mp4 = tmp_path / "orig_24fps_with_outro.mp4"
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c",
            "copy",
            str(orig_mp4),
        ],
        stdin=subprocess.DEVNULL,
        check=True,
        capture_output=True,
        timeout=60,
    )
    orig_hash = _sha256(orig_mp4)

    # 24fps bright-red cutaway for [5.0, 8.0] (3.0s).
    cut_mp4 = _make_synthetic_clip(
        tmp_path / "cut_red.mp4",
        fps=24,
        duration=3.0,
        color="red",
        gop_seconds=2,
        with_audio=False,
    )

    out_mp4 = tmp_path / "enhanced_24fps.mp4"
    res = smart_splice_cutaways(
        orig_mp4,
        [SpliceCutaway(start_sec=5.0, end_sec=8.0, video_path=cut_mp4)],
        out_mp4,
        outro_seconds=1.8,
        ffmpeg_bin=FFMPEG,
        ffprobe_bin=FFPROBE,
    )

    assert res.applied is True
    assert res.splice_mode == "smart_concat"
    assert out_mp4.is_file()
    assert _sha256(orig_mp4) == orig_hash

    out_stream = probe_source_stream(out_mp4, ffprobe_bin=FFPROBE, ffmpeg_bin=FFMPEG)
    assert out_stream is not None
    assert abs(out_stream.fps - 24.0) < 0.05
    assert out_stream.has_audio is True
    assert abs(out_stream.duration - 21.8) < 0.25

    # Verify untouched leading body (blue), cutaway (red), untouched trailing body (blue), and outro (green).
    r0, g0, b0 = _sample_center_rgb(out_mp4, 2.0)
    assert b0 > 180 and r0 < 60
    r1, g1, b1 = _sample_center_rgb(out_mp4, 6.5)
    assert r1 > 180 and b1 < 60
    r2, g2, b2 = _sample_center_rgb(out_mp4, 15.0)
    assert b2 > 180 and r2 < 60
    r3, g3, b3 = _sample_center_rgb(out_mp4, 20.9)
    assert g3 > 100 and r3 < 60 and b3 < 60


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg/ffprobe required")
def test_smart_splice_30fps_multi_cutaway(tmp_path: Path):
    orig_mp4 = _make_synthetic_clip(tmp_path / "orig_30fps.mp4", fps=30, duration=24.0, color="blue", gop_seconds=4)
    orig_hash = _sha256(orig_mp4)
    kfs = probe_keyframes(orig_mp4, ffprobe_bin=FFPROBE, ffmpeg_bin=FFMPEG)
    assert len(kfs) >= 5

    cut1 = _make_synthetic_clip(tmp_path / "cut1.mp4", fps=30, duration=3.0, color="red", with_audio=False)
    cut2 = _make_synthetic_clip(tmp_path / "cut2.mp4", fps=30, duration=3.0, color="green", with_audio=False)

    out_mp4 = tmp_path / "enhanced_30fps.mp4"
    res = smart_splice_cutaways(
        orig_mp4,
        [
            SpliceCutaway(start_sec=5.0, end_sec=8.0, video_path=cut1),
            SpliceCutaway(start_sec=14.0, end_sec=17.0, video_path=cut2),
        ],
        out_mp4,
        ffmpeg_bin=FFMPEG,
        ffprobe_bin=FFPROBE,
    )

    assert res.applied is True
    assert res.splice_mode == "smart_concat"
    assert _sha256(orig_mp4) == orig_hash

    out_stream = probe_source_stream(out_mp4, ffprobe_bin=FFPROBE, ffmpeg_bin=FFMPEG)
    assert out_stream is not None
    assert abs(out_stream.fps - 30.0) < 0.05
    assert out_stream.has_audio is True
    assert abs(out_stream.duration - 24.0) < 0.25

    # Cutaway 1 is red at t=6.5s, Cutaway 2 is green at t=15.5s, untouched middle is blue at t=10.5s.
    r1, g1, b1 = _sample_center_rgb(out_mp4, 6.5)
    assert r1 > 180 and b1 < 60
    rm, gm, bm = _sample_center_rgb(out_mp4, 10.5)
    assert bm > 180 and rm < 60
    r2, g2, b2 = _sample_center_rgb(out_mp4, 15.5)
    assert g2 > 100 and r2 < 60 and b2 < 60


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg/ffprobe required")
def test_smart_splice_vfr_falls_back_to_single_pass(tmp_path: Path):
    orig_mp4 = _make_synthetic_clip(tmp_path / "orig_vfr.mp4", fps=30, duration=12.0, color="blue", gop_seconds=4)
    orig_hash = _sha256(orig_mp4)
    cut = _make_synthetic_clip(tmp_path / "cut_red.mp4", fps=30, duration=2.5, color="red", with_audio=False)

    probed = probe_source_stream(orig_mp4, ffprobe_bin=FFPROBE, ffmpeg_bin=FFMPEG)
    assert probed is not None
    vfr_stream = replace(probed, is_cfr=False)

    out_mp4 = tmp_path / "enhanced_vfr.mp4"
    res = smart_splice_cutaways(
        orig_mp4,
        [SpliceCutaway(start_sec=4.0, end_sec=6.5, video_path=cut)],
        out_mp4,
        ffmpeg_bin=FFMPEG,
        ffprobe_bin=FFPROBE,
        stream_info=vfr_stream,
    )

    assert res.applied is True
    assert res.splice_mode == "single_pass_fallback"
    assert out_mp4.is_file()
    assert _sha256(orig_mp4) == orig_hash
    r1, _, b1 = _sample_center_rgb(out_mp4, 5.2)
    assert r1 > 180 and b1 < 60
    out_stream = probe_source_stream(out_mp4, ffprobe_bin=FFPROBE, ffmpeg_bin=FFMPEG)
    assert out_stream is not None and out_stream.has_audio is True


def test_event_catalog_splice_mode_and_sync():
    import json

    repo_root = Path(__file__).resolve().parents[2]
    docs_cat = repo_root / "docs" / "analytics" / "event_catalog.json"
    core_cat = repo_root / "backend" / "core" / "event_catalog.json"
    assert docs_cat.read_bytes() == core_cat.read_bytes()

    payload = json.loads(docs_cat.read_text(encoding="utf-8"))
    prop = payload["events"]["automotion_beta_finished"]["properties"]["splice_mode"]
    assert prop["enum"] == ["smart_concat", "single_pass_fallback", "legacy_layered"]

    for mode in ("smart_concat", "single_pass_fallback", "legacy_layered"):
        assert validate_event("automotion_beta_finished", {"outcome": "enhanced", "splice_mode": mode}) == []


def test_cfr_classification_rejects_dropped_frame_rates(tmp_path: Path, monkeypatch):
    """r_frame_rate=30/1 vs avg_frame_rate=299/10 (~0.33% drop) must NOT be classified as CFR."""
    import json
    from types import SimpleNamespace

    fake_mp4 = tmp_path / "dropped.mp4"
    fake_mp4.write_bytes(b"fake-video-bytes")
    payload = {
        "format": {"duration": "10.0"},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "profile": "High",
                "level": 40,
                "pix_fmt": "yuv420p",
                "width": 1080,
                "height": 1920,
                "r_frame_rate": "30/1",
                "avg_frame_rate": "299/10",
                "time_base": "1/15360",
                "sample_aspect_ratio": "1:1",
            }
        ],
    }
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr=""),
    )
    info = probe_source_stream(fake_mp4, ffprobe_bin="ffprobe")
    assert info is not None
    assert info.is_cfr is False


def test_plan_gop_splice_segments_preserves_sub_50ms_tail(tmp_path: Path):
    """A final single-frame tail (e.g. 1/30s = 33.3ms) must not be dropped."""
    duration = 12.0 + 1.0 / 30.0
    cut = SpliceCutaway(start_sec=9.0, end_sec=11.0, video_path=tmp_path / "cut.mp4")
    segs = plan_gop_splice_segments(
        keyframes=[0.0, 4.0, 8.0, 12.0],
        duration=duration,
        cutaways=[cut],
    )
    assert segs[-1].kind == "copy"
    assert segs[-1].start_sec == pytest.approx(12.0)
    assert segs[-1].end_sec == pytest.approx(duration)


def test_prepare_caption_window_overlays_enforces_capture_timeout(tmp_path: Path, monkeypatch):
    """A stalled browser capture must be bounded by `timeout` and raise OverlayEncodeError('timeout')."""
    import asyncio

    from backend.services.studio import packaging_html

    async def _slow_capture(*args, **kwargs):
        await asyncio.sleep(0.5)
        return {}

    monkeypatch.setattr(packaging_html, "_playwright_capture_caption_windows", _slow_capture)
    with pytest.raises(packaging_html.OverlayEncodeError, match="timeout"):
        packaging_html.prepare_caption_window_overlays(
            "editorial",
            {},
            [(0, 90)],
            folder=tmp_path / "cap",
            timeout=0.05,
        )


def test_smart_splice_propagates_job_cancellation_without_fallback(tmp_path: Path, monkeypatch):
    """JobStopped during smart_concat must propagate immediately, never trigger single_pass_fallback."""
    from backend.core import project_cancellation
    from backend.services.studio.automotion import smart_splice

    orig_mp4 = tmp_path / "orig.mp4"
    orig_mp4.write_bytes(b"orig")
    cut_mp4 = tmp_path / "cut.mp4"
    cut_mp4.write_bytes(b"cut")

    fake_stream = smart_splice.SourceStreamInfo(
        codec_name="h264",
        profile="high",
        level="4.0",
        pix_fmt="yuv420p",
        width=1080,
        height=1920,
        fps_num=30,
        fps_den=1,
        r_frame_rate=smart_splice.Fraction(30, 1),
        avg_frame_rate=smart_splice.Fraction(30, 1),
        timescale=15360,
        sar="1:1",
        color_range="",
        color_space="",
        color_transfer="",
        color_primaries="",
        duration=20.0,
        has_audio=True,
        is_cfr=True,
    )
    fallback_called = []
    monkeypatch.setattr(smart_splice, "probe_keyframes", lambda *a, **k: [0.0, 4.0, 8.0, 12.0, 16.0])
    monkeypatch.setattr(
        smart_splice,
        "_extract_copy_segment",
        lambda *a, **k: (_ for _ in ()).throw(project_cancellation.JobStopped("stopped")),
    )
    monkeypatch.setattr(
        smart_splice,
        "_run_single_pass_fallback",
        lambda *a, **k: fallback_called.append(True),
    )

    with pytest.raises(project_cancellation.JobStopped):
        smart_splice.smart_splice_cutaways(
            orig_mp4,
            [SpliceCutaway(start_sec=5.0, end_sec=8.0, video_path=cut_mp4)],
            tmp_path / "out.mp4",
            stream_info=fake_stream,
        )
    assert fallback_called == []


def test_plan_gop_splice_segments_never_emits_phantom_copy_before_first_keyframe(tmp_path: Path):
    """When kfs[0] > 0.05 (e.g. 0.083s after -avoid_negative_ts make_zero), never split [0.0, kfs[0]]."""
    cut = SpliceCutaway(start_sec=2.0, end_sec=5.0, video_path=tmp_path / "cut.mp4")
    segs = plan_gop_splice_segments(
        keyframes=[0.083, 10.5, 15.083],
        duration=20.0,
        cutaways=[cut],
        outro_seconds=1.8,
    )
    assert segs[0].kind == "bridge"
    assert segs[0].start_sec == pytest.approx(0.0)
    assert segs[0].end_sec == pytest.approx(10.5)
    assert segs[1].kind == "copy"
    assert segs[1].start_sec == pytest.approx(10.5)
    assert segs[1].end_sec == pytest.approx(20.0)


def test_smart_splice_nonzero_start_time_bframe_h264_first_gop_clean_dts(tmp_path: Path):
    """Real B-frame H.264 with start_time~0.083s (make_zero) must hit smart_concat with 0 DTS errors."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe unavailable")

    from backend.services.studio.automotion.smart_splice import (
        _probe_media_stats,
        probe_keyframes,
        probe_source_stream,
    )

    raw = tmp_path / "raw.mp4"
    orig = tmp_path / "orig_make_zero.mp4"
    cut = tmp_path / "cut.mp4"
    out = tmp_path / "enhanced.mp4"

    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=navy:s=640x360:r=24:d=18.0",
            "-f", "lavfi", "-i", "sine=f=440:r=48000:d=18.0",
            "-c:v", "libx264", "-preset", "medium", "-g", "250", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(raw),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(raw), "-c", "copy", "-avoid_negative_ts", "make_zero", str(orig),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=crimson:s=640x360:r=24:d=3.0",
            "-f", "lavfi", "-i", "sine=f=440:r=48000:d=3.0",
            "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(cut),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    kfs = probe_keyframes(orig)
    stream = probe_source_stream(orig)
    orig_stats = _probe_media_stats(orig, ffprobe_bin="ffprobe")
    assert stream is not None and orig_stats is not None
    assert kfs and kfs[0] > 0.05

    segs = plan_gop_splice_segments(
        kfs, stream.duration, [SpliceCutaway(start_sec=2.0, end_sec=5.0, video_path=cut)], outro_seconds=1.8
    )
    assert segs[0].kind == "bridge" and segs[0].start_sec == pytest.approx(0.0)

    res = smart_splice_cutaways(
        orig, [SpliceCutaway(start_sec=2.0, end_sec=5.0, video_path=cut)], out, outro_seconds=1.8
    )
    assert res.applied is True
    assert res.splice_mode == "smart_concat"
    assert res.frames == int(orig_stats["nb_read_frames"])

    demux = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(out),
            "-fps_mode", "passthrough", "-enc_time_base:v", "demux", "-f", "null", "-",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert demux.returncode == 0
    assert demux.stderr.strip() == ""


def test_verify_spliced_output_rejects_non_monotonic_dts_and_triggers_fallback(tmp_path: Path, monkeypatch):
    """Non-monotonic DTS reported by ffmpeg demux check must fail verification and fall back."""
    from types import SimpleNamespace

    from backend.services.studio.automotion import smart_splice

    candidate = tmp_path / "bad_dts.mp4"
    candidate.write_bytes(b"fake-mp4")
    fake_stream = smart_splice.SourceStreamInfo(
        codec_name="h264",
        profile="high",
        level="4.0",
        pix_fmt="yuv420p",
        width=1080,
        height=1920,
        fps_num=24,
        fps_den=1,
        r_frame_rate=smart_splice.Fraction(24, 1),
        avg_frame_rate=smart_splice.Fraction(24, 1),
        timescale=16000,
        sar="1:1",
        color_range="",
        color_space="",
        color_transfer="",
        color_primaries="",
        duration=20.0,
        has_audio=True,
        is_cfr=True,
    )
    monkeypatch.setattr(
        smart_splice,
        "_probe_media_stats",
        lambda *a, **k: {"nb_read_frames": 480, "video_duration": 20.0, "has_audio": True, "audio_duration": 20.0},
    )
    monkeypatch.setattr(smart_splice, "probe_source_stream", lambda *a, **k: fake_stream)
    monkeypatch.setattr(
        smart_splice,
        "_run_media_cmd",
        lambda *a, **k: SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="[null @ 0x1] Application provided invalid, non monotonically increasing dts to muxer in stream 0: 2672 >= 1328\n",
        ),
    )

    ok, detail, _meta = smart_splice._verify_spliced_output(
        candidate,
        expected_stream=fake_stream,
        ffprobe_bin="ffprobe",
        ffmpeg_bin="ffmpeg",
        check_cfr_fps=True,
        expected_frames=480,
    )
    assert ok is False
    assert detail.startswith("demux_verify_failed:")
    assert "non monotonically increasing dts" in detail

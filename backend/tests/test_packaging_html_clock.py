"""Real-FFmpeg clock & PTS alignment tests for packaging_html._concat_listing / composite_tail."""

from __future__ import annotations

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from backend.services.studio import packaging_html as html


def _ffmpeg_ready() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _make_rgba_png(path: Path, size: tuple[int, int], *, top_bar: tuple[int, int, int, int] | None = None, bottom_bar: tuple[int, int, int, int] | None = None) -> Path:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    w, h = size
    if top_bar:
        draw.rectangle([0, 0, w, h // 4], fill=top_bar)
    if bottom_bar:
        draw.rectangle([0, int(h * 0.75), w, h], fill=bottom_bar)
    img.save(path, format="PNG")
    return path


def _probe_packet_pts(path: Path) -> list[float]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "packet=pts_time", "-of", "json", str(path),
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return [float(pkt["pts_time"]) for pkt in json.loads(out).get("packets", []) if pkt.get("pts_time") is not None]


def _probe_video_and_audio(path: Path) -> dict:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-count_frames",
            "-show_streams", "-show_entries", "stream=codec_type,nb_read_frames,start_time,duration",
            "-of", "json", str(path),
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    streams = json.loads(out).get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {"video": v, "audio": a}


def _sample_region_rgb(video: Path, frame_idx: int, *, crop_expr: str) -> tuple[int, int, int]:
    raw = subprocess.check_output(
        [
            "ffmpeg", "-v", "error", "-i", str(video),
            "-vf", f"select='eq(n\\,{frame_idx})',{crop_expr},scale=1:1",
            "-fps_mode", "passthrough", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
    )
    assert len(raw) >= 3, f"failed to decode frame {frame_idx}"
    return raw[0], raw[1], raw[2]


@pytest.mark.skipif(not _ffmpeg_ready(), reason="ffmpeg/ffprobe not installed")
@pytest.mark.parametrize(
    "fps_input,expected_step",
    [
        (25, 1.0 / 25.0),
        (30, 1.0 / 30.0),
        (Fraction(30000, 1001), 1001.0 / 30000.0),
    ],
)
def test_encode_ffv1_preserves_vfr_holds_and_exact_timebase_pts(tmp_path, fps_input, expected_step):
    """_concat_listing declares per-PNG framerate and VFR long holds stay sparse with exact packet PTS."""
    png_a = _make_rgba_png(tmp_path / "a.png", (160, 90), top_bar=(220, 20, 20, 255))
    png_b = _make_rgba_png(tmp_path / "b.png", (160, 90), bottom_bar=(20, 220, 20, 255))
    png_c = _make_rgba_png(tmp_path / "c.png", (160, 90), top_bar=(220, 220, 20, 255))

    mkv = tmp_path / "overlay.mkv"
    # 1 frame + 1 frame + 60-frame long hold = 62 logical frames, must stay sparse (4 packets, not 62)
    html.encode_ffv1([(png_a, 1), (png_b, 1), (png_c, 60)], mkv, fps=fps_input, timeout=30)
    pts = _probe_packet_pts(mkv)
    assert len(pts) <= 6, f"VFR long hold expanded unexpectedly: {len(pts)} packets"
    assert pts[0] == pytest.approx(0.0, abs=0.002)
    assert pts[1] == pytest.approx(expected_step, abs=0.002)
    assert pts[2] == pytest.approx(2.0 * expected_step, abs=0.002)
    assert pts[3] == pytest.approx(61.0 * expected_step, abs=0.005)


@pytest.mark.skipif(not _ffmpeg_ready(), reason="ffmpeg/ffprobe not installed")
@pytest.mark.parametrize(
    "fps_input,fps_str",
    [
        (25, "25"),
        (30, "30"),
        (Fraction(30000, 1001), "30000/1001"),
    ],
)
def test_composite_tail_exact_cut_boundaries_no_ghosting_across_timebases(tmp_path, fps_input, fps_str):
    """Exact +/-1 frame boundary check at entry (frame 30) and exit (frame 90) across 25, 30, 30000/1001."""
    size = (320, 180)
    total_frames = 120
    dur = float(Fraction(total_frames, 1) / html._normalize_fps_fraction(fps_input))

    base_mp4 = tmp_path / "base.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c=blue:s=320x180:r={fps_str}:d={dur:.6f}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur:.6f}",
            "-frames:v", str(total_frames),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", fps_str,
            "-c:a", "aac",
            str(base_mp4),
        ],
        check=True,
    )

    png_header = _make_rgba_png(tmp_path / "hdr.png", size, top_bar=(240, 20, 20, 255))
    png_cutaway = _make_rgba_png(tmp_path / "cut.png", size, bottom_bar=(20, 230, 20, 255))
    ov_mkv = tmp_path / "ov.mkv"
    html.encode_ffv1([(png_header, 30), (png_cutaway, 60), (png_header, 30)], ov_mkv, fps=fps_input, timeout=30)

    graph, out_label = html.composite_tail("0:v", 1, 320, 180, "", fps=fps_input)
    out_mp4 = tmp_path / "out.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(base_mp4), "-i", str(ov_mkv),
            "-filter_complex", graph,
            "-map", f"[{out_label}]", "-map", "0:a",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", fps_str,
            "-c:a", "copy",
            str(out_mp4),
        ],
        check=True,
    )

    stats = _probe_video_and_audio(out_mp4)
    assert int(stats["video"]["nb_read_frames"]) == total_frames
    assert stats["audio"] is not None

    # Check top band (header) at first frame (0), entry-1 (29), entry (30), exit-1 (89), exit (90), last (119)
    top_crop = "crop=160:24:80:8"
    bot_crop = "crop=160:24:80:148"
    for f_hdr in (0, 29, 90, 119):
        r, g, b = _sample_region_rgb(out_mp4, f_hdr, crop_expr=top_crop)
        assert r > 170 and b < 80, f"fps={fps_str} frame {f_hdr} expected RED header, got {(r, g, b)}"
    for f_cut in (30, 89):
        r, g, b = _sample_region_rgb(out_mp4, f_cut, crop_expr=top_crop)
        assert b > 170 and r < 80, f"fps={fps_str} frame {f_cut} had header ghosting! got {(r, g, b)}"
        rb, gb, bb = _sample_region_rgb(out_mp4, f_cut, crop_expr=bot_crop)
        assert gb > 150 and rb < 80, f"fps={fps_str} frame {f_cut} missing caption bar! got {(rb, gb, bb)}"


@pytest.mark.skipif(not _ffmpeg_ready(), reason="ffmpeg/ffprobe not installed")
def test_composite_tail_aligns_nonzero_source_start_pts_and_preserves_audio(tmp_path):
    """Non-zero source start PTS (0.033008s) must zero-anchor cleanly with exact frame 30 cut and intact audio."""
    size = (320, 180)
    total_frames = 90
    raw_mp4 = tmp_path / "raw.mp4"
    shifted_mp4 = tmp_path / "shifted.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=30:d=3.0",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3.0",
            "-frames:v", str(total_frames),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac",
            str(raw_mp4),
        ],
        check=True,
    )
    # Shift source start PTS to 0.033008s (reproducing Codex Round 5 laser baseline video)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(raw_mp4),
            "-c", "copy", "-output_ts_offset", "0.033008",
            str(shifted_mp4),
        ],
        check=True,
    )

    png_header = _make_rgba_png(tmp_path / "hdr.png", size, top_bar=(240, 20, 20, 255))
    png_cutaway = _make_rgba_png(tmp_path / "cut.png", size, bottom_bar=(20, 230, 20, 255))
    ov_mkv = tmp_path / "ov.mkv"
    html.encode_ffv1([(png_header, 30), (png_cutaway, 60)], ov_mkv, fps=30, timeout=30)

    graph, out_label = html.composite_tail("0:v", 1, 320, 180, "", fps=30)
    out_mp4 = tmp_path / "aligned_out.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(shifted_mp4), "-i", str(ov_mkv),
            "-filter_complex", graph,
            "-map", f"[{out_label}]", "-map", "0:a",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "copy",
            str(out_mp4),
        ],
        check=True,
    )

    stats = _probe_video_and_audio(out_mp4)
    assert int(stats["video"]["nb_read_frames"]) == total_frames
    assert abs(float(stats["video"].get("start_time") or 0.0)) <= 0.005
    assert stats["audio"] is not None

    top_crop = "crop=160:24:80:8"
    r29, _, b29 = _sample_region_rgb(out_mp4, 29, crop_expr=top_crop)
    r30, _, b30 = _sample_region_rgb(out_mp4, 30, crop_expr=top_crop)
    assert r29 > 170 and b29 < 80, f"frame 29 expected RED header, got {(r29, b29)}"
    assert b30 > 170 and r30 < 80, f"frame 30 shifted/ghosted on non-zero start PTS! got {(r30, b30)}"

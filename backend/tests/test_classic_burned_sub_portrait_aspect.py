"""Real FFmpeg + ffprobe regression test for Grok Round 8 P1:

16:9 landscape source (1920x1080) with burned-in subtitles routed to
portrait 9:16 + `classic` (`interview_zh`, `layout='window'`, `subtitles=False`)
must produce a real 1080x1920 portrait MP4 (blur full-frame preserving burned
captions, zero double-burned subtitles) whose `result.width/height` matches
real `ffprobe` output 100%.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.services.publish_export import _probe
from backend.services.studio import render, store
from backend.services.studio.models import Draft, Packaging, Scene
from backend.utils.ffmpeg_utils import get_ffmpeg_path


def _make_landscape_mp4(dest: Path, *, width: int = 1920, height: int = 1080, duration: float = 2.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        get_ffmpeg_path(),
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={width}x{height}:rate=24:duration={duration}",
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
        "-b:a",
        "128k",
        str(dest),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
    return dest


@pytest.mark.parametrize("layout", ["window", "crop"])
def test_classic_burned_subtitles_landscape_to_portrait_outputs_real_1080x1920(tmp_path, monkeypatch, layout):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = f"proj_burned_classic_{layout}"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    (pdir / "raw").mkdir(parents=True, exist_ok=True)

    source_mp4 = _make_landscape_mp4(pdir / "raw" / "zh_interview.mp4", width=1920, height=1080, duration=2.0)
    src_info = _probe(source_mp4)
    assert int(src_info["width"]) == 1920
    assert int(src_info["height"]) == 1080

    draft = Draft(
        id=f"draft_{layout}",
        title="中文访谈硬字幕测试",
        aspect="portrait",
        layout=layout,
        subtitles=False,
        language="zh",
        original_audio=True,
        scenes=[Scene(id="s1", label="s1", start=0.0, end=2.0)],
        packaging=Packaging(
            template="interview_zh",
            audience_language="zh",
            source_language="zh",
            captions_enabled=False,
            burned_captions=True,
        ),
    )

    job_id = f"job_burned_{layout}"
    result = render.render_draft(
        pid,
        source_mp4,
        draft,
        job_id,
        lambda *a, **kw: None,
        brand_outro=False,
        html_template="classic",
    )

    out_mp4 = pdir / "output" / "studio" / f"{job_id}.mp4"
    assert out_mp4.is_file()

    probed = _probe(out_mp4)
    assert int(probed["width"]) == 1080
    assert int(probed["height"]) == 1920
    assert int(result["width"]) == int(probed["width"]) == 1080
    assert int(result["height"]) == int(probed["height"]) == 1920
    assert result["packaging_plan"]["burn_classic_subtitles"] is False
    assert result["packaging_plan"]["reason"] == "classic_plain"

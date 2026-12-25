"""Regression tests for v1.8.3-rc3 desktop packaged FFmpeg resolution (no PATH)."""

from __future__ import annotations

import ast
import os
import subprocess
from pathlib import Path

import pytest

from backend.services.studio.automotion import studio_bridge
from backend.services.studio.automotion.studio_bridge import (
    CutawayInterval,
    LayeredFrameClock,
    apply_layered_cutaway_before_captions,
)
from backend.services.studio import jobs as studio_jobs
from backend.services.studio.templates.cloner_parts import media_and_vision


def test_resolve_ffmpeg_bin_uses_get_ffmpeg_path_when_not_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bundled_ffmpeg = tmp_path / "resources" / "ffmpeg.exe"
    bundled_ffmpeg.parent.mkdir(parents=True)
    bundled_ffmpeg.write_bytes(b"")

    import backend.utils.ffmpeg_utils as ffmpeg_utils

    monkeypatch.setattr(studio_bridge.shutil, "which", lambda _name: None)
    monkeypatch.setattr(ffmpeg_utils, "get_ffmpeg_path", lambda: str(bundled_ffmpeg))

    resolved = studio_bridge._resolve_ffmpeg_bin(None)
    assert resolved == os.path.abspath(str(bundled_ffmpeg))


def test_apply_layered_cutaway_before_captions_never_returns_ffmpeg_unavailable_with_bundled_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bundled_ffmpeg = tmp_path / "resources" / "ffmpeg.exe"
    bundled_ffmpeg.parent.mkdir(parents=True)
    bundled_ffmpeg.write_bytes(b"")

    plate = tmp_path / "live_plate.mp4"
    cutaway = tmp_path / "cutaway_0.mp4"
    out_mp4 = tmp_path / "substituted_plate.mp4"
    plate.write_bytes(b"plate")
    cutaway.write_bytes(b"cutaway")

    import backend.utils.ffmpeg_utils as ffmpeg_utils

    monkeypatch.setattr(studio_bridge.shutil, "which", lambda _name: None)
    monkeypatch.setattr(ffmpeg_utils, "get_ffmpeg_path", lambda: str(bundled_ffmpeg))
    monkeypatch.setattr(ffmpeg_utils, "get_ffprobe_path", lambda: "missing-ffprobe")

    seen_cmds: list[list[str]] = []

    def _fake_run(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        # Write the output path (last arg) so post-splice file check passes
        Path(cmd[-1]).write_bytes(b"spliced")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(studio_bridge.subprocess, "run", _fake_run)

    result = apply_layered_cutaway_before_captions(
        live_plate_path=plate,
        output_path=out_mp4,
        intervals=[CutawayInterval(start_frame=0, end_frame=30, video_path=cutaway)],
        clock=LayeredFrameClock(fps_num=30, fps_den=1, frames=90, width=1080, height=1920),
        stage="layered",
        caption_owner="html_template",
        enabled=True,
        ffmpeg_bin=None,
    )

    assert result.reason != "ffmpeg_unavailable"
    assert result.outcome == "applied"
    assert seen_cmds, "Expected ffmpeg splice command to execute"
    assert seen_cmds[0][0] == os.path.abspath(str(bundled_ffmpeg))


def test_automotion_beta_passes_ffmpeg_bin_to_apply_layered_cutaway_hook():
    beta_path = (
        Path(__file__).resolve().parents[1]
        / "services"
        / "studio"
        / "jobs_parts"
        / "automotion_beta.py"
    )
    tree = ast.parse(beta_path.read_text(encoding="utf-8"))
    hook_calls: list[ast.Call] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "apply_layered_cutaway_hook"
        ):
            hook_calls.append(node)

    assert hook_calls, "Expected at least one apply_layered_cutaway_hook call in automotion_beta.py"
    for call in hook_calls:
        kw_names = {kw.arg for kw in call.keywords}
        assert "ffmpeg_bin" in kw_names, "automotion_beta.py must explicitly pass ffmpeg_bin to apply_layered_cutaway_hook"


def test_apply_layered_cutaway_hook_forwards_ffmpeg_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    captured: dict[str, object] = {}

    def _fake_apply(**kwargs):
        captured.update(kwargs)
        return studio_bridge.LayeredCutawayResult(
            outcome="preserved",
            stage="layered",
            caption_owner="html_template",
            output_path=Path(kwargs["live_plate_path"]),
            original_plate_path=Path(kwargs["live_plate_path"]),
            applied_intervals=(),
            clock={},
            reason="test_stub",
        )

    monkeypatch.setattr(studio_bridge, "apply_layered_cutaway_before_captions", _fake_apply)

    bundled_ffmpeg = str(tmp_path / "ffmpeg.exe")
    studio_jobs.apply_layered_cutaway_hook(
        live_plate_path=tmp_path / "plate.mp4",
        output_path=tmp_path / "out.mp4",
        intervals=[],
        clock={"fps_num": 30, "fps_den": 1, "frames": 30, "width": 1080, "height": 1920},
        stage="layered",
        caption_owner="html_template",
        enabled=True,
        ffmpeg_bin=bundled_ffmpeg,
    )
    assert captured.get("ffmpeg_bin") == bundled_ffmpeg


def test_cloner_media_and_vision_resolves_bundled_ffmpeg_without_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bundled_ffmpeg = tmp_path / "bundled" / "ffmpeg.exe"
    bundled_ffprobe = tmp_path / "bundled" / "ffprobe.exe"
    bundled_ffmpeg.parent.mkdir(parents=True)
    bundled_ffmpeg.write_bytes(b"")
    bundled_ffprobe.write_bytes(b"")

    import backend.utils.ffmpeg_utils as ffmpeg_utils

    monkeypatch.delenv("AUTOCLIP_FFMPEG_PATH", raising=False)
    monkeypatch.delenv("AUTOCLIP_FFPROBE_PATH", raising=False)
    monkeypatch.setattr(media_and_vision._cl().shutil, "which", lambda _name: None)
    monkeypatch.setattr(ffmpeg_utils, "get_ffmpeg_path", lambda: str(bundled_ffmpeg))
    monkeypatch.setattr(ffmpeg_utils, "get_ffprobe_path", lambda: str(bundled_ffprobe))

    assert media_and_vision._ffmpeg_bin() == os.path.abspath(str(bundled_ffmpeg))
    assert media_and_vision._ffprobe_bin() == os.path.abspath(str(bundled_ffprobe))

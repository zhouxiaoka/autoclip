"""Regression tests for v1.7.8 Sentry fixes: PYTHON-FASTAPI-D3 and PYTHON-FASTAPI-J (UTF-8 subprocess)."""
from __future__ import annotations

import subprocess

import pytest

from backend.core import desktop_env_guard, project_cancellation
from backend.core.failure_codes import UserFacingError
from backend.services import output_branding
from backend.services.studio import audio as studio_audio
from backend.services.studio.qa import media as qa_media
from backend.services.studio.templates.cloner_parts import jobs as cloner_jobs
from backend.services.studio.templates.cloner_parts import media_and_vision


def test_d3_download_reference_url_sets_download_failed_code_and_skips_sentry(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-D3: reference URL download failure must carry code='download_failed' and skip Sentry."""
    from backend.utils import download_recovery

    monkeypatch.setattr(
        download_recovery,
        "download_with_recovery",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("network unreachable")),
    )

    with pytest.raises(UserFacingError) as exc_info:
        media_and_vision.download_reference_url("https://example.com/ref", tmp_path)

    assert exc_info.value.code == "download_failed"
    studio_code, clone_code = cloner_jobs._classify_clone_codes(exc_info.value, step="download")
    assert studio_code == "source_blocked"
    assert clone_code == "download_failed"
    assert clone_code in cloner_jobs._SENTRY_SKIP_CLONE_CODES


def test_j_text_subprocess_helpers_force_utf8_replace_encoding(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-J: text=True subprocess calls must pass encoding='utf-8' and errors='replace' for Windows."""
    seen_kwargs: list[dict] = []

    def _fake_run(cmd, **kwargs):
        seen_kwargs.append(dict(kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

    # 1. studio/audio.py: measure_loudnorm
    studio_audio.measure_loudnorm(["-i", "x.mp4"], _fake_run, timeout=5.0)
    assert seen_kwargs[-1]["encoding"] == "utf-8"
    assert seen_kwargs[-1]["errors"] == "replace"

    # 2. studio/qa/media.py: run(..., text=True)
    monkeypatch.setattr(qa_media.subprocess, "run", _fake_run)
    qa_media.run(["ffprobe", "-version"], 5.0, text=True)
    assert seen_kwargs[-1]["encoding"] == "utf-8"
    assert seen_kwargs[-1]["errors"] == "replace"

    # 3. output_branding.py: _ffmpeg(..., text=True)
    monkeypatch.setattr(project_cancellation, "run", _fake_run)
    output_branding._ffmpeg(["ffprobe", "-version"], timeout=5, text=True)
    assert seen_kwargs[-1]["encoding"] == "utf-8"
    assert seen_kwargs[-1]["errors"] == "replace"

    # 4. desktop_env_guard.py: probe_media_anomalies
    monkeypatch.setattr(desktop_env_guard.subprocess, "run", _fake_run)
    desktop_env_guard.probe_media_anomalies(tmp_path / "clip.mp4")
    assert seen_kwargs[-1]["encoding"] == "utf-8"
    assert seen_kwargs[-1]["errors"] == "replace"

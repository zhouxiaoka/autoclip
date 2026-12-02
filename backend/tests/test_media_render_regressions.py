"""Regression tests for render duration fallback, Windows file-lock rename/cleanup resilience, Whisper HF timeouts, and macOS subtitle smoke."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest


def test_render_duration_probe_falls_back_to_preflight_when_container_duration_is_zero(monkeypatch, tmp_path):
    """When ffprobe returns duration=0 (e.g. WebM/MKV), render_draft must fall back to preflight duration instead of failing scene validation."""
    from backend.services.studio import preflight, render
    from backend.services.studio.models import Draft, Scene

    video = tmp_path / "recording.webm"
    video.write_bytes(b"fake-webm")
    draft = Draft(id="d1", title="WebM", scenes=[Scene(id="s1", start=0.0, end=5.0)])

    monkeypatch.setattr(render, "_probe", lambda _v: {"duration": 0.0, "width": 1280, "height": 720, "rotation": 0})
    monkeypatch.setattr(
        preflight,
        "probe_from_info",
        lambda path, info=None: preflight.MaterialProbe(preflight.ProbeState.READABLE, Path(path), 10.0, True),
    )

    validated_with = []

    def spy_validate(scenes, duration):
        validated_with.append(duration)
        raise RuntimeError("stop-after-validate")

    monkeypatch.setattr(render, "validate_scenes", spy_validate)
    with pytest.raises(RuntimeError, match="stop-after-validate"):
        render.render_draft("p1", video, draft, "j1", lambda _p: None)
    assert validated_with == [10.0]


def test_output_branding_retries_locked_rename_on_winerror_32(monkeypatch, tmp_path):
    """output_branding.append_outro must retry atomic os.replace when Windows AV briefly holds the fresh mp4."""
    from backend.services import output_branding

    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    src.write_bytes(b"video-data")
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    real_replace = os.replace
    attempts = []

    def flaky_replace(a, b):
        attempts.append((Path(a), Path(b)))
        if len(attempts) <= 2:
            err = PermissionError("sharing violation")
            err.winerror = 32  # type: ignore[attr-defined]
            raise err
        return real_replace(a, b)

    monkeypatch.setattr(os, "replace", flaky_replace)
    added = output_branding.append_outro(src, dst, width=1080, height=1920, enabled=False)
    assert added is False
    assert len(attempts) == 3
    assert dst.read_bytes() == b"video-data"


def test_whisper_download_sets_hf_hub_timeouts_before_import_and_on_constants(monkeypatch, tmp_path):
    """Whisper model download must configure HF_HUB_DOWNLOAD_TIMEOUT before importing huggingface_hub and update constants."""
    from backend.services import whisper_model_manager as wm

    monkeypatch.delenv("HF_HUB_DOWNLOAD_TIMEOUT", raising=False)
    monkeypatch.delenv("HF_HUB_ETAG_TIMEOUT", raising=False)

    env_at_import: dict[str, str | None] = {}
    fake_constants = ModuleType("huggingface_hub.constants")
    fake_constants.HF_HUB_DOWNLOAD_TIMEOUT = 10  # type: ignore[attr-defined]
    fake_constants.HF_HUB_ETAG_TIMEOUT = 10  # type: ignore[attr-defined]

    fake_hf = ModuleType("huggingface_hub")
    fake_hf.constants = fake_constants  # type: ignore[attr-defined]

    def fake_snapshot_download(**kwargs):
        raise RuntimeError("stop-after-timeout-check")

    fake_hf.snapshot_download = fake_snapshot_download  # type: ignore[attr-defined]

    real_import = __import__

    def spy_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "huggingface_hub":
            env_at_import["download"] = os.environ.get("HF_HUB_DOWNLOAD_TIMEOUT")
            env_at_import["etag"] = os.environ.get("HF_HUB_ETAG_TIMEOUT")
            return fake_hf
        if name == "huggingface_hub.constants":
            return fake_constants
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf)
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", fake_constants)
    monkeypatch.setattr("builtins.__import__", spy_import)
    monkeypatch.setattr(wm.whisper_runtime, "ensure_on_path", lambda: None)
    monkeypatch.setattr(wm.whisper_runtime, "get_models_dir", lambda: tmp_path)
    monkeypatch.setattr(wm, "_silence_download_progress", lambda: None)
    monkeypatch.setattr(wm, "_disable_xet", lambda: None)
    monkeypatch.setattr(wm, "download_plan", lambda: [("mirror", "https://hf-mirror.com")])

    mgr = wm.WhisperModelManager()
    mgr._download_state["base"] = {"status": "downloading", "progress": 0}
    mgr._download_blocking("base")

    assert env_at_import.get("download") == str(int(wm._HF_STALL_TIMEOUT_SEC))
    assert env_at_import.get("etag") == "15"
    assert int(fake_constants.HF_HUB_DOWNLOAD_TIMEOUT) == int(wm._HF_STALL_TIMEOUT_SEC)
    assert int(fake_constants.HF_HUB_ETAG_TIMEOUT) == 15


def test_verify_macos_bundle_smoke_renders_subtitles():
    """macOS bundle smoke verification must exercise real CJK subtitle rendering (subtitles=True)."""
    script = (Path(__file__).resolve().parents[2] / "scripts" / "verify_macos_bundle.py").read_text(encoding="utf-8")
    assert "subtitles=True" in script
    assert "input.srt" in script

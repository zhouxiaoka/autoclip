"""Regression tests for v1.7.5 Sentry noise hygiene (C0/C1, 5M, 36)."""
from __future__ import annotations

import logging
import sys
import types
from types import SimpleNamespace

import pytest
import requests

from backend.core import sentry_setup
from backend.services import bilibili_publisher as bili
from backend.services import sensevoice_runtime as sv_runtime
from backend.services.whisper_model_manager import ModelStatus, WhisperModelManager


VALID_COOKIE = "SESSDATA=abc123; bili_jct=csrf456; DedeUserID=123456"


def test_bilibili_verify_cookie_converts_ssl_and_network_errors_to_502():
    """PYTHON-FASTAPI-C0 / C1: SSL/proxy/network failures in verify_cookie raise BilibiliError(502), not 500."""
    class _SSLFailSession:
        def get(self, *args, **kwargs):
            raise requests.exceptions.SSLError("EOF occurred in violation of protocol")

    with pytest.raises(bili.BilibiliError) as ssl_exc:
        bili.verify_cookie(VALID_COOKIE, session=_SSLFailSession())
    assert ssl_exc.value.status_code == 502
    assert "SSL" in str(ssl_exc.value) or "TLS" in str(ssl_exc.value)

    class _ConnFailSession:
        def get(self, *args, **kwargs):
            raise requests.exceptions.ConnectionError("proxy unreachable")

    with pytest.raises(bili.BilibiliError) as conn_exc:
        bili.verify_cookie(VALID_COOKIE, session=_ConnFailSession())
    assert conn_exc.value.status_code == 502
    assert "网络" in str(conn_exc.value) or "代理" in str(conn_exc.value)


def test_whisper_model_download_network_error_is_posthog_only_and_not_sent_to_sentry(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-5M: expected network failures during Whisper model download do not hit Sentry."""
    assert "network" in sentry_setup.POSTHOG_ONLY_STUDIO_ERROR_CODES

    captured: list[tuple[object, dict]] = []
    monkeypatch.setattr(
        sentry_setup,
        "capture_studio_exception",
        lambda exc, **kwargs: captured.append((exc, kwargs)),
    )

    def _drop(**kwargs):
        raise ConnectionError("reset by peer")

    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = _drop
    utils = types.ModuleType("huggingface_hub.utils")
    utils.disable_progress_bars = lambda: None
    constants = types.ModuleType("huggingface_hub.constants")
    constants.HF_HUB_DISABLE_XET = False
    hub.constants = constants
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setitem(sys.modules, "huggingface_hub.utils", utils)
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", constants)
    monkeypatch.setattr(
        "backend.services.whisper_model_manager.download_plan",
        lambda: [("huggingface", "https://huggingface.co")],
    )
    monkeypatch.setenv("AUTOCLIP_WHISPER_MODELS_DIR", str(tmp_path / "models"))

    manager = WhisperModelManager()
    manager._download_blocking("base")

    assert manager.get_model_info("base").status == ModelStatus.ERROR
    assert captured == []


def test_sensevoice_worker_failure_logs_warning_not_error(monkeypatch, tmp_path, caplog):
    """PYTHON-FASTAPI-36: handled SenseVoice failures log WARNING only so Sentry LoggingIntegration stays quiet."""
    def _failed_run(command, **kwargs):
        log = kwargs.get("stderr")
        if log is not None:
            log.write(b"RuntimeError: onnxruntime crash\n")
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(sv_runtime.subprocess, "run", _failed_run)
    with caplog.at_level(logging.WARNING, logger=sv_runtime.__name__):
        with pytest.raises(RuntimeError, match="SenseVoice"):
            sv_runtime.worker("transcribe", tmp_path / "result.json", timeout=5)
    assert any(r.levelno == logging.WARNING for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)

    caplog.clear()

    def _spawn_error(command, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(sv_runtime.subprocess, "run", _spawn_error)
    with caplog.at_level(logging.WARNING, logger=sv_runtime.__name__):
        with pytest.raises(RuntimeError, match="SenseVoice"):
            sv_runtime.worker("transcribe", tmp_path / "result.json", timeout=5)
    assert any(r.levelno == logging.WARNING for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)

"""Regression tests for v1.8.5 backend P1 hotfixes (Issues #1484, Sentry 5M/FH/D4, OpenAI-compat 200/400 errors)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------------------
# 1. #1484 + Sentry PYTHON-FASTAPI-5M: Whisper ModelScope fallback + lazy HF import
# ---------------------------------------------------------------------------


def test_whisper_download_plan_auto_always_includes_modelscope(monkeypatch):
    from backend.services import whisper_model_manager as wmm

    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    monkeypatch.setattr(wmm, "model_source", lambda: "auto")
    # Even when huggingface.co answers HEAD (e.g. half-working proxy / HTTP error),
    # ModelScope must stay in the auto fallback chain.
    monkeypatch.setattr(wmm, "_reachable", lambda _url, timeout=3.0: True)

    plan = wmm.download_plan()
    sources = [src for src, _ in plan]
    assert "modelscope" in sources
    assert sources == ["huggingface", "hf-mirror", "modelscope"]


def test_whisper_modelscope_download_does_not_import_huggingface_hub(tmp_path: Path, monkeypatch):
    from backend.services import whisper_model_manager as wmm
    from backend.services import whisper_runtime

    monkeypatch.setattr(whisper_runtime, "ensure_on_path", lambda: None)
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path)
    monkeypatch.setattr(wmm, "download_plan", lambda: [("modelscope", wmm.MODELSCOPE_ENDPOINT)])

    called_ms = []

    def _fake_ms(repo_id, cache_dir, *, progress_cb=None):
        called_ms.append(repo_id)
        snap = cache_dir / "snapshots" / "modelscope"
        snap.mkdir(parents=True, exist_ok=True)
        for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
            (snap / name).write_bytes(b"ok")
        if progress_cb:
            progress_cb(100)
        return str(snap)

    monkeypatch.setattr(wmm, "_download_from_modelscope", _fake_ms)
    # Poison huggingface_hub import to guarantee ModelScope path never touches it.
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)

    mgr = wmm.WhisperModelManager()
    monkeypatch.setattr(mgr, "_model_cache_dir", lambda name: tmp_path / f"models--{name}")
    monkeypatch.setattr(mgr, "get_local_model_path", lambda name: str(tmp_path / f"models--{name}" / "snapshots" / "modelscope"))
    mgr._download_state["tiny"] = {"status": "downloading", "progress": 0, "error": None}

    mgr._download_blocking("tiny")
    assert len(called_ms) == 1
    assert mgr._download_state["tiny"]["status"] == "downloaded"


# ---------------------------------------------------------------------------
# 2. Sentry PYTHON-FASTAPI-FH: output_branding ProjectDeleted & Windows retry race
# ---------------------------------------------------------------------------


def test_append_outro_propagates_project_deleted_without_replace_error(tmp_path: Path, monkeypatch):
    from backend.core import project_cancellation
    from backend.services import output_branding

    src = tmp_path / "body.mp4"
    dst = tmp_path / "final.mp4"
    src.write_bytes(b"body")

    def _raise_deleted(*_a, **_k):
        src.unlink(missing_ok=True)
        raise project_cancellation.ProjectDeleted("deleted")

    monkeypatch.setattr(output_branding, "_append", _raise_deleted)
    with pytest.raises(project_cancellation.ProjectDeleted):
        output_branding.append_outro(src, dst, width=1080, height=1920, enabled=True)


def test_replace_file_with_retry_tolerates_completed_rename_after_win_lock(tmp_path: Path, monkeypatch):
    import os

    from backend.services import output_branding

    src = tmp_path / "src.mp4"
    dst = tmp_path / "dst.mp4"
    src.write_bytes(b"video")

    attempts = {"n": 0}

    def _flaky_replace(a, b):
        attempts["n"] += 1
        if attempts["n"] == 1:
            # Simulate Windows AV completing move asynchronously after raising sharing violation
            dst.write_bytes(src.read_bytes())
            src.unlink()
            err = PermissionError("sharing violation")
            err.winerror = 32
            raise err
        raise FileNotFoundError("already moved")

    monkeypatch.setattr(os, "replace", _flaky_replace)
    output_branding.replace_file_with_retry(src, dst)
    assert dst.is_file()
    assert attempts["n"] == 2


# ---------------------------------------------------------------------------
# 3. studio_auto_frame CPU speedup & Sentry D4 stderr diagnostics
# ---------------------------------------------------------------------------


def test_hard_cuts_uses_4fps_sampling_and_devnull(tmp_path: Path, monkeypatch):
    from backend.services.studio import framing

    captured: dict = {}

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(framing.subprocess, "run", _fake_run)
    dummy = tmp_path / "clip.mp4"
    dummy.write_bytes(b"mp4")
    # Long clip (>=20s) uses 4fps sampling for Windows CPU speedup
    assert framing._hard_cuts(dummy, 0.0, 30.0) == []
    vf_idx = captured["cmd"].index("-vf")
    assert captured["cmd"][vf_idx + 1].startswith("fps=4,scale=320:-2,")
    assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
    assert captured["kwargs"]["encoding"] == "utf-8"
    assert captured["kwargs"]["errors"] == "replace"
    # Short clip (<20s) preserves full-framerate exact cut detection
    assert framing._hard_cuts(dummy, 0.0, 10.0) == []
    vf_idx2 = captured["cmd"].index("-vf")
    assert captured["cmd"][vf_idx2 + 1].startswith("scale=320:-2,")


# ---------------------------------------------------------------------------
# 4. OpenAI-compatible gateway HTTP 200 error envelope & HTTP 400 INVALID_KEY
# ---------------------------------------------------------------------------


def test_from_sdk_completion_raises_stream_error_on_http_200_error_envelope():
    from backend.core.llm_stream_parts.parsers import StreamError, from_sdk_completion

    class _FakeSdkResp:
        choices = []

        def model_dump(self):
            return {"error": {"message": "无效的令牌", "code": "invalid_token"}}

    with pytest.raises(StreamError, match="无效的令牌"):
        from_sdk_completion(_FakeSdkResp())


def test_upstream_errors_classifies_http_400_invalid_token_and_http_200_envelope():
    from backend.core.upstream_errors import UpstreamErrorType, classify_upstream_error

    c400 = classify_upstream_error(400, {"error": {"message": "无效的令牌 (request id: abc)", "type": "new_api_error"}})
    assert c400.error_type is UpstreamErrorType.INVALID_KEY
    assert c400.retryable is False

    c400_en = classify_upstream_error(400, {"error": {"message": "invalid_token", "code": "bad_request"}})
    assert c400_en.error_type is UpstreamErrorType.INVALID_KEY
    assert c400_en.retryable is False

    c200_quota = classify_upstream_error(200, {"error": {"message": "余额不足", "code": "insufficient_quota"}})
    assert c200_quota.error_type is UpstreamErrorType.INSUFFICIENT_QUOTA
    assert c200_quota.retryable is False


# ---------------------------------------------------------------------------
# 5. HTTP 400 model_not_found vs unsupported parameter in openai_compat.py
# ---------------------------------------------------------------------------


def test_is_model_not_found_distinguishes_missing_model_from_bad_param():
    from backend.core.llm_providers_parts.openai_compat import _is_model_not_found_error

    class _HttpErr(Exception):
        def __init__(self, status_code: int, msg: str):
            super().__init__(msg)
            self.status_code = status_code

    assert _is_model_not_found_error(_HttpErr(400, "Error code: 400 - {'error': {'message': '模型不存在'}}")) is True
    assert _is_model_not_found_error(_HttpErr(400, "Error code: 400 - {'error': {'message': 'no available channel for model foo'}}")) is True
    assert _is_model_not_found_error(_HttpErr(400, "Error code: 400 - {'error': {'code': 'model_not_found'}}")) is True
    # 5xx transient channel outage must NEVER be treated as model_not_found
    assert _is_model_not_found_error(_HttpErr(503, "Error code: 503 - {'error': {'message': '没有可用渠道'}}")) is False
    assert _is_model_not_found_error(_HttpErr(400, "Error code: 400 - response_format json_object is not supported")) is False
    assert _is_model_not_found_error(_HttpErr(400, "Error code: 400 - unknown parameter enable_thinking")) is False

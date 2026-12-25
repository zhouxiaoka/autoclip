"""Tests for GET/POST /api/v1/studio/packaging/status|install endpoints."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1.studio_routes import editor_export
from backend.services import packaging_runtime


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(editor_export.router, prefix="/api/v1/studio")
    return TestClient(app)


def test_packaging_status_sanitizes_local_paths_and_reports_missing_browser(monkeypatch):
    monkeypatch.setattr(
        packaging_runtime,
        "get_status",
        lambda: {
            "status": "not_installed",
            "progress": 0,
            "message": "",
            "log_tail": "/Users/secret/path/pip.log",
            "install_dir": "/Users/secret/.autoclip/packaging",
            "browsers_path": "/Users/secret/.autoclip/browsers",
            "platform_supported": True,
            "browser": {
                "mode": "chromium-headless-shell",
                "channel": None,
                "needs_download": True,
                "ready": False,
            },
            "fallback_template": "classic",
            "blocks_output": False,
        },
    )

    resp = _client().get("/api/v1/studio/packaging/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["installed"] is False
    assert body["installing"] is False
    assert body["stage"] == "not_installed"
    assert body["error"] == ""
    assert body["missing_browser"] is True
    assert body["browser_mode"] == "chromium-headless-shell"
    # Must never leak local filesystem paths or raw logs.
    assert "install_dir" not in body
    assert "browsers_path" not in body
    assert "log_tail" not in body
    assert "/Users/secret" not in resp.text


def test_packaging_install_idempotent_when_already_installed(monkeypatch):
    monkeypatch.setattr(packaging_runtime, "is_installed", lambda: True)
    monkeypatch.setattr(
        packaging_runtime,
        "browser_plan",
        lambda: {"ready": True, "mode": "system", "channel": "chrome", "executable": "/Applications/Chrome", "needs_download": False},
    )
    monkeypatch.setattr(packaging_runtime, "download_host", lambda: None)
    with packaging_runtime._state_lock:
        packaging_runtime._state.update(status="not_installed", progress=0, message="", log_tail="")

    resp = _client().post("/api/v1/studio/packaging/install")
    assert resp.status_code == 200
    body = resp.json()
    assert body["started"] is False
    assert body["installed"] is True
    assert body["installing"] is False
    assert body["missing_browser"] is False
    assert body["browser_mode"] == "system"
    assert "/Applications/Chrome" not in resp.text


def test_packaging_install_starts_once_and_is_idempotent_while_installing(monkeypatch):
    launched = []

    class _FakeThread:
        def __init__(self, target, args=(), name=None, daemon=None):
            launched.append((target, args, name))

        def start(self):
            pass

    monkeypatch.setattr(packaging_runtime, "is_installed", lambda: False)
    monkeypatch.setattr(packaging_runtime.threading, "Thread", _FakeThread)
    monkeypatch.setattr(
        packaging_runtime,
        "browser_plan",
        lambda: {"ready": False, "mode": "chromium-headless-shell", "channel": None, "executable": None, "needs_download": True},
    )
    monkeypatch.setattr(packaging_runtime, "download_host", lambda: None)
    with packaging_runtime._state_lock:
        packaging_runtime._state.update(status="not_installed", progress=0, message="", log_tail="")

    client = _client()
    r1 = client.post("/api/v1/studio/packaging/install")
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["started"] is True
    assert b1["installing"] is True
    assert b1["installed"] is False
    assert len(launched) == 1

    # Second concurrent request must be idempotent (started=False, no second thread).
    r2 = client.post("/api/v1/studio/packaging/install")
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["started"] is False
    assert b2["installing"] is True
    assert len(launched) == 1

    # Reset state cleanly for subsequent tests.
    with packaging_runtime._state_lock:
        packaging_runtime._state.update(status="not_installed", progress=0, message="", log_tail="")

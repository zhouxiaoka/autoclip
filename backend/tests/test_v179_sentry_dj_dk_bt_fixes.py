"""Regression tests for v1.7.8 Sentry findings (PYTHON-FASTAPI-DJ, DK/DH/DD, BT, DG/D5/DF)."""
from __future__ import annotations

import http.client
import socket
import subprocess
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace

import pytest

from backend.core import sentry_setup
from backend.core.failure_codes import UserFacingError
from backend.services.studio import framing
from backend.services.studio.framing_parts.pipeline import _scan_speakers_subprocess
from backend.services.studio.templates.cloner_parts.media_and_vision import (
    resolve_and_validate_reference_url,
    validate_public_reference_url,
)

# ---------------------------------------------------------------------------
# 1. PYTHON-FASTAPI-DJ: InvalidURL / control-char URLs must raise UserFacingError, not 500
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_url",
    [
        "https://www.youtube.com/watch?v=abc def",
        "https://www.youtube.com/watch?v=abc\r\nX-Injected: 1",
        "https://www.youtube.com/watch?v=abc\t123",
    ],
)
def test_validate_public_reference_url_rejects_whitespace_and_control_chars(bad_url):
    with pytest.raises(UserFacingError) as exc_info:
        validate_public_reference_url(bad_url)
    assert exc_info.value.code == "validation"


def test_resolve_reference_url_wraps_invalid_url_and_bad_redirect_as_validation_error(monkeypatch):
    def fake_getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    # Case A: http.client.InvalidURL raised during probe
    class InvalidUrlOpener:
        def open(self, req, timeout=5):
            raise http.client.InvalidURL("URL can't contain control characters.")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: InvalidUrlOpener())
    with pytest.raises(UserFacingError) as exc_info:
        resolve_and_validate_reference_url("https://www.youtube.com/watch?v=valid")
    assert exc_info.value.code == "validation"

    # Case B: 302 redirect Location containing spaces / CRLF
    class BadRedirectOpener:
        def open(self, req, timeout=5):
            headers = Message()
            headers["Location"] = "https://www.youtube.com/watch?v=bad space\r\nfoo"
            raise urllib.error.HTTPError(req.full_url, 302, "Found", headers, None)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: BadRedirectOpener())
    with pytest.raises(UserFacingError) as exc_info2:
        resolve_and_validate_reference_url("https://short.example.com/clip")
    assert exc_info2.value.code == "validation"


# ---------------------------------------------------------------------------
# 2. PYTHON-FASTAPI-DK / DH / DD: import_visual releases DB session before long I/O
# ---------------------------------------------------------------------------

def test_import_visual_releases_db_session_before_long_io(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.api.v1 import studio as studio_facade
    from backend.api.v1.studio_routes import intake
    from backend.core.database import get_db

    events: list[str] = []

    class TrackingDB:
        def __init__(self):
            self.closed = False
            self._saved = SimpleNamespace(id="proj-dk", video_path=None, status="pending")

        def close(self):
            self.closed = True
            events.append("db.close")

        def commit(self):
            events.append("db.commit")

        def rollback(self):
            events.append("db.rollback")

        def get(self, _model, pid):
            self.closed = False
            return self._saved if pid == "proj-dk" else None

    class FakeProjectService:
        def __init__(self, db):
            self.db = db

        def create_project(self, _data, **_kw):
            self.db.closed = False
            events.append("db.create_project")
            return self.db._saved

    async def fake_stage_for_gate(*_a, **_kw):
        events.append(f"stage_for_gate(db_closed={db.closed})")

    def fake_call(fn, *args, **kwargs):
        events.append(f"inspect_project(db_closed={db.closed})")
        return "run-1"

    db = TrackingDB()
    monkeypatch.setattr(intake, "_stage_for_gate", fake_stage_for_gate)
    monkeypatch.setattr(studio_facade, "ProjectService", FakeProjectService)
    monkeypatch.setattr(studio_facade, "call", fake_call)
    monkeypatch.setattr(studio_facade.store, "directory", lambda pid: tmp_path / pid)

    app = FastAPI()
    app.state.mode = "desktop"
    app.include_router(intake.router, prefix="/api/v1/studio")
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    resp = client.post(
        "/api/v1/studio/import",
        files={"video": ("clip.mp4", b"\x00" * 64, "video/mp4")},
        data={"name": "test"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["project_id"] == "proj-dk"
    assert "stage_for_gate(db_closed=True)" in events
    assert "inspect_project(db_closed=True)" in events
    # DB was closed before staging and after create_project before streaming the upload to disk
    assert events.index("db.close") < events.index("db.create_project")
    create_idx = events.index("db.create_project")
    commit_idx = events.index("db.commit")
    assert "db.close" in events[create_idx:commit_idx]


# ---------------------------------------------------------------------------
# 3. PYTHON-FASTAPI-BT & Sentry DG/D5/DF: timeout wrapping + UserFacingError validation filter
# ---------------------------------------------------------------------------

def test_scan_speakers_subprocess_wraps_timeout_as_user_facing_error(monkeypatch, tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    scenes = [SimpleNamespace(id="s1", start=0.0, end=10.0, model_dump=lambda: {"id": "s1", "start": 0.0, "end": 10.0})]

    monkeypatch.setattr(framing, "is_installed", lambda: True)

    def raise_timeout(cmd, *, timeout, env):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    monkeypatch.setattr(framing, "_run_worker_subprocess", raise_timeout)

    with pytest.raises(UserFacingError) as exc_info:
        _scan_speakers_subprocess(video, scenes)
    assert exc_info.value.code == "timeout"


def test_sentry_drops_user_facing_validation_errors_but_keeps_unexpected_value_errors(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))

    # UserFacingError(code='validation') -> dropped from Sentry (PostHog-only)
    uf_err = UserFacingError("单个切片不能超过 30 分钟", code="validation")
    event_uf = {
        "tags": {"area": "studio", "phase": "editor", "error_code": "validation"},
        "exception": {"values": [{"type": "UserFacingError", "value": str(uf_err)}]},
    }
    assert sentry_setup.before_send(event_uf, {"exc_info": (UserFacingError, uf_err, None)}) is None
    assert sentry_setup.before_send(event_uf) is None

    # Unexpected internal ValueError with error_code='validation' -> still reported at warning level
    event_val = {
        "tags": {"area": "studio", "phase": "production", "error_code": "validation"},
        "exception": {"values": [{"type": "ValueError", "value": "internal invariant"}]},
    }
    clean = sentry_setup.before_send(event_val)
    assert clean is not None
    assert clean["level"] == "warning"

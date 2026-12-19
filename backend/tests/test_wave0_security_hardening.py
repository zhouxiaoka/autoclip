"""Wave 0 (P0-3) security hardening regression tests.

Covers:
  1. ApiTokenAuthMiddleware strict token enforcement (no loopback bypass when token
     or AUTOCLIP_REQUIRE_API_TOKEN is configured; loopback dev mode preserved when unset).
  2. backend/api/v1/files.py Path.resolve() directory allowlist containment & cross-project guard.
  3. backend/core/shared_config.py atomic _save_settings (temp + fsync + os.replace + logger).
  4. src-tauri/tauri.conf.json plugin permission tightening (no fs.all, restricted shell.open).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from backend.api.v1 import files as files_api
from backend.core.api_auth import ApiTokenAuthMiddleware
from backend.core.shared_config import ConfigManager

REPO_ROOT = Path(__file__).resolve().parents[2]


def _asgi_request(
    app,
    *,
    method: str = "GET",
    path: str = "/api/v1/files/clips/c1/download",
    headers: dict[str, str] | None = None,
    client: tuple[str, int] = ("127.0.0.1", 54321),
) -> tuple[int, bytes]:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("latin-1"),
        "query_string": b"",
        "headers": raw_headers,
        "client": client,
        "server": ("127.0.0.1", 8000),
    }
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], body


def _ok_app():
    async def app(scope, receive, send):
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "http.response.body", "body": b'{"ok":true}'})

    return app


class TestApiTokenAuthHardening:
    def test_token_enforced_even_on_loopback(self, monkeypatch):
        monkeypatch.setenv("AUTOCLIP_API_TOKEN", "wave0-secret-token")
        monkeypatch.delenv("AUTOCLIP_REQUIRE_API_TOKEN", raising=False)
        app = ApiTokenAuthMiddleware(_ok_app())

        status, _ = _asgi_request(app, client=("127.0.0.1", 12345))
        assert status == 401

        status, _ = _asgi_request(
            app,
            client=("127.0.0.1", 12345),
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert status == 401

        status, _ = _asgi_request(
            app,
            client=("127.0.0.1", 12345),
            headers={"Authorization": "Bearer wave0-secret-token"},
        )
        assert status == 200

        status, _ = _asgi_request(
            app,
            client=("127.0.0.1", 12345),
            headers={"X-AutoClip-Token": "wave0-secret-token"},
        )
        assert status == 200

    def test_require_token_flag_fails_closed_when_token_missing(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
        monkeypatch.setenv("AUTOCLIP_REQUIRE_API_TOKEN", "1")
        app = ApiTokenAuthMiddleware(_ok_app())

        status, _ = _asgi_request(app, client=("127.0.0.1", 12345))
        assert status == 401

    def test_loopback_dev_mode_preserved_when_unset(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
        monkeypatch.delenv("AUTOCLIP_REQUIRE_API_TOKEN", raising=False)
        monkeypatch.delenv("AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN", raising=False)
        app = ApiTokenAuthMiddleware(_ok_app())

        status, _ = _asgi_request(app, client=("127.0.0.1", 12345))
        assert status == 200

        status, _ = _asgi_request(app, client=("10.0.0.9", 12345))
        assert status == 403


class TestFilesRoutePathContainment:
    def test_require_video_path_allows_file_inside_data_dir(self, tmp_path, monkeypatch):
        data_dir = tmp_path / "data"
        monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
        clip_file = data_dir / "projects" / "p1" / "output" / "clips" / "c1.mp4"
        clip_file.parent.mkdir(parents=True)
        clip_file.write_bytes(b"mp4-bytes")

        resolved = files_api._require_video_path(str(clip_file), "切片")
        assert resolved == clip_file.resolve()

    def test_require_video_path_rejects_outside_and_traversal_with_403(self, tmp_path, monkeypatch):
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
        outside = tmp_path / "secret.txt"
        outside.write_text("top-secret", encoding="utf-8")

        for raw in (str(outside), str(data_dir / ".." / "secret.txt")):
            with pytest.raises(HTTPException) as exc:
                files_api._require_video_path(raw, "切片")
            assert exc.value.status_code == 403

    def test_require_video_path_rejects_symlink_escape_with_403(self, tmp_path, monkeypatch):
        data_dir = tmp_path / "data"
        clips_dir = data_dir / "projects" / "p1" / "output" / "clips"
        clips_dir.mkdir(parents=True)
        monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
        outside = tmp_path / "outside.mp4"
        outside.write_bytes(b"secret")
        escape_link = clips_dir / "escape.mp4"
        escape_link.symlink_to(outside)

        with pytest.raises(HTTPException) as exc:
            files_api._require_video_path(str(escape_link), "切片")
        assert exc.value.status_code == 403

    def test_require_video_path_missing_in_root_returns_404(self, tmp_path, monkeypatch):
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
        missing = data_dir / "projects" / "p1" / "output" / "clips" / "missing.mp4"

        with pytest.raises(HTTPException) as exc:
            files_api._require_video_path(str(missing), "切片")
        assert exc.value.status_code == 404

    def test_project_collection_video_rejects_cross_project_collection(self):
        db = MagicMock()
        proj_query = MagicMock()
        proj_query.filter.return_value.first.return_value = SimpleNamespace(id="proj-a")
        col_query = MagicMock()
        col_query.filter.return_value.first.return_value = SimpleNamespace(
            id="col-1", project_id="proj-b", export_path="/tmp/x.mp4"
        )
        db.query.side_effect = [proj_query, col_query]

        with pytest.raises(HTTPException) as exc:
            asyncio.run(files_api.get_project_collection_video("proj-a", "col-1", db=db))
        assert exc.value.status_code == 403


class TestSharedConfigAtomicSave:
    def test_save_settings_writes_atomically_with_fsync_and_replace(self, tmp_path, monkeypatch):
        data_dir = tmp_path / "data"
        monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
        cm = ConfigManager()

        fsync_called = []
        replace_called = []
        orig_fsync = os.fsync
        orig_replace = os.replace

        def spy_fsync(fd):
            fsync_called.append(fd)
            return orig_fsync(fd)

        def spy_replace(src, dst):
            replace_called.append((Path(src), Path(dst)))
            return orig_replace(src, dst)

        monkeypatch.setattr(os, "fsync", spy_fsync)
        monkeypatch.setattr(os, "replace", spy_replace)

        cm.update_settings(chunk_size=12345)

        settings_path = data_dir / "settings.json"
        assert settings_path.exists()
        assert json.loads(settings_path.read_text(encoding="utf-8"))["chunk_size"] == 12345
        assert len(fsync_called) == 1
        assert len(replace_called) == 1
        assert replace_called[0][0].parent == settings_path.parent
        assert replace_called[0][1] == settings_path
        assert list(data_dir.glob("*.tmp")) == []

    def test_save_settings_failure_preserves_existing_file_and_logs(self, tmp_path, monkeypatch, caplog):
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
        settings_path = data_dir / "settings.json"
        settings_path.write_text('{"chunk_size": 9999}', encoding="utf-8")

        cm = ConfigManager()
        monkeypatch.setattr(os, "replace", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("disk full")))

        with caplog.at_level(logging.ERROR):
            cm._save_settings()

        assert json.loads(settings_path.read_text(encoding="utf-8")) == {"chunk_size": 9999}
        assert list(data_dir.glob("*.tmp")) == []
        assert any("保存配置文件失败" in rec.message for rec in caplog.records)


class TestTauriConfSecurityContract:
    def test_tauri_conf_removes_fs_all_and_restricts_shell_open(self):
        conf = json.loads((REPO_ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
        plugins = conf.get("plugins", {})
        assert "fs" not in plugins, "plugins.fs wildcard must be removed"
        shell_open = plugins.get("shell", {}).get("open")
        assert isinstance(shell_open, str), "plugins.shell.open must be a protocol allowlist regex"
        pattern = re.compile(shell_open)
        assert pattern.match("https://autoclip.tv")
        assert pattern.match("http://127.0.0.1:8000")
        assert pattern.match("mailto:security@autoclip.tv")
        assert not pattern.match("file:///etc/passwd")
        assert not pattern.match("javascript:alert(1)")
        assert not pattern.match("cmd.exe")

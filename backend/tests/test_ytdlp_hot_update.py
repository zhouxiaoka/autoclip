"""Tests for Wave 1 (1-9) yt-dlp independent hot-update channel."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from backend.services import pip_install, ytdlp_runtime as yr


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    for name in ("AUTOCLIP_PIP_INDEX", "PIP_INDEX_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(yr, "_data_dir", lambda: tmp_path)
    yr._set_state(status="idle", progress=0, message="", log_tail="", error_code="", restart_required=False)
    yield
    install_str = str(tmp_path / "ytdlp-runtime")
    while install_str in sys.path:
        sys.path.remove(install_str)


def _write_fake_ytdlp(root: Path, version: str) -> None:
    pkg = root / "yt_dlp"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("from . import version\n", encoding="utf-8")
    (pkg / "version.py").write_text(f"__version__ = '{version}'\n", encoding="utf-8")


def test_ensure_on_path_noop_when_absent_and_prepends_when_override_exists(tmp_path):
    assert yr.ensure_on_path() is False
    assert str(yr.get_install_dir()) not in sys.path

    _write_fake_ytdlp(yr.get_install_dir(), "2026.99.01")
    assert yr.installed_override_version() == "2026.99.01"
    assert yr.ensure_on_path() is True
    assert sys.path[0] == str(yr.get_install_dir())


def test_pip_command_uses_no_deps_and_only_binary(tmp_path):
    cmd = yr.pip_command(str(tmp_path / "stage"), "https://pypi.org/simple")
    assert "--only-binary=:all:" in cmd
    assert "--no-deps" in cmd
    assert "yt-dlp" in cmd
    assert "--upgrade" in cmd


def test_atomic_update_falls_back_to_mirror_probes_and_swaps(tmp_path, monkeypatch):
    _write_fake_ytdlp(yr.get_install_dir(), "2026.08.19")
    calls = []

    def fake_stream(cmd, timeout, stall, label=""):
        calls.append(label)
        target = Path(cmd[cmd.index("--target") + 1])
        if len(calls) == 1:
            return pip_install.TIMEOUT_EXIT, ["timed out"]
        _write_fake_ytdlp(target, "2026.12.05")
        return 0, ["Successfully installed yt-dlp-2026.12.05"]

    monkeypatch.setattr(yr, "_stream", fake_stream)
    yr._do_update(None)

    assert calls == ["pypi", "mirror"]
    assert yr.installed_override_version() == "2026.12.05"
    st = yr.get_status()
    assert st["status"] == "updated"
    assert st["progress"] == 100
    assert st["override_version"] == "2026.12.05"
    assert st["has_override"] is True
    # No staging or backup leftovers remain on disk
    leftovers = [p.name for p in tmp_path.iterdir() if "staging" in p.name or ".bak-" in p.name]
    assert leftovers == []


def test_failed_probe_preserves_previous_override_and_cleans_staging(tmp_path, monkeypatch):
    _write_fake_ytdlp(yr.get_install_dir(), "2026.08.19")

    def fake_stream(cmd, timeout, stall, label=""):
        target = Path(cmd[cmd.index("--target") + 1])
        pkg = target / "yt_dlp"
        pkg.mkdir(parents=True, exist_ok=True)
        (pkg / "__init__.py").write_text("raise RuntimeError('corrupt wheel')\n", encoding="utf-8")
        return 0, []

    monkeypatch.setattr(yr, "_stream", fake_stream)
    yr._do_update("https://pypi.org/simple")

    assert yr.installed_override_version() == "2026.08.19"
    st = yr.get_status()
    assert st["status"] == "error"
    assert st["error_code"] == "not_usable"
    leftovers = [p.name for p in tmp_path.iterdir() if "staging" in p.name]
    assert leftovers == []


def test_cancelled_update_restores_idle_and_keeps_existing_override(tmp_path, monkeypatch):
    _write_fake_ytdlp(yr.get_install_dir(), "2026.08.19")
    monkeypatch.setattr(yr, "_stream", lambda *a, **k: (pip_install.CANCEL_EXIT, []))
    yr._do_update("https://pypi.org/simple")
    assert yr.get_status()["status"] == "idle"
    assert yr.installed_override_version() == "2026.08.19"


def test_duplicate_start_update_deduplicated_and_reset_removes_override(tmp_path, monkeypatch):
    _write_fake_ytdlp(yr.get_install_dir(), "2026.12.05")
    yr.ensure_on_path()
    started = []

    class FakeThread:
        def __init__(self, **kw):
            started.append(kw)
        def start(self):
            pass

    monkeypatch.setattr(yr.threading, "Thread", FakeThread)
    assert yr.start_update()["started"] is True
    assert yr.start_update()["started"] is False
    assert len(started) == 1
    assert yr.reset_to_bundled()["success"] is False  # blocked while updating

    yr._set_state(status="updated")
    res = yr.reset_to_bundled()
    assert res["success"] is True
    assert yr.installed_override_version() is None
    assert str(yr.get_install_dir()) not in sys.path


def test_ytdlp_api_routes_registered():
    from fastapi import FastAPI
    from backend.api.v1 import api_router, ytdlp

    paths = {getattr(route, "path", "") for route in ytdlp.router.routes}
    assert {"/status", "/update", "/cancel", "/reset"}.issubset(paths)
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")
    openapi_paths = set(app.openapi().get("paths", {}).keys())
    assert {
        "/api/v1/ytdlp/status",
        "/api/v1/ytdlp/update",
        "/api/v1/ytdlp/cancel",
        "/api/v1/ytdlp/reset",
    }.issubset(openapi_paths)

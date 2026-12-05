"""Tests for Wave 1 (1-9) yt-dlp independent hot-update channel."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

from backend.services import pip_install, ytdlp_runtime as yr


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    for name in ("AUTOCLIP_PIP_INDEX", "PIP_INDEX_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(yr, "_data_dir", lambda: tmp_path)
    monkeypatch.delitem(sys.modules, "yt_dlp", raising=False)
    monkeypatch.delitem(sys.modules, "yt_dlp.version", raising=False)
    yr._set_state(status="idle", progress=0, message="", log_tail="", error_code="", restart_required=False)
    yield
    root_resolved = (tmp_path / "ytdlp-runtime").resolve()
    sys.path[:] = [
        p for p in sys.path
        if not (Path(p).resolve() == root_resolved or root_resolved in Path(p).resolve().parents)
    ]


def _write_fake_ytdlp(root: Path, version: str) -> None:
    pkg = root / "yt_dlp"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("from . import version\n", encoding="utf-8")
    (pkg / "version.py").write_text(f"__version__ = '{version}'\n", encoding="utf-8")


def _install_active_release(version: str) -> Path:
    rel = yr._releases_dir() / f"{version}-seed"
    _write_fake_ytdlp(rel, version)
    yr._write_pointer(rel, version)
    return rel


def test_ensure_on_path_noop_when_absent_and_prepends_active_release(tmp_path):
    assert yr.ensure_on_path() is False
    rel = _install_active_release("2026.99.01")
    assert yr.installed_override_version() == "2026.99.01"
    assert yr.ensure_on_path() is True
    assert sys.path[0] == str(rel.resolve())
    env = yr.subprocess_env({"PYTHONPATH": "/existing"})
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(rel.resolve())


def test_pip_command_uses_no_deps_and_only_binary(tmp_path):
    cmd = yr.pip_command(str(tmp_path / "stage"), "https://pypi.org/simple")
    assert "--only-binary=:all:" in cmd
    assert "--no-deps" in cmd
    assert "yt-dlp" in cmd
    assert "--upgrade" in cmd


def test_atomic_update_falls_back_to_mirror_probes_swaps_and_prunes_old(tmp_path, monkeypatch):
    old_rel = _install_active_release("2026.08.19")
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
    assert st["restart_required"] is False
    # Old release pruned because yt_dlp was not loaded yet
    assert not old_rel.exists()
    leftovers = [p.name for p in yr.get_install_dir().iterdir() if p.name.startswith("staging-")]
    assert leftovers == []


def test_update_and_reset_keep_loaded_release_intact_until_restart(tmp_path, monkeypatch):
    old_rel = _install_active_release("2026.08.19")
    monkeypatch.setitem(sys.modules, "yt_dlp", ModuleType("yt_dlp"))

    def fake_stream(cmd, timeout, stall, label=""):
        target = Path(cmd[cmd.index("--target") + 1])
        _write_fake_ytdlp(target, "2026.12.06")
        return 0, []

    monkeypatch.setattr(yr, "_stream", fake_stream)
    yr._do_update("https://pypi.org/simple")

    assert yr.installed_override_version() == "2026.12.06"
    assert yr.get_status()["restart_required"] is True
    # Old release MUST stay intact on disk so deferred extractor imports don't break before restart
    assert (old_rel / "yt_dlp" / "__init__.py").is_file()

    # Reset while yt_dlp is loaded clears pointer without deleting release files on disk
    res = yr.reset_to_bundled()
    assert res["success"] is True
    assert res["restart_required"] is True
    assert yr.installed_override_version() is None
    assert (old_rel / "yt_dlp" / "__init__.py").is_file()


def test_reset_persists_disabled_state_for_legacy_layout_until_next_startup(tmp_path, monkeypatch):
    # Simulate legacy <runtime>/yt_dlp layout already loaded in sys.modules
    _write_fake_ytdlp(yr.get_install_dir(), "2026.08.19")
    assert yr.installed_override_version() == "2026.08.19"
    monkeypatch.setitem(sys.modules, "yt_dlp", ModuleType("yt_dlp"))

    res = yr.reset_to_bundled()
    assert res["success"] is True
    assert res["restart_required"] is True
    assert yr.active_override_dir() is None
    assert yr.installed_override_version() is None
    # Legacy package stays intact until restart, then startup ensure_on_path() prunes it cleanly
    assert (yr.get_install_dir() / "yt_dlp" / "__init__.py").is_file()
    monkeypatch.delitem(sys.modules, "yt_dlp")
    assert yr.ensure_on_path() is False
    assert not (yr.get_install_dir() / "yt_dlp").exists()


def test_failed_probe_preserves_previous_override_and_cleans_staging(tmp_path, monkeypatch):
    _install_active_release("2026.08.19")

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
    assert st["error_code"] == "validation"
    leftovers = [p.name for p in yr.get_install_dir().iterdir() if p.name.startswith("staging-")]
    assert leftovers == []


def test_preparation_error_does_not_strand_updating_state(tmp_path, monkeypatch):
    monkeypatch.setattr(yr, "_releases_dir", lambda: (_ for _ in ()).throw(OSError("permission denied")))
    yr._do_update("https://pypi.org/simple")
    assert yr.get_status()["status"] == "error"


def test_cancelled_update_restores_idle_and_keeps_existing_override(tmp_path, monkeypatch):
    _install_active_release("2026.08.19")
    monkeypatch.setattr(yr, "_stream", lambda *a, **k: (pip_install.CANCEL_EXIT, []))
    yr._do_update("https://pypi.org/simple")
    assert yr.get_status()["status"] == "idle"
    assert yr.installed_override_version() == "2026.08.19"


def test_duplicate_start_update_deduplicated_and_reset_removes_override(tmp_path, monkeypatch):
    rel = _install_active_release("2026.12.05")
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
    assert str(rel.resolve()) not in sys.path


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

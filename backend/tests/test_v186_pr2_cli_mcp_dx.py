"""Regression tests for v1.8.6 PR-2 (CLI/MCP zero-friction DX & uv pip fallback)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from backend import __version__
from backend.cli_parts.parser import build_parser
from backend.services import mcp_telemetry, packaging_runtime, pip_install, sensevoice_runtime


# ── 1. Unified uv pip fallback when pip module is absent (e.g. uvx) ─────────

def test_pip_install_falls_back_to_uv_pip_without_pip_only_flags(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(pip_install, "has_pip_module", lambda: False)
    monkeypatch.setattr(pip_install, "uv_binary", lambda: "/usr/local/bin/uv")

    cmd = pip_install.command(["faster-whisper==1.1.0"], str(tmp_path), "https://pypi.org/simple")
    assert cmd[:5] == ["/usr/local/bin/uv", "pip", "install", "--python", sys.executable]
    assert "--target" in cmd and str(tmp_path) in cmd
    assert "--index-url" in cmd and "https://pypi.org/simple" in cmd
    assert "--only-binary" in cmd and ":all:" in cmd
    assert "--disable-pip-version-check" not in cmd
    assert "--timeout" not in cmd
    assert "--retries" not in cmd


def test_packaging_and_sensevoice_installers_use_uv_pip_when_pip_missing(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(pip_install, "has_pip_module", lambda: False)
    monkeypatch.setattr(pip_install, "uv_binary", lambda: "/usr/local/bin/uv")

    pkg_cmd = packaging_runtime.pip_command("https://pypi.org/simple")
    assert pkg_cmd[:5] == ["/usr/local/bin/uv", "pip", "install", "--python", sys.executable]
    assert "--disable-pip-version-check" not in pkg_cmd
    assert "--timeout" not in pkg_cmd

    sv_cmd = sensevoice_runtime._installation_command(tmp_path)
    assert sv_cmd[:5] == ["/usr/local/bin/uv", "pip", "install", "--python", sys.executable]
    assert "--target" in sv_cmd and str(tmp_path) in sv_cmd
    assert "--only-binary" in sv_cmd


def test_pip_install_prefers_python_m_pip_when_available(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(pip_install, "has_pip_module", lambda: True)
    monkeypatch.setattr(pip_install, "uv_binary", lambda: "/usr/local/bin/uv")

    cmd = pip_install.command(["faster-whisper==1.1.0"], str(tmp_path), None)
    assert cmd[:4] == [sys.executable, "-m", "pip", "install"]
    assert "--disable-pip-version-check" in cmd
    assert "--only-binary=:all:" in cmd


# ── 2. mcp_server.py --version and --help ───────────────────────────────────

def test_mcp_server_cli_version_and_help_exit_zero():
    ver = subprocess.run(
        [sys.executable, "-m", "backend.mcp_server", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=15,
    )
    assert ver.returncode == 0
    assert __version__ in ver.stdout

    hlp = subprocess.run(
        [sys.executable, "-m", "backend.mcp_server", "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=15,
    )
    assert hlp.returncode == 0
    assert "autoclip-mcp" in hlp.stdout


# ── 3. autoclip runtime install parser + headless CLI hints ─────────────────

def test_cli_runtime_install_parser_and_headless_framing_hint():
    parser = build_parser()
    args = parser.parse_args(["runtime", "install", "framing", "--json"])
    assert args.cmd == "runtime"
    assert args.runtime_cmd == "install"
    assert args.component == "framing"
    assert args.json is True


# ── 4. Expanded MCP telemetry tool whitelist ────────────────────────────────

def test_mcp_telemetry_tool_whitelist_covers_zero_key_and_cli_tools():
    for tool in ("prepare_media", "render_from_plan", "ingest", "render", "doctor", "runtime_install"):
        assert mcp_telemetry.normalize_tool(tool) == tool
    assert mcp_telemetry.normalize_tool("unknown_custom_tool") == "other"

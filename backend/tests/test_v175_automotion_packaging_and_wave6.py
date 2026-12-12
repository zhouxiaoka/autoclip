"""Regression tests for v1.7.5 P0 AutoMotion packaging/browser discovery & Wave 6 fixes (C2, BY)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import tomllib

from backend.api.v1.studio_routes import editor_export
from backend.core import project_cancellation
from backend.services.studio.automotion.v11 import engine as v11_engine
from backend.services.studio.automotion.v11 import html_overlay
from backend.services.studio.models import Scene


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_pyproject_packages_automotion_sdk_gsap_and_engine_resolves_it():
    """P0 v1.7.4 100% AutoMotion fallback: gsap.min.js must be included in setuptools package-data."""
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pkg_data = data["tool"]["setuptools"]["package-data"]["backend"]
    assert "assets/automotion_sdk/*.js" in pkg_data
    gsap_path = v11_engine._find_bundled_gsap_path()
    assert gsap_path is not None and gsap_path.is_file()
    assert gsap_path.name == "gsap.min.js"


def test_html_overlay_uses_packaging_runtime_launch_kwargs_and_discovers_windows_edge(monkeypatch, tmp_path):
    """P0 v1.7.4 100% AutoMotion fallback: Chromium discovery must work on Windows Chrome/Edge & packaging_runtime."""
    from backend.services import packaging_runtime

    monkeypatch.setattr(
        packaging_runtime,
        "launch_kwargs",
        lambda: {
            "headless": True,
            "channel": "msedge",
            "executable_path": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "args": ["--no-sandbox"],
        },
    )
    kwargs = html_overlay._chromium_launch_kwargs()
    assert kwargs["channel"] == "msedge"
    assert kwargs["executable_path"].endswith("msedge.exe")
    assert "--force-device-scale-factor=1" in kwargs["args"]
    assert "--no-sandbox" in kwargs["args"]

    # Also verify direct fallback executable discovery inspects Windows PROGRAMFILES/LOCALAPPDATA
    fake_pf = tmp_path / "ProgramFiles"
    edge_exe = fake_pf / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge_exe.parent.mkdir(parents=True)
    edge_exe.write_bytes(b"MZ")
    monkeypatch.setenv("PROGRAMFILES", str(fake_pf))
    monkeypatch.delenv("PROGRAMFILES(X86)", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(html_overlay.shutil, "which", lambda _name: None)
    orig_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: orig_is_file(self) if str(tmp_path) in str(self) else False)
    assert html_overlay._find_chromium_executable() == str(edge_exe)


def test_clean_source_mp4_uses_progress_heartbeat_runner(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-C2: _render_clean_source_mp4 must pass progress_path via project_cancellation.run."""
    calls: list[dict] = []

    def fake_run(cmd, **kwargs):
        calls.append({"cmd": cmd, "kwargs": kwargs})
        progress_path = kwargs.get("progress_path")
        if progress_path is not None:
            Path(progress_path).write_bytes(b"mp4data")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(project_cancellation, "run", fake_run)

    src = tmp_path / "source.mp4"
    src.write_bytes(b"src")
    dest1 = tmp_path / "out_single.mp4"
    editor_export._render_clean_source_mp4(src, [Scene(id="s1", start=1.0, end=12.0)], dest1)
    assert dest1.is_file()
    assert len(calls) == 1
    assert calls[0]["kwargs"].get("progress_path") is not None

    calls.clear()
    dest2 = tmp_path / "out_multi.mp4"
    editor_export._render_clean_source_mp4(
        src,
        [Scene(id="s1", start=1.0, end=5.0), Scene(id="s2", start=10.0, end=16.0)],
        dest2,
    )
    assert dest2.is_file()
    assert len(calls) == 3  # 2 segment encodes + 1 concat
    assert all(c["kwargs"].get("progress_path") is not None for c in calls)


def test_encoder_has_output_side_accurate_seek_corrupt_gop_recovery():
    """PYTHON-FASTAPI-BY: encoder fallback includes output-side accurate seek with corrupt-packet tolerance."""
    src = (REPO_ROOT / "backend" / "services" / "studio" / "render_parts" / "encoder.py").read_text(encoding="utf-8")
    assert "+genpts+discardcorrupt" in src
    assert "'-err_detect', 'ignore_err'" in src
    assert "'-i', str(video)," in src

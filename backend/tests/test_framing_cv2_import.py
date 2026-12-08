"""PYTHON-FASTAPI-40: a broken cv2/numpy import must degrade, not 502 or report to Sentry."""
import sys

import pytest
from fastapi.testclient import TestClient

from backend.services import whisper_runtime
from backend.services.studio import framing


@pytest.fixture
def broken_cv2(monkeypatch, tmp_path):
    runtime = tmp_path / "framing-runtime"
    (runtime / "cv2").mkdir(parents=True)
    (runtime / "cv2" / "__init__.py").write_text(
        "raise ImportError('Error importing numpy: you should not try to import numpy from its source directory')\n")
    monkeypatch.setattr(framing, "get_install_dir", lambda: runtime)
    monkeypatch.setattr(framing, "MODEL", tmp_path / "model.onnx")
    (tmp_path / "model.onnx").write_bytes(b"x")
    monkeypatch.setattr(sys, "path", list(sys.path))
    for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
        monkeypatch.delitem(sys.modules, name)
    framing.reset_cv2_cache()
    yield runtime
    framing.reset_cv2_cache()
    for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
        sys.modules.pop(name, None)


def test_broken_cv2_is_not_installed_and_cleans_modules(broken_cv2):
    assert framing.load_cv2() is None
    assert framing.is_installed() is False
    assert "cv2" not in sys.modules
    assert "重新安装" in framing.unavailable_reason()


def test_speaker_center_falls_back_without_raising(broken_cv2, tmp_path):
    frame = tmp_path / "a.jpg"
    frame.write_bytes(b"")
    assert framing._speaker_center((frame, frame)) is None


def test_auto_frame_endpoint_returns_409_without_sentry(broken_cv2, monkeypatch):
    from backend.api.v1 import studio
    monkeypatch.setattr(studio, "project_or_404", lambda *_a, **_k: None)
    monkeypatch.setattr(studio, "capture_studio_exception", lambda *_a, **_k: pytest.fail("must not report to Sentry"))
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(studio.router)
    app.dependency_overrides[studio.get_db] = lambda: None
    body = {"id": "d", "title": "T", "scenes": [{"id": "s", "label": "S", "start": 0, "end": 5}]}
    path = next(r.path for r in studio.router.routes if r.path.endswith("/auto-frame")).replace("{project_id}", "p1")
    response = TestClient(app).post(path, json=body)
    assert response.status_code == 409
    assert "重新安装" in response.json()["detail"]


def test_framing_runtime_precedes_whisper_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "path", ["/stdlib"])
    framing_dir = tmp_path / "framing-runtime"
    whisper_dir = tmp_path / "whisper-runtime"
    monkeypatch.setattr(framing, "get_install_dir", lambda: framing_dir)
    monkeypatch.setattr(whisper_runtime, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(whisper_runtime, "get_install_dir", lambda: whisper_dir)
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path / "models")
    framing.ensure_on_path()
    whisper_runtime.ensure_on_path()
    assert sys.path.index(str(framing_dir)) < sys.path.index(str(whisper_dir))
    monkeypatch.setattr(sys, "path", ["/stdlib"])
    whisper_runtime.ensure_on_path()
    framing.ensure_on_path()
    assert sys.path.index(str(framing_dir)) < sys.path.index(str(whisper_dir))


def test_failed_cv2_import_keeps_already_loaded_numpy(monkeypatch, tmp_path):
    """1.5.7 Mac acceptance: framebreak purged numpy, the next Whisper run hit RecursionError."""
    import numpy
    runtime = tmp_path / "framing-runtime"
    (runtime / "cv2").mkdir(parents=True)
    (runtime / "cv2" / "__init__.py").write_text("import numpy\nraise ImportError('broken cv2')\n")
    monkeypatch.setattr(framing, "get_install_dir", lambda: runtime)
    monkeypatch.setattr(sys, "path", list(sys.path))
    for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
        monkeypatch.delitem(sys.modules, name)
    framing.reset_cv2_cache()
    try:
        assert framing.load_cv2() is None
        assert sys.modules["numpy"] is numpy
        import numpy as again
        assert again is numpy and float(again.zeros(3).sum()) == 0.0
        assert "cv2" not in sys.modules
    finally:
        framing.reset_cv2_cache()


def test_framing_packages_pin_opencv_below_5():
    assert any("opencv-python-headless" in pkg and "<5" in pkg for pkg in framing.PACKAGES), framing.PACKAGES


def test_cv2_5_x_is_rejected_and_marks_reinstall(monkeypatch, tmp_path):
    """OpenCV 5.0+ shifts PP-HumanSeg ONNX masks; framing must reject 5.x and trigger self-heal."""
    runtime = tmp_path / "framing-runtime"
    (runtime / "cv2").mkdir(parents=True)
    (runtime / "cv2" / "__init__.py").write_text("__version__ = '5.0.0'\n")
    (runtime / "opencv_python_headless-5.0.0.dist-info").mkdir(parents=True)
    monkeypatch.setattr(framing, "get_install_dir", lambda: runtime)
    monkeypatch.setattr(framing, "MODEL", tmp_path / "model.onnx")
    (tmp_path / "model.onnx").write_bytes(b"x")
    monkeypatch.setattr(sys, "path", list(sys.path))
    for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
        monkeypatch.delitem(sys.modules, name)
    framing.reset_cv2_cache()
    try:
        assert framing.load_cv2() is None
        assert framing.is_installed() is False
        st = framing.get_status()
        assert st["status"] == "not_installed"
        assert st.get("needs_reinstall") is True
    finally:
        framing.reset_cv2_cache()
        for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
            sys.modules.pop(name, None)


def test_is_installed_probes_cv2_in_subprocess_without_importing_in_main_process(monkeypatch, tmp_path):
    """P0 macOS arm64 regression: is_installed() must NEVER import cv2 into the main Uvicorn process."""
    runtime = tmp_path / "framing-runtime"
    (runtime / "cv2").mkdir(parents=True)
    (runtime / "cv2" / "__init__.py").write_text("__version__ = '4.10.0'\n", encoding="utf-8")
    monkeypatch.setattr(framing, "get_install_dir", lambda: runtime)
    monkeypatch.setattr(framing, "MODEL", tmp_path / "model.onnx")
    (tmp_path / "model.onnx").write_bytes(b"x")
    monkeypatch.setattr(sys, "path", list(sys.path))
    for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
        monkeypatch.delitem(sys.modules, name)
    framing.reset_cv2_cache()
    probe_calls: list[object] = []
    real_probe = framing._probe_cv2_subprocess

    def spy_probe(install_dir):
        probe_calls.append(install_dir)
        return real_probe(install_dir)

    monkeypatch.setattr(framing, "_probe_cv2_subprocess", spy_probe)
    try:
        assert framing.is_installed() is True
        assert framing.is_installed() is True  # cached: no second subprocess spawn
        assert len(probe_calls) == 1
        assert "cv2" not in sys.modules, "is_installed() must probe cv2 in a subprocess, never in the main process"
    finally:
        framing.reset_cv2_cache()
        for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
            sys.modules.pop(name, None)


def test_is_installed_broken_cv2_via_subprocess_sets_reinstall_reason_without_polluting_main(broken_cv2):
    """Calling is_installed() directly on a broken framing-runtime must not import cv2 in main and must set reinstall hint."""
    assert framing.is_installed() is False
    assert "cv2" not in sys.modules
    assert "重新安装" in framing.unavailable_reason()


def test_is_installed_returns_false_without_probing_while_another_thread_installs(monkeypatch, tmp_path):
    """Polling is_installed() from jobs.py while pip is still extracting must never spawn a premature probe."""
    runtime = tmp_path / "framing-runtime"
    (runtime / "cv2").mkdir(parents=True)
    (runtime / "cv2" / "__init__.py").write_text("__version__ = '4.10.0'\n", encoding="utf-8")
    monkeypatch.setattr(framing, "get_install_dir", lambda: runtime)
    monkeypatch.setattr(framing, "MODEL", tmp_path / "model.onnx")
    (tmp_path / "model.onnx").write_bytes(b"x")
    for name in [n for n in sys.modules if n.split(".")[0] == "cv2"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(
        framing,
        "_probe_cv2_subprocess",
        lambda *_a, **_k: pytest.fail("must not probe cv2 while another thread is running pip install"),
    )
    framing.reset_cv2_cache()
    framing._set_state(status="installing", progress=50, message="installing")
    try:
        assert framing.is_installed() is False
        assert "cv2" not in sys.modules
    finally:
        framing._set_state(status="unknown", progress=0, message="")
        framing.reset_cv2_cache()

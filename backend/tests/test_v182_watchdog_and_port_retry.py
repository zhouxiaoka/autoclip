"""Regression tests for v1.8.2 Windows ServiceRestarted (PYTHON-FASTAPI-5Z) & WinError 10013 (PYTHON-FASTAPI-EG)."""
from __future__ import annotations

import inspect
import sys
import types
from pathlib import Path

import pytest


def test_bind_ephemeral_listen_socket_retries_permission_error_and_closes_failed_sockets(monkeypatch):
    from backend import desktop_main

    attempts_seen: list[str] = []
    closed: list[int] = []

    class FakeSocket:
        def __init__(self, idx: int):
            self.idx = idx
            self.listening = False

        def setsockopt(self, *_args):
            pass

        def bind(self, _addr):
            attempts_seen.append(f"bind:{self.idx}")

        def listen(self, _backlog):
            attempts_seen.append(f"listen:{self.idx}")
            if self.idx < 2:
                raise PermissionError(13, "WinError 10013 reserved port range")
            self.listening = True

        def close(self):
            closed.append(self.idx)

    counter = {"n": 0}

    def fake_socket(*_args, **_kwargs):
        idx = counter["n"]
        counter["n"] += 1
        return FakeSocket(idx)

    monkeypatch.setattr(desktop_main.socket, "socket", fake_socket)

    sock = desktop_main._bind_ephemeral_listen_socket("127.0.0.1", attempts=5, backlog=128)
    assert sock.idx == 2
    assert sock.listening is True
    assert closed == [0, 1]
    assert attempts_seen == ["bind:0", "listen:0", "bind:1", "listen:1", "bind:2", "listen:2"]


def test_bind_ephemeral_listen_socket_raises_last_error_when_exhausted(monkeypatch):
    from backend import desktop_main

    closed: list[int] = []
    counter = {"n": 0}

    class FailingSocket:
        def __init__(self, idx: int):
            self.idx = idx

        def setsockopt(self, *_args):
            pass

        def bind(self, _addr):
            pass

        def listen(self, _backlog):
            raise PermissionError(13, f"WinError 10013 attempt {self.idx}")

        def close(self):
            closed.append(self.idx)

    def fake_socket(*_args, **_kwargs):
        idx = counter["n"]
        counter["n"] += 1
        return FailingSocket(idx)

    monkeypatch.setattr(desktop_main.socket, "socket", fake_socket)

    with pytest.raises(PermissionError, match="attempt 2"):
        desktop_main._bind_ephemeral_listen_socket("127.0.0.1", attempts=3, backlog=128)
    assert closed == [0, 1, 2]


def test_load_cv2_caps_opencv_threads_and_fails_open(monkeypatch, tmp_path: Path):
    from backend.services.studio import framing
    from backend.services.studio.framing_parts import runtime

    seen_threads: list[int] = []
    fake_cv2 = types.ModuleType("cv2")
    fake_cv2.__version__ = "4.10.0"
    fake_cv2.setNumThreads = lambda n: seen_threads.append(int(n))  # type: ignore[attr-defined]
    fake_numpy = types.ModuleType("numpy")

    monkeypatch.setattr(framing, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(runtime, "_runtime_has_unsupported_cv2_dist", lambda: None)
    monkeypatch.setattr(runtime.importlib.util, "find_spec", lambda name: object() if name == "cv2" else None)
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setitem(sys.modules, "numpy", fake_numpy)

    runtime.reset_cv2_cache()
    try:
        loaded = runtime.load_cv2()
        assert loaded is fake_cv2
        assert len(seen_threads) == 1
        assert 1 <= seen_threads[0] <= 2

        # Fail-open if setNumThreads raises
        def boom(_n):
            raise RuntimeError("setNumThreads unavailable")

        fake_cv2.setNumThreads = boom  # type: ignore[attr-defined]
        runtime.reset_cv2_cache()
        assert runtime.load_cv2() is fake_cv2
    finally:
        runtime.reset_cv2_cache()


def test_hot_polling_routes_are_sync_def_to_avoid_blocking_health_event_loop():
    from backend.api.v1 import projects, tasks

    for fn in (
        projects.create_project,
        projects.get_processing_status,
        projects.get_project_logs,
        projects.get_import_status,
        projects.get_project_file,
        projects.get_project_clip,
        projects.download_project_file,
        projects.list_export_presets,
        projects.start_clip_export,
        projects.get_clip_export_job,
        projects.download_clip_export,
        tasks.get_tasks,
        tasks.get_project_tasks,
        tasks.get_task,
        tasks.create_task,
        tasks.update_task,
        tasks.delete_task,
        tasks.get_task_status,
    ):
        assert not inspect.iscoroutinefunction(fn), f"{fn.__module__}.{fn.__name__} must be sync def"


def test_sentry_before_send_preserves_shutdown_kind_and_redacted_crash_diag(monkeypatch, tmp_path: Path):
    from backend.core import sentry_setup
    from backend.services.studio import shutdown_marker

    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_SHUTDOWN_MARKER_DIR", str(tmp_path / "markers"))
    monkeypatch.setattr(sentry_setup, "crash_reports_enabled", lambda: True)
    monkeypatch.setattr(sentry_setup, "_initialized", True)
    sentry_setup._crash_reported.clear()

    instance = "a" * 32
    marker_dir = tmp_path / "markers"
    marker_dir.mkdir(parents=True, exist_ok=True)
    (marker_dir / instance).write_text("exit:handle_lost", encoding="ascii")
    (marker_dir / f"{instance}.stderr").write_text(
        r"Fatal in C:\Users\alice\secret\video.mp4 with sk-live-secretkey123456",
        encoding="utf-8",
    )

    captured: list[dict] = []

    class FakeScope:
        def __init__(self):
            self.tags = {}
            self.fingerprint = None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def set_tag(self, k, v):
            self.tags[k] = v

    fake_sdk = types.SimpleNamespace(
        new_scope=lambda: FakeScope(),
        capture_event=lambda payload: (captured.append(payload), "evt-diag-1")[1],
    )
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake_sdk)

    event_id = sentry_setup.capture_crash_recovery(
        instance,
        {
            "restart_reason": "crash",
            "shutdown_kind": "parent_lost",
            "crash_exit": "unknown",
            "crash_stage": "analyze",
        },
    )
    assert event_id == "evt-diag-1"
    assert len(captured) == 1
    raw_event = captured[0]
    assert raw_event["tags"]["shutdown_kind"] == "parent_lost"

    cleaned = sentry_setup.before_send(raw_event, {})
    assert cleaned is not None
    assert cleaned["tags"]["shutdown_kind"] == "parent_lost"
    assert cleaned["contexts"]["crash_diag"]["exit_hex"] == "exit:handle_lost"
    stderr_tail = cleaned["contexts"]["crash_diag"]["stderr_tail"]
    assert "alice" not in stderr_tail
    assert "sk-live-secretkey123456" not in stderr_tail
    assert "<win_path>" in stderr_tail
    assert "<redacted>" in stderr_tail
    assert shutdown_marker.read_raw_exit_hex(instance) == "exit:handle_lost"

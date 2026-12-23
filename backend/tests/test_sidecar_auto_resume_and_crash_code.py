"""Regression tests for 1x sidecar auto-resume and exact OS/NTSTATUS crash exit codes."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.services.studio import (
    import_queue,
    restart_recovery,
    shutdown_marker,
    store,
)
from backend.services.studio.import_queue_parts import worker as iq_worker

# ---------------------------------------------------------------------------
# 1. Windows NTSTATUS hex & decimal crash exit marker parsing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "marker_body,expected_enum,expected_hex",
    [
        ("exit:0xC0000005", "access_violation", "0xC0000005"),
        ("exit:0xC00000FD", "stack_overflow", "0xC00000FD"),
        ("exit:0xC0000374", "heap_corruption", "0xC0000374"),
        ("exit:3221225477", "access_violation", "0xC0000005"),
        ("exit:-1073741819", "access_violation", "0xC0000005"),
        ("exit:1", "nonzero_other", "exit:1"),
        ("signal:11", "sigsegv", "signal:11"),
        ("exit:handle_lost", "unknown", "exit:handle_lost"),
    ],
)
def test_shutdown_marker_parses_hex_ntstatus_and_decimal_exit_codes(
    monkeypatch, tmp_path, marker_body, expected_enum, expected_hex
):
    monkeypatch.setenv("AUTOCLIP_SHUTDOWN_MARKER_DIR", str(tmp_path))
    instance = "a" * 32
    (tmp_path / instance).write_text(marker_body, encoding="ascii")

    assert shutdown_marker.crash_exit_from_text(marker_body) == expected_enum
    assert shutdown_marker.read_raw_exit_hex(instance) == expected_hex


# ---------------------------------------------------------------------------
# 2. Standalone auto-resume skips watchdog_timeout and caps at 1x with auto_resumed=True
# ---------------------------------------------------------------------------

def test_standalone_auto_resume_skips_watchdog_timeout_and_marks_auto_resumed(monkeypatch, tmp_path):
    monkeypatch.delenv("AUTOCLIP_DISABLE_AUTO_RESUME", raising=False)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"mp4")

    states: dict[str, dict] = {
        "p_watchdog": {
            "generation": {
                "auto_start": True,
                "status": "failed",
                "error_code": store.RESTART_CODE,
                "restart_reason": "crash",
                "crash_exit": "watchdog_timeout",
            },
            "analysis": {"status": "failed", "phase": "render", "run_id": "run-wd"},
            "drafts": [{"id": "d1"}],
        },
        "p_crash": {
            "generation": {
                "auto_start": True,
                "status": "failed",
                "error_code": store.RESTART_CODE,
                "restart_reason": "crash",
                "crash_exit": "access_violation",
            },
            "analysis": {"status": "failed", "phase": "render", "run_id": "run-av"},
            "drafts": [{"id": "d1"}],
        },
    }

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def query(self, _model):
            return self

        def filter(self, *_args):
            return self

        def all(self):
            return [
                SimpleNamespace(id=pid, processing_config={"smart_import": {"goal": "highlight"}})
                for pid in states
            ]

    monkeypatch.setattr(store, "read", lambda pid: dict(states[pid]))
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path)
    monkeypatch.setattr(store, "directory", lambda pid: tmp_path / pid)
    monkeypatch.setattr(
        store,
        "change",
        lambda pid, fn: fn(states[pid]),
    )
    monkeypatch.setattr("backend.services.studio.jobs.source", lambda _pid: video)
    monkeypatch.setattr("backend.services.studio.jobs.resumable_failed_variants", lambda _s: [])
    monkeypatch.setattr("backend.services.studio.preflight.check", lambda _inp: None)

    dispatched: list[tuple[str, dict]] = []

    def fake_inspect(pid, _prefs, *, retry=None, **_kw):
        dispatched.append((pid, dict(retry or {})))
        return {"ok": True}

    monkeypatch.setattr("backend.services.studio.jobs.inspect_project", fake_inspect)

    # First pass: p_watchdog is skipped, p_crash is auto-resumed once with auto_resumed=True
    resumed_1 = restart_recovery.auto_resume_interrupted_projects(
        ["p_watchdog", "p_crash"], session_factory=FakeSession
    )
    assert resumed_1 == ["p_crash"]
    assert len(dispatched) == 1
    assert dispatched[0][0] == "p_crash"
    assert dispatched[0][1]["auto_resumed"] is True
    assert states["p_crash"]["auto_resume"]["count"] == 1
    assert states["p_crash"]["auto_resume"]["auto_resumed"] is True

    # Second crash on the same flow: capped at MAX_AUTO_RESUME_ATTEMPTS (1), no infinite loop
    resumed_2 = restart_recovery.auto_resume_interrupted_projects(
        ["p_crash"], session_factory=FakeSession
    )
    assert resumed_2 == []
    assert len(dispatched) == 1


# ---------------------------------------------------------------------------
# 3. Durable import_queue startup recovery requeues crashed items 1x (never watchdog/2nd crash)
# ---------------------------------------------------------------------------

def test_import_queue_startup_requeues_crashed_item_once_and_stops_on_second_crash(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_DISABLE_AUTO_RESUME", raising=False)
    dead_instance = "b" * 32
    active_items = [
        {"id": "q_crash_1st", "status": "importing", "project_id": "p1", "claim_instance": dead_instance, "recoveries": 0},
        {"id": "q_crash_2nd", "status": "importing", "project_id": "p2", "claim_instance": dead_instance, "recoveries": 1},
        {"id": "q_watchdog", "status": "importing", "project_id": "p3", "claim_instance": dead_instance, "recoveries": 0},
    ]
    gen_states = {
        "p1": ("failed", {"error_code": store.RESTART_CODE, "restart_reason": "crash", "crash_exit": "access_violation", "error": "restarted"}, {}),
        "p2": ("failed", {"error_code": store.RESTART_CODE, "restart_reason": "crash", "crash_exit": "access_violation", "error": "restarted"}, {}),
        "p3": ("failed", {"error_code": store.RESTART_CODE, "restart_reason": "crash", "crash_exit": "watchdog_timeout", "error": "hung"}, {}),
    }

    class FakeConn:
        def execute(self, sql, *_args):
            if "FROM control" in sql:
                return SimpleNamespace(fetchone=lambda: {"desired_state": "running", "last_instance": dead_instance})
            if "unknown" in sql:
                return SimpleNamespace(fetchone=lambda: None)
            return SimpleNamespace(fetchall=lambda: active_items)

        def close(self):
            pass

    updates: dict[str, dict] = {}
    monkeypatch.setattr(import_queue, "cleanup_orphans", lambda **_kw: 0)
    monkeypatch.setattr(import_queue, "connect", lambda: FakeConn())
    monkeypatch.setattr(import_queue, "_generation_state", lambda pid: gen_states.get(pid))
    monkeypatch.setattr(import_queue, "_is_instance_alive", lambda _inst: False)
    monkeypatch.setattr(import_queue, "_local_claims_active", lambda: False)
    monkeypatch.setattr(import_queue, "_update_item", lambda item_id, **kw: updates.setdefault(item_id, {}).update(kw))
    monkeypatch.setattr(import_queue, "_set_paused", lambda *_a, **_kw: None)
    monkeypatch.setattr(import_queue, "read_queue", lambda: {"desired_state": "paused"})
    monkeypatch.setattr(shutdown_marker, "restart_reason", lambda _inst: "crash")

    iq_worker._reconcile_startup_locked(cleanup_uploads=False)

    # 1st crash -> requeued to ready for 1x auto-resume
    assert updates["q_crash_1st"]["status"] == "ready"
    assert updates["q_crash_1st"]["issue"] == ""
    # 2nd crash (recoveries == 1) -> permanently failed, no loop
    assert updates["q_crash_2nd"]["status"] == "failed"
    # Watchdog timeout -> permanently failed, never auto-resumed
    assert updates["q_watchdog"]["status"] == "failed"

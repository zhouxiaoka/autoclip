"""Red-green regression suite for v1.7.1 backend concurrency, locks, queue, event-loop & lifecycle fixes."""
from __future__ import annotations

import asyncio
import errno
import inspect
import json
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core import orphan_reaper, project_cancellation, sentry_setup
from backend.models.base import Base
from backend.models.clip import Clip
from backend.models.collection import Collection
from backend.models.project import Project, ProjectStatus, ProjectType
from backend.models.task import Task, TaskStatus, TaskType
from backend.schemas.base import PaginationParams
from backend.services.project_service import ProjectService
from backend.services.studio import (
    import_queue,
    motion_pipeline,
    production_checkpoint,
    project_completion,
    restart_recovery,
    store,
    subject_matte,
    subject_matte_worker,
)


@pytest.fixture
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def db_session_factory(isolated_data_dir, monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr("backend.core.database.SessionLocal", factory)
    yield engine, factory
    engine.dispose()


# ---------------------------------------------------------------------------
# 1. Batch queue 'cancelled' deadlock & _QUEUE_PROCESS_LOCK scope (#916)
# ---------------------------------------------------------------------------


def test_import_queue_cancelled_project_releases_lane_instead_of_stalling(monkeypatch):
    assert "cancelled" in import_queue._PROJECT_TERMINAL

    polls = {"count": 0}

    def fake_state(_pid: str):
        polls["count"] += 1
        if polls["count"] == 1:
            return ("rendering", {"status": "rendering"}, {})
        return ("cancelled", {"status": "cancelled", "error_code": "cancelled"}, {})

    monkeypatch.setattr(import_queue, "_generation_state", fake_state)
    monkeypatch.setattr(import_queue, "_project_exists", lambda _pid: True)
    monkeypatch.setattr(import_queue._WAKE, "wait", lambda _t=None: True)

    item = {"id": "item-cancel", "retry_requested": 0, "recoveries": 0}
    status, issue = import_queue._wait_for_project(item, object(), "proj-cancel", {})
    assert status == "cancelled"
    assert issue == ""
    assert polls["count"] == 2


def test_import_queue_worker_loop_does_not_hold_queue_lock_during_wait(isolated_data_dir, monkeypatch):
    entered_run = threading.Event()
    release_run = threading.Event()
    lock_available_during_run = {"ok": False}

    claimed_once = {"done": False}

    def fake_claim():
        if claimed_once["done"]:
            import_queue._STOP.set()
            return None
        claimed_once["done"] = True
        return {"id": "item-long", "batch_id": "b1", "status": "importing"}

    monkeypatch.setattr(import_queue, "_claim_next", fake_claim)

    def slow_run(_item):
        entered_run.set()
        release_run.wait(5)
        import_queue._STOP.set()

    monkeypatch.setattr(import_queue, "_run_claimed", slow_run)

    import_queue._STOP.clear()
    worker = threading.Thread(target=import_queue._worker_loop)
    worker.start()
    try:
        assert entered_run.wait(3), "_run_claimed was never entered"
        got = import_queue._QUEUE_PROCESS_LOCK.acquire(blocking=False)
        if got:
            lock_available_during_run["ok"] = True
            import_queue._QUEUE_PROCESS_LOCK.release()
    finally:
        release_run.set()
        import_queue._STOP.set()
        import_queue._WAKE.set()
        worker.join(5)
        import_queue._STOP.clear()

    assert lock_available_during_run["ok"] is True, (
        "_QUEUE_PROCESS_LOCK must not be held while _run_claimed / _wait_for_project executes"
    )


# ---------------------------------------------------------------------------
# 2. Per-project store locks, AB-BA deadlock fix, checkpoint & restart_recovery
# ---------------------------------------------------------------------------


def test_store_per_project_locks_allow_parallel_access_across_projects(isolated_data_dir):
    assert hasattr(store, "project_lock"), "store.project_lock(project_id) must exist"
    for pid in ("proj_alpha", "proj_beta"):
        (store.directory(pid) / "metadata").mkdir(parents=True, exist_ok=True)
        store.write(pid, {"schema_version": 2, "drafts": [], "events": [], "jobs": [], "output_variants": [], "tag": pid})

    alpha_lock = store.project_lock("proj_alpha")
    beta_lock = store.project_lock("proj_beta")
    assert alpha_lock is not beta_lock

    beta_done = threading.Event()
    alpha_blocked = {"blocked": False}
    alpha_done = threading.Event()
    errors: list[BaseException] = []

    def access_beta():
        try:
            data = store.read("proj_beta")
            data["updated"] = True
            store.write("proj_beta", data)
            beta_done.set()
        except BaseException as exc:
            errors.append(exc)

    def read_alpha():
        try:
            store.read("proj_alpha")
            alpha_done.set()
        except BaseException as exc:
            errors.append(exc)

    with alpha_lock:
        t_beta = threading.Thread(target=access_beta)
        t_alpha = threading.Thread(target=read_alpha)
        t_beta.start()
        assert beta_done.wait(2.0), "Different project must not block on proj_alpha's lock"
        t_alpha.start()
        alpha_blocked["blocked"] = not alpha_done.wait(0.15)
    t_beta.join(2.0)
    t_alpha.join(2.0)

    assert not errors, errors
    assert alpha_blocked["blocked"] is True, "Same project must still serialize on its own project lock"
    assert alpha_done.is_set()
    assert store.read("proj_beta")["updated"] is True


def test_project_completion_releases_project_lock_before_sqlite_commit(db_session_factory, monkeypatch):
    _engine, factory = db_session_factory
    pid = "proj_abba"
    meta = store.directory(pid) / "metadata"
    meta.mkdir(parents=True, exist_ok=True)
    (meta / "studio.json").write_text(
        json.dumps({
            "generation": {"status": "completed", "auto_start": True},
            "analysis": {"status": "completed"},
            "drafts": [{"id": "d1"}],
            "jobs": [],
            "output_variants": [{"id": "v1", "status": "completed"}],
        }),
        encoding="utf-8",
    )
    with factory() as db:
        db.add(
            Project(
                id=pid,
                name="ABBA Test",
                status=ProjectStatus.PROCESSING,
                processing_config={"smart_import": {"auto_start": True}},
            )
        )
        db.commit()

    lock_states: dict[str, bool] = {}
    real_update = project_completion._update_index

    def spy_update(*args, **kwargs):
        lock_states["global_held"] = store.lock._is_owned()
        lock_states["project_held"] = store.project_lock(pid)._is_owned()
        return real_update(*args, **kwargs)

    monkeypatch.setattr(project_completion, "_update_index", spy_update)

    with factory() as db:
        assert project_completion.sync_project_completion(pid, db) is True
        proj = db.get(Project, pid)
        assert proj.status == ProjectStatus.COMPLETED

    assert lock_states == {"global_held": False, "project_held": False}, (
        f"File locks must be released before SQLite commit: {lock_states}"
    )


def test_production_checkpoint_guards_cancellation_and_retries_windows_permission_error(isolated_data_dir, monkeypatch):
    pid_cancelled = "proj_ckpt_cancelled"
    video = isolated_data_dir / "source.mp4"
    video.write_bytes(b"video-bytes-123456")
    plan = {"content_type": "talk", "recommended_analysis": "subtitle", "preferences": {"goal": "content", "language": "zh"}}
    drafts = [{"id": "d1", "title": "t1", "scenes": [{"id": "s1", "start": 0.0, "end": 10.0}]}]

    project_cancellation.cancel(pid_cancelled)
    try:
        with pytest.raises(project_cancellation.ProjectDeleted):
            production_checkpoint.save_production_checkpoint(pid_cancelled, video, plan, base_drafts=drafts)
        assert not store.directory(pid_cancelled).exists(), "Cancelled/deleted project directory must not be resurrected"
    finally:
        project_cancellation._cancelled.discard(pid_cancelled)

    pid_win = "proj_ckpt_win_retry"
    (store.directory(pid_win) / "metadata").mkdir(parents=True, exist_ok=True)
    real_replace = store.os.replace
    attempts = {"n": 0}

    def flaky_win_replace(src, dst):
        if Path(dst).name == production_checkpoint.CHECKPOINT_NAME and attempts["n"] < 2:
            attempts["n"] += 1
            err = PermissionError(13, "sharing violation")
            err.winerror = 32
            raise err
        return real_replace(src, dst)

    monkeypatch.setattr(store.os, "replace", flaky_win_replace)
    monkeypatch.setattr(store, "sleep", lambda _d: None)
    assert production_checkpoint.save_production_checkpoint(pid_win, video, plan, base_drafts=drafts) is True
    assert attempts["n"] == 2


def test_restart_recovery_increments_auto_resume_count_only_after_dispatch_succeeds(db_session_factory, monkeypatch):
    _engine, factory = db_session_factory
    from backend.services.studio import jobs, shutdown_marker

    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()
    pid = "proj_resume_after_dispatch"
    old_instance = "ab" * 16
    root = store.directory(pid)
    (root / "metadata").mkdir(parents=True, exist_ok=True)
    (root / "raw").mkdir(parents=True, exist_ok=True)
    (root / "raw" / "input.mp4").write_bytes(b"video-data")
    (root / "metadata" / "studio.json").write_text(
        json.dumps({
            "generation": {"status": "rendering", "auto_start": True, "attempt_id": "att-1"},
            "analysis": {"status": "running", "phase": "rendering", "run_id": "run-1", "instance": old_instance},
            "attempts": [{"attempt_id": "att-1", "flow_id": "flow-1", "sequence": 1, "kind": "generation", "trigger": "initial", "state": "open", "run_id": "run-1", "causes": []}],
            "attempt_sequence": 1,
            "drafts": [{"id": "d1", "title": "t1"}],
            "jobs": [{"job_id": "j1", "status": "running", "instance": old_instance}],
            "output_variants": [{"id": "v1", "draft_id": "d1", "render_job_id": "j1", "status": "running", "produced_by_attempt": "att-1"}],
        }),
        encoding="utf-8",
    )
    with factory() as db:
        db.add(
            Project(
                id=pid,
                name=pid,
                status=ProjectStatus.PROCESSING,
                processing_config={"smart_import": {"auto_start": True, "platforms": ["douyin"], "goal": "content"}},
                project_metadata={},
            )
        )
        db.commit()

    recovered = restart_recovery.reconcile_interrupted_projects(factory)
    assert recovered == [pid]

    # First dispatch raises a transient error -> auto_resume.count must NOT be burned
    monkeypatch.setattr(jobs, "retry_failed_variants", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("transient dispatch failure")))
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=factory) == []
    assert "auto_resume" not in store.read(pid), "Failed dispatch must not burn auto_resume.count"

    # Second dispatch succeeds -> auto_resume.count becomes 1
    calls = []
    monkeypatch.setattr(jobs, "retry_failed_variants", lambda p, retry=None: calls.append((p, retry)) or ("run-2", []))
    monkeypatch.setattr("backend.services.studio.project_completion.sync_project_completion", lambda _pid: None)
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=factory) == [pid]
    assert len(calls) == 1
    assert store.read(pid)["auto_resume"]["count"] == 1


# ---------------------------------------------------------------------------
# 3. FastAPI event-loop unblocking, N+1 batching, projects.py & settings.py
# ---------------------------------------------------------------------------


def test_pipeline_control_restart_uses_asyncio_sleep_not_time_sleep(monkeypatch):
    from backend.api.v1 import pipeline_control

    slept_async: list[float] = []

    async def fake_stop(_pid, _db):
        return {"status": "stopped"}

    async def fake_start(_pid, _bg, _db):
        return {"status": "started"}

    async def fake_async_sleep(sec: float):
        slept_async.append(sec)

    monkeypatch.setattr(pipeline_control, "stop_pipeline", fake_stop)
    monkeypatch.setattr(pipeline_control, "start_pipeline", fake_start)
    monkeypatch.setattr(pipeline_control.asyncio, "sleep", fake_async_sleep)
    monkeypatch.setattr(time, "sleep", lambda _s: (_ for _ in ()).throw(AssertionError("blocking time.sleep called in async route")))

    result = asyncio.run(pipeline_control.restart_pipeline("p1", None, None))
    assert result["status"] == "restarted"
    assert slept_async == [2]


def test_projects_routes_sync_def_batched_sql_http400_and_real_put_response(db_session_factory):
    from backend.api.v1 import projects as projects_api

    engine, factory = db_session_factory

    assert not inspect.iscoroutinefunction(projects_api.get_projects), "get_projects must be sync def to run in threadpool"
    assert not inspect.iscoroutinefunction(projects_api.get_project), "get_project must be sync def to run in threadpool"
    assert not inspect.iscoroutinefunction(projects_api.update_project), "update_project must be sync def to run in threadpool"

    created_time = datetime(2026, 1, 15, 10, 30, 0, tzinfo=timezone.utc)
    with factory() as db:
        for i in range(12):
            pid = f"proj-batch-{i:02d}"
            db.add(
                Project(
                    id=pid,
                    name=f"Project {i}",
                    description=f"Desc {i}",
                    project_type=ProjectType.KNOWLEDGE,
                    status=ProjectStatus.COMPLETED if i % 2 == 0 else ProjectStatus.FAILED,
                    video_path=f"/videos/{pid}.mp4",
                    processing_config={"custom_key": i},
                    project_metadata={"source_url": f"https://example.com/{pid}"},
                    created_at=created_time,
                    updated_at=created_time,
                )
            )
            db.add(Clip(id=f"clip-{i}-1", project_id=pid, title="c1", start_time=0, end_time=10, duration=10))
            db.add(Clip(id=f"clip-{i}-2", project_id=pid, title="c2", start_time=10, end_time=20, duration=10))
            db.add(Collection(id=f"col-{i}-1", project_id=pid, name="col1"))
            db.add(
                Task(
                    id=f"task-{i}-1",
                    project_id=pid,
                    name="t1",
                    task_type=TaskType.VIDEO_PROCESSING,
                    status=TaskStatus.FAILED if i % 2 == 1 else TaskStatus.COMPLETED,
                    error_message=f"err-{i}" if i % 2 == 1 else None,
                )
            )
        db.commit()

    sql_count = {"n": 0}

    def count_sql(_conn, _cursor, _statement, _params, _context, _executemany):
        sql_count["n"] += 1

    event.listen(engine, "before_cursor_execute", count_sql)
    try:
        with factory() as db:
            listing = ProjectService(db).get_projects_paginated(PaginationParams(page=1, size=20))
    finally:
        event.remove(engine, "before_cursor_execute", count_sql)

    assert len(listing.items) == 12
    # Before fix: 12 projects * 4 queries = 48+ queries. Batched SQL should be <= 10 total queries.
    assert sql_count["n"] <= 10, f"Expected batched SQL (<=10 queries), got {sql_count['n']}"
    by_id = {item.id: item for item in listing.items}
    assert by_id["proj-batch-00"].total_clips == 2
    assert by_id["proj-batch-00"].total_collections == 1
    assert by_id["proj-batch-00"].total_tasks == 1
    assert by_id["proj-batch-01"].error_message == "err-1"

    app = FastAPI()
    app.include_router(projects_api.router, prefix="/api/v1/projects")

    def override_service():
        with factory() as db:
            yield ProjectService(db)

    app.dependency_overrides[projects_api.get_project_service] = override_service
    client = TestClient(app)

    # Invalid status must return HTTP 400, NOT 500
    bad_status = client.get("/api/v1/projects/", params={"status": "not_a_real_status"})
    assert bad_status.status_code == 400

    bad_type = client.get("/api/v1/projects/", params={"project_type": "not_a_real_type"})
    assert bad_type.status_code == 400

    # PUT /projects/{id} must return actual persisted ORM fields, not hardcoded PENDING/DEFAULT/0
    resp = client.put("/api/v1/projects/proj-batch-00", json={"name": "Renamed Project"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Renamed Project"
    assert body["status"] == "completed"
    assert body["project_type"] == "knowledge"
    assert body["source_url"] == "https://example.com/proj-batch-00"
    assert body["total_clips"] == 2
    assert body["total_collections"] == 1
    assert body["total_tasks"] == 1


def test_settings_data_directory_single_route_supports_json_and_query_params(isolated_data_dir, tmp_path):
    from backend.api.v1 import settings as settings_api

    post_routes = [
        r for r in settings_api.router.routes
        if getattr(r, "path", None) == "/settings/paths/data-directory" and "POST" in getattr(r, "methods", set())
    ]
    assert len(post_routes) == 1, f"Expected exactly 1 POST /settings/paths/data-directory route, found {len(post_routes)}"

    app = FastAPI()
    app.include_router(settings_api.router, prefix="/api/v1")
    client = TestClient(app)

    target_json = tmp_path / "dir_json"
    r_json = client.post(
        "/api/v1/settings/paths/data-directory",
        json={"new_data_directory": str(target_json), "migrate": False},
    )
    assert r_json.status_code == 200, r_json.text
    assert Path(r_json.json()["paths"]["data_directory"]) == target_json.resolve()

    target_query = tmp_path / "dir_query"
    r_query = client.post(
        "/api/v1/settings/paths/data-directory",
        params={"new_path": str(target_query), "migrate_data": "false"},
    )
    assert r_query.status_code == 200, r_query.text
    assert Path(r_query.json()["new_path"]) == target_query.resolve()


# ---------------------------------------------------------------------------
# 4. Subprocess cancellation/timeout, shutdown guard, orphan_reaper & Sentry
# ---------------------------------------------------------------------------


def test_motion_pipeline_uses_timeout_cancellation_and_no_window(tmp_path, monkeypatch):
    base = tmp_path / "base.mp4"
    front = tmp_path / "front.mkv"
    dest = tmp_path / "out.mp4"
    base.write_bytes(b"base")
    front.write_bytes(b"front")
    bundle = motion_pipeline.MotionV3Bundle(
        payload={"duration": 12.0, "sfx_events": []},
        front_overlay=front,
        back_overlay=None,
        back_window=None,
        sfx_files={},
    )
    monkeypatch.setattr(motion_pipeline.audio, "has_audio", lambda _p: False)
    monkeypatch.setattr(motion_pipeline.video_encoder, "encoder", lambda: motion_pipeline.video_encoder.SOFTWARE)

    captured: list[dict] = []

    def fake_cancel_run(cmd, **kwargs):
        captured.append({"via": "project_cancellation", "cmd": cmd, "kwargs": kwargs})
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(project_cancellation, "run", fake_cancel_run)
    monkeypatch.setattr(motion_pipeline, "_is_windows", lambda: True)

    with project_cancellation.bind("proj-motion-1"):
        motion_pipeline._composite_motion_v3(base, bundle, dest, tmp_path)

    assert len(captured) == 1
    assert captured[0]["via"] == "project_cancellation"
    assert isinstance(captured[0]["kwargs"].get("timeout"), (int, float)) and captured[0]["kwargs"]["timeout"] > 0
    assert captured[0]["kwargs"].get("creationflags", 0) != 0

    # enhance_rendered_clip must propagate JobStopped instead of swallowing it as silent fallback
    monkeypatch.setattr(
        motion_pipeline,
        "extract_word_tokens_from_entries",
        lambda *_a, **_k: (_ for _ in ()).throw(project_cancellation.JobStopped("user cancelled")),
    )
    draft = SimpleNamespace(aspect="portrait", scenes=[])
    with pytest.raises(project_cancellation.JobStopped):
        motion_pipeline.enhance_rendered_clip(
            draft=draft,
            entries=[],
            rendered_path=base,
            features={"studio_motion_spec_v3": True},
        )


def test_subject_matte_passes_create_no_window_on_windows(monkeypatch):
    captured: list[dict] = []

    def fake_sub_run(cmd, **kwargs):
        captured.append(kwargs)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subject_matte.subprocess, "run", fake_sub_run)
    monkeypatch.setattr(subject_matte, "_is_windows", lambda: True)

    subject_matte._run_worker_subprocess(["python", "worker.py"], timeout=30.0, env={})
    assert len(captured) == 1
    assert captured[0].get("creationflags", 0) != 0

    src = Path(subject_matte_worker.__file__).read_text(encoding="utf-8")
    assert "CREATE_NO_WINDOW" in src, "subject_matte_worker.py must pass CREATE_NO_WINDOW to dec/enc Popen on Windows"


def test_app_factory_shutdown_kills_children_even_if_replay_validation_missing(isolated_data_dir, monkeypatch):
    from backend import app_factory
    from backend.services import child_guard

    killed = []
    monkeypatch.setattr(child_guard, "kill_all", lambda: killed.append(True))
    monkeypatch.setattr("backend.services.studio.import_queue.stop_background", lambda: None)

    app = app_factory.create_app(mode="desktop")
    # Simulate aborted startup where replay_validation was never attached to app.state
    assert not hasattr(app.state, "replay_validation")

    for handler in app.router.on_shutdown:
        asyncio.run(handler())

    assert killed == [True], "child_guard.kill_all() must still execute even if app.state.replay_validation is absent"


def test_orphan_reaper_matches_autoclip_workers_and_caffeinate_safely(monkeypatch):
    import psutil

    monkeypatch.delenv(orphan_reaper.ENV, raising=False)
    orphan_reaper.mark_environment()
    dead = f"{os_getpid()}:{psutil.Process().create_time() - 1000:.3f}"

    class FakeWorkerProc:
        def __init__(self, pid: int, name: str, env: dict, cmd: list[str]):
            self.pid = pid
            self.info = {"name": name}
            self._env = dict(env)
            self._cmd = list(cmd)

        def environ(self):
            return dict(self._env)

        def cmdline(self):
            return list(self._cmd)

    whisper_orphan = FakeWorkerProc(901, "python3", {orphan_reaper.ENV: dead}, ["python3", "/app/backend/services/whisper_worker.py", "--in", "a.wav"])
    matte_orphan = FakeWorkerProc(902, "python.exe", {orphan_reaper.ENV: dead}, ["python.exe", r"C:\app\backend\services\studio\subject_matte_worker.py"])
    caffeinate_orphan = FakeWorkerProc(903, "caffeinate", {orphan_reaper.ENV: dead}, ["caffeinate", "-i", "-w", "9999"])
    unrelated_python = FakeWorkerProc(904, "python3", {orphan_reaper.ENV: dead}, ["python3", "-m", "http.server"])
    unmarked_worker = FakeWorkerProc(905, "python3", {}, ["python3", "/app/backend/services/whisper_worker.py"])

    found = orphan_reaper.find_orphans([whisper_orphan, matte_orphan, caffeinate_orphan, unrelated_python, unmarked_worker])
    assert found == [whisper_orphan, matte_orphan, caffeinate_orphan]


def os_getpid() -> int:
    import os
    return os.getpid()


def test_sentry_before_send_filters_disk_guard_and_proactor_accept_teardown(isolated_data_dir):
    # PYTHON-FASTAPI-AJ: expected <2GB desktop_env_guard disk OSError
    disk_guard_err = OSError(errno.ENOSPC, "磁盘可用空间不足")
    disk_guard_event = {
        "exception": {
            "values": [
                {
                    "type": "OSError",
                    "value": "磁盘可用空间不足",
                    "stacktrace": {
                        "frames": [
                            {
                                "module": "backend.core.desktop_env_guard",
                                "filename": "backend/core/desktop_env_guard.py",
                                "function": "check_heavy_job_disk_space",
                            }
                        ]
                    },
                }
            ]
        },
        "tags": {"area": "studio", "phase": "production", "error_code": "disk"},
    }
    assert sentry_setup.before_send(disk_guard_event, {"exc_info": (OSError, disk_guard_err, None)}) is None

    # Unrelated backend OSError must still be reported
    other_os_event = {
        "exception": {
            "values": [
                {
                    "type": "OSError",
                    "value": "unexpected io error",
                    "stacktrace": {
                        "frames": [
                            {
                                "module": "backend.services.studio.store",
                                "filename": "backend/services/studio/store.py",
                                "function": "write",
                            }
                        ]
                    },
                }
            ]
        },
    }
    assert sentry_setup.before_send(other_os_event) is not None

    # Windows Proactor accept_coro / finish_accept teardown OSError (no backend frames, no exc_info)
    for fn_name in ("accept_coro", "finish_accept"):
        proactor_accept_event = {
            "exception": {
                "values": [
                    {
                        "type": "OSError",
                        "value": "[WinError 64] network name no longer available",
                        "stacktrace": {
                            "frames": [
                                {
                                    "module": "asyncio.windows_events",
                                    "filename": "asyncio/windows_events.py",
                                    "function": fn_name,
                                }
                            ]
                        },
                    }
                ]
            }
        }
        assert sentry_setup.before_send(proactor_accept_event) is None

    # Proactor RuntimeError must still be kept
    proactor_runtime = {
        "exception": {
            "values": [
                {
                    "type": "RuntimeError",
                    "value": "unexpected proactor state",
                    "stacktrace": {
                        "frames": [
                            {
                                "module": "asyncio.windows_events",
                                "filename": "asyncio/windows_events.py",
                                "function": "accept_coro",
                            }
                        ]
                    },
                }
            ]
        }
    }
    assert sentry_setup.before_send(proactor_runtime) is not None


# ---------------------------------------------------------------------------
# 5. PR #953 CodeRabbit Major findings regressions
# ---------------------------------------------------------------------------


def test_store_global_lock_waits_for_admitted_project_lock_and_preserves_reentrancy(isolated_data_dir, monkeypatch):
    """Finding 1: store.lock waits for in-flight/admitted project locks, blocks new project admissions,
    and preserves store.lock -> project_lock re-entrancy on the same thread."""
    for pid in ("proj_rw_main", "proj_rw_other"):
        (store.directory(pid) / "metadata").mkdir(parents=True, exist_ok=True)
        store.write(pid, {"schema_version": 2, "drafts": [], "events": [], "jobs": [], "output_variants": []})

    in_project_lock = threading.Event()
    release_project_lock = threading.Event()
    global_entered = threading.Event()
    global_done = threading.Event()
    other_entered = threading.Event()
    other_done = threading.Event()
    observed: dict[str, object] = {}
    errors: list[BaseException] = []

    def project_writer():
        try:
            with store.project_lock("proj_rw_main"):
                in_project_lock.set()
                assert release_project_lock.wait(5.0)
                data = store.read("proj_rw_main")
                data["drafts"].append({"id": "d1", "title": "saved-draft"})
                store.write("proj_rw_main", data)
        except BaseException as exc:
            errors.append(exc)

    def global_writer():
        try:
            with store.lock:
                global_entered.set()
                # Re-entrant store.lock -> project_lock on the same thread must work and see d1.
                data = store.read("proj_rw_main")
                observed["draft_ids_seen_by_global"] = [d["id"] for d in data["drafts"]]
                data["global_touched"] = True
                store.write("proj_rw_main", data)
                observed["other_blocked_during_global"] = not other_entered.is_set()
                global_done.set()
        except BaseException as exc:
            errors.append(exc)

    def other_project_reader():
        try:
            with store.project_lock("proj_rw_other"):
                other_entered.set()
                store.read("proj_rw_other")
                other_done.set()
        except BaseException as exc:
            errors.append(exc)

    t_proj = threading.Thread(target=project_writer)
    t_proj.start()
    assert in_project_lock.wait(3.0)

    # Non-blocking global lock must fail while a per-project lock is active.
    assert store.lock.acquire(blocking=False) is False

    t_global = threading.Thread(target=global_writer)
    t_global.start()
    assert not global_entered.wait(0.15), "store.lock must wait for active project_lock to finish"

    # A new per-project admission arriving while store.lock is waiting must wait behind store.lock.
    t_other = threading.Thread(target=other_project_reader)
    t_other.start()
    assert not other_entered.wait(0.15), "New project_lock must wait behind queued global store.lock"

    release_project_lock.set()
    t_proj.join(5.0)
    t_global.join(5.0)
    t_other.join(5.0)

    assert not errors, errors
    assert global_done.is_set() and other_done.is_set()
    assert observed["draft_ids_seen_by_global"] == ["d1"], "Global writer must see the draft saved by in-flight project op"
    assert observed["other_blocked_during_global"] is True
    final_data = store.read("proj_rw_main")
    assert [d["id"] for d in final_data["drafts"]] == ["d1"]
    assert final_data["global_touched"] is True

    # Also verify the exact pause-after-admission / before-super-acquire window:
    admitted_pause = threading.Event()
    resume_admitted = threading.Event()
    global_entered_2 = threading.Event()
    real_super_acquire = store.ProcessLock.acquire
    plock = store.project_lock("proj_rw_main")
    paused_once = {"done": False}

    def pausing_super_acquire(self, *args, **kwargs):
        if self is plock and not paused_once["done"]:
            paused_once["done"] = True
            admitted_pause.set()
            resume_admitted.wait(5.0)
        return real_super_acquire(self, *args, **kwargs)

    monkeypatch.setattr(store.ProcessLock, "acquire", pausing_super_acquire)

    def admitted_writer():
        try:
            with store.project_lock("proj_rw_main"):
                data = store.read("proj_rw_main")
                data["drafts"].append({"id": "d2", "title": "after-pause"})
                store.write("proj_rw_main", data)
        except BaseException as exc:
            errors.append(exc)

    def global_reader_2():
        try:
            with store.lock:
                global_entered_2.set()
                observed["draft_ids_after_pause"] = [d["id"] for d in store.read("proj_rw_main")["drafts"]]
        except BaseException as exc:
            errors.append(exc)

    t1 = threading.Thread(target=admitted_writer)
    t1.start()
    assert admitted_pause.wait(3.0)
    t2 = threading.Thread(target=global_reader_2)
    t2.start()
    assert not global_entered_2.wait(0.15), "store.lock must wait for already-admitted project op even before ProcessLock.acquire"
    resume_admitted.set()
    t1.join(5.0)
    t2.join(5.0)
    assert not errors, errors
    assert observed["draft_ids_after_pause"] == ["d1", "d2"]


def test_project_completion_stale_failed_snapshot_cannot_overwrite_newer_completed(db_session_factory, monkeypatch):
    """Finding 2: a paused reader with an older FAILED snapshot must not overwrite a newer COMPLETED retry."""
    _engine, factory = db_session_factory
    pid = "proj_stale_completion"
    meta = store.directory(pid) / "metadata"
    meta.mkdir(parents=True, exist_ok=True)
    studio_path = meta / "studio.json"

    failed_state = {
        "generation": {"status": "failed", "auto_start": True, "attempt_id": "att-1", "error": "boom", "error_code": "timeout"},
        "analysis": {"status": "failed", "run_id": "run-1"},
        "attempts": [{"attempt_id": "att-1", "flow_id": "flow-1", "sequence": 1, "state": "failed", "run_id": "run-1"}],
        "attempt_sequence": 1,
        "drafts": [{"id": "d1"}],
        "jobs": [],
        "output_variants": [{"id": "v1", "status": "failed"}],
    }
    completed_state = {
        "generation": {"status": "completed", "auto_start": True, "attempt_id": "att-2"},
        "analysis": {"status": "completed", "run_id": "run-2"},
        "attempts": [
            {"attempt_id": "att-1", "flow_id": "flow-1", "sequence": 1, "state": "failed", "run_id": "run-1"},
            {"attempt_id": "att-2", "flow_id": "flow-1", "sequence": 2, "state": "completed", "run_id": "run-2"},
        ],
        "attempt_sequence": 2,
        "drafts": [{"id": "d1"}],
        "jobs": [],
        "output_variants": [{"id": "v1", "status": "completed"}],
    }
    studio_path.write_text(json.dumps(failed_state), encoding="utf-8")

    with factory() as db:
        db.add(
            Project(
                id=pid,
                name="Stale Snapshot Test",
                status=ProjectStatus.PROCESSING,
                processing_config={"smart_import": {"auto_start": True}},
            )
        )
        db.commit()

    real_update = project_completion._update_index
    interleaved = {"ran": False}

    def racing_update(project_id, db, outcome, *args, **kwargs):
        # Thread A snapshotted FAILED and released project_lock; before it writes SQLite,
        # Thread B retries, succeeds, writes COMPLETED to studio.json and mirrors it to SQLite.
        if outcome == "failed" and not interleaved["ran"]:
            interleaved["ran"] = True
            studio_path.write_text(json.dumps(completed_state), encoding="utf-8")
            with factory() as other_db:
                assert project_completion.sync_project_completion(pid, other_db) is True
                assert other_db.get(Project, pid).status == ProjectStatus.COMPLETED
        return real_update(project_id, db, outcome, *args, **kwargs)

    monkeypatch.setattr(project_completion, "_update_index", racing_update)

    with factory() as stale_db:
        # Pre-load Project into stale_db identity map (just like GET /projects/ does).
        cached = stale_db.get(Project, pid)
        assert cached.status == ProjectStatus.PROCESSING
        assert project_completion.sync_project_completion(pid, stale_db) is False

    assert interleaved["ran"] is True
    with factory() as verify_db:
        row = verify_db.get(Project, pid)
        assert row.status == ProjectStatus.COMPLETED
        assert row.processing_config["studio_generation_status"] == "completed"
        assert row.processing_config["studio_synced_attempt_seq"] == 2
        assert "studio_generation_error" not in row.processing_config

    # Also verify SQLite conditional UPDATE (CAS) rejects a stale write if another session
    # commits COMPLETED in the micro-window right before db.execute(update(Project)...).
    pid2 = "proj_stale_cas"
    meta2 = store.directory(pid2) / "metadata"
    meta2.mkdir(parents=True, exist_ok=True)
    (meta2 / "studio.json").write_text(json.dumps(failed_state), encoding="utf-8")
    with factory() as db:
        db.add(
            Project(
                id=pid2,
                name="Stale CAS Test",
                status=ProjectStatus.PROCESSING,
                processing_config={"smart_import": {"auto_start": True}},
            )
        )
        db.commit()

    monkeypatch.setattr(project_completion, "_update_index", real_update)
    with factory() as cas_db:
        real_execute = cas_db.execute
        cas_raced = {"ran": False}

        def racing_execute(stmt, *args, **kwargs):
            if not cas_raced["ran"] and "UPDATE projects" in str(stmt):
                cas_raced["ran"] = True
                (meta2 / "studio.json").write_text(json.dumps(completed_state), encoding="utf-8")
                with factory() as other_db:
                    assert project_completion.sync_project_completion(pid2, other_db) is True
            return real_execute(stmt, *args, **kwargs)

        monkeypatch.setattr(cas_db, "execute", racing_execute)
        assert project_completion.sync_project_completion(pid2, cas_db) is False
        assert cas_raced["ran"] is True

    with factory() as verify_db:
        row2 = verify_db.get(Project, pid2)
        assert row2.status == ProjectStatus.COMPLETED
        assert row2.processing_config["studio_generation_status"] == "completed"


def test_import_queue_reconcile_startup_skips_active_claim_owned_by_another_live_process(
    db_session_factory, isolated_data_dir, monkeypatch
):
    """Finding 3: reconcile_startup must not reset an importing/processing item owned by another live process."""
    import sys
    import textwrap
    from backend.services.studio import shutdown_marker

    root_dir = str(Path(__file__).resolve().parents[2])
    other_instance = "11" * 16
    hb_instance = "22" * 16
    monkeypatch.setattr(store, "INSTANCE", "aa" * 16)

    import_queue.create_batch(
        batch_key="live-owner-batch",
        name="Live Owner Batch",
        options={"auto_start": True, "platforms": ["douyin"], "goal": "content"},
        features={},
        items=[{"id": "item-live-lock", "name": "a.mp4", "extension": ".mp4", "source_window": "review"}],
        start_immediately=True,
    )
    import_queue._update_item(
        "item-live-lock",
        status="processing",
        project_id="proj-live-1",
        claim_instance=other_instance,
    )
    with import_queue._transaction() as conn:
        conn.execute("UPDATE control SET last_instance=? WHERE singleton=1", (other_instance,))

    lock_path = import_queue._instance_claim_lock_path(other_instance)
    assert lock_path is not None
    ready_file = isolated_data_dir / "child_lock.ready"
    stop_file = isolated_data_dir / "child_lock.stop"
    child_code = textwrap.dedent(
        f"""
        import pathlib, time
        from backend.core import file_lock
        h = file_lock.acquire(pathlib.Path({str(lock_path)!r}), 5)
        pathlib.Path({str(ready_file)!r}).write_text("1")
        stop = pathlib.Path({str(stop_file)!r})
        deadline = time.monotonic() + 20
        while not stop.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        file_lock.release(h)
        """
    )
    child = subprocess.Popen([sys.executable, "-c", child_code], cwd=root_dir)
    try:
        deadline = time.monotonic() + 15
        while not ready_file.exists():
            assert time.monotonic() < deadline and child.poll() is None, "child failed to acquire instance claim lock"
            time.sleep(0.02)

        import_queue.reconcile_startup(cleanup_uploads=False)
        item = import_queue.get_item("item-live-lock")
        assert item["status"] == "processing", "reconcile_startup must preserve item owned by live sibling process"
        assert item["claim_instance"] == other_instance
        with import_queue.connect() as conn:
            assert conn.execute("SELECT last_instance FROM control WHERE singleton=1").fetchone()[0] == other_instance
    finally:
        stop_file.write_text("1")
        child.wait(15)

    # Once the sibling process exits, its OS lock is released and reconcile_startup recovers the row.
    import_queue.reconcile_startup(cleanup_uploads=False)
    recovered_item = import_queue.get_item("item-live-lock")
    assert recovered_item["status"] == "ready"
    assert recovered_item["claim_instance"] is None

    # Secondary liveness path: fresh heartbeat sidecar with live PID and no shutdown marker.
    import_queue._update_item(
        "item-live-lock",
        status="importing",
        claim_instance=hb_instance,
    )
    hb_child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], cwd=root_dir)
    try:
        marker_root = shutdown_marker._root()
        marker_root.mkdir(parents=True, exist_ok=True)
        (marker_root / f"{hb_instance}.hb").write_text(
            json.dumps({"pid": hb_child.pid, "ts": time.time(), "stage": "render"}),
            encoding="ascii",
        )
        import_queue.reconcile_startup(cleanup_uploads=False)
        assert import_queue.get_item("item-live-lock")["status"] == "importing"
        assert import_queue.get_item("item-live-lock")["claim_instance"] == hb_instance

        # Once a shutdown marker is written for that instance, it is no longer treated as live.
        assert shutdown_marker.mark("user_quit", hb_instance)
        import_queue.reconcile_startup(cleanup_uploads=False)
        assert import_queue.get_item("item-live-lock")["claim_instance"] is None
    finally:
        hb_child.terminate()
        hb_child.wait(10)


def test_restart_recovery_persists_auto_resume_before_dispatch_and_rolls_back_on_failure_or_none(
    db_session_factory, monkeypatch
):
    """Finding 4: auto_resume.count is persisted BEFORE dispatch (crash-safe) and rolled back on exception or None."""
    _engine, factory = db_session_factory
    from backend.services.studio import jobs, preflight, readiness, shutdown_marker

    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()

    # 1. Interrupted render branch
    pid_render = "proj_resume_prepersist_render"
    old_instance = "cd" * 16
    root = store.directory(pid_render)
    (root / "metadata").mkdir(parents=True, exist_ok=True)
    (root / "raw").mkdir(parents=True, exist_ok=True)
    (root / "raw" / "input.mp4").write_bytes(b"video-data")
    (root / "metadata" / "studio.json").write_text(
        json.dumps({
            "generation": {"status": "rendering", "auto_start": True, "attempt_id": "att-r1"},
            "analysis": {"status": "running", "phase": "rendering", "run_id": "run-r1", "instance": old_instance},
            "attempts": [{"attempt_id": "att-r1", "flow_id": "flow-r1", "sequence": 1, "kind": "generation", "trigger": "initial", "state": "open", "run_id": "run-r1", "causes": []}],
            "attempt_sequence": 1,
            "drafts": [{"id": "d1", "title": "t1"}],
            "jobs": [{"job_id": "j1", "status": "running", "instance": old_instance}],
            "output_variants": [{"id": "v1", "draft_id": "d1", "render_job_id": "j1", "status": "running", "produced_by_attempt": "att-r1"}],
        }),
        encoding="utf-8",
    )
    with factory() as db:
        db.add(
            Project(
                id=pid_render,
                name=pid_render,
                status=ProjectStatus.PROCESSING,
                processing_config={"smart_import": {"auto_start": True, "platforms": ["douyin"], "goal": "content"}},
                project_metadata={},
            )
        )
        db.commit()

    recovered = restart_recovery.reconcile_interrupted_projects(factory)
    assert recovered == [pid_render]

    seen_during_dispatch: list[int] = []

    def fail_after_checking_disk(project_id, retry=None):
        seen_during_dispatch.append(store.read(project_id)["auto_resume"]["count"])
        raise RuntimeError("transient dispatch error")

    monkeypatch.setattr(jobs, "retry_failed_variants", fail_after_checking_disk)
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=factory) == []
    assert seen_during_dispatch == [1], "auto_resume.count must be persisted on disk BEFORE calling dispatch"
    assert "auto_resume" not in store.read(pid_render), "Exception during dispatch must roll back auto_resume.count"

    def return_none_after_checking_disk(project_id, retry=None):
        seen_during_dispatch.append(store.read(project_id)["auto_resume"]["count"])
        return None

    monkeypatch.setattr(jobs, "retry_failed_variants", return_none_after_checking_disk)
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=factory) == []
    assert seen_during_dispatch == [1, 1]
    assert "auto_resume" not in store.read(pid_render), "Returning None from dispatch must roll back auto_resume.count"

    def succeed_after_checking_disk(project_id, retry=None):
        seen_during_dispatch.append(store.read(project_id)["auto_resume"]["count"])
        return ("run-r2", [])

    monkeypatch.setattr(jobs, "retry_failed_variants", succeed_after_checking_disk)
    monkeypatch.setattr("backend.services.studio.project_completion.sync_project_completion", lambda _pid: None)
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=factory) == [pid_render]
    assert seen_during_dispatch == [1, 1, 1]
    assert store.read(pid_render)["auto_resume"]["count"] == 1
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=factory) == []

    # 2. Interrupted production branch (inspect_project returning None also rolls back)
    pid_prod = "proj_resume_prepersist_prod"
    root_p = store.directory(pid_prod)
    (root_p / "metadata").mkdir(parents=True, exist_ok=True)
    (root_p / "raw").mkdir(parents=True, exist_ok=True)
    (root_p / "raw" / "input.mp4").write_bytes(b"video-data")
    (root_p / "metadata" / "studio.json").write_text(
        json.dumps({
            "generation": {"status": "production", "auto_start": True, "attempt_id": "att-p1"},
            "analysis": {"status": "running", "phase": "production", "run_id": "run-p1", "instance": old_instance},
            "attempts": [{"attempt_id": "att-p1", "flow_id": "flow-p1", "sequence": 1, "kind": "generation", "trigger": "initial", "state": "open", "run_id": "run-p1", "causes": []}],
            "attempt_sequence": 1,
            "drafts": [],
            "jobs": [],
            "output_variants": [],
        }),
        encoding="utf-8",
    )
    with factory() as db:
        db.add(
            Project(
                id=pid_prod,
                name=pid_prod,
                status=ProjectStatus.PROCESSING,
                processing_config={"smart_import": {"auto_start": True, "platforms": ["douyin"], "goal": "content"}},
                project_metadata={},
            )
        )
        db.commit()

    recovered_p = restart_recovery.reconcile_interrupted_projects(factory)
    assert recovered_p == [pid_prod]
    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)
    monkeypatch.setattr(preflight, "check", lambda *_a, **_k: None)

    prod_seen: list[int] = []

    def inspect_returns_none(project_id, *_a, **_k):
        prod_seen.append(store.read(project_id)["auto_resume"]["count"])
        return None

    monkeypatch.setattr(jobs, "inspect_project", inspect_returns_none)
    assert restart_recovery.auto_resume_interrupted_projects(recovered_p, session_factory=factory) == []
    assert prod_seen == [1]
    assert "auto_resume" not in store.read(pid_prod)

    def inspect_succeeds(project_id, *_a, **_k):
        prod_seen.append(store.read(project_id)["auto_resume"]["count"])
        return "run-p2"

    monkeypatch.setattr(jobs, "inspect_project", inspect_succeeds)
    assert restart_recovery.auto_resume_interrupted_projects(recovered_p, session_factory=factory) == [pid_prod]
    assert prod_seen == [1, 1]
    assert store.read(pid_prod)["auto_resume"]["count"] == 1

"""Single-kernel pipeline task submission, admission bounds, DB persistence, and startup recovery."""

from __future__ import annotations

from contextlib import contextmanager
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.v1 import tasks as tasks_api
from backend.core import database
from backend.models.base import Base
from backend.models.project import Project, ProjectStatus, ProjectType
from backend.models.task import Task, TaskStatus, TaskType
from backend.pipeline import runner


@pytest.fixture
def isolated_runner_db(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)

    @contextmanager
    def _scope():
        session = sessions()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    monkeypatch.setattr(database, "SessionLocal", sessions)
    monkeypatch.setattr(runner, "session_scope", _scope)
    runner.reset_runner_for_tests()

    def _get_db():
        with sessions() as db:
            yield db

    app = FastAPI()
    app.include_router(tasks_api.router, prefix="/api/v1/tasks")
    app.dependency_overrides[database.get_db] = _get_db
    with TestClient(app) as client:
        yield tmp_path, sessions, client
    runner.shutdown_pipeline_runner(timeout=0.5)
    runner.reset_runner_for_tests()
    engine.dispose()


def test_submit_task_persists_lookupable_queue_task_id_and_rejects_unsupported_retry(
    isolated_runner_db, monkeypatch
):
    tmp_path, sessions, client = isolated_runner_db
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")
    srt = tmp_path / "source.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    done = threading.Event()

    def _fake_pipeline(**kwargs):
        done.set()
        return {"success": True, "project_id": kwargs["project_id"], "result": {}}

    monkeypatch.setattr(runner, "process_video_pipeline", _fake_pipeline)
    monkeypatch.setattr(
        "backend.api.v1.transcription_gate.for_paths",
        lambda *_a, **_kw: _noop_async(),
    )

    with sessions() as db:
        db.add(
            Project(
                id="p1",
                name="P1",
                status=ProjectStatus.PENDING,
                project_type=ProjectType.DEFAULT,
            )
        )
        t_ok = Task(
            id="t-video",
            name="Video",
            project_id="p1",
            task_type=TaskType.VIDEO_PROCESSING,
            status=TaskStatus.PENDING,
            task_config={
                "input_video_path": str(video),
                "input_srt_path": str(srt),
            },
        )
        t_bad = Task(
            id="t-unsupported",
            name="Legacy Clip Gen",
            project_id="p1",
            task_type=TaskType.CLIP_GENERATION,
            status=TaskStatus.FAILED,
            progress=42.0,
        )
        db.add_all([t_ok, t_bad])
        db.commit()

    # Unsupported retry returns HTTP 400 BEFORE mutating stored FAILED status or progress.
    bad_resp = client.post("/api/v1/tasks/t-unsupported/retry")
    assert bad_resp.status_code == 400
    lookup_bad = client.get("/api/v1/tasks/t-unsupported").json()
    assert lookup_bad["status"] == "failed"
    assert lookup_bad["progress"] == 42.0

    # Supported video_processing submit persists execution row before returning so GET /tasks/{queue_task_id} succeeds.
    sub = client.post("/api/v1/tasks/t-video/submit")
    assert sub.status_code == 200, sub.text
    queue_task_id = sub.json()["queue_task_id"]
    assert queue_task_id
    lookup = client.get(f"/api/v1/tasks/{queue_task_id}")
    assert lookup.status_code == 200
    assert done.wait(timeout=3.0)


async def _noop_async():
    return None


def test_admission_cap_conflict_guard_import_handoff_and_startup_recovery(
    isolated_runner_db, monkeypatch
):
    tmp_path, sessions, _client = isolated_runner_db
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")

    with sessions() as db:
        for pid in ("p-a", "p-b", "p-c", "p-recover"):
            db.add(
                Project(
                    id=pid,
                    name=pid,
                    status=ProjectStatus.PROCESSING,
                    project_type=ProjectType.DEFAULT,
                )
            )
        db.commit()

    monkeypatch.setattr(runner, "MAX_PENDING_PIPELINES", 1)
    gate = threading.Event()
    started_a = threading.Event()
    completed: list[str] = []

    def _controlled_pipeline(**kwargs):
        pid = kwargs["project_id"]
        if pid == "p-a":
            started_a.set()
            gate.wait(timeout=3.0)
        completed.append(pid)
        return {"success": True, "project_id": pid, "result": {}}

    monkeypatch.setattr(runner, "process_video_pipeline", _controlled_pipeline)

    # p-a enters execution; p-b fills the single pending slot; duplicate p-b is rejected; p-c hits admission cap.
    res_a = runner.submit_video_pipeline_task("p-a", str(video))
    assert res_a["success"] is True
    assert started_a.wait(timeout=3.0)

    res_b = runner.submit_video_pipeline_task("p-b", str(video))
    assert res_b["success"] is True

    dup_b = runner.submit_video_pipeline_task("p-b", str(video))
    assert dup_b["success"] is False and dup_b.get("skipped") is True

    full_c = runner.submit_video_pipeline_task("p-c", str(video))
    assert full_c["success"] is False and full_c.get("busy") is True

    # An already-admitted import task handoff (from_import=True) bypasses the outer admission cap without deadlocking.
    handoff_c = runner.submit_video_pipeline_task("p-c", str(video), from_import=True)
    assert handoff_c["success"] is True

    # Simulate bounded shutdown before p-b / p-c run, then startup recovery with AUTOCLIP_DISABLE_AUTO_RESUME=1.
    runner.shutdown_pipeline_runner(timeout=0.05)
    gate.set()
    runner.reset_runner_for_tests()

    monkeypatch.setenv("AUTOCLIP_DISABLE_AUTO_RESUME", "1")
    settled = runner.reconcile_startup_tasks()
    assert settled >= 2
    with sessions() as db:
        proj_b = db.get(Project, "p-b")
        assert proj_b is not None and proj_b.status == ProjectStatus.FAILED


def test_import_worker_blocks_duplicate_reentry_while_allowing_own_handoff(
    monkeypatch, tmp_path
):
    """While process_import_task runs for project_id, external duplicates are blocked but from_import handoff succeeds."""
    from contextlib import contextmanager
    import threading
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from backend.core.database import Base
    from backend.models.project import Project, ProjectStatus
    from backend.pipeline import import_errors, runner

    engine = create_engine(f"sqlite:///{tmp_path / 'imp.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)

    @contextmanager
    def _scope():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(runner, "session_scope", _scope)
    runner.reset_runner_for_tests()

    video = tmp_path / "in.mp4"
    video.write_bytes(b"mp4")
    with _scope() as db:
        db.add(Project(id="p-imp", name="Import", status=ProjectStatus.PENDING))
        db.commit()

    in_import = threading.Event()
    release_import = threading.Event()
    handoff_result: dict[str, object] = {}

    def _fake_import(project_id, video_path, srt_file_path=None, task_id=None):
        in_import.set()
        release_import.wait(timeout=3.0)
        handoff_result.update(
            runner.submit_video_pipeline_task(
                project_id=project_id,
                input_video_path=video_path,
                input_srt_path=srt_file_path,
                from_import=True,
                mark_project_processing=True,
            )
        )
        return {"status": "completed"}

    pipeline_ran = threading.Event()
    monkeypatch.setattr(import_errors, "process_import_task", _fake_import)
    monkeypatch.setattr(
        runner,
        "process_video_pipeline",
        lambda **kwargs: (pipeline_ran.set(), {"success": True})[1],
    )

    try:
        runner.submit_import_task("p-imp", str(video))
        assert in_import.wait(timeout=3.0)

        # Duplicate import and external pipeline submissions must be rejected while import is active.
        with pytest.raises(RuntimeError, match="运行或排队"):
            runner.submit_import_task("p-imp", str(video))
        ext_pipe = runner.submit_video_pipeline_task("p-imp", str(video))
        assert ext_pipe["success"] is False
        assert ext_pipe.get("skipped") is True
        assert ext_pipe.get("reason_code") == "pipeline_already_active"

        # Releasing the import allows its own from_import=True handoff to succeed and run.
        release_import.set()
        assert pipeline_ran.wait(timeout=3.0)
        assert handoff_result.get("success") is True
    finally:
        release_import.set()
        runner.shutdown_pipeline_runner(timeout=0.5)
        runner.reset_runner_for_tests()

"""Red-first regression tests for #838: stop running Studio projects and cancel Whisper runtime install."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.core import project_cancellation
from backend.services.studio import jobs, store


def test_whisper_cancel_install_endpoint_invokes_runtime_cancel(monkeypatch):
    from backend.main import app
    from backend.services import whisper_runtime

    called = []
    monkeypatch.setattr(whisper_runtime, "cancel_install", lambda: (called.append(True), True)[1])

    client = TestClient(app)
    res = client.post("/api/v1/whisper/cancel-install")
    assert res.status_code == 200
    body = res.json()
    assert body["cancelled"] is True
    assert called == [True]


def test_cancel_project_stops_active_work_and_preserves_completed_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    pid = "proj_stop_838"
    (tmp_path / "projects" / pid / "metadata").mkdir(parents=True)
    store.change(
        pid,
        lambda data: data.update(
            analysis={"status": "running", "phase": "transcribe", "instance": store.INSTANCE},
            generation={"status": "rendering", "instance": store.INSTANCE},
            jobs=[
                {"job_id": "j_done", "status": "completed", "draft_id": "d1", "instance": store.INSTANCE},
                {"job_id": "j_run", "status": "running", "draft_id": "d2", "instance": store.INSTANCE},
            ],
            output_variants=[
                {"id": "v_done", "status": "completed", "draft_id": "d1"},
                {"id": "v_run", "status": "running", "draft_id": "d2"},
            ],
        ),
    )

    stopped_pids: list[str] = []
    monkeypatch.setattr(project_cancellation, "stop", lambda p: stopped_pids.append(p))

    marked: list[tuple[str, str]] = []
    monkeypatch.setattr(jobs, "_mark_stopped_project_if_processing", lambda p: marked.append((p, "failed")))

    result = jobs.cancel_project(pid)
    assert result["cancelled"] is True
    assert result["stopped_active"] is True
    assert stopped_pids == [pid]
    assert marked == [(pid, "failed")]

    after = store.read(pid)
    assert after["analysis"]["status"] == "failed"
    assert after["analysis"]["error"] == "已手动停止处理，可随时重试。"
    assert after["generation"]["status"] == "failed"
    assert after["generation"]["error"] == "已手动停止处理，可随时重试。"
    by_job = {j["job_id"]: j for j in after["jobs"]}
    assert by_job["j_done"]["status"] == "completed"
    assert by_job["j_run"]["status"] == "cancelled"
    assert by_job["j_run"]["error_code"] == "cancelled"
    by_var = {v["id"]: v for v in after["output_variants"]}
    assert by_var["v_done"]["status"] == "completed"
    assert by_var["v_run"]["status"] == "cancelled"


def test_cancelled_render_is_rejected_before_bind_and_retry_still_runs(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from backend.services.studio.models import Draft, Scene

    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    pid = "proj_admit_838"
    (tmp_path / "projects" / pid / "metadata").mkdir(parents=True)
    draft = Draft(id="d1", title="Clip", scenes=[Scene(id="s1", start=0, end=5)])
    store.change(
        pid,
        lambda data: data.update(
            drafts=[draft.model_dump()],
            generation={"status": "production", "auto_start": True, "instance": store.INSTANCE},
            jobs=[
                {"job_id": "j_cancelled", "status": "queued", "draft_id": "d1", "instance": store.INSTANCE},
            ],
            output_variants=[
                {"id": "v_prep", "status": "preparing", "draft_id": "d1", "instance": store.INSTANCE, "preparation_run_id": "prep1"},
            ],
        ),
    )

    monkeypatch.setattr(jobs, "_mark_stopped_project_if_processing", lambda _p: None)
    monkeypatch.setattr(jobs, "mark_project", lambda *a, **k: None)
    jobs.cancel_project(pid)

    after_cancel = store.read(pid)
    assert after_cancel["generation"]["status"] == "failed"
    assert after_cancel["jobs"][0]["status"] == "cancelled"
    assert after_cancel["output_variants"][0]["status"] == "cancelled"
    assert after_cancel["output_variants"][0]["needs_prepare"] is True
    # Cancelled variants remain eligible for aggregate resume
    assert [v["id"] for v in jobs.resumable_failed_variants({**after_cancel, "generation": {**after_cancel["generation"], "status": "partial"}})] == ["v_prep"]

    # Track whether bind() or render_draft() is invoked when the already-cancelled task starts
    bind_calls: list[str] = []
    render_calls: list[str] = []

    @contextmanager
    def spy_bind(p):
        bind_calls.append(p)
        yield

    monkeypatch.setattr(project_cancellation, "bind", spy_bind)
    monkeypatch.setattr(jobs, "render_draft", lambda *a, **k: (render_calls.append(a[3]), {"title": "Clip"})[1])
    monkeypatch.setattr(jobs, "source", lambda _p: tmp_path / "unused.mp4")

    # 1. Stale queued task whose job was cancelled must bail BEFORE bind() clears the stop marker
    jobs._render(pid, draft, "j_cancelled", _io_receipt=("render", "j_cancelled"))
    assert bind_calls == []
    assert render_calls == []
    assert store.read(pid)["jobs"][0]["status"] == "cancelled"

    # 2. A newly accepted retry gets a fresh queued job_id and MUST still run cleanly
    store.change(
        pid,
        lambda data: data["jobs"].append(
            {"job_id": "j_retry", "status": "queued", "draft_id": "d1", "instance": store.INSTANCE}
        ),
    )
    jobs._render(pid, draft, "j_retry", _io_receipt=("render", "j_retry"))
    assert bind_calls == [pid]
    assert render_calls == ["j_retry"]


def test_cancelled_production_tasks_are_rejected_before_bind_and_in_callbacks(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from backend.services.studio.models import Draft, Scene

    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    pid = "proj_prod_cancel_838"
    (tmp_path / "projects" / pid / "metadata").mkdir(parents=True)
    draft = Draft(id="d1", title="Clip", scenes=[Scene(id="s1", start=0, end=5)])
    store.change(
        pid,
        lambda data: data.update(
            drafts=[draft.model_dump()],
            analysis={"status": "running", "phase": "production", "run_id": "run_old", "instance": store.INSTANCE},
            generation={"status": "production", "attempt_id": "att_old", "requested_platforms": ["douyin"], "instance": store.INSTANCE},
            output_variants=[
                {
                    "id": "v_prep",
                    "draft_id": "d1",
                    "strategy_id": "douyin",
                    "status": "preparing",
                    "preparation_run_id": "prep_old",
                    "instance": store.INSTANCE,
                },
            ],
        ),
    )

    monkeypatch.setattr(jobs, "_mark_stopped_project_if_processing", lambda _p: None)
    monkeypatch.setattr(jobs, "mark_project", lambda *a, **k: None)
    jobs.cancel_project(pid)

    bind_calls: list[str] = []
    derive_calls: list[str] = []
    framing_calls: list[str] = []

    @contextmanager
    def spy_bind(p):
        bind_calls.append(p)
        yield

    monkeypatch.setattr(project_cancellation, "bind", spy_bind)
    monkeypatch.setattr(jobs, "source", lambda _p: tmp_path / "unused.mp4")
    monkeypatch.setattr(jobs, "_initial_derive", lambda *a, **k: (derive_calls.append("derive"), ([], [], [], None))[1])
    monkeypatch.setattr(jobs, "_apply_framing", lambda *a, **k: (framing_calls.append("frame"), (a[1], "crop"))[1])

    # 1. Queued _auto_generate and _produce_on_demand from before cancel must bail BEFORE bind()
    jobs._auto_generate(pid, {"content_type": "talk"}, _io_receipt=("analysis", "run_old", "production"))
    jobs._produce_on_demand(pid, "v_prep", _io_receipt=("preparation", "v_prep", "prep_old"))
    assert bind_calls == []
    assert derive_calls == []
    assert framing_calls == []

    # 2. Stale _produce_on_demand token must STILL be rejected even after a fresh retry starts
    store.change(
        pid,
        lambda data: data["output_variants"][0].update(
            status="preparing", preparation_run_id="prep_new", instance=store.INSTANCE
        ),
    )
    jobs._produce_on_demand(pid, "v_prep", _io_receipt=("preparation", "v_prep", "prep_old"))
    assert bind_calls == []
    assert framing_calls == []

    # 3. _still_this_run must reject a cancelled generation even when attempt_id/run_id match
    cancelled_state = store.read(pid)
    assert jobs._still_this_run(cancelled_state, "att_old", "run_old") is False

    # 4. A fresh _auto_generate retry with a new run_id & active state passes admission
    store.change(
        pid,
        lambda data: (
            data["analysis"].update(status="running", phase="production", run_id="run_new", error=None, error_code=None),
            data["generation"].update(status="production", attempt_id="att_new", error=None, error_code=None),
        ),
    )
    jobs._auto_generate(pid, {"content_type": "talk"}, _io_receipt=("analysis", "run_new", "production"))
    assert bind_calls == [pid]
    assert derive_calls == ["derive"]


def test_cancel_project_preserves_variant_whose_render_job_already_completed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    pid = "proj_cover_race_838"
    (tmp_path / "projects" / pid / "metadata").mkdir(parents=True)
    store.change(
        pid,
        lambda data: data.update(
            generation={"status": "rendering", "instance": store.INSTANCE},
            jobs=[
                {"job_id": "j_done_in_cover", "status": "completed", "cover_pending": True, "draft_id": "d1", "instance": store.INSTANCE},
                {"job_id": "j_still_running", "status": "running", "draft_id": "d2", "instance": store.INSTANCE},
            ],
            output_variants=[
                {"id": "v_cover_phase", "status": "running", "draft_id": "d1", "render_job_id": "j_done_in_cover"},
                {"id": "v_unfinished", "status": "running", "draft_id": "d2", "render_job_id": "j_still_running"},
            ],
        ),
    )

    monkeypatch.setattr(jobs, "_mark_stopped_project_if_processing", lambda _p: None)
    monkeypatch.setattr(jobs, "mark_project", lambda *a, **k: None)
    jobs.cancel_project(pid)

    after = store.read(pid)
    by_var = {v["id"]: v for v in after["output_variants"]}
    assert by_var["v_cover_phase"]["status"] == "completed"
    assert by_var["v_unfinished"]["status"] == "cancelled"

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

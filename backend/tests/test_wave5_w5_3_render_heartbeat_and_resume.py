"""Wave 5 (W5-3): ffmpeg progress-heartbeat timeout extension and production/render auto-resume."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import project_cancellation
from backend.services.studio import restart_recovery, store


def test_w5_3_wait_child_extends_timeout_while_progress_path_is_actively_growing(tmp_path: Path) -> None:
    out = tmp_path / "clip.mp4"
    script = (
        "import pathlib, time, sys\n"
        "p = pathlib.Path(sys.argv[1])\n"
        "for i in range(6):\n"
        "    with p.open('ab') as f:\n"
        "        f.write(b'x' * 1024)\n"
        "        f.flush()\n"
        "    time.sleep(0.15)\n"
    )
    with project_cancellation.bind("proj-w5-3-grow"):
        res = project_cancellation.run(
            [sys.executable, "-c", script, str(out)],
            capture_output=True,
            check=True,
            timeout=0.35,
            progress_path=out,
            stall_timeout=1.5,
        )
    assert res.returncode == 0
    assert out.stat().st_size >= 6 * 1024


def test_w5_3_wait_child_kills_truly_stalled_process_after_stall_timeout(tmp_path: Path) -> None:
    out = tmp_path / "stalled.mp4"
    out.write_bytes(b"initial")
    script = "import time; time.sleep(10)"
    with project_cancellation.bind("proj-w5-3-stall"):
        with pytest.raises(subprocess.TimeoutExpired):
            project_cancellation.run(
                [sys.executable, "-c", script],
                capture_output=True,
                timeout=0.25,
                progress_path=out,
                stall_timeout=0.35,
            )


def test_w5_3_auto_resume_requeues_interrupted_render_phase_with_saved_checkpoint_without_llm_readiness(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project_id = "proj-w5-3-resume"
    proj_dir = tmp_path / project_id
    (proj_dir / "metadata").mkdir(parents=True)
    (proj_dir / "raw").mkdir(parents=True)
    video = proj_dir / "raw" / "input.mp4"
    video.write_bytes(b"mp4")
    (proj_dir / "metadata" / "production_checkpoint.json").write_text('{"base_drafts": []}', encoding="utf-8")

    state = {
        "generation": {
            "auto_start": True,
            "error_code": store.RESTART_CODE,
            "restart_reason": "crash",
            "started_at": "2026-12-11T08:00:00Z",
        },
        "analysis": {"phase": "render", "status": "failed", "run_id": "run-1"},
        "drafts": [{"id": "d1", "scenes": [{"start": 0, "end": 10}]}],
    }

    class FakeDB:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def query(self, _model):
            return self

        def filter(self, _expr):
            return self

        def all(self):
            return [SimpleNamespace(id=project_id, processing_config={"smart_import": {"goal": "auto"}})]

    dispatched_calls: list[dict] = []
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path)
    monkeypatch.setattr(store, "directory", lambda _pid: proj_dir)
    monkeypatch.setattr(store, "read", lambda _pid: state)
    monkeypatch.setattr(store, "change", lambda _pid, fn: fn(state))

    from backend.services.studio import jobs, preflight, readiness
    monkeypatch.setattr(jobs, "source", lambda _pid: video)
    monkeypatch.setattr(jobs, "resumable_failed_variants", lambda _st: False)
    monkeypatch.setattr(
        readiness,
        "ensure_analysis_usable",
        lambda: (_ for _ in ()).throw(AssertionError("should not require LLM readiness when drafts checkpoint exists")),
    )
    monkeypatch.setattr(preflight, "check", lambda _inputs: None)
    monkeypatch.setattr(
        jobs,
        "inspect_project",
        lambda pid, prefs, **kw: dispatched_calls.append({"pid": pid, **kw}) or {"status": "queued"},
    )

    resumed = restart_recovery.auto_resume_interrupted_projects([project_id], session_factory=FakeDB)
    assert resumed == [project_id]
    assert len(dispatched_calls) == 1
    assert dispatched_calls[0]["retry"]["fresh"] is False

"""Unit tests for Wave 16 RunLogContext, concurrent run_heartbeat isolation, and fallback reasons."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
from types import SimpleNamespace

from backend.core.log_redaction import install_log_redaction
from backend.core.run_context import (
    RunContextFilter,
    bind_run_context,
    get_run_context,
    sanitize_context_id,
    start_thread_with_context,
    submit_with_context,
)
from backend.services.studio import run_heartbeat
from backend.services.studio.automotion import studio_bridge


def test_sanitize_context_id_rejects_secrets_paths_and_free_text():
    assert sanitize_context_id("proj_123-abc.1") == "proj_123-abc.1"
    assert sanitize_context_id("attempt-9f8e") == "attempt-9f8e"
    assert sanitize_context_id("") == ""
    assert sanitize_context_id(None) == ""
    assert sanitize_context_id(True) == ""
    assert sanitize_context_id("https://example.invalid/secret") == ""
    assert sanitize_context_id("/Users/alice/private.mp4") == ""
    assert sanitize_context_id("hello world spaces") == ""
    assert sanitize_context_id("a" * 65) == ""


def test_run_context_filter_prefixes_logs_and_nests_cleanly(caplog):
    install_log_redaction()
    logger = logging.getLogger("backend.tests.run_context_demo")
    caplog.set_level(logging.INFO, logger="backend.tests.run_context_demo")
    caplog.handler.addFilter(RunContextFilter())
    try:
        with bind_run_context(project_id="proj-1", job_id="job-2", attempt_id="att-3", stage="render"):
            logger.info("outer message")
            with bind_run_context(stage="automotion"):
                logger.info("inner message")
            assert get_run_context().stage == "render"
        assert get_run_context().is_empty()
    finally:
        caplog.handler.filters[:] = [f for f in caplog.handler.filters if not isinstance(f, RunContextFilter)]

    assert len(caplog.records) == 2
    assert "[project=proj-1 job=job-2 attempt=att-3 stage=render] outer message" in caplog.records[0].getMessage()
    assert caplog.records[0].project_id == "proj-1"
    assert caplog.records[0].attempt_id == "att-3"
    assert "[project=proj-1 job=job-2 attempt=att-3 stage=automotion] inner message" in caplog.records[1].getMessage()
    assert caplog.records[1].stage == "automotion"


def test_submit_and_thread_propagate_run_context():
    with bind_run_context(project_id="proj-x", job_id="job-y", stage="subtitle"):
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = submit_with_context(pool, get_run_context)
            worker_ctx = fut.result(timeout=5)
        assert worker_ctx.project_id == "proj-x"
        assert worker_ctx.job_id == "job-y"
        assert worker_ctx.stage == "subtitle"

        captured = []
        t = start_thread_with_context(lambda: captured.append(get_run_context()), name="ctx-test")
        t.join(timeout=5)
        assert len(captured) == 1
        assert captured[0].project_id == "proj-x"
        assert captured[0].stage == "subtitle"


def test_run_heartbeat_isolates_concurrent_projects(tmp_path: Path):
    # Ensure clean slate for test projects
    for pid in ("proj_a", "proj_b"):
        while run_heartbeat.current_stage(project_id=pid) != "idle":
            run_heartbeat.set_stage("idle", project_id=pid)

    try:
        run_heartbeat.set_stage("analyze", project_id="proj_a")
        run_heartbeat.set_stage("render", project_id="proj_b")

        assert run_heartbeat.current_stage(project_id="proj_a") == "analyze"
        assert run_heartbeat.current_stage(project_id="proj_b") == "render"
        assert run_heartbeat.current_stage() == "render"
        snap = run_heartbeat.active_project_stages()
        assert snap["proj_a"] == "analyze"
        assert snap["proj_b"] == "render"

        hb_path = run_heartbeat.write_once(root=tmp_path, instance="inst-iso")
        assert hb_path is not None and hb_path.is_file()
        assert '"project_stages"' in hb_path.read_text(encoding="ascii")

        # Finishing proj_b must NOT clear proj_a's active stage
        run_heartbeat.set_stage("idle", project_id="proj_b")
        assert run_heartbeat.current_stage(project_id="proj_b") == "idle"
        assert run_heartbeat.current_stage(project_id="proj_a") == "analyze"
        assert run_heartbeat.current_stage() == "analyze"

        # Same-project concurrent worker handoff (screening -> analyze on separate threads):
        # screening finishing must NOT pop production's analyze stage.
        import threading
        entered = threading.Event()
        release = threading.Event()

        def _worker():
            run_heartbeat.set_stage("analyze", project_id="proj_handoff")
            entered.set()
            release.wait(timeout=5)
            run_heartbeat.set_stage("idle", project_id="proj_handoff")

        run_heartbeat.set_stage("screening", project_id="proj_handoff")
        t = threading.Thread(target=_worker)
        t.start()
        assert entered.wait(timeout=5)
        run_heartbeat.set_stage("idle", project_id="proj_handoff")
        assert run_heartbeat.current_stage(project_id="proj_handoff") == "analyze"
        release.set()
        t.join(timeout=5)
        assert run_heartbeat.current_stage(project_id="proj_handoff") == "idle"
    finally:
        for pid in ("proj_a", "proj_b"):
            while run_heartbeat.current_stage(project_id=pid) != "idle":
                run_heartbeat.set_stage("idle", project_id=pid)


def test_automotion_fallback_reason_classification_and_logging(tmp_path: Path, monkeypatch, caplog):
    from backend.services import labs_settings

    assert studio_bridge.classify_automotion_fallback_reason(TimeoutError("timed out")) == "timeout"
    assert studio_bridge.classify_automotion_fallback_reason(RuntimeError("playwright missing")) == "runtime_missing"
    assert studio_bridge.classify_automotion_fallback_reason(RuntimeError("Stage 4 Viewer-First FFmpeg composition failed")) == "render_error"
    assert studio_bridge.classify_automotion_fallback_reason(ValueError("bad frame")) == "render_error"
    assert studio_bridge.classify_automotion_fallback_reason(approved=[], has_output=True) == "zero_approved_cues"
    assert studio_bridge.classify_automotion_fallback_reason(approved=[1], has_output=False) == "empty_output"

    monkeypatch.setattr(labs_settings, "is_automotion_enabled", lambda: True)
    video_path = tmp_path / "clean.mp4"
    video_path.write_bytes(b"clean-bytes")

    class _TimeoutEngine:
        def run_clip(self, **kwargs):
            raise TimeoutError("automotion render timed out")

    monkeypatch.setattr(studio_bridge, "AutoMotionV8Engine", _TimeoutEngine)
    caplog.set_level(logging.WARNING, logger="backend.services.studio.automotion.studio_bridge")
    _, meta = studio_bridge.apply_automotion_post_packaging(video_path, None, work_dir=tmp_path / "w")
    assert meta == {"automotion_enabled": True, "automotion_fallback": True}
    assert any("automotion_fallback_reason=timeout" in rec.getMessage() for rec in caplog.records)

"""Regression tests for Sprint 2 studio orchestration, boundary budget, lock scope, and provider init."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest


def test_boundary_refinement_caps_model_calls_respects_local_concurrency_and_degrades_on_step_budget(monkeypatch):
    """Boundary polish caps LLM calls to AUTO_RENDER_LIMIT, obeys local concurrency=1, and degrades on step timeout."""
    from backend.core.job_budget import JobDurationExceeded, bound_clip_job
    from backend.core.llm_concurrency import llm_slot, reset_state, set_user_limit
    from backend.services.studio import boundaries, jobs
    from backend.services.studio.models import Preferences

    # 1. Local concurrency=1 must serialize refine_clips workers (never >1 in flight).
    rows = [
        (0.0, 5.0, "第一句话。"),
        (5.0, 10.0, "第二句话。"),
        (10.0, 15.0, "第三句话。"),
        (15.0, 20.0, "第四句话。"),
        (20.0, 25.0, "第五句话。"),
        (25.0, 30.0, "第六句话。"),
    ]
    in_flight = 0
    peak_in_flight = 0
    guard = threading.Lock()
    reset_state()
    set_user_limit(1)

    def slow_call(_prompt, _payload):
        nonlocal in_flight, peak_in_flight
        with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
            with guard:
                in_flight += 1
                peak_in_flight = max(peak_in_flight, in_flight)
            time.sleep(0.04)
            with guard:
                in_flight -= 1
            return {"start_index": 0, "end_index": 1}

    monkeypatch.setattr(boundaries, "refine_with_model", lambda r, s, e, call, silences=None: (slow_call("", {}), (s, e))[1])
    clips_4 = [(0.0, 6.0), (8.0, 14.0), (16.0, 22.0), (24.0, 29.0)]
    boundaries.refine_clips(rows, clips_4, call=slow_call)
    assert peak_in_flight == 1
    reset_state()

    # 2. _drafts_from_content_clips caps LLM boundary polish to AUTO_RENDER_LIMIT while keeping all clips.
    called_counts = {"n": 0}
    monkeypatch.setattr("backend.services.publish_export._load_srt_entries", lambda _pid: [
        {"start_time": f"00:{i:02d}:00,000", "end_time": f"00:{i:02d}:50,000", "text": f"段落 {i}。"}
        for i in range(20)
    ])
    monkeypatch.setattr(jobs, "source", lambda _pid: SimpleNamespace(exists=lambda: False))
    monkeypatch.setattr(jobs.audio, "has_audio", lambda _src: False)
    monkeypatch.setattr(
        "backend.utils.llm_client.LLMClient",
        lambda: SimpleNamespace(llm_manager=SimpleNamespace(get_current_provider_info=lambda: {"available": True})),
    )

    def counting_refine(r, s, e, call, silences=None):
        called_counts["n"] += 1
        return (s, e)

    monkeypatch.setattr(boundaries, "refine_with_model", counting_refine)
    raw_clips = [
        {"id": f"c{i}", "generated_title": f"Clip {i}", "start_time_seconds": float(i * 60), "end_time_seconds": float(i * 60 + 45), "final_score": 0.9 - i * 0.01}
        for i in range(15)
    ]
    drafts = jobs._drafts_from_content_clips("p1", raw_clips, Preferences(goal="content"), source_duration=1200.0)
    assert len(drafts) == 15
    assert called_counts["n"] <= jobs.AUTO_RENDER_LIMIT

    # 3. Step timeout inside _complete_thought_bounds degrades to sentence bounds when parent job still has budget.
    def timeout_refine(*a, **k):
        raise JobDurationExceeded()

    monkeypatch.setattr(boundaries, "refine_clips", timeout_refine)
    with bound_clip_job(300.0):
        out = jobs._complete_thought_bounds("p1", [(0.0, 45.0), (60.0, 105.0)])
    assert len(out) == 2


def test_render_progress_write_failure_does_not_abort_completed_render(monkeypatch, tmp_path):
    """Transient store lock/IO failure during percent-only progress updates must not fail a healthy render."""
    from backend.core.file_lock import LockTimeout
    from backend.services.studio import jobs, store
    from backend.services.studio.models import Draft

    state = {
        "jobs": [{"job_id": "j1", "status": "queued", "percent": 0}],
        "generation": {},
    }

    def fake_change(_pid, mutate):
        before = dict(state["jobs"][0])
        mutate(state)
        after = state["jobs"][0]
        # Fail ONLY percent-only progress writes (status unchanged as 'running' and percent > 5)
        if before.get("status") == "running" and after.get("status") == "running" and after.get("percent", 0) > 5 and after.get("percent", 0) < 100:
            state["jobs"][0] = before
            raise LockTimeout("busy during progress")

    monkeypatch.setattr(store, "change", fake_change)
    monkeypatch.setattr(store, "read", lambda _pid: state)
    monkeypatch.setattr(store, "mark_render_finished", lambda *a, **k: None)
    monkeypatch.setattr(store, "mark_worker_error_reported", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "source", lambda _pid: tmp_path / "src.mp4")
    monkeypatch.setattr(jobs, "_design_covers", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "_sync_variant_status", lambda *a, **k: None)

    def fake_render_draft(_pid, _src, _draft, _jid, on_progress, **_kw):
        on_progress(40)
        on_progress(75)
        return {"video_path": str(tmp_path / "out.mp4")}

    monkeypatch.setattr(jobs, "render_draft", fake_render_draft)
    from backend.services.studio.models import Draft, Scene
    draft = Draft(id="d1", title="Test", scenes=[Scene(id="s1", label="S", start=0.0, end=10.0)])
    jobs._render("p1", draft, "j1")
    assert state["jobs"][0]["status"] == "completed"
    assert state["jobs"][0]["percent"] == 100


def test_confirm_project_runs_production_route_check_outside_store_lock(monkeypatch):
    """confirm_project must not hold store.lock while running _check_production_route (ffprobe/preflight)."""
    from backend.services.studio import jobs, readiness, store

    state = {
        "plan": {
            "id": "plan-1",
            "recommended_analysis": "subtitle",
            "preferences": {"goal": "content", "duration": 60},
            "aspect": "original",
        },
        "analysis": {"status": "awaiting_confirmation"},
    }
    lock_free_during_check = {"ok": False}

    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)
    monkeypatch.setattr(store, "recover", lambda _pid: state)
    monkeypatch.setattr(jobs, "_dispatch_confirmed_plan", lambda _pid, st, _prev: st)

    def fake_check(_pid, _route, _goals):
        # Try acquiring store.lock from a second thread with short timeout:
        # if confirm_project holds store.lock, this thread will fail to acquire it.
        acquired = {"yes": False}

        def probe():
            if store.lock.acquire(blocking=False):
                acquired["yes"] = True
                store.lock.release()

        t = threading.Thread(target=probe)
        t.start()
        t.join(timeout=2.0)
        lock_free_during_check["ok"] = acquired["yes"]

    monkeypatch.setattr(jobs, "_check_production_route", fake_check)

    body = SimpleNamespace(
        plan_id="plan-1",
        goals=["content"],
        analysis_mode="subtitle",
        aspect="original",
        model_fields_set={"aspect"},
        model_dump=lambda **k: {"aspect": "original"},
    )
    jobs.confirm_project("p1", body)
    assert lock_free_during_check["ok"] is True


def test_llm_manager_distinguishes_provider_init_error_from_missing_api_key(monkeypatch, tmp_path):
    """When create_provider fails with TypeError despite a key, LLMManager exposes init_error_type instead of missing key."""
    from backend.core.llm_manager import LLMManager
    from backend.core.llm_providers import LLMProviderFactory

    settings_file = tmp_path / "settings.json"
    settings_file.write_text('{"llm_provider": "openai", "openai_api_key": "sk-valid", "model_name": "gpt-4o"}', encoding="utf-8")
    monkeypatch.setattr("backend.services.ai_model_settings.load", lambda: None)
    monkeypatch.setattr(
        LLMProviderFactory,
        "create_provider",
        classmethod(lambda cls, *a, **k: (_ for _ in ()).throw(TypeError("unexpected init arg"))),
    )

    mgr = LLMManager(settings_file=settings_file)
    info = mgr.get_current_provider_info()
    assert info["available"] is False
    assert info.get("init_error_type") == "TypeError"

    with pytest.raises(RuntimeError, match="初始化失败"):
        mgr.call("hello")


def test_unknown_validation_error_does_not_hard_block_generation(monkeypatch):
    """An unclassified ('unknown') probe failure must warn without blocking generation; confirmed failures still block."""
    from backend.services import ai_model_settings as ai
    from backend.services.studio import readiness

    unknown_conn = ai.Connection(
        id="c1",
        name="Relay",
        provider="compatible",
        base_url="https://relay.example.com/v1",
        api_key="sk-test",
        validation_status="failed",
        validation_error_type="unknown",
    )
    assert ai.failure_scope(unknown_conn, "analysis", "gpt-4o") is None
    assert ai.endpoint_provider_ready(unknown_conn) is True

    settings = ai.ModelSettings(
        connections=[unknown_conn],
        analysis=ai.Assignment(connection_id="c1", model="gpt-4o"),
        analysis_mode="subtitle",
        allow_visual_screening=False,
    )
    monkeypatch.setattr(ai, "load", lambda: settings)
    monkeypatch.setattr(ai, "for_editing", lambda: settings)
    monkeypatch.setattr("backend.core.quota_precheck.check_for_analysis_settings", lambda: ("ok", {}))
    assert readiness.report()["checks"]["analysis"]["ok"] is True
    readiness.ensure_analysis_usable()  # must not raise

    # Confirmed invalid_key MUST still block.
    bad_key_conn = unknown_conn.model_copy(update={"validation_error_type": "invalid_key"})
    assert ai.failure_scope(bad_key_conn, "analysis", "gpt-4o") == "validation_failed"

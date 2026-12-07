"""Regression tests for v1.7.0 RC failover, budget rescue, retry, download, and error-code fixes.

Covers:
1. Cross-provider failover reachable after primary 429/503 retries while staying within CHUNK_CALL_CAP.
2. Cross-provider backup responses run response_validator (no KeyError in text_json; garbage rejected).
3. Budget rescue on subtitle route preserves JobDurationExceeded across run_content and rescues in _auto_generate.
4. production_checkpoint.build_budget_rescue_drafts delegates to backend.pipeline.local_fallback_slicer.slice_locally.
5. Manual confirmation _produce_selected rescues drafts when JobDurationExceeded fires with 0 drafts.
6. Gemini 3.x 404 fallback prioritizes live 3.x Flash tiers ahead of retired gemini-2.5-flash.
7. result_retry.classify_for_retry recognizes ModelResponseInvalid via .error_code.
8. jobs.download omits hardcoded retries=2 so download_recovery default retries=8 applies.
9. Out-of-catalog error codes map to valid STUDIO_ERROR_CODES with user-side insufficient_quota attribution.
10. installed_video_acceptance loopback probe replies with JSON '{"ok":true}'.
"""
from __future__ import annotations

import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import (
    job_budget,
    llm_degrade,
    llm_manager,
    llm_providers,
    provider_failover,
    result_retry,
    sentry_setup,
)
from backend.core.failure_attribution import ModelResponseInvalid
from backend.pipeline import local_fallback_slicer
from backend.pipeline.failures import PipelineFailure
from backend.services import ai_model_settings as ai
from backend.services import simple_pipeline_adapter
from backend.services.studio import intelligence, jobs, production_checkpoint, store


class _HttpError(RuntimeError):
    def __init__(self, status_code: int, body: dict):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.body = body


def _make_manager(primary_provider) -> llm_manager.LLMManager:
    mgr = llm_manager.LLMManager.__new__(llm_manager.LLMManager)
    mgr.settings = {
        "connection_id": "c-primary",
        "llm_provider": "openai",
        "llm_provider_preset": "openai",
        "model_name": "gpt-4o",
        "model_source": "user",
    }
    mgr.current_provider = primary_provider
    mgr._route_lock = llm_manager.threading.RLock()
    mgr._snapshot_call_route = lambda: llm_manager._CallRoute(
        provider=mgr.current_provider,
        settings=dict(mgr.settings),
        info={"provider": "openai", "model": "gpt-4o", "available": True},
    )
    mgr.get_current_provider_info = lambda: {
        "available": True,
        "provider": "openai",
        "model": "gpt-4o",
    }
    return mgr


def _configure_two_connections(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    doc = ai.ModelSettings(
        connections=[
            ai.Connection(
                id="c-primary",
                name="OpenAI",
                provider="openai",
                api_key="sk-primary",
                validation_status="ok",
            ),
            ai.Connection(
                id="c-backup",
                name="DeepSeek",
                provider="deepseek",
                api_key="sk-backup",
                validation_status="ok",
            ),
        ],
        analysis=ai.Assignment(connection_id="c-primary", model="gpt-4o", model_source="user"),
    )
    monkeypatch.setattr(ai, "load", lambda: doc)
    monkeypatch.setattr("backend.core.llm_emit._submit_event", lambda *a, **k: None)


@pytest.mark.parametrize(
    "status,body",
    [
        (503, {"error": {"message": "service unavailable"}}),
        (429, {"error": {"code": "rate_limit_exceeded", "message": "too many requests"}}),
        (402, {"error": {"code": "insufficient_quota", "message": "balance exhausted"}}),
    ],
)
def test_cross_provider_failover_reached_for_429_503_and_402_within_cap(monkeypatch, tmp_path, status, body):
    _configure_two_connections(monkeypatch, tmp_path)
    primary_calls: list[int] = []
    backup_calls: list[int] = []

    class _FailingPrimary:
        model_name = "gpt-4o"

        def call(self, prompt, input_data=None, **kwargs):
            primary_calls.append(1)
            raise _HttpError(status, body)

    class _HealthyBackup:
        def call(self, prompt, input_data=None, **kwargs):
            backup_calls.append(1)
            return SimpleNamespace(content='{"clips": []}')

    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _cand: _HealthyBackup())
    mgr = _make_manager(_FailingPrimary())
    out = mgr.call_with_retry("pick clips")
    assert out == '{"clips": []}'
    assert len(backup_calls) == 1
    max_calls = llm_degrade.CHUNK_CALL_CAP // llm_degrade.http_attempts_per_call()
    assert len(primary_calls) + len(backup_calls) <= max_calls


def test_cross_provider_backup_runs_response_validator_and_rejects_garbage(monkeypatch, tmp_path):
    _configure_two_connections(monkeypatch, tmp_path)

    class _QuotaPrimary:
        model_name = "gpt-4o"

        def call(self, prompt, input_data=None, **kwargs):
            raise _HttpError(402, {"error": {"code": "insufficient_quota", "message": "out of credit"}})

    # 1. Valid JSON from backup populates text_json parsed_box without KeyError.
    class _ValidJsonBackup:
        def call(self, prompt, input_data=None, **kwargs):
            return SimpleNamespace(content='{"clips": [{"start": 0, "end": 12, "title": "亮点一"}]}')

    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _cand: _ValidJsonBackup())
    mgr = _make_manager(_QuotaPrimary())
    monkeypatch.setattr("backend.utils.llm_client.get_llm_manager", lambda: mgr)
    parsed = intelligence.text_json("pick clips", {"rows": "demo"})
    assert parsed == {"clips": [{"start": 0, "end": 12, "title": "亮点一"}]}

    # 2. Non-JSON refusal text from backup must fail validation and not be returned as success.
    seen: list[str] = []
    emitted: list[tuple[str, str]] = []
    monkeypatch.setattr(
        provider_failover,
        "emit_provider_failover",
        lambda src, dst, **_k: emitted.append((src, dst)),
    )

    class _RefusalBackup:
        def call(self, prompt, input_data=None, **kwargs):
            return SimpleNamespace(content="Sorry, I cannot help.")

    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _cand: _RefusalBackup())
    mgr2 = _make_manager(_QuotaPrimary())

    def _validator(raw: str):
        seen.append(raw)
        if not str(raw).strip().startswith("{"):
            raise ModelResponseInvalid("not json")

    with pytest.raises(Exception) as exc_info:
        mgr2.call_with_retry("pick clips", response_validator=_validator)
    assert getattr(exc_info.value, "status_code", None) == 402
    assert seen == ["Sorry, I cannot help."]
    assert emitted == []


def test_run_content_reconstructs_job_duration_exceeded_and_auto_generate_rescues(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    pid = "proj-rc-budget-sub"
    root = store.directory(pid)
    (root / "raw").mkdir(parents=True, exist_ok=True)
    (root / "metadata").mkdir(parents=True, exist_ok=True)
    video = root / "raw" / "input.mp4"
    video.write_bytes(b"x" * 512)
    (root / "raw" / "input.srt").write_text(
        "1\n00:00:01,000 --> 00:00:18,000\n核心观点一，这是最关键的转折。\n\n"
        "2\n00:00:20,000 --> 00:00:42,000\n核心观点二，总结为什么会成功。\n",
        encoding="utf-8",
    )

    # 1. run_content preserves JobDurationExceeded across Celery apply().get() dict boundary.
    outcome = {
        "success": False,
        "project_id": pid,
        "task_id": "t1",
        "error": "本次制作超过了时间上限",
        "result": {"status": "failed", "stage": "ANALYZE", "error_code": "job_budget"},
    }
    fake_task = SimpleNamespace(apply=lambda kwargs=None, throw=True: SimpleNamespace(get=lambda: outcome))
    monkeypatch.setattr("backend.tasks.processing.process_video_pipeline", fake_task)
    monkeypatch.setattr(store, "read", lambda _pid: {})
    with pytest.raises(job_budget.JobDurationExceeded):
        jobs.run_content(pid, video)

    # 2. _auto_generate rescues even when _initial_derive raises ContentPipelineFailure(code='job_budget').
    monkeypatch.undo()
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(local_fallback_slicer, "_probe_audio_rms_timeline", lambda _v: [])
    store.write(
        pid,
        {
            "drafts": [],
            "events": [],
            "jobs": [],
            "output_variants": [],
            "generation": {
                "status": "production",
                "auto_start": True,
                "requested_platforms": ["douyin"],
            },
            "analysis": {
                "status": "running",
                "phase": "production",
                "run_id": "run-rc",
                "instance": store.INSTANCE,
            },
        },
    )
    dispatched: list[str] = []
    monkeypatch.setattr(jobs, "source", lambda _pid: video)
    monkeypatch.setattr(
        jobs,
        "_initial_derive",
        lambda *a, **k: (_ for _ in ()).throw(
            jobs.ContentPipelineFailure("ANALYZE", "timeout", code="job_budget")
        ),
    )
    monkeypatch.setattr(jobs, "_dispatch_pending_variants", lambda p: dispatched.append(p))
    monkeypatch.setattr(jobs, "mark_project", lambda *a, **k: None)

    plan = {"content_type": "talk", "recommended_analysis": "subtitle", "preferences": {"goal": "content"}}
    jobs._auto_generate(pid, plan)
    saved = store.read(pid)
    assert saved["generation"].get("budget_rescued") is True
    assert saved["generation"].get("budget_rescue_source") == "local_fallback"
    assert len(saved["drafts"]) >= 1
    assert dispatched == [pid]


def test_production_checkpoint_calls_real_local_fallback_slicer(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    pid = "proj-rc-slicer"
    raw = store.directory(pid) / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    video = raw / "input.mp4"
    video.write_bytes(b"v" * 512)
    (raw / "input.srt").write_text(
        "1\n00:00:00,000 --> 00:00:15,000\n其实最核心的秘密在这里。\n\n"
        "2\n00:00:16,000 --> 00:00:35,000\n为什么一定要先做这一步？\n",
        encoding="utf-8",
    )

    called: list[int] = []
    real_slice = local_fallback_slicer.slice_locally

    def _spy(rows, **kwargs):
        called.append(len(rows))
        return real_slice(rows, **kwargs)

    monkeypatch.setattr(local_fallback_slicer, "slice_locally", _spy)
    monkeypatch.setattr(local_fallback_slicer, "_probe_audio_rms_timeline", lambda _v: [])
    drafts, events, coverage, rescue_src = production_checkpoint.build_budget_rescue_drafts(pid, video, None)
    assert called == [2]
    assert rescue_src == "local_fallback"
    assert events == [] and coverage is None
    assert len(drafts) >= 1
    assert drafts[0]["fallback_origin"] == "local_quick_cut"
    assert drafts[0]["scenes"][0]["end"] > drafts[0]["scenes"][0]["start"]


def test_produce_selected_rescues_drafts_on_job_budget(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(local_fallback_slicer, "_probe_audio_rms_timeline", lambda _v: [])
    pid = "proj-rc-manual-rescue"
    raw = store.directory(pid) / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    video = raw / "input.mp4"
    video.write_bytes(b"v" * 512)
    (raw / "input.srt").write_text(
        "1\n00:00:01,000 --> 00:00:22,000\n第一段完整口播内容。\n\n"
        "2\n00:00:24,000 --> 00:00:46,000\n第二段关键总结。\n",
        encoding="utf-8",
    )
    store.write(
        pid,
        {
            "drafts": [],
            "events": [],
            "jobs": [],
            "output_variants": [],
            "analysis": {"status": "running", "phase": "production", "run_id": "run-manual", "instance": store.INSTANCE},
        },
    )
    monkeypatch.setattr(jobs, "source", lambda _pid: video)
    monkeypatch.setattr(jobs, "run_content", lambda *a, **k: (_ for _ in ()).throw(job_budget.JobDurationExceeded()))
    marked: list[str] = []
    monkeypatch.setattr(jobs, "mark_project", lambda _pid, status, **_k: marked.append(status))

    plan = {
        "confirmed_analysis": "subtitle",
        "selected_goals": ["content", "promo"],
        "confirmed_preferences": {"goal": "content", "language": "en", "aspect": "landscape"},
        "overrides": {"source_window": {"start": 10.0, "end": 30.0}},
    }
    jobs._produce_selected(pid, plan)
    saved = store.read(pid)
    assert len(saved["drafts"]) >= 1
    assert saved["drafts"][0]["language"] == "en"
    assert saved["drafts"][0]["aspect"] == "landscape"
    assert saved["drafts"][0]["layout"] == "fit"
    for sc in saved["drafts"][0]["scenes"]:
        assert 10.0 <= sc["start"] < sc["end"] <= 30.0
    assert saved["analysis"]["outcome"] == "partial"
    assert saved["analysis"]["succeeded_goals"] == ["content"]
    assert saved["analysis"]["failed_goals"] == ["promo"]
    assert saved["analysis"].get("budget_rescued") is True


def test_gemini_3x_404_skips_retired_25_flash():
    cands = llm_providers.gemini_fallback_candidates("gemini-3-flash-preview", 404)
    assert cands == ("gemini-3.5-flash-lite", "gemini-3.8-flash")
    assert "gemini-2.5-flash" not in cands


def test_result_retry_recognizes_model_response_invalid_error_code():
    err = ModelResponseInvalid("bad json")
    kind, retryable = result_retry.classify_for_retry(err)
    assert kind == "invalid_response"
    assert retryable is True
    assert result_retry.is_retryable_result(err) is True


def test_download_does_not_override_recovery_default_retries(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    pid = "proj-rc-dl"
    (store.directory(pid) / "raw").mkdir(parents=True, exist_ok=True)
    captured_opts: dict = {}

    def _fake_download_with_recovery(url, opts):
        captured_opts.update(opts)
        raise RuntimeError("stop-after-capture")

    monkeypatch.setattr("backend.utils.download_recovery.download_with_recovery", _fake_download_with_recovery)
    monkeypatch.setattr("backend.core.desktop_env_guard.check_heavy_job_disk_space", lambda *_a, **_k: None)
    monkeypatch.setattr("backend.utils.ffmpeg_utils.get_ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr("backend.utils.ffmpeg_utils.ytdlp_js_runtimes", lambda: {})
    with pytest.raises(RuntimeError, match="stop-after-capture"):
        jobs.download(pid, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", None)
    assert "retries" not in captured_opts


def test_catalog_error_codes_and_siwc_quota_attribution():
    # 1. simple_pipeline_adapter emits valid catalog codes (no stale out-of-catalog codes).
    adapter_src = inspect.getsource(simple_pipeline_adapter)
    assert "source_window_cut_failed" not in adapter_src
    assert "asr_not_ready" not in adapter_src

    # 2. VisionRequestError('vision_unsupported') maps to 'validation' (in catalog).
    vis_err = intelligence.VisionRequestError("vision_unsupported", "no image support", http_status=400)
    assert sentry_setup.studio_error_code(vis_err) == "validation"
    assert "validation" in sentry_setup.STUDIO_ERROR_CODES

    # 3. Quota exhaustion maps to provider_error + upstream_error_type='insufficient_quota'.
    quota_err = intelligence.VisionRequestError(
        "provider_error",
        "quota exhausted",
        http_status=402,
        upstream_error_type="insufficient_quota",
    )
    assert sentry_setup.studio_error_code(quota_err) == "provider_error"
    ctx = sentry_setup.studio_failure_context(quota_err, "production")
    assert ctx.get("upstream_error_type") == "insufficient_quota"

    legacy_quota_err = intelligence.VisionRequestError("insufficient_quota", "quota exhausted", http_status=402)
    assert sentry_setup.studio_error_code(legacy_quota_err) == "provider_error"
    legacy_ctx = sentry_setup.studio_failure_context(legacy_quota_err, "production")
    assert legacy_ctx.get("upstream_error_type") == "insufficient_quota"

    # 4. Subtitle setup & frame extract codes stay in catalog.
    assert sentry_setup.studio_error_code(PipelineFailure("SUBTITLE", "x", code="subtitle_setup")) == "subtitle_setup"
    assert sentry_setup.studio_error_code(PipelineFailure("SUBTITLE", "x", code="frame_extract_failed")) == "frame_extract_failed"

    # 5. Visual-to-subtitle fallback never masks SIWC insufficient_quota.
    assert jobs._can_fallback_visual_to_subtitle(quota_err, Path("/tmp/none.mp4"), {}) is False


def test_installed_video_acceptance_probe_returns_json():
    script_text = Path("scripts/installed_video_acceptance.py").read_text(encoding="utf-8")
    assert 'stage, content = \'connection\', \'{"ok":true}\'' in script_text

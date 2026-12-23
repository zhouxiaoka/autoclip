"""Regression tests for SR-99% PR 1:
1. model_not_found recovery on openai, gemini, seed official presets (with #1269 same-host guard)
2. service_restarted 1x auto-resume seq=1 terminal deferral + unresumed flush + render watchdog keepalive
3. planning.py auto-mode fast-track for text-only providers (Native SR boost)
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import model_recovery
from backend.core.llm_manager_parts import invocation
from backend.core.llm_providers import LLMResponse
from backend.services.studio import attempts, planning, run_heartbeat
from backend.services.studio.models import ImportOptions


class _ModelNotFoundError(RuntimeError):
    def __init__(self, model_id: str):
        super().__init__(f"Error code: 404 - model_not_found: The model `{model_id}` does not exist")
        self.status_code = 404
        self.body = {"error": {"code": "model_not_found", "message": f"The model `{model_id}` does not exist"}}


def _model_not_found_err(model_id: str) -> _ModelNotFoundError:
    return _ModelNotFoundError(model_id)


def _fake_manager(catalog: str, base_url: str, invoke_fn):
    class FakeMgr:
        def _analysis_endpoint(self, _route):
            return catalog, base_url, "sk-test-key"

        def _invoke_text(self, route, prompt, input_data, model, kwargs):
            return invoke_fn(model)

    route = SimpleNamespace(
        provider=SimpleNamespace(kwargs={}),
        info={"provider": catalog, "model": ""},
        settings={"model_source": "preset"},
    )
    return FakeMgr(), route


@pytest.mark.parametrize(
    ("catalog", "base_url", "failed_model", "expected_alt"),
    [
        ("openai", "https://api.openai.com/v1", "gpt-5-mini", "gpt-6-luna"),
        ("seed", "https://ark.cn-beijing.volces.com/api/v3", "deepseek-v4-1-flash-260910", "doubao-seed-2-1-lite-260915"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini-3.8-flash", "gemini-3.5-flash-lite"),
    ],
)
def test_retry_missing_text_model_recovers_official_presets_when_models_list_unavailable(
    monkeypatch, catalog, base_url, failed_model, expected_alt
):
    model_recovery.clear_remembered_models()
    monkeypatch.setattr(model_recovery, "resolve_available_analysis_model", lambda **_kw: None)

    called_models: list[str] = []

    def fake_invoke(model: str):
        called_models.append(model)
        if model == expected_alt:
            return LLMResponse(content='{"ok":true}', model=model, usage={}), model
        raise _model_not_found_err(model)

    mgr, route = _fake_manager(catalog, base_url, fake_invoke)
    resp, chosen = invocation.retry_missing_text_model(
        mgr,
        _model_not_found_err(failed_model),
        route,
        "prompt",
        None,
        {},
        asked=failed_model,
        sent=failed_model,
    )
    assert chosen == expected_alt
    assert resp.content == '{"ok":true}'
    assert called_models == [expected_alt]


def test_retry_missing_text_model_enforces_same_host_guard_for_third_party_proxy(monkeypatch):
    model_recovery.clear_remembered_models()
    monkeypatch.setattr(model_recovery, "resolve_available_analysis_model", lambda **_kw: None)

    called_models: list[str] = []
    mgr, route = _fake_manager(
        "openai",
        "https://untrusted-proxy.example.com/v1",
        lambda m: (called_models.append(m), LLMResponse(content="x", model=m, usage={}))[1],
    )
    with pytest.raises(_ModelNotFoundError):
        invocation.retry_missing_text_model(
            mgr,
            _model_not_found_err("gpt-5-mini"),
            route,
            "prompt",
            None,
            {},
            asked="gpt-5-mini",
            sent="gpt-5-mini",
        )
    assert called_models == [], "Third-party proxy host must NEVER receive official OpenAI preset hints"


def test_service_restarted_seq1_terminal_deferred_only_when_auto_resume_eligible_and_flushed_if_unresumed(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_DISABLE_AUTO_RESUME", raising=False)

    base_prev = {
        "attempts": [{"attempt_id": "att-1", "flow_id": "flow-1", "kind": "generation", "state": "open"}],
    }

    # 1. Eligible seq=1 crash with defer flag -> suppressed from immediate terminal emission
    data_eligible = {
        "_defer_auto_resume_terminal": True,
        "generation": {"auto_start": True, "restart_reason": "crash", "crash_exit": "unknown"},
        "attempts": [{
            "attempt_id": "att-1",
            "flow_id": "flow-1",
            "kind": "generation",
            "state": "failed",
            "error_code": "service_restarted",
            "failure_stage": "production",
        }],
    }
    events = attempts.note_settled_terminals(data_eligible, base_prev)
    assert events == []
    assert "_defer_auto_resume_terminal" not in data_eligible
    assert data_eligible["attempts"][0].get("auto_resume_deferred") is True

    # Flushing an unresumed project emits the deferred event once and clears the flag
    flushed = attempts.flush_deferred_auto_resume_terminals(data_eligible)
    assert len(flushed) == 1
    assert flushed[0]["event"] == "studio_generation_finished"
    assert flushed[0]["properties"]["outcome"] == "error"
    assert flushed[0]["properties"]["error_code"] == "service_restarted"
    assert attempts.flush_deferred_auto_resume_terminals(data_eligible) == []

    # 2. watchdog_timeout, user_quit, or exhausted auto_resume.count >= 1 MUST emit immediately
    for gen_extra, ar_extra in [
        ({"auto_start": True, "restart_reason": "user_quit", "crash_exit": "unknown"}, {}),
        ({"auto_start": True, "restart_reason": "crash", "crash_exit": "watchdog_timeout"}, {}),
        ({"auto_start": True, "restart_reason": "crash", "crash_exit": "unknown"}, {"flow_id": "flow-1", "count": 1}),
    ]:
        data_immediate = {
            "_defer_auto_resume_terminal": True,
            "generation": gen_extra,
            "auto_resume": ar_extra,
            "attempts": [{
                "attempt_id": "att-1",
                "flow_id": "flow-1",
                "kind": "generation",
                "state": "failed",
                "error_code": "service_restarted",
                "failure_stage": "production",
            }],
        }
        emitted = attempts.note_settled_terminals(data_immediate, base_prev)
        assert len(emitted) == 1
        assert emitted[0]["properties"]["error_code"] == "service_restarted"


def test_render_watchdog_heartbeat_cadence_and_rust_bounds():
    assert run_heartbeat._INTERVAL_ACTIVE == 10.0
    health_rs = (Path(__file__).resolve().parents[2] / "src-tauri" / "src" / "backend_manager" / "health.rs").read_text(encoding="utf-8")
    assert "pub(crate) const MAX_ACTIVE_RENDER_HEALTH_FAILURES: u8 = 36;" in health_rs
    assert "pub(crate) const ACTIVE_HEARTBEAT_FRESHNESS: Duration = Duration::from_secs(90);" in health_rs


def test_planning_auto_mode_fasttracks_text_only_providers_without_vision_degrade(tmp_path, monkeypatch):
    # Provider classification checks
    for prov in ("lmstudio", "groq", "nvidia", "apimart", "deepseek"):
        assert planning.is_auto_text_fasttrack_provider({"provider": prov, "model": "any-model"}) is True
    assert planning.is_auto_text_fasttrack_provider({"provider": "ollama", "model": "qwen2.5:7b"}) is True
    assert planning.is_auto_text_fasttrack_provider({"provider": "ollama", "model": "qwen2.5vl:7b"}) is False
    assert planning.is_auto_text_fasttrack_provider({"provider": "gemini", "model": "gemini-3.8-flash"}) is False
    assert planning.is_auto_text_fasttrack_provider({"provider": "openai", "model": "gpt-4o-mini"}) is False

    # End-to-end recommend() skips vision_call and sets no degrade_reason on lmstudio in auto mode
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"fake-video")
    (tmp_path / "input.srt").write_text(
        "1\n00:00:00,000 --> 00:00:04,000\nHello world\n\n"
        "2\n00:00:04,000 --> 00:00:08,000\nSecond line\n\n"
        "3\n00:00:08,000 --> 00:00:12,000\nThird line\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(planning.intelligence, "_probe", lambda _v: {"duration": 60.0, "width": 1920, "height": 1080, "audio": True})
    monkeypatch.setattr(planning, "source_duration", lambda _v, _i=None: 60.0)
    monkeypatch.setattr(planning.intelligence, "ready", lambda: True)
    monkeypatch.setattr(
        planning.analysis_preferences,
        "load",
        lambda: SimpleNamespace(
            analysis_mode="auto",
            allow_visual_screening=True,
            model_dump=lambda: {"analysis_mode": "auto", "allow_visual_screening": True},
        ),
    )
    monkeypatch.setattr(planning, "_subtitle_blockers", lambda *_a, **_kw: (False, False))
    monkeypatch.setattr(planning, "_require_local_transcription", lambda *_a, **_kw: None)

    from backend.services.studio import vision_settings
    monkeypatch.setattr(vision_settings, "effective", lambda: {"provider": "lmstudio", "model": "qwen2.5-7b-instruct"})

    vision_called = []
    monkeypatch.setattr(
        planning.intelligence,
        "vision_call",
        lambda *_a, **_kw: (vision_called.append(True), {})[1],
    )

    rec = planning.recommend(video, ImportOptions(goal="auto", auto_start=True))
    assert vision_called == [], "auto mode must skip speculative 30s vision_call for text-only providers"
    assert rec["mode"] == "local"
    assert rec["recommended_analysis"] == "subtitle"
    assert "degrade_reason" not in rec

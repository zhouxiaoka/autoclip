"""Regression tests for v1.7.3 99% Wave 3 (T+6h findings: B7 capabilities 500 & transcription_provider telemetry)."""
from __future__ import annotations

from backend.api.v1.studio_routes import intake
from backend.core.failure_codes import UserFacingError
from backend.services import ai_model_settings
from backend.services.studio import attempts, intelligence


def test_capabilities_degrades_cleanly_on_invalid_runtime_bindings(monkeypatch) -> None:
    """Sentry PYTHON-FASTAPI-B7: /api/v1/studio/capabilities must never 500 when ensure_runtime_bindings raises ValueError."""
    def _boom():
        raise ValueError("已保存的模型配置需要修复")

    monkeypatch.setattr(intelligence, "ready", _boom)
    monkeypatch.setattr(intelligence, "visual_config", _boom)

    body = intake.capabilities()
    assert body["visual_analysis"] is False
    assert body["visual_model"] == ""
    assert "source" in body["languages"]
    assert isinstance(body["output_languages"], list) and len(body["output_languages"]) > 0

    def _uf_boom():
        raise UserFacingError("bad config")

    monkeypatch.setattr(intelligence, "ready", _uf_boom)
    body2 = intake.capabilities()
    assert body2["visual_analysis"] is False
    assert body2["visual_model"] == ""


def test_studio_generation_finished_populates_closed_set_transcription_provider(monkeypatch) -> None:
    settings = ai_model_settings.ModelSettings(
        connections=[ai_model_settings.Connection(id="c1", provider="openai", name="OpenAI", api_key="sk-test")],
        transcription=ai_model_settings.Transcription(provider="cloud", connection_id="c1", model="whisper-1"),
    )
    monkeypatch.setattr(ai_model_settings, "load", lambda: settings)

    # 1. Normal subtitle route inherits active configured transcription provider ('cloud')
    receipt_cloud = {
        "attempt_id": "att-1",
        "flow_id": "flow-1",
        "kind": "generation",
        "state": "completed",
        "trigger": "initial",
        "summary": {"route": "subtitle", "duration_ms": 12000},
    }
    ev_cloud = attempts._terminal_event(receipt_cloud)
    assert ev_cloud["event"] == "studio_generation_finished"
    assert ev_cloud["properties"]["transcription_provider"] == "cloud"

    # 2. Visual-only route records 'skip'
    receipt_visual = {
        "attempt_id": "att-2",
        "flow_id": "flow-2",
        "kind": "generation",
        "state": "completed",
        "trigger": "initial",
        "summary": {"route": "visual", "duration_ms": 8000},
    }
    ev_visual = attempts._terminal_event(receipt_visual)
    assert ev_visual["properties"]["transcription_provider"] == "skip"

    # 3. Explicit summary value ('platform_subtitle') is preserved
    receipt_plat = {
        "attempt_id": "att-3",
        "flow_id": "flow-3",
        "kind": "generation",
        "state": "completed",
        "trigger": "initial",
        "summary": {"route": "subtitle", "transcription_provider": "platform_subtitle"},
    }
    ev_plat = attempts._terminal_event(receipt_plat)
    assert ev_plat["properties"]["transcription_provider"] == "platform_subtitle"

"""Unit tests for backend.core.model_router (PR 2: 1-Key capability routing & fallback)."""
from __future__ import annotations

import logging

import pytest

from backend.core.failure_codes import UserFacingError
from backend.core.model_router import (
    RouteCandidate,
    build_routing_summary,
    execute_with_capability_fallback,
    resolve_capability_chain,
)
from backend.core.project_cancellation import JobStopped
from backend.core.run_context import RunContextFilter, bind_run_context
from backend.services import ai_model_settings as ai


class _HttpErr(Exception):
    def __init__(self, msg: str, *, status_code: int | None = None, code: str = ""):
        super().__init__(msg)
        self.status_code = status_code
        self.code = code


def _sample_openai_settings(*, user_pinned: bool = True, cover_enabled: bool = False) -> ai.ModelSettings:
    return ai.ModelSettings(
        connections=[
            ai.Connection(
                id="c-oa",
                provider="openai",
                name="OpenAI",
                api_key="sk-live-test",
                base_url="https://api.openai.com/v1",
                validation_status="ok",
            )
        ],
        analysis=ai.Assignment(
            connection_id="c-oa",
            model="gpt-4o-mini",
            capability="multimodal",
            model_source="user" if user_pinned else "preset",
        ),
        vision=None,
        cover=ai.Assignment(connection_id="c-oa", model="gpt-image-1", model_source="preset") if cover_enabled else None,
        cover_enabled=cover_enabled,
        transcription=ai.Transcription(provider="whisper_local", model="base"),
    )


def test_resolve_capability_chain_filters_modalities_and_keeps_user_pin_first():
    settings = _sample_openai_settings(user_pinned=True, cover_enabled=True)
    discovered = {
        "c-oa": [
            {"id": "gpt-image-1", "image": True, "analysis": False},
            {"id": "whisper-1", "asr": True, "asr_supported": True, "analysis": False},
            {"id": "text-embedding-3-large", "analysis": False},
            {"id": "gpt-4o", "analysis": True, "capability": "multimodal"},
            {"id": "gpt-4.1-mini", "analysis": True, "capability": "multimodal"},
        ]
    }

    analysis_chain = resolve_capability_chain(settings, "analysis", discovered)
    analysis_ids = [c.model_id for c in analysis_chain]
    assert analysis_ids[0] == "gpt-4o-mini"
    assert analysis_chain[0].reason == "explicit_user"
    assert "gpt-4o" in analysis_ids
    assert "gpt-image-1" not in analysis_ids
    assert "whisper-1" not in analysis_ids
    assert "text-embedding-3-large" not in analysis_ids

    vision_chain = resolve_capability_chain(settings, "vision", discovered)
    vision_ids = [c.model_id for c in vision_chain]
    assert vision_ids[0] == "gpt-4o-mini"
    assert vision_chain[0].reason == "analysis_multimodal_reuse"
    assert "gpt-4o" in vision_ids
    assert "gpt-image-1" not in vision_ids

    trans_chain = resolve_capability_chain(settings, "transcription", discovered)
    assert trans_chain[0].model_id == "whisper-1"
    assert trans_chain[-1].is_local is True

    cover_chain = resolve_capability_chain(settings, "cover", discovered)
    assert cover_chain[0].model_id == "gpt-image-1"
    assert cover_chain[-1].is_local is True
    assert cover_chain[-1].model_id == "local_frame"


def test_deepseek_text_only_marks_vision_as_subtitle_fallback():
    settings = ai.ModelSettings(
        connections=[
            ai.Connection(
                id="c-ds",
                provider="deepseek",
                name="DeepSeek",
                api_key="sk-ds-test",
                base_url="https://api.deepseek.com",
                validation_status="ok",
            )
        ],
        analysis=ai.Assignment(connection_id="c-ds", model="deepseek-chat", capability="text", model_source="preset"),
        vision=None,
        cover=None,
        cover_enabled=False,
        transcription=ai.Transcription(provider="whisper_local", model="base"),
    )
    assert resolve_capability_chain(settings, "vision") == []
    summary = build_routing_summary(settings)
    assert summary["connected"] is True
    assert summary["primary_provider"] == "deepseek"
    assert summary["capabilities"]["analysis"]["status"] == "ready"
    assert summary["capabilities"]["vision"]["status"] == "text_only_fallback"
    assert summary["capabilities"]["transcription"]["status"] == "local_on_demand"
    assert summary["capabilities"]["cover"]["status"] == "local_frame"

    pub = ai.public(settings)
    assert pub["routing_summary"]["connected"] is True
    assert pub["routing_summary"]["capabilities"]["vision"]["mode"] == "subtitle_only"


def test_execute_with_capability_fallback_retries_404_429_5xx_and_logs_run_context(caplog):
    candidates = [
        RouteCandidate("c1", "openai", "gpt-4o-retired", "explicit_user"),
        RouteCandidate("c1", "openai", "gpt-4o-mini", "provider_default"),
        RouteCandidate("c1", "openai", "gpt-4.1-mini", "discovered_fallback"),
    ]
    seen: list[str] = []

    def invoke(cand: RouteCandidate) -> str:
        seen.append(cand.model_id)
        if cand.model_id == "gpt-4o-retired":
            raise _HttpErr("model not found", status_code=404, code="model_not_found")
        if cand.model_id == "gpt-4o-mini":
            raise _HttpErr("rate limit", status_code=429, code="rate_limited")
        return f"ok:{cand.model_id}"

    router_logger = logging.getLogger("backend.core.model_router")
    ctx_filter = RunContextFilter()
    router_logger.addFilter(ctx_filter)
    try:
        with caplog.at_level(logging.INFO, logger="backend.core.model_router"):
            with bind_run_context(project_id="proj-123", stage="analysis"):
                result = execute_with_capability_fallback(candidates, invoke, capability="analysis", max_hops=2)
    finally:
        router_logger.removeFilter(ctx_filter)

    assert result.value == "ok:gpt-4.1-mini"
    assert result.selected.model_id == "gpt-4.1-mini"
    assert result.fallback_used is True
    assert result.fallback_reason == "rate_limited"
    assert result.attempts == 3
    assert seen == ["gpt-4o-retired", "gpt-4o-mini", "gpt-4.1-mini"]
    assert any(
        "router_fallback_used=true" in rec.getMessage() and "project=proj-123" in rec.getMessage()
        for rec in caplog.records
    )


@pytest.mark.parametrize(
    "fatal_error",
    [
        _HttpErr("unauthorized", status_code=401, code="invalid_key"),
        _HttpErr("quota exhausted", status_code=402, code="insufficient_quota"),
        _HttpErr("forbidden", status_code=403, code="permission_denied"),
        UserFacingError("invalid key", code="invalid_key"),
        JobStopped("cancelled"),
    ],
)
def test_execute_with_capability_fallback_never_retries_auth_quota_or_cancellation(fatal_error):
    candidates = [
        RouteCandidate("c1", "openai", "gpt-4o-mini", "explicit_user"),
        RouteCandidate("c1", "openai", "gpt-4o", "provider_default"),
    ]
    calls = 0

    def invoke(_cand: RouteCandidate) -> str:
        nonlocal calls
        calls += 1
        raise fatal_error

    with pytest.raises(type(fatal_error)):
        execute_with_capability_fallback(candidates, invoke, capability="analysis", max_hops=2)
    assert calls == 1


def test_execute_with_capability_fallback_vision_retries_400_unsupported():
    candidates = [
        RouteCandidate("c1", "openai", "bad-vision-alias", "explicit_user"),
        RouteCandidate("c1", "openai", "gpt-4o-mini", "discovered_fallback"),
    ]

    def invoke(cand: RouteCandidate) -> str:
        if cand.model_id == "bad-vision-alias":
            raise _HttpErr("image not supported", status_code=400, code="vision_unsupported")
        return "vision-ok"

    result = execute_with_capability_fallback(candidates, invoke, capability="vision", max_hops=1)
    assert result.value == "vision-ok"
    assert result.fallback_used is True
    assert result.fallback_reason == "vision_unsupported"


def test_build_routing_summary_maps_raw_builtin_provider_slug_to_friendly_name():
    from types import SimpleNamespace

    conn = SimpleNamespace(id="c1", provider="dashscope", name="dashscope", api_key="sk-test", base_url="")
    settings = SimpleNamespace(
        connections=[conn],
        analysis=SimpleNamespace(connection_id="c1", model="qwen-plus", capability="text"),
        vision=None,
        transcription=None,
        cover=None,
        cover_enabled=False,
    )
    summary = build_routing_summary(settings)
    assert summary["primary_provider"] == "dashscope"
    assert summary["primary_provider_name"] != "dashscope"
    assert "百炼" in summary["primary_provider_name"] or "Bailian" in summary["primary_provider_name"]

    custom_conn = SimpleNamespace(id="c2", provider="compatible", name="My Relay", api_key="sk-test", base_url="https://example.com")
    custom_settings = SimpleNamespace(
        connections=[custom_conn],
        analysis=SimpleNamespace(connection_id="c2", model="gpt-4o", capability="text"),
        vision=None,
        transcription=None,
        cover=None,
        cover_enabled=False,
    )
    custom_summary = build_routing_summary(custom_settings)
    assert custom_summary["primary_provider_name"] == "My Relay"

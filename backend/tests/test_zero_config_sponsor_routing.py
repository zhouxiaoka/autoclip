"""Tests for 4-layer zero-config dynamic sponsor model routing and self-healing fallback."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.core import model_router, sponsor_promo, sponsor_promo_client
from backend.core.provider_model_fetch import (
    list_account_models,
    rank_live_models_by_quality,
    recommended_by_purpose,
)


def _v3_payload_with_recommended_models():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    return now, {
        "schema": sponsor_promo.SCHEMA_V3,
        "sequence": 10,
        "issued_at": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "min_app": "1.7.0",
        "providers": [
            {
                "id": "modelgo",
                "name": {"en": "ModelGo", "zh": "ModelGo 聚合"},
                "base_url": "https://api.modelgo.ai/v1",
                "register_url": "https://modelgo.ai/register?ref=autoclip",
                "docs_url": "https://docs.modelgo.ai/",
                "capabilities": ["language", "vision", "image", "asr"],
                "recommended_models": {
                    "analysis": ["retired-model-v0", "gemini-2.5-flash", "gpt-4.1-mini"],
                    "vision": ["gemini-2.5-flash", "gpt-4o"],
                    "asr": ["gpt-4o-mini-transcribe", "whisper-1"],
                    "image": ["gpt-image-1", "dall-e-3"],
                    "default_model": "gpt-4.1-mini",
                },
            }
        ],
        "sponsors": [
            {
                "id": "modelgo",
                "order": 1,
                "status": "healthy",
                "new_user_default": True,
            }
        ],
    }


def test_layer1_v3_schema_accepts_recommended_models_and_mirrors_candidates():
    now, payload = _v3_payload_with_recommended_models()
    decision = sponsor_promo.validate_payload(
        payload,
        app_version="1.7.8",
        now=now,
        hosts=sponsor_promo.builtin_sponsor_hosts(),
        min_sequence=1,
        cache_sequence=None,
        retired=set(),
    )
    assert decision.ok is True, decision.reason
    assert decision.payload is not None
    dp = decision.payload["providers"][0]
    assert dp["recommended_models"]["analysis"] == ["retired-model-v0", "gemini-2.5-flash", "gpt-4.1-mini"]
    assert dp["default_model"] == "gpt-4.1-mini"
    # Backward-compatible mirror into candidates
    assert dp["candidates"]["analysis"] == ["retired-model-v0", "gemini-2.5-flash", "gpt-4.1-mini"]
    assert dp["candidates"]["vision"] == ["gemini-2.5-flash", "gpt-4o"]
    assert dp["candidates"]["image"] == ["gpt-image-1", "dall-e-3"]


def test_layer1_v3_schema_ignores_unknown_recommended_models_role():
    now, payload = _v3_payload_with_recommended_models()
    payload["providers"][0]["recommended_models"]["unknown_slot"] = ["gpt-4o"]
    decision = sponsor_promo.validate_payload(
        payload,
        app_version="1.7.8",
        now=now,
        hosts=sponsor_promo.builtin_sponsor_hosts(),
        min_sequence=1,
        cache_sequence=None,
        retired=set(),
    )
    assert decision.ok is True
    assert decision.payload is not None
    assert "unknown_slot" not in decision.payload["providers"][0]["recommended_models"]


def test_layer2_dynamic_sponsor_host_match_intersects_live_models(monkeypatch):
    _, payload = _v3_payload_with_recommended_models()
    monkeypatch.setattr(sponsor_promo_client, "active_dynamic_providers", lambda: payload["providers"])

    live = ["text-embedding-3-small", "gpt-4.1-mini", "gemini-2.5-flash", "gpt-4o", "gpt-image-1"]
    rec = recommended_by_purpose(
        "compatible",
        live,
        base_url="https://api.modelgo.ai/v1",
    )
    # retired-model-v0 is excluded because it is absent from live /models
    assert rec["analysis"] == ["gemini-2.5-flash", "gpt-4.1-mini"]
    assert rec["vision"] == ["gemini-2.5-flash", "gpt-4o"]
    assert rec["image"] == ["gpt-image-1"]
    assert rec["asr"] == []


def test_layer2_list_account_models_uses_dynamic_sponsor_order(monkeypatch):
    _, payload = _v3_payload_with_recommended_models()
    monkeypatch.setattr(sponsor_promo_client, "active_dynamic_providers", lambda: payload["providers"])

    class _Resp:
        status_code = 200
        headers = {"content-type": "application/json"}
        text = ""

        def json(self):
            return {"data": [{"id": "babbage-002"}, {"id": "gpt-4.1-mini"}, {"id": "gemini-2.5-flash"}]}

    result = list_account_models(
        base_url="https://api.modelgo.ai/v1",
        api_key="sk-test-key",
        provider="compatible",
        http=lambda url, **kwargs: _Resp(),
    )
    assert result.ok is True
    assert result.recommended["analysis"] == ["gemini-2.5-flash", "gpt-4.1-mini"]
    assert result.models[:2] == ["gemini-2.5-flash", "gpt-4.1-mini"]


def test_layer3_quality_fallback_filters_non_chat_and_ranks_best_models():
    live = [
        "bge-reranker-v2-m3",
        "text-embedding-3-large",
        "whisper-1",
        "gpt-3.5-turbo",
        "babbage-002",
        "gpt-4.1-mini-preview",
        "deepseek-chat",
        "gpt-4.1-mini",
        "gemini-2.5-flash",
    ]
    ranked_analysis = rank_live_models_by_quality(live, "analysis")
    assert ranked_analysis[0] == "gpt-4.1-mini"
    assert "gemini-2.5-flash" in ranked_analysis[:3]
    assert "deepseek-chat" in ranked_analysis[:4]
    for banned in ("bge-reranker-v2-m3", "text-embedding-3-large", "whisper-1", "gpt-3.5-turbo", "babbage-002"):
        assert banned not in ranked_analysis

    rec = recommended_by_purpose(
        "compatible",
        live,
        base_url="https://unknown-relay.example/v1",
        quality_fallback=True,
    )
    assert rec["analysis"][0] == "gpt-4.1-mini"
    assert rec["vision"][0] == "gemini-2.5-flash"


def test_layer4_router_self_heals_on_404_and_403_model_not_allowed_but_not_account_403(monkeypatch):
    _, payload = _v3_payload_with_recommended_models()
    monkeypatch.setattr(sponsor_promo_client, "active_dynamic_providers", lambda: payload["providers"])

    conn = SimpleNamespace(
        id="conn-mg",
        provider="compatible",
        catalog_provider_id="",
        base_url="https://api.modelgo.ai/v1",
        api_key="sk-test",
        validation_status="ok",
    )
    settings = SimpleNamespace(
        connections=[conn],
        analysis=SimpleNamespace(connection_id="conn-mg", model="gemini-2.5-flash", model_source="preset"),
        vision=None,
        transcription=None,
        cover=None,
        cover_enabled=False,
    )
    discovered = {"conn-mg": ["babbage-002", "gpt-4.1-mini", "gemini-2.5-flash"]}
    chain = model_router.resolve_capability_chain(settings, "analysis", discovered)
    assert [c.model_id for c in chain[:2]] == ["gemini-2.5-flash", "gpt-4.1-mini"]

    class _ModelNotAllowedError(Exception):
        status_code = 403
        code = "model_not_allowed"

    calls = []

    def _invoke_403_model(candidate):
        calls.append(candidate.model_id)
        if candidate.model_id == "gemini-2.5-flash":
            raise _ModelNotAllowedError("model_not_allowed for this key tier")
        return f"ok:{candidate.model_id}"

    result = model_router.execute_with_capability_fallback(chain, _invoke_403_model, capability="analysis")
    assert result.value == "ok:gpt-4.1-mini"
    assert result.fallback_used is True
    assert result.fallback_reason == "model_not_allowed"
    assert calls == ["gemini-2.5-flash", "gpt-4.1-mini"]

    # Account-level 403 permission_denied must still fail fast without retrying other models
    class _AccountForbiddenError(Exception):
        status_code = 403
        code = "permission_denied"

    with pytest.raises(_AccountForbiddenError):
        model_router.execute_with_capability_fallback(
            chain,
            lambda _c: (_ for _ in ()).throw(_AccountForbiddenError("account suspended")),
            capability="analysis",
        )


def test_discover_classifies_standard_compatible_models_for_zero_config():
    from backend.core import model_registry

    conn = SimpleNamespace(
        id="conn-compat",
        provider="compatible",
        catalog_provider_id="",
        base_url="http://127.0.0.1:18046/v1",
    )
    raw = [
        {"id": "gemini-2.5-flash"},
        {"id": "gpt-4.1-mini"},
        {"id": "gpt-4o"},
        {"id": "deepseek-chat"},
        {"id": "text-embedding-3-small"},
        {"id": "opaque-custom-alias"},
    ]
    rows = {row["id"]: row for row in model_registry._records(conn, raw, {})}
    for mid in ("gemini-2.5-flash", "gpt-4.1-mini", "gpt-4o"):
        assert rows[mid]["analysis"] is True
        assert rows[mid]["kind"] == "language"
        assert rows[mid]["capability"] == "multimodal"
    assert rows["deepseek-chat"]["analysis"] is True
    assert rows["deepseek-chat"]["kind"] == "language"
    assert rows["deepseek-chat"]["capability"] == "text"
    assert rows["text-embedding-3-small"]["analysis"] is False
    assert rows["opaque-custom-alias"]["analysis"] is False
    assert rows["opaque-custom-alias"]["kind"] == "other"
    assert "analysis" in rows["opaque-custom-alias"]["manual_roles"]


def test_custom_override_host_on_openai_avoids_false_no_overlap():
    from backend.core.provider_model_fetch import FETCH_LIST_UPDATED

    class _Resp:
        status_code = 200
        headers = {"content-type": "application/json"}
        text = ""

        def json(self):
            return {
                "data": [
                    {"id": "gemini-2.5-flash"},
                    {"id": "gpt-4o"},
                    {"id": "text-embedding-3-small"},
                ]
            }

    result = list_account_models(
        base_url="http://127.0.0.1:18046/v1",
        api_key="sk-local-mock",
        provider="openai",
        http=lambda url, **kwargs: _Resp(),
    )
    assert result.ok is True
    assert result.message_key == FETCH_LIST_UPDATED
    assert result.recommended["analysis"]
    assert "gpt-4o" in result.recommended["analysis"] or "gemini-2.5-flash" in result.recommended["analysis"]

"""Cross-provider contract tests for unified live /models 404 recovery and user-lock enforcement."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import requests

from backend.core import model_recovery, provider_model_fetch
from backend.core.llm_providers_parts import gemini as gemini_mod
from backend.core.llm_providers_parts.gemini import (
    GeminiProvider,
    gemini_fallback_candidates,
)
from backend.core.llm_providers_parts.openai_compat import OpenAIProvider


@pytest.fixture(autouse=True)
def _clean_recovery_state():
    model_recovery.clear_remembered_models()
    yield
    model_recovery.clear_remembered_models()


def _http_404_response(body: dict | None = None) -> requests.Response:
    resp = requests.Response()
    resp.status_code = 404
    resp._content = json.dumps(body or {"error": {"code": 404, "message": "model not found"}}).encode("utf-8")
    return resp


def _ok_gemini_response(text: str = "ok") -> requests.Response:
    resp = requests.Response()
    resp.status_code = 200
    resp._content = json.dumps(
        {
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2, "totalTokenCount": 5},
        }
    ).encode("utf-8")
    return resp


def test_gemini_404_queries_live_models_first_and_remembers(monkeypatch):
    """GeminiProvider must consult live /models BEFORE static preset hints on 404."""
    seen_urls: list[str] = []

    def _fake_post(url, **_kwargs):
        seen_urls.append(url)
        if "gemini-retired-xyz" in url:
            return _http_404_response()
        if "gemini-live-only-99" in url:
            return _ok_gemini_response("recovered-live")
        raise AssertionError(f"Unexpected static fallback attempted before live /models: {url}")

    monkeypatch.setattr(requests, "post", _fake_post)
    monkeypatch.setattr(
        provider_model_fetch,
        "list_account_models",
        lambda **_kw: provider_model_fetch.AccountModelList(
            ok=True,
            models=["gemini-live-only-99"],
            capabilities={"gemini-live-only-99": "multimodal"},
        ),
    )

    provider = GeminiProvider(api_key="AIza-live-test", model_name="gemini-retired-xyz")
    res1 = provider.call("hello")
    assert res1.content == "recovered-live"
    assert res1.model == "gemini-live-only-99"
    # Exactly 2 POSTs: 1 initial 404 + 1 live-discovered model (zero wasted static 404 round-trips).
    assert len(seen_urls) == 2

    # Second call reuses remembered substitute directly without repeating 404.
    seen_urls.clear()
    res2 = provider.call("hello again")
    assert res2.model == "gemini-live-only-99"
    assert len(seen_urls) == 1
    assert "gemini-live-only-99" in seen_urls[0]


def test_gemini_user_locked_model_never_substitutes_on_404(monkeypatch):
    seen_urls: list[str] = []
    live_called: list[bool] = []

    def _fake_post(url, **_kwargs):
        seen_urls.append(url)
        return _http_404_response()

    monkeypatch.setattr(requests, "post", _fake_post)
    monkeypatch.setattr(
        provider_model_fetch,
        "list_account_models",
        lambda **_kw: (
            live_called.append(True),
            provider_model_fetch.AccountModelList(ok=True, models=["gemini-3.8-flash"], capabilities={"gemini-3.8-flash": "multimodal"}),
        )[1],
    )

    provider = GeminiProvider(api_key="AIza-locked", model_name="gemini-custom-locked", model_source="user")
    with pytest.raises(Exception, match="model_not_found"):
        provider.call("hello")
    assert len(seen_urls) == 1
    assert not live_called


class _Fake404Error(Exception):
    def __init__(self, message: str = "model_not_found"):
        super().__init__(message)
        self.status_code = 404


def _fake_stream_result(content: str = "ok-openai"):
    return SimpleNamespace(content=content, usage={"total_tokens": 5}, finish_reason="stop")


@pytest.mark.parametrize(
    ("base_url", "provider_slug"),
    [
        ("https://api.openai.com/v1", "openai"),
        ("https://dashscope.aliyuncs.com/compatible-mode/v1", "dashscope"),
        ("https://api.apimart.ai/v1", "apimart"),
    ],
)
def test_openai_compat_direct_call_uses_live_models_and_remembers(monkeypatch, base_url, provider_slug):
    """Direct OpenAIProvider.call() across official OpenAI and compatible gateways uses unified model_recovery."""
    attempted_models: list[str] = []

    def _fake_create_chat(_client, payload, _timeout, _timeout_fn):
        m = payload["model"]
        attempted_models.append(m)
        if m == "dead-model-x":
            raise _Fake404Error("Error code: 404 - model_not_found")
        return SimpleNamespace(_content=f"ok:{m}")

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", _fake_create_chat)
    monkeypatch.setattr("backend.core.llm_stream.collect_sdk", lambda r: _fake_stream_result(r._content))
    monkeypatch.setattr(
        provider_model_fetch,
        "list_account_models",
        lambda **_kw: provider_model_fetch.AccountModelList(
            ok=True,
            models=["live-chat-model-v2"],
            capabilities={"live-chat-model-v2": "text"},
        ),
    )

    provider = OpenAIProvider(api_key="sk-test-key", model_name="dead-model-x", base_url=base_url, provider=provider_slug)
    res1 = provider.call("hello")
    assert res1.content == "ok:live-chat-model-v2"
    assert res1.model == "live-chat-model-v2"
    assert attempted_models == ["dead-model-x", "live-chat-model-v2"]

    # Second call uses remembered substitute directly without repeating 404.
    attempted_models.clear()
    res2 = provider.call("second")
    assert res2.model == "live-chat-model-v2"
    assert attempted_models == ["live-chat-model-v2"]


def test_openai_compat_respects_user_locked_model_on_404(monkeypatch):
    attempted_models: list[str] = []

    def _fake_create_chat(_client, payload, _timeout, _timeout_fn):
        attempted_models.append(payload["model"])
        raise _Fake404Error("Error code: 404 - model_not_found")

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", _fake_create_chat)
    monkeypatch.setattr(
        provider_model_fetch,
        "list_account_models",
        lambda **_kw: provider_model_fetch.AccountModelList(
            ok=True,
            models=["gpt-5-mini"],
            capabilities={"gpt-5-mini": "text"},
        ),
    )

    provider = OpenAIProvider(
        api_key="sk-test-locked",
        model_name="gpt-locked-custom",
        base_url="https://api.openai.com/v1",
        model_source="user",
    )
    with pytest.raises(Exception, match="model_not_found"):
        provider.call("hello")
    assert attempted_models == ["gpt-locked-custom"]


def test_account_list_cache_deduplicates_across_catalog_aliases(monkeypatch):
    calls = {"n": 0}

    def _fake_list(**_kw):
        calls["n"] += 1
        return provider_model_fetch.AccountModelList(ok=True, models=["qwen3.8-flash"], capabilities={"qwen3.8-flash": "text"})

    monkeypatch.setattr(provider_model_fetch, "list_account_models", _fake_list)

    r1 = model_recovery.resolve_404_substitute(
        provider="compatible",
        base_url="https://api.apimart.ai/v1",
        api_key="sk-shared",
        failed_model="old-1",
    )
    r2 = model_recovery.resolve_404_substitute(
        provider="apimart",
        base_url="https://api.apimart.ai/v1",
        api_key="sk-shared",
        failed_model="old-2",
    )
    assert r1 == "qwen3.8-flash"
    assert r2 == "qwen3.8-flash"
    assert calls["n"] == 1


def test_gemini_has_no_hardcoded_retirement_table_and_reads_presets():
    assert not hasattr(gemini_mod, "_GEMINI_RETIRED_PRESET_MODELS")
    chain = gemini_fallback_candidates("gemini-4-argon", 404)
    all_presets = set(model_recovery.preset_analysis_hints("gemini", exclude=("gemini-4-argon",), limit=12))
    assert len(chain) == 3
    assert set(chain) <= all_presets


def test_managed_official_openai_preserves_offline_preset_fallback_on_404(monkeypatch):
    """When LLMManager handles an official OpenAI 404 and /models is unreachable, offline preset fallback still works."""
    from backend.core.llm_manager_parts.invocation import retry_missing_text_model

    monkeypatch.setattr(
        provider_model_fetch,
        "list_account_models",
        lambda **_kw: provider_model_fetch.AccountModelList(ok=False, models=[], error_type="timeout"),
    )
    monkeypatch.setattr("backend.services.ai_model_settings.load", lambda: None)

    invoked: list[str] = []

    class _FakeMgr:
        def _analysis_endpoint(self, _route):
            return ("openai", "https://api.openai.com/v1", "sk-official")

        def _invoke_text(self, _route, _prompt, _input_data, model_override, _kwargs):
            invoked.append(model_override)
            return SimpleNamespace(content="ok-offline", model=model_override, usage={}, finish_reason="stop"), model_override

    fake_route = SimpleNamespace(provider=SimpleNamespace(kwargs={}), settings={}, info={})
    resp, chosen = retry_missing_text_model(
        _FakeMgr(),
        _Fake404Error("Error code: 404 - model_not_found"),
        fake_route,
        "hello",
        None,
        {},
        asked="gpt-4-nonexistent-999",
        sent="gpt-4-nonexistent-999",
    )
    expected = model_recovery.preset_analysis_hints("openai", exclude=("gpt-4-nonexistent-999",), limit=1)[0]
    assert chosen == expected
    assert invoked == [expected]
    assert resp.content == "ok-offline"

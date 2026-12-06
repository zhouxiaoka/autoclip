"""Regression suite for Axe 1B: 4-gateway protocol compatibility & preset hardening."""
from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest

from backend.core import llm_providers, llm_stream, provider_url


def test_http_200_gateway_error_envelopes_raise_classified_stream_error():
    for envelope, expected_status in (
        ({"code": 402, "msg": "insufficient balance"}, 402),
        ({"code": 401, "message": "invalid api key"}, 401),
        ({"code": 400, "msg": "invalid parameter"}, 400),
        ({"status": 503, "message": "upstream overloaded"}, 503),
    ):
        with pytest.raises(llm_stream.StreamError) as caught:
            llm_stream.from_chat_json(envelope)
        assert caught.value.status_code == expected_status

        fake_resp = SimpleNamespace(
            headers={"Content-Type": "application/json"},
            read=lambda _n=-1, raw=json.dumps(envelope).encode("utf-8"): raw,
        )
        # Ensure _read_bounded terminates on second read()
        buf = io.BytesIO(json.dumps(envelope).encode("utf-8"))
        fake_resp.read = buf.read
        with pytest.raises(llm_stream.StreamError) as caught_vision:
            llm_stream.read_completion_response(fake_resp)
        assert caught_vision.value.status_code == expected_status


def test_empty_stream_retries_once_non_streaming(monkeypatch):
    seen_payloads: list[dict] = []

    def fake_create(**payload):
        seen_payloads.append(dict(payload))
        if payload.get("stream") is True:
            # Simulates PoYo accepting stream=true with HTTP 200 and closing empty stream.
            return iter([])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"clips": [1]}'), finish_reason="stop")],
            usage=None,
            model="deepseek-chat",
        )

    provider = llm_providers.OpenAIProvider.__new__(llm_providers.OpenAIProvider)
    provider.api_key = "sk-test"
    provider.model_name = "deepseek-chat"
    provider.base_url = "https://api.poyo.ai/v1"
    provider.is_custom_endpoint = True
    provider.kwargs = {}
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)),
    )

    resp = provider.call("hello")
    assert resp.content == '{"clips": [1]}'
    assert [p.get("stream") for p in seen_payloads] == [True, False]


def test_relay_generic_400_strips_injected_thinking_param_and_caches_rejection():
    llm_providers.clear_thinking_param_rejection_cache()
    seen_payloads: list[dict] = []

    def fake_create(**payload):
        seen_payloads.append(dict(payload))
        extra = payload.get("extra_body") or {}
        if "thinking" in extra:
            err = RuntimeError("Bad Request")
            err.status_code = 400
            err.body = {"error": {"message": "Bad Request"}}
            raise err
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'), finish_reason="stop")],
            usage=None,
            model="deepseek-v4-flash",
        )

    provider = llm_providers.OpenAIProvider.__new__(llm_providers.OpenAIProvider)
    provider.api_key = "sk-test"
    provider.model_name = "deepseek-v4-flash"
    provider.base_url = "https://api.apimart.ai/v1"
    provider.is_custom_endpoint = True
    provider.kwargs = {}
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)),
    )

    try:
        first = provider.call("chunk-1")
        assert first.content == '{"ok": true}'
        assert len(seen_payloads) == 2
        assert "thinking" in (seen_payloads[0].get("extra_body") or {})
        assert "thinking" not in (seen_payloads[1].get("extra_body") or {})

        # Subsequent call skips injecting thinking right away without another 400 roundtrip.
        second = provider.call("chunk-2")
        assert second.content == '{"ok": true}'
        assert len(seen_payloads) == 3
        assert "thinking" not in (seen_payloads[2].get("extra_body") or {})
    finally:
        llm_providers.clear_thinking_param_rejection_cache()


def test_known_thinking_relay_hosts_cover_poyo_cometapi_and_novita():
    assert llm_providers.is_known_thinking_relay("https://api.poyo.ai/v1") is True
    assert llm_providers.is_known_thinking_relay("https://api.cometapi.com/v1") is True
    assert llm_providers.is_known_thinking_relay("https://api.novita.ai/v3/openai") is True


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://api.apimart.aihttps://api.apimart.ai/v1", "https://api.apimart.ai/v1"),
        ("apimart.aihttps://api.apimart.ai/v1/", "https://api.apimart.ai/v1"),
        ("https://gw.example/proxy?url=https://other.example", "https://gw.example/proxy?url=https://other.example"),
        ("https://proxy.example/https://api.openai.com/v1", "https://proxy.example/https://api.openai.com/v1"),
    ],
)
def test_cleanup_base_url_recovers_duplicate_paste(raw, expected):
    assert provider_url.cleanup_base_url(raw) == expected

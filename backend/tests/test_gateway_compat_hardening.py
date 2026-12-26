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
    assert llm_providers.is_known_thinking_relay("https://xindu.xyz/v1") is True


@pytest.mark.parametrize(
    "envelope,expected_status",
    [
        ({"error": {"message": "bad param", "type": "invalid_request_error"}}, 400),
        ({"error": {"message": "bad key", "code": "invalid_api_key", "type": "invalid_request_error"}}, 401),
        ({"error": {"message": "unauthenticated", "type": "authentication_error"}}, 401),
        ({"error": {"message": "quota exhausted", "code": "insufficient_quota"}}, 402),
        ({"error": {"message": "no balance", "code": "insufficient_balance"}}, 402),
        ({"error": {"message": "hard cap", "code": "billing_hard_limit_reached"}}, 402),
        ({"error": {"message": "forbidden", "status": "PERMISSION_DENIED"}}, 403),
        ({"error": {"message": "unknown model", "code": "model_not_found", "type": "invalid_request_error"}}, 404),
        ({"error": {"message": "missing", "type": "not_found_error"}}, 404),
        ({"error": {"message": "slow down", "code": "rate_limit_exceeded"}}, 429),
        ({"error": {"message": "throttled", "status": "rate_limited"}}, 429),
        ({"error": {"message": "crash", "type": "server_error"}}, 500),
        ({"error": {"message": "internal", "code": "internal_error"}}, 500),
        ({"error": {"message": "down", "status": "service_unavailable"}}, 503),
        ({"error": {"message": "busy", "code": "overloaded"}}, 503),
        ({"error": {"message": "busy", "type": "overloaded_error"}}, 503),
        ({"error": {"message": "busy", "code": "upstream_busy"}}, 503),
    ],
)
def test_symbolic_error_codes_map_to_classified_http_statuses(envelope, expected_status):
    with pytest.raises(llm_stream.StreamError) as caught_json:
        llm_stream.from_chat_json(envelope)
    assert caught_json.value.status_code == expected_status

    sse_line = f"data: {json.dumps(envelope)}\n\n"
    with pytest.raises(llm_stream.StreamError) as caught_sse:
        llm_stream.collect_sse(sse_line)
    assert caught_sse.value.status_code == expected_status


def test_from_sdk_completion_raises_stream_error_on_http_200_error_envelopes():
    class DumpedSdkCompletion:
        choices = None

        def model_dump(self):
            return {
                "choices": None,
                "error": {
                    "message": "Incorrect API key provided",
                    "type": "invalid_request_error",
                    "code": "invalid_api_key",
                },
            }

    with pytest.raises(llm_stream.StreamError) as caught_dump:
        llm_stream.from_sdk_completion(DumpedSdkCompletion())
    assert caught_dump.value.status_code == 401
    assert "Incorrect API key" in str(caught_dump.value)

    extra_obj = SimpleNamespace(
        choices=[],
        model_extra={"error": {"message": "Quota exceeded", "type": "insufficient_quota"}},
    )
    with pytest.raises(llm_stream.StreamError) as caught_extra:
        llm_stream.from_sdk_completion(extra_obj)
    assert caught_extra.value.status_code == 402

    flat_obj = SimpleNamespace(
        choices=None,
        code=503,
        msg="upstream busy",
    )
    with pytest.raises(llm_stream.StreamError) as caught_flat:
        llm_stream.from_sdk_completion(flat_obj)
    assert caught_flat.value.status_code == 503

    nested_ns = SimpleNamespace(
        choices=None,
        error=SimpleNamespace(message="Rate limit hit", code="rate_limit_exceeded"),
    )
    with pytest.raises(llm_stream.StreamError) as caught_nested:
        llm_stream.from_sdk_completion(nested_ns)
    assert caught_nested.value.status_code == 429


def test_empty_stream_non_streaming_retry_surfaces_http_200_sdk_error_envelope():
    def fake_create(**payload):
        if payload.get("stream") is True:
            return iter([])
        return SimpleNamespace(
            choices=None,
            model_extra={
                "error": {
                    "message": "Insufficient account balance",
                    "code": "insufficient_balance",
                }
            },
        )

    provider = llm_providers.OpenAIProvider.__new__(llm_providers.OpenAIProvider)
    provider.api_key = "sk-test"
    provider.model_name = "qwen3.8-flash"
    provider.base_url = "https://gateway.example/v1"
    provider.is_custom_endpoint = True
    provider.kwargs = {}
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)),
    )

    with pytest.raises(RuntimeError) as caught:
        provider.call("hello")
    assert getattr(caught.value, "status_code", None) == 402
    assert str(caught.value) == "insufficient_quota"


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


def test_generic_400_invalid_request_error_preserves_invalid_key_and_blocks_degrade():
    from backend.core.llm_degrade import should_degrade_to_next
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception

    envelope = {
        "error": {
            "message": "Incorrect API key provided: sk-bad-secret",
            "type": "invalid_request_error",
            "code": None,
        }
    }
    with pytest.raises(llm_stream.StreamError) as caught_json:
        llm_stream.from_chat_json(envelope)
    assert caught_json.value.status_code == 400
    classified_json = classify_exception(caught_json.value)
    assert classified_json.error_type is UpstreamErrorType.INVALID_KEY
    assert classified_json.retryable is False
    assert should_degrade_to_next(caught_json.value) is False

    sdk_obj = SimpleNamespace(choices=None, model_extra=envelope)
    with pytest.raises(llm_stream.StreamError) as caught_sdk:
        llm_stream.from_sdk_completion(sdk_obj)
    assert caught_sdk.value.status_code == 400
    classified_sdk = classify_exception(caught_sdk.value)
    assert classified_sdk.error_type is UpstreamErrorType.INVALID_KEY
    assert classified_sdk.retryable is False
    assert should_degrade_to_next(caught_sdk.value) is False

    mixed_envelope = {
        "error": {
            "message": "Authentication Fails",
            "type": "authentication_error",
            "code": "invalid_request_error",
        }
    }
    with pytest.raises(llm_stream.StreamError) as caught_mixed:
        llm_stream.from_chat_json(mixed_envelope)
    assert caught_mixed.value.status_code == 401
    assert classify_exception(caught_mixed.value).error_type is UpstreamErrorType.INVALID_KEY
    assert should_degrade_to_next(caught_mixed.value) is False

    outer_numeric_envelope = {
        "status": 503,
        "error": {
            "type": "invalid_request_error",
            "message": "upstream failure",
        },
    }
    with pytest.raises(llm_stream.StreamError) as caught_outer_json:
        llm_stream.from_chat_json(outer_numeric_envelope)
    assert caught_outer_json.value.status_code == 503

    with pytest.raises(llm_stream.StreamError) as caught_outer_sdk:
        llm_stream.from_sdk_completion(SimpleNamespace(choices=None, model_extra=outer_numeric_envelope))
    assert caught_outer_sdk.value.status_code == 503

    with pytest.raises(llm_stream.StreamError) as caught_outer_sse:
        llm_stream.collect_sse(f"data: {json.dumps(outer_numeric_envelope)}\n\n")
    assert caught_outer_sse.value.status_code == 503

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


def test_token_parameter_400_remains_degradable_unlike_credential_400():
    from backend.core.llm_degrade import should_degrade_to_next
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception

    for token_msg in (
        "invalid tokens for this model",
        "invalid token count: max_tokens exceeds model limit",
    ):
        err = RuntimeError(token_msg)
        err.status_code = 400
        err.body = {
            "error": {
                "type": "invalid_request_error",
                "message": token_msg,
                "code": None,
            }
        }
        classified = classify_exception(err)
        assert classified.error_type is UpstreamErrorType.UNKNOWN
        assert should_degrade_to_next(err) is True

    for auth_body in (
        {"error": {"type": "invalid_request_error", "message": "Invalid access token", "code": None}},
        {"error": {"type": "invalid_request_error", "message": "Token rejected", "code": "invalid_token"}},
    ):
        auth_err = RuntimeError(auth_body["error"]["message"])
        auth_err.status_code = 400
        auth_err.body = auth_body
        assert classify_exception(auth_err).error_type is UpstreamErrorType.INVALID_KEY
        assert should_degrade_to_next(auth_err) is False


def test_xindu_http_400_model_not_found_substitutes_instead_of_stripping_thinking(monkeypatch):
    from backend.core import model_recovery, provider_model_fetch

    model_recovery.clear_remembered_models()
    llm_providers.clear_thinking_param_rejection_cache()
    seen_payloads: list[dict] = []

    def _fake_create_chat(_client, payload, _timeout, _timeout_fn):
        seen_payloads.append(dict(payload))
        if payload["model"] == "qwen3.8-flash":
            err = RuntimeError("Error code: 400 - {'error': {'code': 'model_not_found', 'message': 'Model qwen3.8-flash does not exist'}}")
            err.status_code = 400
            err.body = {"error": {"code": "model_not_found", "message": "Model qwen3.8-flash does not exist"}}
            raise err
        return SimpleNamespace(_content=f"ok:{payload['model']}")

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", _fake_create_chat)
    monkeypatch.setattr(
        "backend.core.llm_stream.collect_sdk",
        lambda r: SimpleNamespace(content=r._content, usage={"total_tokens": 6}, finish_reason="stop"),
    )
    monkeypatch.setattr(
        provider_model_fetch,
        "list_account_models",
        lambda **_kw: provider_model_fetch.AccountModelList(
            ok=True,
            models=["deepseek-v3.2"],
            capabilities={"deepseek-v3.2": "text"},
        ),
    )

    try:
        provider = llm_providers.OpenAIProvider(
            api_key="sk-xindu-test",
            model_name="qwen3.8-flash",
            base_url="https://xindu.xyz/v1",
            provider="xindu",
        )
        resp = provider.call("hello")
        assert resp.content == "ok:deepseek-v3.2"
        assert resp.model == "deepseek-v3.2"
        assert [p["model"] for p in seen_payloads] == ["qwen3.8-flash", "deepseek-v3.2"]
        assert (seen_payloads[0].get("extra_body") or {}).get("enable_thinking") is False
        assert llm_providers.thinking_param_rejected("https://xindu.xyz/v1", "qwen3.8-flash") is False
    finally:
        model_recovery.clear_remembered_models()
        llm_providers.clear_thinking_param_rejection_cache()


def test_collect_sse_raises_on_flat_error_envelopes_and_preserves_usage_chunks():
    flat_rate_limit = 'data: {"code":"rate_limit_exceeded","message":"Rate limit reached"}\n\n'
    with pytest.raises(llm_stream.StreamError) as caught:
        llm_stream.collect_sse(flat_rate_limit)
    assert caught.value.status_code == 429
    assert "Rate limit reached" in str(caught.value)

    valid_stream_with_usage_chunk = (
        'data: {"id":"cmpl-1","choices":[{"index":0,"delta":{"content":"hello"},"finish_reason":null}]}\n\n'
        'data: {"id":"cmpl-1","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        'data: {"id":"cmpl-1","choices":[],"usage":{"prompt_tokens":4,"completion_tokens":1,"total_tokens":5}}\n\n'
        "data: [DONE]\n\n"
    )
    collected = llm_stream.collect_sse(valid_stream_with_usage_chunk)
    assert collected.content == "hello"
    assert collected.finish_reason == "stop"
    assert collected.usage == {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}


def test_http_400_parameter_does_not_exist_strips_thinking_instead_of_model_not_found(monkeypatch):
    llm_providers.clear_thinking_param_rejection_cache()
    seen_payloads: list[dict] = []

    def _fake_create_chat(_client, payload, _timeout, _timeout_fn):
        seen_payloads.append(dict(payload))
        if (payload.get("extra_body") or {}).get("enable_thinking") is not None:
            err = RuntimeError("Error code: 400 - {'error': {'message': 'Parameter enable_thinking does not exist'}}")
            err.status_code = 400
            err.body = {"error": {"message": "Parameter enable_thinking does not exist"}}
            raise err
        return SimpleNamespace(_content="ok:stripped")

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", _fake_create_chat)
    monkeypatch.setattr(
        "backend.core.llm_stream.collect_sdk",
        lambda r: SimpleNamespace(content=r._content, usage={"total_tokens": 5}, finish_reason="stop"),
    )

    param_err = RuntimeError("Parameter foo_bar does not exist for model qwen3.8-flash")
    param_err.status_code = 400
    assert llm_providers._is_model_not_found_error(param_err) is False

    structured_think_model_err = RuntimeError("Error code: 400 - Model think-x does not exist")
    structured_think_model_err.status_code = 400
    structured_think_model_err.body = {
        "error": {"code": "model_not_found", "message": "Model think-x does not exist"}
    }
    assert llm_providers._is_model_not_found_error(structured_think_model_err) is True

    try:
        provider = llm_providers.OpenAIProvider(
            api_key="sk-xindu-test",
            model_name="qwen3.8-flash",
            base_url="https://xindu.xyz/v1",
            provider="xindu",
            model_source="user",
        )
        resp = provider.call("hello")
        assert resp.content == "ok:stripped"
        assert len(seen_payloads) == 2
        assert (seen_payloads[0].get("extra_body") or {}).get("enable_thinking") is False
        assert "enable_thinking" not in (seen_payloads[1].get("extra_body") or {})
    finally:
        llm_providers.clear_thinking_param_rejection_cache()


def test_substituted_fallback_model_strips_rejected_thinking_param_and_records_against_fallback(monkeypatch):
    from backend.core import model_recovery, provider_model_fetch

    model_recovery.clear_remembered_models()
    llm_providers.clear_thinking_param_rejection_cache()
    seen_payloads: list[dict] = []

    def _fake_create_chat(_client, payload, _timeout, _timeout_fn):
        seen_payloads.append(dict(payload))
        if payload["model"] == "think-retired":
            err = RuntimeError("Model think-retired does not exist")
            err.status_code = 400
            err.body = {"error": {"code": "model_not_found", "message": "Model think-retired does not exist"}}
            raise err
        if (payload.get("extra_body") or {}).get("enable_thinking") is not None:
            err = RuntimeError("Unknown parameter: enable_thinking")
            err.status_code = 400
            err.body = {"error": {"message": "Unknown parameter: enable_thinking"}}
            raise err
        return SimpleNamespace(_content=f"ok:{payload['model']}")

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", _fake_create_chat)
    monkeypatch.setattr(
        "backend.core.llm_stream.collect_sdk",
        lambda r: SimpleNamespace(content=r._content, usage={"total_tokens": 5}, finish_reason="stop"),
    )
    monkeypatch.setattr(
        provider_model_fetch,
        "list_account_models",
        lambda **_kw: provider_model_fetch.AccountModelList(
            ok=True,
            models=["qwen3.8-flash"],
            capabilities={"qwen3.8-flash": "text"},
        ),
    )

    try:
        provider = llm_providers.OpenAIProvider(
            api_key="sk-xindu-test",
            model_name="think-retired",
            base_url="https://xindu.xyz/v1",
            provider="xindu",
        )
        resp = provider.call("hello")
        assert resp.content == "ok:qwen3.8-flash"
        assert resp.model == "qwen3.8-flash"
        assert [p["model"] for p in seen_payloads] == ["think-retired", "qwen3.8-flash", "qwen3.8-flash"]
        assert (seen_payloads[1].get("extra_body") or {}).get("enable_thinking") is False
        assert "enable_thinking" not in (seen_payloads[2].get("extra_body") or {})
        assert llm_providers.thinking_param_rejected("https://xindu.xyz/v1", "qwen3.8-flash") is True
        assert llm_providers.thinking_param_rejected("https://xindu.xyz/v1", "think-retired") is False
    finally:
        model_recovery.clear_remembered_models()
        llm_providers.clear_thinking_param_rejection_cache()


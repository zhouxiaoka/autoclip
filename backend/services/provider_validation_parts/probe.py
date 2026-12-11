"""Quick chat connectivity probe, SSE/JSON response parsing, and /models fetch adapter."""
from __future__ import annotations

from typing import Any, Optional

from backend.core.llm_providers import is_local_url, uses_max_completion_tokens
from backend.core.upstream_errors import (
    ClassifiedUpstreamError,
    UpstreamErrorType,
    classify_provider_429,
)
from backend.services.provider_validation_parts.types_and_errors import (
    LOCAL_PROBE_TIMEOUT,
    PROBE_JSON_PROMPT,
    PROBE_MAX_TOKENS,
    PROBE_REASONING_MAX_TOKENS,
    PROBE_TIMEOUT,
    _as_type,
    _classify,
    _html_or_classify,
    _json_incompatible_error,
    _with_detail,
)


def _pv():
    from backend.services import provider_validation

    return provider_validation


def _get_models(base: str, api_key: str, provider: str = 'compatible', *, options=None):
    models, error, fetched = _pv().fetch_account_models(
        base,
        api_key,
        provider,
        **({'extra_headers': options['http_headers']} if options and options.get('http_headers') else {}),
    )
    return models, error, fetched


def _probe_json_ok(text: str) -> bool:
    """True when the quick probe returned a real parseable JSON object or array."""
    raw = (text or '').strip()
    if not raw:
        return False
    from backend.services.studio.intelligence import decode_json

    try:
        parsed = decode_json(raw)
    except Exception:  # noqa: BLE001
        return False
    return isinstance(parsed, (dict, list))


def _completion_text(message: Any) -> str:
    """Visible answer text. Empty, whitespace, and reasoning-only replies are not a success."""
    if not isinstance(message, dict):
        return ''
    content = message.get('content')
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get('text'), str):
                parts.append(item['text'])
        return ''.join(parts).strip()
    return ''


def _non_stream_completion_text(payload: Any) -> str:
    if not isinstance(payload, dict) or payload.get('error'):
        return ''
    choices = payload.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ''
    return _completion_text(choices[0].get('message'))


def _non_stream_completion(payload: Any) -> bool:
    """A chat completion with a non-empty answer, not an SSE stream, error object, or blank 2xx."""
    if not isinstance(payload, dict) or payload.get('error'):
        return False
    choices = payload.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return False
    return bool(_completion_text(choices[0].get('message')))


def _chat_headers(api_key: str, options=None):
    from backend.core.custom_request_options import merge_headers

    custom = (options or {}).get('http_headers')
    auth = {'Authorization': 'Bearer ' + (api_key or 'EMPTY')} if api_key or not custom else {}
    return merge_headers({**auth, 'Content-Type': 'application/json'}, custom)


def _has_reasoning_text(payload: Any) -> bool:
    """True when a 200 completion contains non-empty reasoning/thinking text in choices[0].message."""
    if not isinstance(payload, dict):
        return False
    choices = payload.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return False
    message = choices[0].get('message')
    if isinstance(message, dict):
        for field_name in ('reasoning_content', 'reasoning', 'thought'):
            val = message.get(field_name)
            if isinstance(val, str) and val.strip():
                return True
    return False


def _has_reasoning_output(payload: Any) -> bool:
    """True when a 200 completion spent its token budget on reasoning/thinking before visible content."""
    if _has_reasoning_text(payload):
        return True
    if not isinstance(payload, dict):
        return False
    choices = payload.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return False
    return str(choices[0].get('finish_reason') or '').lower() in ('length', 'max_tokens', 'max_output_tokens')


def _rejects_probe_thinking_400(text: str) -> bool:
    blob = (text or '').lower()
    return any(
        token in blob
        for token in (
            'enable_thinking',
            'thinking',
            'think',
            'reasoning_effort',
            'reasoning',
            'extra_body',
            'unrecognized',
            'unknown parameter',
            'unknown field',
            'unsupported',
        )
    )


def _stream_only_400(text: str) -> bool:
    blob = (text or '').lower()
    return 'stream' in blob and any(
        token in blob for token in ('only support', 'must be true', 'stream mode', 'streaming is required', 'requires stream')
    )


def _response_format_400(text: str) -> bool:
    blob = (text or '').lower()
    return any(token in blob for token in ('response_format', 'json_object', 'structured output', 'structured_output'))


def _sse_completion_text(text: str) -> str:
    """Extract visible assistant content from an OpenAI-compatible SSE stream body."""
    import json as _json

    parts: list[str] = []
    for line in (text or '').splitlines():
        stripped = line.strip()
        if not stripped.startswith('data:'):
            continue
        data = stripped[5:].strip()
        if not data or data == '[DONE]':
            continue
        try:
            chunk = _json.loads(data)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(chunk, dict):
            continue
        choices = chunk.get('choices')
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            continue
        delta = choices[0].get('delta') or choices[0].get('message')
        content = _completion_text(delta)
        if content:
            parts.append(content)
    return ''.join(parts).strip()


def _probe(base: str, api_key: str, model: str, provider: str = 'compatible', *, options=None) -> Optional[ClassifiedUpstreamError]:
    import httpx

    from backend.core import gemini_transport
    from backend.core.custom_request_options import apply_chat_options
    from backend.core.llm_providers import (
        _ollama_thinking_chat_kwargs,
        asks_for_max_completion_tokens,
        gemini_low_thinking_kwargs,
        guarded_chat_kwargs,
        http_chat_body,
        to_max_completion_tokens,
        token_param_kwargs,
    )
    from backend.core.provider_model_fetch import _should_retry_direct_without_proxy
    from backend.core.upstream_errors import symbolic_error_code

    native = gemini_transport.is_official_gemini(provider, base)
    gemini_hint = gemini_low_thinking_kwargs(model) if native else {}
    tokens = (
        PROBE_REASONING_MAX_TOKENS
        if (uses_max_completion_tokens(model, base) or bool(gemini_hint.get('thinking_level')))
        else PROBE_MAX_TOKENS
    )
    payload = http_chat_body(
        token_param_kwargs(
            model,
            base,
            _ollama_thinking_chat_kwargs(
                base,
                guarded_chat_kwargs(
                    base,
                    apply_chat_options(
                        {
                            'model': model,
                            'messages': [{'role': 'user', 'content': PROBE_JSON_PROMPT}],
                            'max_tokens': tokens,
                        },
                        options or {},
                    ),
                ),
            ),
        )
    )
    # Hosts such as APIMart default to text/event-stream unless this is false.
    payload['stream'] = False
    url = base.rstrip('/') + '/chat/completions'
    headers = _chat_headers(api_key, options)
    if native:
        for k, v in gemini_hint.items():
            payload.setdefault(k, v)
        url, headers, payload = gemini_transport.request(base, api_key, payload)
    stream_retried = False
    probe_timeout = LOCAL_PROBE_TIMEOUT if is_local_url(base) else PROBE_TIMEOUT
    use_env_proxy = not is_local_url(base)

    def _run_probe(trust_env: bool):
        nonlocal payload, stream_retried
        with httpx.Client(timeout=probe_timeout, trust_env=trust_env) as client:
            resp = client.post(url, json=payload, headers=headers)
            # Some official Gemini models reject thinkingConfig with HTTP 400; retry once without it.
            if (
                native
                and resp.status_code == 400
                and isinstance(payload.get('generationConfig'), dict)
                and 'thinkingConfig' in payload['generationConfig']
                and _rejects_probe_thinking_400(resp.text or '')
            ):
                gen_cfg = {k: v for k, v in payload['generationConfig'].items() if k != 'thinkingConfig'}
                stripped_native = (
                    {**payload, 'generationConfig': gen_cfg}
                    if gen_cfg
                    else {k: v for k, v in payload.items() if k != 'generationConfig'}
                )
                payload = stripped_native
                resp = client.post(url, json=stripped_native, headers=headers)
            # Older local servers (Ollama / LM Studio) or strict relays may reject thinking flags with HTTP 400.
            thinking_keys = ('think', 'enable_thinking', 'thinking', 'reasoning_effort')
            if (
                resp.status_code == 400
                and any(key in payload for key in thinking_keys)
                and (
                    _rejects_probe_thinking_400(resp.text or '')
                    or (
                        is_local_url(base)
                        and not asks_for_max_completion_tokens(resp.text or '')
                        and not _response_format_400(resp.text or '')
                        and not _stream_only_400(resp.text or '')
                    )
                )
            ):
                stripped = {k: v for k, v in payload.items() if k not in thinking_keys}
                retry_resp = client.post(url, json=stripped, headers=headers)
                if retry_resp.status_code < 400:
                    payload = stripped
                    if is_local_url(base):
                        from backend.core.llm_providers import record_thinking_param_rejection

                        record_thinking_param_rejection(base, model)
                    resp = retry_resp
                elif _rejects_probe_thinking_400(resp.text or ''):
                    payload = stripped
                    resp = retry_resp
            # Relay / Azure / OpenRouter models that require max_completion_tokens on HTTP 400.
            if resp.status_code == 400 and 'max_tokens' in payload and asks_for_max_completion_tokens(resp.text or ''):
                payload = to_max_completion_tokens(payload)
                if payload.get('max_completion_tokens', 0) < PROBE_REASONING_MAX_TOKENS:
                    payload['max_completion_tokens'] = PROBE_REASONING_MAX_TOKENS
                resp = client.post(url, json=payload, headers=headers)
            # Stream-only thinking models (e.g., DashScope qwq-plus) reject stream=False with 400.
            if resp.status_code == 400 and not payload.get('stream') and _stream_only_400(resp.text or ''):
                payload = dict(payload)
                payload['stream'] = True
                for key in ('max_tokens', 'max_completion_tokens'):
                    if key in payload and payload[key] < PROBE_REASONING_MAX_TOKENS:
                        payload[key] = PROBE_REASONING_MAX_TOKENS
                stream_retried = True
                resp = client.post(url, json=payload, headers=headers)
            # Reasoning/hybrid models on non-OpenAI hosts can exhaust PROBE_MAX_TOKENS inside
            # reasoning_content, or emit truncated partial JSON with finish_reason='length'.
            if resp.status_code == 200 and not stream_retried:
                try:
                    first_parsed = resp.json()
                except Exception:  # noqa: BLE001
                    first_parsed = None
                if first_parsed is not None:
                    truncated_json = False
                    if native:
                        try:
                            completed_first = gemini_transport.completion(first_parsed)
                            first_content = _non_stream_completion_text(completed_first)
                            candidates = first_parsed.get('candidates') if isinstance(first_parsed, dict) else None
                            finish_reason = (
                                str(candidates[0].get('finishReason') or '').upper()
                                if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict)
                                else ''
                            )
                            truncated_json = bool(first_content) and not _probe_json_ok(first_content) and finish_reason == 'MAX_TOKENS'
                        except Exception:  # noqa: BLE001
                            truncated_json = False
                    else:
                        choices = first_parsed.get('choices') if isinstance(first_parsed, dict) else None
                        finish_reason = (
                            str(choices[0].get('finish_reason') or '').lower()
                            if isinstance(choices, list) and choices and isinstance(choices[0], dict)
                            else ''
                        )
                        first_content = _non_stream_completion_text(first_parsed)
                        truncated_json = (
                            _non_stream_completion(first_parsed)
                            and not _probe_json_ok(first_content)
                            and finish_reason in ('length', 'max_tokens', 'max_output_tokens')
                        )
                    needs_more_tokens = (
                        (not native and not _non_stream_completion(first_parsed) and _has_reasoning_output(first_parsed))
                        or truncated_json
                    )
                    if needs_more_tokens:
                        if native:
                            gen_cfg = dict(payload.get('generationConfig') or {})
                            if int(gen_cfg.get('maxOutputTokens') or 0) < PROBE_REASONING_MAX_TOKENS:
                                retry_payload = dict(payload)
                                gen_cfg['maxOutputTokens'] = PROBE_REASONING_MAX_TOKENS
                                retry_payload['generationConfig'] = gen_cfg
                                resp = client.post(url, json=retry_payload, headers=headers)
                        else:
                            token_key = 'max_completion_tokens' if 'max_completion_tokens' in payload else 'max_tokens'
                            if int(payload.get(token_key) or 0) < PROBE_REASONING_MAX_TOKENS:
                                retry_payload = dict(payload)
                                retry_payload[token_key] = PROBE_REASONING_MAX_TOKENS
                                resp = client.post(url, json=retry_payload, headers=headers)
            return resp

    try:
        try:
            response = _run_probe(use_env_proxy)
        except httpx.RequestError as first_exc:
            if _should_retry_direct_without_proxy(first_exc, use_env_proxy):
                try:
                    response = _run_probe(False)
                except httpx.RequestError:
                    raise first_exc
            else:
                raise
    except httpx.TimeoutException:
        return _with_detail(_classify(None, '', error_name='TimeoutError'))
    except httpx.RequestError as exc:
        from backend.core.upstream_errors import network_kind_of

        return _with_detail(_classify(None, '', error_name='ConnectionError'), network_kind=network_kind_of(exc))
    status = response.status_code
    text = response.text or ''
    upstream = symbolic_error_code(text[:4000])
    if status == 429:
        return _with_detail(classify_provider_429(text[:4000]), status, upstream_code=upstream)
    if 500 <= status <= 599:
        return _with_detail(_as_type(UpstreamErrorType.UPSTREAM_UNAVAILABLE), status, upstream_code=upstream)
    content_type = (response.headers.get('content-type') or '').lower()
    html = _html_or_classify(response.status_code, text[:4000], content_type)
    if html:
        return _with_detail(html, status, upstream_code=upstream)
    if response.status_code >= 400:
        return _with_detail(_classify(response.status_code, text[:4000]), status, upstream_code=upstream)
    if native:
        try:
            completed = gemini_transport.completion(response.json())
        except (ValueError, KeyError, TypeError):
            return _with_detail(_as_type(UpstreamErrorType.UNKNOWN), status)
        content = _non_stream_completion_text(completed)
        if not content:
            return _with_detail(_as_type(UpstreamErrorType.UNKNOWN), status)
        if not _probe_json_ok(content):
            return _json_incompatible_error(status)
        return None
    if stream_retried:
        streamed = _sse_completion_text(text)
        if not streamed:
            return _with_detail(_as_type(UpstreamErrorType.UNKNOWN), status, upstream_code=upstream)
        if not _probe_json_ok(streamed):
            return _json_incompatible_error(status)
        return None
    # A 200 SSE body used to look like success and then fail every real job.
    if 'text/event-stream' in content_type or text.lstrip().startswith('data:'):
        return _with_detail(_as_type(UpstreamErrorType.UNKNOWN), status, upstream_code=upstream)
    try:
        parsed = response.json()
    except Exception:  # noqa: BLE001 - non-JSON 2xx is not a completion
        return _with_detail(_as_type(UpstreamErrorType.UNKNOWN), status, upstream_code=upstream)
    if not _non_stream_completion(parsed):
        # A genuine 200 completion that emitted reasoning text after the expanded probe budget
        # proves endpoint connectivity and model execution even when visible content was truncated (#695).
        if _has_reasoning_text(parsed):
            return None
        # Some gateways return HTTP 200 with an error envelope and no choices.
        classified = _classify(None, text[:4000])
        if classified.error_type is UpstreamErrorType.UNKNOWN:
            classified = _as_type(UpstreamErrorType.UNKNOWN)
        return _with_detail(classified, status, upstream_code=symbolic_error_code(parsed) or upstream)
    if not _probe_json_ok(_non_stream_completion_text(parsed)):
        return _json_incompatible_error(status)
    return None

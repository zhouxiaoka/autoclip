"""Settings-page provider access check: GET /models, plus a tiny call for chat models.

Image/audio connections check account model access without paid generation. They
must list the selected model; a public catalog is never proof of account access.

Save may persist a failed result (marked red). Generation blocks failed checks,
but permits transient errors. Never returns keys or provider error text.

HTTP failures go through ``classify_upstream_error``; the returned
``hint_key`` is the official catalog sentence. Local remaps (console host,
HTML, GET /models 404) use ``hint_key_for`` of the same enum.

A followed visual-understanding model without vision is a local capability
miss (``vision_unsupported``), not an upstream class: save stays allowed.

Custom, local, and user-supplied OpenAI-compatible addresses treat ``/models``
as advisory. A name missing from a successful list is ``warning``; the chat
probe can still be ok. Cover and transcription still require that name
(``model_not_found``) when the list succeeded. A 404 or unsupported ``/models``
does not fail those addresses by itself. Official cloud providers keep a hard
failure when ``/models`` itself fails.
"""
from __future__ import annotations

from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Literal, Optional
from urllib.parse import urlparse

from backend.core.llm_providers import is_local_url, uses_max_completion_tokens
from backend.core.llm_telemetry import hostname_of_base_url
from backend.core.provider_endpoint import (
    hint_provider_for_key,
    is_console_host,
    looks_like_html,
    normalize_provider_base_url,
)
from backend.core.upstream_errors import (
    UPSTREAM_ERROR_TYPES,
    ClassifiedUpstreamError,
    UpstreamErrorType,
    classify_provider_429,
    classify_upstream_error,
    hint_key_for,
    is_retryable,
)
from backend.services import ai_model_settings as ai_models

from backend.core.provider_model_fetch import AccountModelList, list_account_models
from backend.core.provider_model_fetch import get_models as fetch_account_models

PROBE_MAX_TOKENS = 16
PROBE_REASONING_MAX_TOKENS = 256
PROBE_TIMEOUT = 20.0
LOCAL_PROBE_TIMEOUT = 45.0

# E6: local model server (Ollama / LM Studio) not running -> connection refused on a local URL.
LOCAL_SERVICE_DOWN_HINT_KEY = '连不上本机模型服务。请先启动 Ollama（或 LM Studio），确认地址和端口正确后再点测试。'
# D2: selected name absent from a successful /models list. Non-blocking; also the i18n key.
MODEL_NOT_LISTED_WARNING = '这个模型名不在服务器的模型列表里。请改选列表中已有的模型，否则后面生成时可能会失败。'
VISION_BLOCK_MESSAGE = '画面理解使用的模型不能看图。请到「设置 → 服务商与模型」换一个能看图的模型后再生成。'

# Local capability miss: an image/T2I id bound to the analysis (or vision) slot.
IMAGE_MODEL_IN_ANALYSIS = 'image_model_in_analysis'
# Fixed twenty-locale i18n key — never embed a model id (that would break non-zh locales).
IMAGE_MODEL_IN_ANALYSIS_HINT = '该模型是生图模型，只能用于封面，不能做分析。'

# Local capability miss: model answered HTTP 200 but could not return valid structured JSON.
JSON_INCOMPATIBLE = 'json_incompatible'
JSON_INCOMPATIBLE_HINT = '当前模型未能稳定返回结构化 JSON，建议一键切换为推荐模型后再生成。'
PROBE_JSON_PROMPT = 'Reply with ONLY valid JSON: {"ok":true}'


def image_model_in_analysis_hint(model: str = '', recommend: str = '') -> str:
    """Fixed catalog sentence. Put recommend in ValidationResult.recommended['analysis'];
    frontend composes with analysisImageMisconfigCopy(model, recommend).
    """
    return IMAGE_MODEL_IN_ANALYSIS_HINT


def _recommended_analysis_model(connection: ai_models.Connection) -> str:
    try:
        from backend.services.model_settings_source import recommended_model
        return recommended_model(connection.provider, 'analysis') or ''
    except Exception:
        return ''


@dataclass
class ValidationResult:
    ok: bool
    result: str
    error_type: str = ''
    hint_key: str = ''
    key_hint: Optional[str] = None
    normalized_base_url: str = ''
    base_url_host: str = ''
    model_ids: list[str] = field(default_factory=list)
    recommended: dict[str, list[str]] = field(default_factory=dict)
    truncated: bool = False
    message_key: str = ''
    # Telemetry: closed-set code and integer upstream status only (no URL/key/body).
    http_status: Optional[int] = None
    network_kind: str = ''
    empty_key: bool = False
    # Symbolic upstream error.code / type, when the body had one. Not a message.
    upstream_code: str = ''
    # Non-blocking. Empty when the test has nothing extra to say.
    warning: str = ''
    # F2 trial-run probe (None when probe_kind=quick / not run).
    probe_kind: str = 'quick'
    trial_context_ok: Optional[bool] = None
    trial_rate_limited: Optional[bool] = None
    trial_json_ok: Optional[bool] = None
    trial_avg_ms: Optional[int] = None
    trial_estimate_requests: Optional[int] = None
    trial_estimate_minutes: Optional[float] = None
    trial_passed: Optional[bool] = None
    trial_failure_reason: str = ''
    trial_failure_status: Optional[int] = None
    # Capability miss that is not an UpstreamErrorType (vision_unsupported / image_model_in_analysis).
    # Carried as error_code while error_type stays 'unknown' so sanitize + known_validation_type keep it.
    capability_error_code: str = ''
    # When a preset default model returned model_not_found and validation succeeded via a live fallback model.
    validated_model: str = ''

    @property
    def error_code(self) -> str:
        if self.ok:
            return ''
        if self.capability_error_code:
            return self.capability_error_code
        from backend.core.connection_test_codes import connection_test_error_code
        return connection_test_error_code(self.error_type, http_status=self.http_status,
                                          network_kind=self.network_kind, empty_key=self.empty_key,
                                          upstream_code=self.upstream_code)

    def as_api(self) -> dict:
        from backend.core.connection_test_codes import safe_http_status
        return {
            'error_code': self.error_code,
            'http_status': safe_http_status(self.http_status),
            'success': self.ok,
            'ok': self.ok,
            'result': self.result,
            'error_type': self.error_type,
            'hint_key': self.hint_key,
            'key_hint': self.key_hint,
            'normalized_base_url': self.normalized_base_url,
            'base_url_host': self.base_url_host,
            'models': self.model_ids,
            'recommended': {key: list(value) for key, value in self.recommended.items()},
            'truncated': self.truncated,
            'message_key': self.message_key,
            'warning': self.warning,
            'probe_kind': self.probe_kind,
            'trial_context_ok': self.trial_context_ok,
            'trial_rate_limited': self.trial_rate_limited,
            'trial_json_ok': self.trial_json_ok,
            'trial_avg_ms': self.trial_avg_ms,
            'trial_estimate_requests': self.trial_estimate_requests,
            'trial_estimate_minutes': self.trial_estimate_minutes,
            'trial_passed': self.trial_passed,
            'trial_failure_reason': self.trial_failure_reason,
            'trial_failure_status': safe_http_status(self.trial_failure_status),
            **({'validated_model': self.validated_model} if self.validated_model else {}),
        }


def _host(base: str) -> str:
    return hostname_of_base_url(base) or 'unknown'


def _as_type(error_type: str | UpstreamErrorType) -> ClassifiedUpstreamError:
    typed = error_type if isinstance(error_type, UpstreamErrorType) else (
        UpstreamErrorType(error_type) if error_type in UPSTREAM_ERROR_TYPES else UpstreamErrorType.UNKNOWN
    )
    return ClassifiedUpstreamError(
        error_type=typed,
        retryable=is_retryable(typed),
        hint_key=hint_key_for(typed),
    )


def _classify(status: int | None, body: str | None = None, *, error_name: str | None = None) -> ClassifiedUpstreamError:
    return classify_upstream_error(status, body, error_name=error_name)


def _failed(
    classified: ClassifiedUpstreamError | str | UpstreamErrorType,
    base: str,
    key_hint: Optional[str],
    models: Optional[list[str]] = None,
    *,
    recommended: Optional[dict[str, list[str]]] = None,
    truncated: bool = False,
    message_key: str = '',
    http_status: Optional[int] = None,
    network_kind: str = '',
) -> ValidationResult:
    if not isinstance(classified, ClassifiedUpstreamError):
        classified = _as_type(classified)
    return ValidationResult(
        http_status=http_status, network_kind=network_kind,
        upstream_code=getattr(classified, 'upstream_code', '') or '',
        capability_error_code=getattr(classified, 'capability_error_code', '') or '',
        ok=False, result='transient' if classified.retryable else 'failed',
        error_type=classified.error_type.value,
        hint_key=classified.hint_key,
        key_hint=key_hint, normalized_base_url=base, base_url_host=_host(base), model_ids=models or [],
        recommended=recommended or {}, truncated=truncated, message_key=message_key,
    )


def _ok(
    base: str,
    key_hint: Optional[str],
    models: list[str],
    *,
    recommended: Optional[dict[str, list[str]]] = None,
    truncated: bool = False,
    message_key: str = '',
    warning: str = '',
) -> ValidationResult:
    return ValidationResult(
        ok=True, result='ok', key_hint=key_hint,
        normalized_base_url=base, base_url_host=_host(base), model_ids=models,
        recommended=recommended or {}, truncated=truncated, message_key=message_key,
        warning=warning,
    )


def _html_or_classify(status: int, text: str, content_type: str) -> ClassifiedUpstreamError | None:
    if 'text/html' in content_type or looks_like_html(text):
        classified = _classify(status, text)
        return classified if classified.error_type is UpstreamErrorType.BAD_ENDPOINT else _as_type(UpstreamErrorType.BAD_ENDPOINT)
    return None


def _get_models(base: str, api_key: str, provider: str = 'compatible', *, options=None):
    models, error, fetched = fetch_account_models(base, api_key, provider,
        **({'extra_headers': options['http_headers']} if options and options.get('http_headers') else {}))
    return models, error, fetched


@dataclass(frozen=True)
class _ProbeClassified(ClassifiedUpstreamError):
    """Classified probe failure plus telemetry-only integer status / network kind."""
    http_status: Optional[int] = None
    network_kind: str = ''
    upstream_code: str = ''
    capability_error_code: str = ''


def _with_detail(
    classified: ClassifiedUpstreamError,
    http_status=None,
    network_kind='',
    upstream_code='',
    capability_error_code='',
) -> ClassifiedUpstreamError:
    return _ProbeClassified(
        error_type=classified.error_type,
        retryable=classified.retryable,
        hint_key=classified.hint_key,
        http_status=http_status,
        network_kind=network_kind,
        upstream_code=upstream_code or '',
        capability_error_code=capability_error_code or '',
    )


def _json_incompatible_error(http_status: Optional[int] = 200) -> ClassifiedUpstreamError:
    return _ProbeClassified(
        error_type=UpstreamErrorType.UNKNOWN,
        retryable=False,
        hint_key=JSON_INCOMPATIBLE_HINT,
        http_status=http_status,
        capability_error_code=JSON_INCOMPATIBLE,
    )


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


def _non_stream_completion_text(payload: Any) -> str:
    if not isinstance(payload, dict) or payload.get('error'):
        return ''
    choices = payload.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ''
    return _completion_text(choices[0].get('message'))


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
        for token in ('enable_thinking', 'thinking', 'think', 'reasoning_effort', 'reasoning', 'extra_body', 'unrecognized', 'unknown parameter', 'unknown field', 'unsupported')
    )


def _stream_only_400(text: str) -> bool:
    blob = (text or '').lower()
    return 'stream' in blob and any(
        token in blob for token in ('only support', 'must be true', 'stream mode', 'streaming is required', 'requires stream')
    )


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
    from backend.core.llm_providers import (
        _ollama_thinking_chat_kwargs,
        asks_for_max_completion_tokens,
        guarded_chat_kwargs,
        http_chat_body,
        to_max_completion_tokens,
        token_param_kwargs,
    )
    from backend.core.provider_model_fetch import _should_retry_direct_without_proxy
    from backend.core.upstream_errors import symbolic_error_code
    from backend.core import gemini_transport
    from backend.core.llm_providers import gemini_low_thinking_kwargs
    native = gemini_transport.is_official_gemini(provider, base)
    gemini_hint = gemini_low_thinking_kwargs(model) if native else {}
    tokens = (
        PROBE_REASONING_MAX_TOKENS
        if (uses_max_completion_tokens(model, base) or bool(gemini_hint.get('thinking_level')))
        else PROBE_MAX_TOKENS
    )
    from backend.core.custom_request_options import apply_chat_options
    payload = http_chat_body(token_param_kwargs(model, base, _ollama_thinking_chat_kwargs(base, guarded_chat_kwargs(base, apply_chat_options({
        'model': model,
        'messages': [{'role': 'user', 'content': PROBE_JSON_PROMPT}],
        'max_tokens': tokens,
    }, options or {})))))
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
                stripped_native = {**payload, 'generationConfig': gen_cfg} if gen_cfg else {k: v for k, v in payload.items() if k != 'generationConfig'}
                retry_resp = client.post(url, json=stripped_native, headers=headers)
                if retry_resp.status_code < 400:
                    payload = stripped_native
                    resp = retry_resp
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


def _is_loopback_url(url: str | None) -> bool:
    """only this machine counts. LAN IPs, link-local and ``.local`` gateways are
    remote self-hosted services, so "start local Ollama" would mislead there. (Proxy
    bypass still uses the wider ``is_local_url``.)"""
    if not url:
        return False
    try:
        from urllib.parse import urlparse
        import ipaddress
        host = (urlparse(url).hostname or '').lower().rstrip('.')
    except Exception:  # noqa: BLE001
        return False
    if host == 'localhost' or host.endswith('.localhost'):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _local_service_down(result: ValidationResult, base: str) -> ValidationResult:
    if not result.ok and result.error_type == UpstreamErrorType.CONNECTION.value and _is_loopback_url(base):
        result.hint_key = LOCAL_SERVICE_DOWN_HINT_KEY
    return result


def _custom_or_local_compat(connection: ai_models.Connection, base: str) -> bool:
    """Addresses where ``/models`` is advisory: custom compat, Ollama, LM Studio, localhost.

    Official cloud presets keep a hard failure when the list endpoint itself fails.
    A user-supplied OpenAI-compatible base URL (a relay pasted onto a preset) is included.
    """
    provider = (connection.provider or '').strip().lower()
    if provider in {'compatible', 'ollama', 'lmstudio'} or is_local_url(base):
        return True
    from backend.core.provider_presets import get_provider
    preset = get_provider(provider)
    if preset is None:
        return False
    if preset.local_compat_remap or preset.protocol == 'local':
        return True
    return (connection.base_url_source or '') == 'user' and preset.protocol == 'openai-completions'


def _models_unsupported(error: ClassifiedUpstreamError, fetched: Any) -> bool:
    """``/models`` 404, HTML, or a method the gateway does not implement.

    Auth, quota, rate limit, and connection failures are still real test failures.
    """
    if error.error_type is UpstreamErrorType.BAD_ENDPOINT:
        return True
    status = int(getattr(fetched, 'http_status', 0) or 0)
    return error.error_type is UpstreamErrorType.UNKNOWN and status in {404, 405, 501}


def validate_connection(
    connection: ai_models.Connection, model: str,
    *, purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
) -> ValidationResult:
    # Analysis/vision chat probe must never fire for a pure image/T2I id (#565).
    if purpose == 'analysis':
        from backend.core.model_catalog import is_image_model
        if is_image_model(model):
            recommend = _recommended_analysis_model(connection)
            base = ''
            try:
                base = ai_models.chat_endpoint(connection, model or 'unused')['base_url']
            except Exception:
                base = connection.base_url or ''
            return ValidationResult(
                ok=False,
                result='failed',
                # Like vision_unsupported: persistable upstream class is 'unknown'; code carries the miss.
                error_type='unknown',
                hint_key=IMAGE_MODEL_IN_ANALYSIS_HINT,
                recommended={'analysis': [recommend]} if recommend else {},
                capability_error_code=IMAGE_MODEL_IN_ANALYSIS,
                normalized_base_url=base,
                base_url_host=_host(base) if base else '',
                empty_key=False,
                # No trial lights: leave trial_* as None so the UI only shows validationCopy.
                probe_kind='quick',
            )
    resolved = ai_models.resolve_secret(connection, ai_models.for_editing())
    result = _validate_resolved(resolved, model, purpose=purpose)
    result.empty_key = False if resolved.provider == 'chatgpt_subscription' else not (resolved.api_key or '').strip()
    return _local_service_down(result, result.normalized_base_url)


def _validate_chatgpt_subscription(
    resolved: ai_models.Connection,
    model: str,
    *,
    purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
) -> ValidationResult:
    from backend.core.openai_responses_transport import (
        ResponsesTransportError,
        call_responses_stream,
        probe_vision_support,
    )
    from backend.services import chatgpt_siwc

    base = chatgpt_siwc.get_config().api_base
    if purpose in ('cover', 'transcription'):
        return ValidationResult(
            ok=False,
            result='failed',
            error_type='permission_denied',
            hint_key='ChatGPT 订阅不支持 AI 生图封面或云端转写，请使用本地转写与默认排版封面，或改用标准 API Key',
            normalized_base_url=base,
            base_url_host=_host(base),
            empty_key=False,
            probe_kind='quick',
        )
    try:
        items = chatgpt_siwc.list_models(resolved.id)
        models = [item['id'] for item in items if item.get('id')]
    except chatgpt_siwc.SIWCError as exc:
        err_type = (
            UpstreamErrorType.INSUFFICIENT_QUOTA
            if exc.code == 'subscription_quota'
            else UpstreamErrorType.INVALID_KEY
            if exc.code in ('subscription_reconnect', 'access_denied')
            else UpstreamErrorType.CONNECTION
        )
        return _failed(_as_type(err_type), base, None, [], http_status=exc.http_status)

    selected = (model or '').strip() or (models[0] if models else '')
    if not selected:
        return _failed(UpstreamErrorType.MODEL_NOT_FOUND, base, None, models)

    try:
        siwc_res = call_responses_stream(
            api_base=base,
            model=selected,
            input_messages=[{'role': 'user', 'content': PROBE_JSON_PROMPT}],
            token_provider=lambda force: chatgpt_siwc.ensure_access_token(resolved.id, force_refresh=force),
            timeout=20.0,
        )
    except (chatgpt_siwc.SIWCError, ResponsesTransportError) as exc:
        if exc.code == 'subscription_quota':
            classified = _as_type(UpstreamErrorType.INSUFFICIENT_QUOTA)
        elif exc.code == 'subscription_reconnect':
            classified = _as_type(UpstreamErrorType.INVALID_KEY)
        elif exc.code in ('access_denied', 'permission_denied'):
            classified = _as_type(UpstreamErrorType.PERMISSION_DENIED)
        elif exc.code == 'model_not_found':
            classified = _as_type(UpstreamErrorType.MODEL_NOT_FOUND)
        elif exc.code == 'timeout':
            classified = _as_type(UpstreamErrorType.TIMEOUT)
        elif exc.code == 'upstream_transient':
            classified = _as_type(UpstreamErrorType.UPSTREAM_UNAVAILABLE)
        elif exc.code in ('network_error', 'stream_interrupted'):
            classified = _as_type(UpstreamErrorType.CONNECTION)
        else:
            raw_body = getattr(exc, 'body', None)
            classified = classify_upstream_error(exc.http_status, raw_body)
            if classified.error_type is UpstreamErrorType.UNKNOWN and exc.http_status is None:
                classified = _as_type(UpstreamErrorType.UNKNOWN)
        upstream_code = getattr(exc, 'upstream_code', '') or (exc.code if exc.code not in ('upstream_error',) else '')
        return _failed(
            _with_detail(classified, http_status=exc.http_status, upstream_code=upstream_code),
            base,
            None,
            models,
            http_status=exc.http_status,
        )

    if not _probe_json_ok(getattr(siwc_res, 'content', '') or ''):
        alternatives = [m for m in models if m != selected][:3]
        return _failed(
            _json_incompatible_error(200),
            base,
            None,
            models,
            recommended={'analysis': alternatives} if alternatives else {},
            http_status=200,
        )

    # Best-effort 1x1 vision probe; never blocks validation.
    try:
        token = chatgpt_siwc.ensure_access_token(resolved.id)
        probe_vision_support(access_token=token, model=selected, api_base=base, timeout=10.0)
    except Exception:  # noqa: BLE001
        pass

    result = _ok(base, None, models)
    result.validated_model = selected
    result.empty_key = False
    return result


def _validate_resolved(
    resolved: ai_models.Connection, model: str,
    *, purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
) -> ValidationResult:
    if resolved.provider == 'chatgpt_subscription':
        return _validate_chatgpt_subscription(resolved, model, purpose=purpose)
    hint = hint_provider_for_key(resolved.api_key)
    if hint == resolved.provider:
        hint = None
    if resolved.provider == 'compatible' and resolved.base_url:
        normalized = normalize_provider_base_url(resolved.base_url, resolved.provider)
        base = normalized.url
        if 'console_host' in normalized.warnings:
            return _failed(UpstreamErrorType.BAD_ENDPOINT, base, hint)
    else:
        base = ai_models.chat_endpoint(resolved, model or 'unused')['base_url']
    if purpose == 'cover' and resolved.image_base_url:
        base = ai_models.image_endpoint(resolved)['base_url']
    host = urlparse(base).hostname or ''
    if is_console_host(host):
        return _failed(UpstreamErrorType.BAD_ENDPOINT, base, hint)
    if resolved.provider == 'compatible' and not base:
        return _failed(UpstreamErrorType.BAD_ENDPOINT, base, hint)
    api_key = resolved.api_key or ''
    from backend.core.custom_request_options import request_options
    options = request_options(resolved)
    models, models_error, fetched = _get_models(base, api_key, resolved.provider, **({'options': options} if options else {}))
    list_known = models_error is None
    advisory = _custom_or_local_compat(resolved, base)
    if models_error and advisory and _models_unsupported(models_error, fetched):
        # Gateways that omit /models: keep the chat probe (or, for image/audio, do not
        # fail the test solely because the list URL is missing).
        models_error = None
        list_known = False
        extras = dict(recommended={}, truncated=False, message_key='')
    else:
        extras = dict(recommended=fetched.recommended, truncated=fetched.truncated, message_key=fetched.message_key)
    if models_error:
        return _failed(models_error, base, hint, models, **extras,
                       http_status=getattr(fetched, 'http_status', 0) or None, network_kind=getattr(fetched, 'network_kind', ''))
    if not (model or '').strip():
        return _failed(UpstreamErrorType.MODEL_NOT_FOUND, base, hint, models, **extras)
    selected = model.strip()
    if purpose in ('cover', 'transcription'):
        # Check authenticated account access, not paid image/audio generation. Never
        # send non-chat models to chat/completions or infer access from a catalog.
        # Bailian's three adapted sync ASR models are omitted from /models but still
        # transcribe, so a successful list fetch is enough for those ids.
        # A missing list endpoint is not that check: do not hard-fail solely for it.
        from backend.core.asr_model_catalog import DASHSCOPE_SYNC
        adapted = purpose == 'transcription' and resolved.provider == 'dashscope' and selected in DASHSCOPE_SYNC
        if selected not in models and not adapted:
            if not list_known:
                return _ok(base, hint, models, **extras)
            return _failed(UpstreamErrorType.MODEL_NOT_FOUND, base, hint, models, **extras)
        return _ok(base, hint, models, **extras)
    # Analysis: a successful list that omits the name is a warning. The chat probe
    # still decides ok/failed. Cover/transcription keep MODEL_NOT_FOUND above.
    warning = ''
    if list_known and not fetched.truncated and advisory and selected not in models:
        warning = MODEL_NOT_LISTED_WARNING
    probe_error = _probe(base, api_key, selected, provider=resolved.provider, **({'options': options} if options else {}))
    validated_model = ''
    probe_capability_code = getattr(probe_error, 'capability_error_code', '') if probe_error else ''
    probe_http_status = getattr(probe_error, 'http_status', None) if probe_error else None
    is_auto_healable_failure = bool(
        probe_error
        and (
            probe_error.error_type in (
                UpstreamErrorType.MODEL_NOT_FOUND,
                UpstreamErrorType.BAD_ENDPOINT,
                UpstreamErrorType.PERMISSION_DENIED,
                UpstreamErrorType.INSUFFICIENT_QUOTA,
                UpstreamErrorType.RATE_LIMITED,
                UpstreamErrorType.UPSTREAM_UNAVAILABLE,
                UpstreamErrorType.TIMEOUT,
            )
            or probe_capability_code == JSON_INCOMPATIBLE
            or probe_http_status == 400
        )
    )
    if is_auto_healable_failure and list_known and models:
        from backend.core.provider_presets import get_provider
        preset = get_provider(resolved.provider)
        preset_defaults = {preset.default_model, *(preset.candidates.get('analysis') or ())} if preset else set()
        preset_defaults.discard('')
        recommended_analysis = list(extras.get('recommended', {}).get('analysis') or [])
        auto_eligible = preset_defaults | set(recommended_analysis)
        if selected in auto_eligible:
            live_candidates: list[str] = []
            for m in recommended_analysis:
                if m in models and m != selected and m not in live_candidates:
                    live_candidates.append(m)
            from backend.core import gemini_transport
            if gemini_transport.is_official_gemini(resolved.provider, base):
                from backend.core.llm_providers import gemini_fallback_candidates
                # Prefer fast, active 3.x fallback tiers ahead of retired 2.5-flash when probing.
                if 'gemini-2.5-flash' in live_candidates:
                    live_candidates.remove('gemini-2.5-flash')
                for m in gemini_fallback_candidates(selected, probe_http_status or 404):
                    if m in models and m != selected and m not in live_candidates:
                        live_candidates.append(m)
                for m in ('gemini-3.5-flash-lite', 'gemini-3.8-flash'):
                    if m in models and m != selected and m not in live_candidates:
                        live_candidates.append(m)
            if preset and preset.default_model and preset.default_model in models and preset.default_model != selected and preset.default_model not in live_candidates:
                live_candidates.append(preset.default_model)
            if not live_candidates:
                live_candidates = [m for m in models if m != selected][:2]
            for fallback_model in live_candidates[:6]:
                fb_err = _probe(base, api_key, fallback_model, provider=resolved.provider, **({'options': options} if options else {}))
                if fb_err is None:
                    probe_error = None
                    validated_model = fallback_model
                    warning = ''
                    break
    if probe_error:
        # Provide actionable same-provider alternatives (excluding the failed model) for 1-click autofix.
        rec = dict(extras.get('recommended') or {})
        existing_analysis = [m for m in (rec.get('analysis') or []) if m != selected]
        if not existing_analysis:
            from backend.core.provider_presets import candidates_for
            preset_pool = [m for m in candidates_for(resolved.provider, 'analysis') if m != selected]
            if list_known and models:
                model_set = set(models)
                live_pool = [m for m in preset_pool if m in model_set]
                if not live_pool:
                    from backend.core.model_catalog import is_image_model, is_non_chat_family
                    live_pool = [m for m in models if m != selected and not is_image_model(m) and not is_non_chat_family(m)]
                existing_analysis = live_pool[:3]
            else:
                existing_analysis = preset_pool[:3]
        if existing_analysis:
            rec['analysis'] = existing_analysis
        else:
            rec.pop('analysis', None)
        extras = {**extras, 'recommended': rec}
        return _failed(probe_error, base, hint, models, **extras,
                       http_status=getattr(probe_error, 'http_status', None),
                       network_kind=getattr(probe_error, 'network_kind', ''))
    ok_res = _ok(base, hint, models, **extras, warning=warning)
    if validated_model:
        ok_res.validated_model = validated_model
    return ok_res


def resolve_fetch_base(connection: ai_models.Connection) -> tuple[str, Optional[ClassifiedUpstreamError]]:
    """Same address rules as ``validate_connection``, without the chat probe."""
    if connection.provider == 'compatible' and connection.base_url:
        normalized = normalize_provider_base_url(connection.base_url)
        if 'console_host' in normalized.warnings:
            return normalized.url, _as_type(UpstreamErrorType.BAD_ENDPOINT)
        return normalized.url, None
    base = ai_models.chat_endpoint(connection, 'unused')['base_url']
    if is_console_host(urlparse(base).hostname or ''):
        return base, _as_type(UpstreamErrorType.BAD_ENDPOINT)
    if connection.provider == 'compatible' and not base:
        return base, _as_type(UpstreamErrorType.BAD_ENDPOINT)
    return base, None


def fetch_list_for_connection(connection: ai_models.Connection, *, http=None) -> AccountModelList:
    """Custom-provider / settings 'fetch list': ``/models`` + preset intersection."""
    resolved = ai_models.resolve_secret(connection, ai_models.for_editing())
    if resolved.provider == 'chatgpt_subscription':
        from backend.services import chatgpt_siwc
        base = chatgpt_siwc.get_config().api_base
        try:
            items = chatgpt_siwc.list_models(resolved.id)
            ids = [item['id'] for item in items if item.get('id')]
            return AccountModelList(
                ok=True,
                source='account',
                models=ids,
                recommended={'analysis': ids[:3]} if ids else {},
                base_url_host=_host(base),
            )
        except chatgpt_siwc.SIWCError as exc:
            from backend.core.provider_model_fetch import FETCH_LIST_FAILED
            return AccountModelList(
                ok=False,
                source='empty',
                error_type='invalid_key' if exc.code == 'subscription_reconnect' else 'connection',
                hint_key=exc.message,
                message_key=FETCH_LIST_FAILED,
                base_url_host=_host(base),
            )
    base, pre = resolve_fetch_base(resolved)
    if pre:
        from backend.core.provider_model_fetch import FETCH_LIST_FAILED
        return AccountModelList(
            ok=False,
            source='empty',
            error_type=pre.error_type.value,
            hint_key=pre.hint_key,
            message_key=FETCH_LIST_FAILED,
            base_url_host=_host(base),
        )
    return list_account_models(
        base_url=base,
        api_key=resolved.api_key or '',
        provider=resolved.provider,
        http=http,
        **({'extra_headers': resolved.http_headers} if resolved.http_headers else {}),
    )


# ---------------------------------------------------------------------------
# F2: trial run — real step1 outline prompt + sample SRT, 3× JSON checks
# ---------------------------------------------------------------------------

TRIAL_ATTEMPTS = 3
TRIAL_GAP_SEC = 1.0
TRIAL_TIMEOUT = 90.0
TRIAL_MAX_TOKENS = 2048
TRIAL_REASONING_MAX_TOKENS = 4096
# ~30 min CN speech transcript size used for the estimate line.
TRIAL_ESTIMATE_30MIN_CHARS = 10_000
_TRIAL_JSON_SUFFIX = (
    "\n\n【试跑输出约束】请只输出一个 JSON 对象，不要 Markdown 代码块，不要解释。"
    "格式：{\"topics\":[{\"title\":\"话题名\",\"subtopics\":[\"子话题1\",\"子话题2\"]}]}。"
)

_PROMPTS_DIR = Path(__file__).resolve().parents[1] / 'prompts'
_OUTLINE_PROMPT_PATH = Path(__file__).resolve().parents[1] / 'prompt' / '大纲.txt'


def _load_trial_sample(*, language: str = 'zh') -> str:
    name = 'trial_sample_zh.srt' if language != 'en' else 'trial_sample_en.srt'
    path = _PROMPTS_DIR / name
    if not path.is_file():
        # Fallback: tiny inline stub so tests without fixtures still exercise the path.
        return "1\n00:00:00,000 --> 00:00:03,000\n试跑样例字幕。\n"
    return path.read_text(encoding='utf-8')


def _load_outline_prompt() -> str:
    if _OUTLINE_PROMPT_PATH.is_file():
        return _OUTLINE_PROMPT_PATH.read_text(encoding='utf-8')
    return (
        "你是视频大纲分析师。根据输入字幕提取话题大纲。"
        "输入为 JSON：{\"text\": \"...\"}。"
    )


def _srt_plain_text(srt: str) -> str:
    """Strip indices and timestamps; keep dialogue lines for the outline input."""
    lines: list[str] = []
    for raw in srt.splitlines():
        line = raw.strip()
        if not line or line.isdigit():
            continue
        if '-->' in line:
            continue
        lines.append(line)
    return '\n'.join(lines)


def _parse_trial_json(text: str) -> bool:
    """True when the body is parseable JSON with at least one topic title."""
    from backend.services.studio.intelligence import decode_json
    raw = (text or '').strip()
    if not raw:
        return False
    try:
        data = decode_json(raw)
    except Exception:  # noqa: BLE001
        return False
    if isinstance(data, list):
        return any(isinstance(item, dict) and isinstance(item.get('title'), str) and item['title'].strip() for item in data)
    if isinstance(data, dict):
        topics = data.get('topics') or data.get('outline') or data.get('outlines')
        if isinstance(topics, list):
            return any(isinstance(item, dict) and isinstance(item.get('title'), str) and item['title'].strip() for item in topics)
        if isinstance(data.get('title'), str) and data['title'].strip():
            return True
    return False


def _is_context_error(status: int | None, body: str) -> bool:
    blob = (body or '').lower()
    if 'context_length' in blob or 'maximum context' in blob or 'context window' in blob:
        return True
    if 'too many tokens' in blob or 'token limit' in blob:
        return True
    return False


def _trial_estimate(avg_ms: int) -> tuple[int, float]:
    """N chunks for ~30 min material; M minutes = avg_ms × N / concurrency / 60000."""
    import math
    try:
        from backend.pipeline.settings import effective_chunk_size
        chunk = max(1000, int(effective_chunk_size()))
    except Exception:  # noqa: BLE001
        chunk = 5000
    try:
        from backend.pipeline.concurrency import workers
        concurrency = max(1, int(workers()))
    except Exception:  # noqa: BLE001
        concurrency = 4
    n = max(1, math.ceil(TRIAL_ESTIMATE_30MIN_CHARS / chunk))
    minutes = round((avg_ms * n / concurrency) / 60_000, 1)
    return n, minutes


def _response_format_400(text: str) -> bool:
    blob = (text or '').lower()
    return any(token in blob for token in ('response_format', 'json_object', 'structured output', 'structured_output'))


def _trial_once(base: str, api_key: str, model: str, full_input: str, provider: str = 'compatible', *, options=None, connection_id: str = 'chatgpt_subscription') -> dict:
    """One chat completion for the trial. Returns timing + classification flags."""
    import time
    if provider == 'chatgpt_subscription':
        from backend.core.openai_responses_transport import ResponsesTransportError, call_responses_stream
        from backend.services import chatgpt_siwc

        started = time.monotonic()
        try:
            res = call_responses_stream(
                api_base=base,
                model=model,
                input_messages=[{'role': 'user', 'content': full_input}],
                token_provider=lambda force: chatgpt_siwc.ensure_access_token(connection_id, force_refresh=force),
                timeout=TRIAL_TIMEOUT,
            )
            ms = int((time.monotonic() - started) * 1000)
            json_ok = _parse_trial_json(res.content)
            return {
                'ms': ms,
                'ok_http': True,
                'context_error': False,
                'rate_limited': False,
                'json_ok': json_ok,
                'status': 200,
                'failure_reason': '' if json_ok else 'invalid_json',
            }
        except (chatgpt_siwc.SIWCError, ResponsesTransportError) as exc:
            ms = int((time.monotonic() - started) * 1000)
            return {
                'ms': ms,
                'ok_http': False,
                'context_error': False,
                'rate_limited': exc.code == 'subscription_quota' or exc.http_status == 429,
                'json_ok': False,
                'status': exc.http_status,
                'failure_reason': 'timeout' if exc.code == 'timeout' else ('http_error' if exc.http_status else 'connection'),
            }
    import httpx
    from backend.core.llm_providers import (
        _ollama_thinking_chat_kwargs,
        asks_for_max_completion_tokens,
        guarded_chat_kwargs,
        http_chat_body,
        to_max_completion_tokens,
        token_param_kwargs,
    )

    from backend.core.custom_request_options import apply_chat_options
    payload = http_chat_body(token_param_kwargs(model, base, _ollama_thinking_chat_kwargs(base, guarded_chat_kwargs(base, apply_chat_options({
        'model': model,
        'messages': [{'role': 'user', 'content': full_input}],
        'max_tokens': TRIAL_MAX_TOKENS,
    }, options or {})))))
    payload['stream'] = False
    # Prefer JSON object mode when the gateway understands it; ignore 400 and retry once without.
    payload['response_format'] = {'type': 'json_object'}
    url = base.rstrip('/') + '/chat/completions'
    headers = _chat_headers(api_key, options)
    from backend.core import gemini_transport
    native = gemini_transport.is_official_gemini(provider, base)
    if native:
        from backend.core.llm_providers import gemini_low_thinking_kwargs
        for k, v in gemini_low_thinking_kwargs(model).items():
            payload.setdefault(k, v)
        url, headers, payload = gemini_transport.request(base, api_key, payload)
    from backend.core.provider_model_fetch import _should_retry_direct_without_proxy
    started = time.monotonic()
    use_env_proxy = not is_local_url(base)

    def _run_trial_http(trust_env: bool):
        nonlocal payload
        with httpx.Client(timeout=TRIAL_TIMEOUT, trust_env=trust_env) as client:
            resp = client.post(url, json=payload, headers=headers)
            if (
                native
                and resp.status_code == 400
                and isinstance(payload.get('generationConfig'), dict)
                and 'thinkingConfig' in payload['generationConfig']
                and _rejects_probe_thinking_400(resp.text or '')
            ):
                gen_cfg = {k: v for k, v in payload['generationConfig'].items() if k != 'thinkingConfig'}
                stripped_native = {**payload, 'generationConfig': gen_cfg} if gen_cfg else {k: v for k, v in payload.items() if k != 'generationConfig'}
                retry_resp = client.post(url, json=stripped_native, headers=headers)
                if retry_resp.status_code < 400:
                    payload = stripped_native
                    resp = retry_resp
            if resp.status_code == 400 and 'max_tokens' in payload and asks_for_max_completion_tokens(resp.text or ''):
                payload = to_max_completion_tokens(payload)
                resp = client.post(url, json=payload, headers=headers)
            if resp.status_code == 400 and 'response_format' in payload and _response_format_400(resp.text or ''):
                payload.pop('response_format', None)
                resp = client.post(url, json=payload, headers=headers)
            # Older local servers (Ollama / LM Studio) or strict relays may reject thinking flags with HTTP 400 (D#695).
            thinking_keys = ('think', 'enable_thinking', 'thinking', 'reasoning_effort')
            if (
                resp.status_code == 400
                and any(key in payload for key in thinking_keys)
                and (_rejects_probe_thinking_400(resp.text or '') or is_local_url(base))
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
            if resp.status_code == 400 and 'response_format' in payload and is_local_url(base):
                payload.pop('response_format', None)
                resp = client.post(url, json=payload, headers=headers)
            # Thinking/reasoning models (e.g. Qwen 3.5, Gemma 4, Kimi K3) can spend TRIAL_MAX_TOKENS
            # inside reasoning_content before emitting JSON; retry once with a larger token cap.
            if resp.status_code == 200 and not native:
                try:
                    first_parsed = resp.json()
                except Exception:  # noqa: BLE001
                    first_parsed = None
                if (
                    first_parsed is not None
                    and not _non_stream_completion(first_parsed)
                    and _has_reasoning_output(first_parsed)
                ):
                    token_key = 'max_completion_tokens' if 'max_completion_tokens' in payload else 'max_tokens'
                    if int(payload.get(token_key) or 0) < TRIAL_REASONING_MAX_TOKENS:
                        retry_payload = dict(payload)
                        retry_payload[token_key] = TRIAL_REASONING_MAX_TOKENS
                        resp = client.post(url, json=retry_payload, headers=headers)
            return resp

    try:
        try:
            response = _run_trial_http(use_env_proxy)
        except httpx.RequestError as first_exc:
            if _should_retry_direct_without_proxy(first_exc, use_env_proxy):
                try:
                    response = _run_trial_http(False)
                except httpx.RequestError:
                    raise first_exc
            else:
                raise
    except httpx.TimeoutException:
        return {'ms': int((time.monotonic() - started) * 1000), 'ok_http': False,
                'rate_limited': False, 'context_error': False, 'json_ok': False,
                'status': None, 'failure_reason': 'timeout'}
    except httpx.RequestError:
        return {'ms': int((time.monotonic() - started) * 1000), 'ok_http': False,
                'rate_limited': False, 'context_error': False, 'json_ok': False,
                'status': None, 'failure_reason': 'connection'}
    ms = int((time.monotonic() - started) * 1000)
    status = response.status_code
    text = response.text or ''
    rate_limited = status == 429
    context_error = _is_context_error(status, text[:4000])
    if status >= 400:
        if native:
            info = classify_upstream_error(status, text)
            rate_limited = info.error_type == UpstreamErrorType.RATE_LIMITED
        reason = 'context_length' if context_error else ('' if rate_limited else 'http_error')
        return {'ms': ms, 'ok_http': False, 'rate_limited': rate_limited,
                'context_error': context_error, 'json_ok': False, 'status': status,
                'failure_reason': reason}
    content = ''
    try:
        parsed = response.json()
        if native:
            parsed = gemini_transport.completion(parsed)
        choices = parsed.get('choices') if isinstance(parsed, dict) else None
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            content = _completion_text(choices[0].get('message'))
    except Exception:  # noqa: BLE001
        content = '' if native else text
    json_ok = _parse_trial_json(content)
    return {
        'ms': ms,
        'ok_http': True,
        'rate_limited': rate_limited,
        'context_error': context_error,
        'json_ok': json_ok,
        'status': status,
        'failure_reason': '' if json_ok else 'invalid_json',
    }


def trial_run(
    base: str,
    api_key: str,
    model: str,
    *,
    language: str = 'zh',
    sleep=None,
    provider: str = 'compatible',
    options=None,
    connection_id: str = 'chatgpt_subscription',
) -> dict:
    """Send the sample SRT through the real outline prompt three times (1s apart).

    Returns a dict of trial_* fields suitable for merging onto ``ValidationResult``.
    Does not raise on upstream failure — callers map flags into the API payload.
    """
    import time
    import json as _json
    sleeper = sleep or time.sleep
    srt = _load_trial_sample(language=language)
    plain = _srt_plain_text(srt)
    prompt = _load_outline_prompt() + _TRIAL_JSON_SUFFIX
    # Match LLMProvider._build_full_input compact JSON shape used by step1.
    full_input = f"{prompt}\n\n输入内容：\n{_json.dumps({'text': plain}, ensure_ascii=False)}"
    attempts: list[dict] = []
    for index in range(TRIAL_ATTEMPTS):
        attempts.append(
            _trial_once(
                base,
                api_key,
                model,
                full_input,
                provider=provider,
                connection_id=connection_id,
                **({'options': options} if options else {}),
            )
        )
        if index + 1 < TRIAL_ATTEMPTS:
            sleeper(TRIAL_GAP_SEC)
    latencies = [a['ms'] for a in attempts]
    avg_ms = int(round(sum(latencies) / max(1, len(latencies))))
    context_ok = all(not a['context_error'] and a['ok_http'] for a in attempts)
    rate_limited = any(a['rate_limited'] for a in attempts)
    json_ok = all(a['json_ok'] for a in attempts)
    n, minutes = _trial_estimate(avg_ms)
    passed = bool(context_ok and json_ok and not rate_limited)
    # Rate limit is a warning (⚠), not a hard fail for trial_passed yellow badge —
    # spec: any ✗ shows yellow. Rate ⚠ counts as not fully passed.
    trial_passed = bool(context_ok and json_ok and not rate_limited)
    # If rate limited but JSON+context ok → still "not fully passed" (yellow).
    if context_ok and json_ok and rate_limited:
        trial_passed = False
    if not context_ok or not json_ok:
        trial_passed = False
    failure_reason = ''
    failure_status: Optional[int] = None
    if not trial_passed:
        reasons = [str(a.get('failure_reason') or '') for a in attempts]
        for candidate in ('context_length', 'timeout', 'connection', 'http_error', 'invalid_json'):
            if candidate in reasons:
                failure_reason = candidate
                break
        if failure_reason in ('http_error', 'context_length'):
            for a in attempts:
                st = a.get('status')
                if a.get('failure_reason') == failure_reason and isinstance(st, int) and 400 <= st <= 599:
                    failure_status = st
                    break
    return {
        'probe_kind': 'trial',
        'trial_context_ok': context_ok,
        'trial_rate_limited': rate_limited,
        'trial_json_ok': json_ok,
        'trial_avg_ms': avg_ms,
        'trial_estimate_requests': n,
        'trial_estimate_minutes': minutes,
        'trial_passed': trial_passed,
        'trial_failure_reason': failure_reason,
        'trial_failure_status': failure_status,
        'attempts': attempts,
    }


def validate_connection_with_probe(
    connection: ai_models.Connection,
    model: str,
    *,
    purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
    probe_kind: Literal['quick', 'trial'] = 'quick',
    language: str = 'zh',
) -> ValidationResult:
    """Quick ``_probe`` (default) or F2 trial run after the same address/list checks."""
    result = validate_connection(connection, model, purpose=purpose)
    result.probe_kind = probe_kind
    if probe_kind != 'trial' or purpose != 'analysis':
        return result
    if not result.ok:
        # Address / key / kind already failed — skip the expensive trial.
        # image_model_in_analysis leaves trial_* unset (no fake three lights).
        if result.capability_error_code != IMAGE_MODEL_IN_ANALYSIS:
            result.trial_passed = False
            result.trial_context_ok = False
            result.trial_json_ok = False
            result.trial_rate_limited = False
        return result
    resolved = ai_models.resolve_secret(connection, ai_models.for_editing())
    base = result.normalized_base_url or ai_models.chat_endpoint(resolved, model)['base_url']
    from backend.core.custom_request_options import request_options
    options = request_options(resolved)
    trial_model = (result.validated_model or model).strip()
    trial = trial_run(
        base,
        resolved.api_key or '',
        trial_model,
        language=language,
        provider=resolved.provider,
        connection_id=resolved.id,
        **({'options': options} if options else {}),
    )
    result.probe_kind = 'trial'
    result.trial_context_ok = trial['trial_context_ok']
    result.trial_rate_limited = trial['trial_rate_limited']
    result.trial_json_ok = trial['trial_json_ok']
    result.trial_avg_ms = trial['trial_avg_ms']
    result.trial_estimate_requests = trial['trial_estimate_requests']
    result.trial_estimate_minutes = trial['trial_estimate_minutes']
    result.trial_passed = trial['trial_passed']
    result.trial_failure_reason = str(trial.get('trial_failure_reason') or '')
    result.trial_failure_status = trial.get('trial_failure_status')
    # Trial failures do not flip ok/result — save stays allowed (yellow badge only).
    return result

"""Validation result types, error classification helpers, and local/custom endpoint checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from backend.core.llm_providers import is_local_url
from backend.core.llm_telemetry import hostname_of_base_url
from backend.core.provider_endpoint import looks_like_html
from backend.core.upstream_errors import (
    UPSTREAM_ERROR_TYPES,
    ClassifiedUpstreamError,
    UpstreamErrorType,
    classify_upstream_error,
    hint_key_for,
    is_retryable,
)
from backend.services import ai_model_settings as ai_models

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


def _recommended_analysis_model(connection: ai_models.Connection) -> str:
    try:
        from backend.services.model_settings_source import recommended_model

        return recommended_model(connection.provider, 'analysis') or ''
    except Exception:  # noqa: BLE001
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

        return connection_test_error_code(
            self.error_type,
            http_status=self.http_status,
            network_kind=self.network_kind,
            empty_key=self.empty_key,
            upstream_code=self.upstream_code,
        )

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
    typed = (
        error_type
        if isinstance(error_type, UpstreamErrorType)
        else (UpstreamErrorType(error_type) if error_type in UPSTREAM_ERROR_TYPES else UpstreamErrorType.UNKNOWN)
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
        http_status=http_status,
        network_kind=network_kind,
        upstream_code=getattr(classified, 'upstream_code', '') or '',
        capability_error_code=getattr(classified, 'capability_error_code', '') or '',
        ok=False,
        result='transient' if classified.retryable else 'failed',
        error_type=classified.error_type.value,
        hint_key=classified.hint_key,
        key_hint=key_hint,
        normalized_base_url=base,
        base_url_host=_host(base),
        model_ids=models or [],
        recommended=recommended or {},
        truncated=truncated,
        message_key=message_key,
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
        ok=True,
        result='ok',
        key_hint=key_hint,
        normalized_base_url=base,
        base_url_host=_host(base),
        model_ids=models,
        recommended=recommended or {},
        truncated=truncated,
        message_key=message_key,
        warning=warning,
    )


def _html_or_classify(status: int, text: str, content_type: str) -> ClassifiedUpstreamError | None:
    if 'text/html' in content_type or looks_like_html(text):
        classified = _classify(status, text)
        return classified if classified.error_type is UpstreamErrorType.BAD_ENDPOINT else _as_type(UpstreamErrorType.BAD_ENDPOINT)
    return None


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


def _is_loopback_url(url: str | None) -> bool:
    """only this machine counts. LAN IPs, link-local and ``.local`` gateways are
    remote self-hosted services, so "start local Ollama" would mislead there. (Proxy
    bypass still uses the wider ``is_local_url``.)"""
    if not url:
        return False
    try:
        import ipaddress
        from urllib.parse import urlparse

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

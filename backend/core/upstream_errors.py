"""上游 HTTP 错误分类（1.5.7 成功率契约）。

只提供能力：解析状态码 + 响应体，输出稳定枚举。不改现有调用链、不重试、不上报。
后续埋点 / 设置页校验 / 退避 / 付费前预检都只应引用这里的枚举与 ``classify_upstream_error``。

兼容 OpenAI、new-api（88API / Infistar）、Gemini、DeepSeek、DashScope 的常见错误信封。
返回值只有枚举、是否可重试、一句中文 i18n key——不含响应原文、URL、密钥或用户内容。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any


class UpstreamErrorType(str, Enum):
    """机器可读分类。埋点 ``upstream_error_type`` 只允许这些值。"""

    INVALID_KEY = "invalid_key"
    INSUFFICIENT_QUOTA = "insufficient_quota"
    PERMISSION_DENIED = "permission_denied"
    MODEL_NOT_FOUND = "model_not_found"
    BAD_ENDPOINT = "bad_endpoint"
    RATE_LIMITED = "rate_limited"
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    OUTPUT_TRUNCATED = "output_truncated"
    UNKNOWN = "unknown"


UPSTREAM_ERROR_TYPES: frozenset[str] = frozenset(item.value for item in UpstreamErrorType)

def _hint_keys() -> dict[UpstreamErrorType, str]:
    from backend.core.failure_codes import sentence
    return {item: sentence(item.value) for item in UpstreamErrorType}


HINT_KEYS: dict[UpstreamErrorType, str] = _hint_keys()

# 瞬时故障才重试。401/402/403/404、余额、权限、地址错、截断、未知一律不重试。
RETRYABLE_TYPES: frozenset[UpstreamErrorType] = frozenset({
    UpstreamErrorType.RATE_LIMITED,
    UpstreamErrorType.UPSTREAM_UNAVAILABLE,
    UpstreamErrorType.TIMEOUT,
    UpstreamErrorType.CONNECTION,
})

_HTML_HEAD = re.compile(r"<!doctype\s+html|<html[\s>]|<head[\s>]|<title[\s>]", re.I)
_STATUS_IN_TEXT = re.compile(r"(?:error[_ ]code|status(?:[_ ]code)?|http)\s*[:=]?\s*(\d{3})\b", re.I)
_LENGTH_REASONS = frozenset({"length", "max_tokens", "max_output_tokens"})

# 结构化 code / type / Gemini reason / DashScope code。只匹配规范化后的小写 token。
_CODE_QUOTA = frozenset({
    "insufficient_quota", "insufficient_user_quota", "insufficient_balance",
    "billing_not_active", "billing_quota_exceeded", "quota_exceeded",
    "allocationquota", "allocationquota.freetieronly", "throttling.allocationquota",
    "arrearage",  # DashScope: account in arrears
})
_CODE_KEY = frozenset({
    "invalid_api_key", "invalid_key", "invalid_token", "authentication_error",
    "api_key_invalid", "invalidapikey", "unauthenticated",
})
_CODE_MODEL = frozenset({"model_not_found", "model_not_available", "not_found"})
_CODE_RATE = frozenset({
    "rate_limit_exceeded", "rate_limit", "rate_limit_error",
    "throttling.ratequota", "throttling", "too_many_requests",
})
_CODE_PERMISSION = frozenset({
    "permission_denied", "access_denied", "model_not_supported",
    "forbidden", "accessdenied", "accessdenied.unpurchased",  # DashScope
})
_CODE_RESOURCE = frozenset({"resource_exhausted"})

_QUOTA_HINTS = (
    "insufficient_quota", "insufficient_user_quota", "insufficient balance",
    "insufficient_balance", "exceeded your current quota", "quota exceeded",
    "check quota", "has been exhausted", "billing", "arrearage", "account is in arrears",
    "余额不足", "额度不足", "额度用尽", "额度已用尽", "额度用完", "额度已用完",
    "令牌额度", "用户余额", "预扣费", "欠费",
)
_LOCAL_OOM_HINTS = (
    "requires more system memory", "out of memory", "cuda out of memory", "not enough memory",
)
LOCAL_OOM_HINT = "本地模型所需内存超过当前可用内存，请换更小的模型（如 4B/7B）或改用云端模型。"
GEO_BLOCKED_HINT = "当前地区暂不支持直接访问该模型接口，请切换网络地区、使用中转接口或更换其他模型服务商。"
_KEY_HINTS = (
    "invalid api key", "incorrect api key", "invalid_api_key", "invalid token",
    "invalid_token", "无效的令牌", "令牌无效", "令牌已禁用", "令牌已过期",
    "api key not valid", "api_key_invalid", "authentication", "unauthorized",
    "incorrect api-key", "invalid api-key",
)
_PERMISSION_HINTS = (
    "无权访问", "无权访问模型", "该令牌无权", "分组", "does not have access",
    "permission denied", "forbidden", "not allowed to use", "model is not supported",
    "ip whitelist", "ip 白名单", "user location is not supported",
)
_MODEL_HINTS = (
    "model_not_found", "does not exist", "model not exist", "no available channel",
    "没有可用渠道", "模型不存在", "is not found",
)
_MODEL_NOT_FOUND_RE = re.compile(r"\bmodel\b.{0,80}\bnot\s+found\b")
_RATE_HINTS = ("rate limit", "too many requests", "retry later", "throttl", "频率")
_TIMEOUT_HINTS = ("timeout", "timed out", "deadline exceeded", "read timed out")
_CONNECTION_HINTS = (
    "connection error", "connection reset", "connecterror", "connect error",
    "name or service not known", "nodename nor servname", "connection refused",
    "network is unreachable", "failed to establish", "apiconnectionerror",
    "winerror 10054", "winerror 10053", "incompleteread", "incomplete read",
    "peer closed connection", "remoteprotocolerror", "chunkedencodingerror",
    "invalid stream event", "stream closed", "proxyerror",
)
_TIMEOUT_NAMES = frozenset({
    "timeouterror", "apitimeouterror", "readtimeout", "connecttimeout",
    "writetimeout", "pooltimeout", "timeoutexception",
    "deadlineexceeded", "timeoutexpired",
})
_CONNECTION_NAMES = frozenset({
    "connectionerror", "apiconnectionerror", "connecterror", "connectionreseterror",
    "connectionabortederror", "connectionrefusederror", "brokenpipeerror",
    "oserror", "urlerror", "remoteprotocolerror", "readerror", "writeerror",
    "proxyerror", "protocolerror", "chunkedencodingerror", "httpexception",
})


@dataclass(frozen=True)
class ClassifiedUpstreamError:
    error_type: UpstreamErrorType
    retryable: bool
    hint_key: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "error_type": self.error_type.value,
            "retryable": self.retryable,
            "hint_key": self.hint_key,
        }


def is_retryable(error_type: UpstreamErrorType | str) -> bool:
    value = error_type if isinstance(error_type, UpstreamErrorType) else _parse_type(error_type)
    return value in RETRYABLE_TYPES


def hint_key_for(error_type: UpstreamErrorType | str) -> str:
    value = error_type if isinstance(error_type, UpstreamErrorType) else _parse_type(error_type)
    return HINT_KEYS[value]


def classify_upstream_error(
    status_code: int | None = None,
    body: Any = None,
    *,
    finish_reason: str | None = None,
    error_name: str | None = None,
) -> ClassifiedUpstreamError:
    """根据 HTTP 状态码和响应体分类。

    ``body`` 可以是 dict / JSON 字符串 / bytes / 异常原文。结果不含任何正文片段。
    ``finish_reason`` 用于 200 + ``length`` 截断。``error_name`` 用于无状态码的超时/断连。
    """
    status = _coerce_status(status_code)
    payload, text = _coerce_body(body)
    if status is None:
        status = _status_from_text(text)
    fields = _error_fields(payload, text)
    error_type = _classify(status, payload, text, fields, finish_reason, error_name)
    code, kind, message = fields
    blob = " ".join(part for part in (code, kind, message, text.lower()) if part)
    hint_key = HINT_KEYS[error_type]
    if status == 500 and _contains(blob, _LOCAL_OOM_HINTS):
        hint_key = LOCAL_OOM_HINT
    elif error_type is UpstreamErrorType.PERMISSION_DENIED and "user location is not supported" in blob:
        hint_key = GEO_BLOCKED_HINT
    return ClassifiedUpstreamError(
        error_type=error_type,
        retryable=error_type in RETRYABLE_TYPES,
        hint_key=hint_key,
    )


def is_local_oom_error(error: BaseException) -> bool:
    """True when a local provider (e.g. Ollama) failed with HTTP 500 out-of-memory."""
    status, body = http_error_parts(error)
    if status != 500:
        return False
    payload, text = _coerce_body(body)
    code, kind, message = _error_fields(payload, text)
    blob = " ".join(part for part in (code, kind, message, text.lower()) if part)
    return _contains(blob, _LOCAL_OOM_HINTS)


def classify_provider_429(body: str) -> ClassifiedUpstreamError:
    """A provider 429 is transient unless its response identifies exhausted quota."""
    classified = classify_upstream_error(429, body)
    if classified.error_type is UpstreamErrorType.INSUFFICIENT_QUOTA:
        return classified
    return classify_upstream_error(429)


def _transport_class_fallback(error: BaseException) -> UpstreamErrorType | None:
    """Classify real transport/socket exceptions by base class when no HTTP status was returned."""
    import http.client
    try:
        import httpx
        httpx_timeout: tuple[type[BaseException], ...] = (httpx.TimeoutException,)
        httpx_transport: tuple[type[BaseException], ...] = (httpx.TransportError,)
    except Exception:  # noqa: BLE001
        httpx_timeout = ()
        httpx_transport = ()
    try:
        import requests
        req_timeout: tuple[type[BaseException], ...] = (requests.exceptions.Timeout,)
        req_transport: tuple[type[BaseException], ...] = (requests.exceptions.RequestException,)
    except Exception:  # noqa: BLE001
        req_timeout = ()
        req_transport = ()
    seen: set[int] = set()
    cur: BaseException | None = error
    while cur is not None and id(cur) not in seen and len(seen) < 12:
        seen.add(id(cur))
        if isinstance(cur, (TimeoutError, *httpx_timeout, *req_timeout)):
            return UpstreamErrorType.TIMEOUT
        if isinstance(cur, (OSError, http.client.HTTPException, *httpx_transport, *req_transport)):
            return UpstreamErrorType.CONNECTION
        cur = cur.__cause__
    return None


def classify_exception(error: BaseException, *, finish_reason: str | None = None) -> ClassifiedUpstreamError:
    """从常见 SDK 异常取出状态码和响应体再分类。不改变异常、不重试。"""
    status, body = http_error_parts(error)
    classified = classify_upstream_error(
        status, body, finish_reason=finish_reason, error_name=type(error).__name__,
    )
    if classified.error_type is UpstreamErrorType.UNKNOWN and status is None:
        fallback = _transport_class_fallback(error)
        if fallback is not None:
            return ClassifiedUpstreamError(
                error_type=fallback,
                retryable=fallback in RETRYABLE_TYPES,
                hint_key=HINT_KEYS[fallback],
            )
    return classified


def http_error_parts(error: BaseException) -> tuple[int | None, Any]:
    """沿异常取出 ``(status_code, body)``，读不到 body 时退回 ``str(error)``。

    google-genai 把响应 JSON 放在 ``details``（以及 ``response``）上，不设 ``body``。
    这里把那份 JSON 交给分类器，才能读到 ``quotaId`` / ``retryDelay``。
    """
    status = _status_from_obj(error)
    body: Any = _first_attr(error, "body")
    response = _first_attr(error, "response")
    if response is not None:
        if status is None:
            status = _status_from_obj(response)
        if _missing_body(body):
            body = _body_from_response(response)
    if _missing_body(body):
        body = _body_from_details(error)
    if body is None:
        body = str(error) if error.args else ""
    return status, body


def _classify(
    status: int | None,
    payload: dict[str, Any] | None,
    text: str,
    fields: tuple[str, str, str],
    finish_reason: str | None,
    error_name: str | None,
) -> UpstreamErrorType:
    reason = (finish_reason or "").strip().lower()
    if reason in _LENGTH_REASONS:
        return UpstreamErrorType.OUTPUT_TRUNCATED
    # A gateway HTML page on any 5xx (including Cloudflare 520-524/530) is an outage, not a wrong /v1 URL.
    if _looks_like_html(text, payload):
        if status is not None and 500 <= status <= 599:
            return UpstreamErrorType.UPSTREAM_UNAVAILABLE
        return UpstreamErrorType.BAD_ENDPOINT

    code, kind, message = fields
    blob = " ".join(part for part in (code, kind, message, text.lower()) if part)
    named = _normalize_token(error_name or "")

    # Azure-style DeploymentNotFound is a retired model id, not a wrong /v1 URL.
    # The message often lacks the word "model", so a bare 404 would be bad_endpoint.
    if _retired_deployment(code, kind, blob):
        return UpstreamErrorType.MODEL_NOT_FOUND

    # HTTP 413 (Payload Too Large) means the request itself exceeds the gateway or
    # per-request TPM size limit (e.g. Groq returns 413 with code="rate_limit_exceeded"
    # and type="tokens"). Blindly retrying the identical payload can never succeed;
    # keep it non-retryable so callers immediately halve the subtitle window.
    if status == 413:
        return UpstreamErrorType.UNKNOWN

    # HTTP 200 JSON error envelopes from OpenAI-compatible gateways carry error
    # details in the body rather than the HTTP status line; treat status=200 as
    # status-less so structured codes & hints classify them accurately.
    effective_status = None if status == 200 else status

    structured = _from_structured_code(code, kind, blob, effective_status)
    if structured is not None:
        return structured

    hinted = _from_hints(blob, effective_status)
    if hinted is not None:
        return hinted

    if status == 402:
        return UpstreamErrorType.INSUFFICIENT_QUOTA
    if status == 401:
        return UpstreamErrorType.INVALID_KEY
    if status == 403:
        return UpstreamErrorType.PERMISSION_DENIED
    if status == 404:
        return UpstreamErrorType.BAD_ENDPOINT
    if status == 429:
        return UpstreamErrorType.RATE_LIMITED
    if status == 500 and _contains(blob, _LOCAL_OOM_HINTS):
        return UpstreamErrorType.UNKNOWN
    if status is not None and 500 <= status <= 599:
        return UpstreamErrorType.UPSTREAM_UNAVAILABLE
    if status == 408:
        return UpstreamErrorType.TIMEOUT

    if named in _TIMEOUT_NAMES or _contains(blob, _TIMEOUT_HINTS):
        return UpstreamErrorType.TIMEOUT
    if named in _CONNECTION_NAMES or _contains(blob, _CONNECTION_HINTS):
        return UpstreamErrorType.CONNECTION
    return UpstreamErrorType.UNKNOWN


def _retired_deployment(code: str, kind: str, blob: str) -> bool:
    compact = re.sub(r"[\s_]+", "", f"{code} {kind} {blob}")
    return "deploymentnotfound" in compact


def _from_structured_code(
    code: str, kind: str, blob: str, status: int | None,
) -> UpstreamErrorType | None:
    tokens = {code, kind, code.replace(".", ""), kind.replace(".", "")}
    if tokens & _CODE_QUOTA:
        return UpstreamErrorType.INSUFFICIENT_QUOTA
    if tokens & _CODE_KEY:
        if _contains(blob, _QUOTA_HINTS):
            return UpstreamErrorType.INSUFFICIENT_QUOTA
        return UpstreamErrorType.INVALID_KEY
    if tokens & _CODE_MODEL:
        if status == 404 and not _contains(blob, _MODEL_HINTS + ("model", "模型")):
            return UpstreamErrorType.BAD_ENDPOINT
        # 88API stamps model_not_found on "no available channel" during a 5xx.
        # That is the gateway, not a retired id, and must not swap the saved model.
        if status in {500, 502, 503, 504} and _channel_outage(blob):
            return UpstreamErrorType.UPSTREAM_UNAVAILABLE
        return UpstreamErrorType.MODEL_NOT_FOUND
    if tokens & _CODE_RATE:
        return UpstreamErrorType.RATE_LIMITED
    if tokens & _CODE_RESOURCE:
        distinguished = _classify_gemini_quota(blob)
        if distinguished is not None:
            return distinguished
        return (
            UpstreamErrorType.INSUFFICIENT_QUOTA
            if _contains(blob, _QUOTA_HINTS)
            else UpstreamErrorType.RATE_LIMITED
        )
    if tokens & _CODE_PERMISSION:
        if _contains(blob, _QUOTA_HINTS):
            return UpstreamErrorType.INSUFFICIENT_QUOTA
        return UpstreamErrorType.PERMISSION_DENIED
    return None


def _channel_outage(blob: str) -> bool:
    return _contains(blob, ("no available channel", "没有可用渠道"))


def _from_hints(blob: str, status: int | None) -> UpstreamErrorType | None:
    # Unparsed Gemini text still carries quotaId / retryDelay. Read those before the
    # generic "exceeded your current quota" phrase, which both RPM and RPD share.
    if status == 429 or "resource_exhausted" in blob:
        distinguished = _classify_gemini_quota(blob)
        if distinguished is not None:
            return distinguished
    if _contains(blob, _QUOTA_HINTS):
        return UpstreamErrorType.INSUFFICIENT_QUOTA
    if _channel_outage(blob) and status in {500, 502, 503, 504}:
        return None
    if (
        _contains(blob, _MODEL_HINTS)
        or (status in {400, 404} and bool(_MODEL_NOT_FOUND_RE.search(blob)))
    ) and status in {400, 404, 503, None}:
        return UpstreamErrorType.MODEL_NOT_FOUND
    if status == 429 or (status is None and _contains(blob, _RATE_HINTS)):
        if _contains(blob, _RATE_HINTS) and status in {429, None}:
            return UpstreamErrorType.RATE_LIMITED
    if status in {400, 403, None} and "user location is not supported" in blob:
        return UpstreamErrorType.PERMISSION_DENIED
    if status in {401, 403, None} and _contains(blob, _PERMISSION_HINTS) and status != 401:
        return UpstreamErrorType.PERMISSION_DENIED
    if status in {400, 401, None} and _contains(blob, _KEY_HINTS):
        return UpstreamErrorType.INVALID_KEY
    if status == 403 and _contains(blob, _PERMISSION_HINTS):
        return UpstreamErrorType.PERMISSION_DENIED
    if status in {429} and _contains(blob, _RATE_HINTS):
        return UpstreamErrorType.RATE_LIMITED
    return None


def _coerce_status(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int) and 100 <= value <= 599:
        return value
    if isinstance(value, str) and value.isdigit():
        number = int(value)
        if 100 <= number <= 599:
            return number
    return None


def _status_from_obj(obj: Any) -> int | None:
    for attr in ("status_code", "status", "http_status", "code"):
        status = _coerce_status(getattr(obj, attr, None))
        if status is not None:
            return status
    return None


def _status_from_text(text: str) -> int | None:
    match = _STATUS_IN_TEXT.search(text or "")
    return _coerce_status(int(match[1])) if match else None


def _coerce_body(body: Any) -> tuple[dict[str, Any] | None, str]:
    if body is None:
        return None, ""
    if isinstance(body, dict):
        return body, ""
    if isinstance(body, (bytes, bytearray)):
        text = body.decode("utf-8", errors="replace")
    else:
        text = str(body)
    text = text.strip()
    if not text:
        return None, ""
    parsed = _parse_json_object(text)
    if parsed is not None:
        return parsed, text
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        parsed = _parse_json_object(text[start:end + 1])
        if parsed is not None:
            return parsed, text
    return None, text


def _parse_json_object(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _error_fields(payload: dict[str, Any] | None, text: str) -> tuple[str, str, str]:
    if not payload:
        return "", "", _with_quota_signals(text.lower(), _loose_quota_signals(text.lower()))
    error = payload.get("error")
    if not isinstance(error, dict):
        error = payload if _looks_like_error_object(payload) else {}
    details = _detail_dicts(error, payload)
    reasons = []
    for item in details:
        if item.get("reason"):
            reasons.append(str(item["reason"]))
    # Gemini 把 HTTP 状态写在 error.code（数字），真正的原因在 details[].reason。
    # quotaId / retryDelay 不在 reason 里，必须另外带进分类文本。
    code = _symbolic_code(*reasons, error.get("reason"), error.get("code"), payload.get("code"))
    kind = _symbolic_code(error.get("type"), error.get("status"), payload.get("type"), payload.get("status"))
    message = _first_str(error.get("message"), payload.get("message"), error.get("msg"))
    blob = (message or text).lower()
    return _normalize_token(code), _normalize_token(kind), _with_quota_signals(blob, _quota_signals(details))


def _looks_like_error_object(payload: dict[str, Any]) -> bool:
    return any(key in payload for key in ("message", "status", "details", "code"))


def _detail_dicts(*sources: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[int] = set()
    for source in sources:
        details = source.get("details")
        if not isinstance(details, list):
            continue
        marker = id(details)
        if marker in seen:
            continue
        seen.add(marker)
        found.extend(item for item in details if isinstance(item, dict))
    return found


def _quota_signals(details: list[dict[str, Any]]) -> tuple[list[str], bool]:
    quota_ids: list[str] = []
    has_delay = False
    for item in details:
        violations = item.get("violations")
        if isinstance(violations, list):
            for violation in violations:
                if not isinstance(violation, dict):
                    continue
                quota_id = violation.get("quotaId")
                if quota_id is None:
                    quota_id = violation.get("quota_id")
                if isinstance(quota_id, str) and quota_id.strip():
                    quota_ids.append(quota_id.strip())
        if _retry_delay_value(item) is not None:
            has_delay = True
    return quota_ids, has_delay


def _retry_delay_value(item: dict[str, Any]) -> Any:
    if "retryDelay" in item:
        return item.get("retryDelay")
    if "retry_delay" in item:
        return item.get("retry_delay")
    return None


def _loose_quota_signals(text: str) -> tuple[list[str], bool]:
    """Pull quotaId / retryDelay out of an unparsed Gemini body (JSON or Python repr)."""
    lowered = (text or "").lower()
    if "quotaid" not in lowered and "retrydelay" not in lowered and "retry_delay" not in lowered:
        return [], False
    ids = re.findall(r"quota_?id[\"']?\s*[:=]\s*[\"']?([a-z0-9_\-]+)", lowered)
    has_delay = re.search(
        r"retry_?delay[\"']?\s*[:=]\s*[\"']?\d+(?:\.\d+)?s",
        lowered,
    ) is not None
    return ids, has_delay


def _with_quota_signals(text: str, signals: tuple[list[str], bool]) -> str:
    quota_ids, has_delay = signals
    extras = [f"ac_quota_id={quota_id.lower()}" for quota_id in quota_ids]
    if has_delay:
        extras.append("ac_retry_delay=1s")
    if not extras:
        return text
    return f"{text} {' '.join(extras)}".strip()


def _classify_gemini_quota(blob: str) -> UpstreamErrorType | None:
    """Classify Gemini quota signals.

    Order: PerMinute → rate limit; all-PerDay → exhausted (even with RetryInfo);
    delay alone (no PerDay/PerMinute id) → rate limit. Gemini RPD 429s often
    include a day-scale retryDelay; treating that as RPM burned ~10 minutes of
    capped retries before surfacing insufficient_quota.
    """
    ids = re.findall(r"ac_quota_id=([^\s]+)", blob)
    has_delay = "ac_retry_delay=" in blob
    if not ids and not has_delay:
        ids, has_delay = _loose_quota_signals(blob)
        ids = [item.lower() for item in ids]
    if not ids and not has_delay:
        return None
    if any(_per_minute(item) for item in ids):
        return UpstreamErrorType.RATE_LIMITED
    if ids and all(_per_day(item) for item in ids):
        return UpstreamErrorType.INSUFFICIENT_QUOTA
    if has_delay:
        return UpstreamErrorType.RATE_LIMITED
    return None


def _compact_quota_id(quota_id: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (quota_id or "").lower())


def _per_minute(quota_id: str) -> bool:
    return "perminute" in _compact_quota_id(quota_id)


def _per_day(quota_id: str) -> bool:
    return "perday" in _compact_quota_id(quota_id)


def _looks_like_html(text: str, payload: dict[str, Any] | None) -> bool:
    if payload is not None:
        return False
    head = (text or "").lstrip()[:800]
    if not head:
        return False
    return bool(_HTML_HEAD.search(head))


def _contains(text: str, needles: tuple[str, ...]) -> bool:
    return any(needle in text for needle in needles)


def _normalize_token(value: str) -> str:
    return re.sub(r"[\s]+", "_", (value or "").strip().lower())


def _first_str(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def symbolic_error_code(body: Any) -> str:
    """Normalized ``error.code`` / ``error.type`` from a response body. Empty when there is none.

    Digits (Gemini's HTTP status stuffed into ``error.code``) are skipped. The value is a
    token such as ``invalid_api_key``, never the message.
    """
    payload, text = _coerce_body(body)
    code, kind, _message = _error_fields(payload, text)
    return code or kind


def _symbolic_code(*values: Any) -> str:
    """跳过纯数字状态码，只取 invalid_api_key / API_KEY_INVALID 这类符号。"""
    for value in values:
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, int):
            continue
        text = str(value).strip()
        if text and not text.isdigit():
            return text
    return ""


def _missing_body(body: Any) -> bool:
    return body is None or body == "" or body == b""


def _body_from_details(error: BaseException) -> Any:
    """google-genai stores the response JSON on ``details``, not ``body``."""
    details = _first_attr(error, "details")
    if isinstance(details, dict) and details:
        return details
    if isinstance(details, list) and details:
        status = _first_attr(error, "status")
        return {
            "error": {
                "message": _first_attr(error, "message") or "",
                "status": status if isinstance(status, str) else "",
                "details": details,
            }
        }
    return None


def _first_attr(obj: Any, name: str) -> Any:
    return getattr(obj, name, None)


def _body_from_response(response: Any) -> Any:
    for attr in ("json", "text", "content", "body"):
        value = getattr(response, attr, None)
        if callable(value):
            try:
                parsed = value()
            except Exception:  # noqa: BLE001 - 分类不得因读 body 失败而抛
                continue
            if parsed not in (None, ""):
                return parsed
        elif value not in (None, ""):
            return value
    return None


def _parse_type(value: str) -> UpstreamErrorType:
    try:
        return UpstreamErrorType(value)
    except ValueError:
        return UpstreamErrorType.UNKNOWN


_DNS_MARKERS = ('name or service not known', 'nodename nor servname', 'getaddrinfo', 'temporary failure in name resolution',
                'no address associated', 'name resolution', 'failed to resolve', 'no such host', '11001')


def network_kind_of(exc: BaseException | None) -> str:
    """'dns' when a transport error is a name-resolution failure, '' otherwise.
    Only the kind leaves this function; the exception text (may hold a host) never does.
    (#3, the rule): only the explicit ``__cause__`` chain is walked; an exception
    that was merely being handled (an earlier DNS failure) never decides this one."""
    import socket
    seen = 0
    while exc is not None and seen < 8:
        if isinstance(exc, socket.gaierror):
            return 'dns'
        text = str(exc).lower()
        if any(marker in text for marker in _DNS_MARKERS):
            return 'dns'
        exc = exc.__cause__
        seen += 1
    return ''

"""Stream response models, reasoning JSON recovery, usage/text extraction, and error classification."""
from __future__ import annotations

import json
import re
from typing import Any

_REJECT_STATUS = frozenset({400, 404, 405, 406, 415, 422, 501})
_REJECT_PHRASES = (
    "not support",
    "unsupported",
    "does not support",
    "doesn't support",
    "do not support",
    "is not supported",
    "isn't supported",
    "not supported",
    "unrecognized",
    "unknown parameter",
    "unknown field",
    "unexpected",
    "must be false",
    "cannot be true",
    "not allowed",
    "不支持",
    "未支持",
    "不能使用流式",
    "无法流式",
)
_REQUIRED_PHRASES = (
    "must be true",
    "stream is required",
    "requires stream",
    "需要流式",
    "必须开启流式",
    "必须为 true",
    "must be enabled",
)
_TRAILING_DECORATION = re.compile(r"^(?:\s|```|[.。!！)）\"'’”`])*$")


def _stream():
    from backend.core import llm_stream

    return llm_stream


class StreamError(RuntimeError):
    """A provider error frame inside an otherwise open stream."""

    def __init__(self, message: str, *, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body if body is not None else message


class StreamRejected(Exception):
    """The host refused ``stream: true`` before any answer text arrived."""

    def __init__(self, error: BaseException) -> None:
        super().__init__("stream rejected")
        self.error = error
        self.status_code = _status_of(error)
        self.body = getattr(error, "body", None)


class CollectedChat:
    def __init__(
        self,
        content: str | None,
        usage: dict | None,
        finish_reason: str | None,
        model: str | None = None,
        reasoning: str = "",
    ) -> None:
        self.content = content
        self.usage = usage
        self.finish_reason = finish_reason
        self.model = model
        self.reasoning = reasoning

    def as_completion(self) -> dict[str, Any]:
        choice: dict[str, Any] = {
            "index": 0,
            "message": {"role": "assistant", "content": self.content},
            "finish_reason": self.finish_reason,
        }
        out: dict[str, Any] = {"choices": [choice]}
        if self.usage is not None:
            out["usage"] = self.usage
        if self.model:
            out["model"] = self.model
        return out


def stream_rejected(status: int | None, body: Any) -> bool:
    """True when this error is about the stream flag, not another 400."""
    if status not in _REJECT_STATUS:
        return False
    text = _flatten(body).lower()
    if "stream" not in text and "text/event-stream" not in text:
        return False
    if any(phrase in text for phrase in _REQUIRED_PHRASES):
        return False
    return any(phrase in text for phrase in _REJECT_PHRASES)


def exception_rejects_stream(error: BaseException) -> bool:
    status = _status_of(error)
    body = getattr(error, "body", None)
    if body is None:
        body = str(error)
    if status is not None:
        return stream_rejected(status, body)
    text = _flatten(body).lower()
    if "stream" not in text:
        return False
    if any(phrase in text for phrase in _REQUIRED_PHRASES):
        return False
    return any(
        phrase in text
        for phrase in (
            "not support",
            "unsupported",
            "not supported",
            "does not support",
            "unrecognized",
            "unknown parameter",
            "不支持",
        )
    )


def merge_text(current: str, piece: str) -> str:
    """Append a delta. A strictly longer prefix replaces it (cumulative hosts)."""
    if not piece:
        return current
    if current and piece.startswith(current) and len(piece) > len(current):
        return piece
    return current + piece


def text_of(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                part = item.get("text")
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
            else:
                part = getattr(item, "text", None)
                if isinstance(part, str):
                    parts.append(part)
        return "".join(parts)
    return ""


def _extract_json_from_reasoning(reasoning: str) -> str:
    """Recover the last complete top-level JSON object when a thinking model writes only to reasoning_content."""
    text = (reasoning or "").strip()
    if not text or "{" not in text:
        return ""
    decoder = json.JSONDecoder()
    candidates: list[tuple[int, int, str]] = []
    idx = 0
    length = len(text)
    open_braces = 0
    open_brackets = 0
    in_string = False
    escaped = False
    while idx < length:
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            idx += 1
            continue
        if open_braces == 0 and open_brackets == 0 and ch == "{":
            try:
                obj, end = decoder.raw_decode(text, idx)
            except ValueError:
                open_braces += 1
                idx += 1
                continue
            if isinstance(obj, dict):
                candidate = text[idx:end].strip()
                if candidate:
                    candidates.append((idx, end, candidate))
                idx = max(end, idx + 1)
                continue
        if ch == '"' and (open_braces > 0 or open_brackets > 0):
            in_string = True
        elif ch == "{":
            open_braces += 1
        elif ch == "}":
            if open_braces > 0:
                open_braces -= 1
        elif ch == "[":
            open_brackets += 1
        elif ch == "]":
            if open_brackets > 0:
                open_brackets -= 1
        idx += 1
    if not candidates:
        return ""
    _start, end, best = candidates[-1]
    tail = text[end:]
    if not _TRAILING_DECORATION.match(tail):
        return ""
    return best


def _raise_if_envelope_error(data: dict[str, Any]) -> None:
    """Raise StreamError for HTTP 200 JSON error envelopes lacking ``choices``."""
    if data.get("choices"):
        return
    if data.get("error"):
        err = data["error"]
        status = _status_of_error_object(err, data)
        message = err.get("message") if isinstance(err, dict) else str(err)
        raise StreamError(str(message or err), status_code=status, body=data)
    status_code = _status_of_error_object(data)
    if status_code is not None and status_code >= 400:
        msg = data.get("message") or data.get("msg") or f"upstream error {status_code}"
        raise StreamError(str(msg), status_code=status_code, body=data)


def _sdk_envelope_dict(obj: Any) -> dict[str, Any] | None:
    """Extract an HTTP-200 error envelope dict from an SDK completion object lacking ``choices``."""
    if isinstance(obj, dict):
        return obj
    out: dict[str, Any] = {}
    for method_name in ("model_dump", "to_dict"):
        method = getattr(obj, method_name, None)
        if callable(method):
            try:
                dumped = method()
            except Exception:  # noqa: BLE001
                dumped = None
            if isinstance(dumped, dict):
                out.update(dumped)
                break
    extra = getattr(obj, "model_extra", None)
    if isinstance(extra, dict):
        for key, value in extra.items():
            if out.get(key) is None:
                out[key] = value
    for key in ("error", "code", "status", "type", "message", "msg"):
        value = getattr(obj, key, None)
        if value is not None and not callable(value) and out.get(key) is None:
            out[key] = value
    err = out.get("error")
    if err is not None and not isinstance(err, (dict, str, int, float, bool)):
        nested = _sdk_envelope_dict(err)
        if nested is not None:
            out["error"] = nested
    return out or None


def from_chat_json(data: Any) -> CollectedChat:
    """One non-stream chat body. Missing choices raise, as the old indexing did."""
    if not isinstance(data, dict):
        raise ValueError("completion was not an object")
    _raise_if_envelope_error(data)
    choice = data["choices"][0]
    message = choice["message"]
    content = message["content"]
    if isinstance(content, list):
        content = text_of(content)
    reasoning = text_of(message.get("reasoning_content")) or text_of(message.get("reasoning"))
    if _stream()._RECOVER_JSON_REASONING.get() and not (isinstance(content, str) and content.strip()) and reasoning:
        recovered = _extract_json_from_reasoning(reasoning)
        if recovered:
            content = recovered
    usage = data.get("usage")
    if usage is not None and not isinstance(usage, dict):
        usage = _usage(usage)
    finish = choice.get("finish_reason") if isinstance(choice, dict) else None
    model = data.get("model") if isinstance(data.get("model"), str) else None
    return CollectedChat(content, usage if isinstance(usage, dict) else None, finish, model, reasoning=reasoning)


def from_sdk_completion(response: Any) -> CollectedChat:
    if isinstance(response, dict):
        return _stream().from_chat_json(response)
    choices = getattr(response, "choices", None) or []
    if not choices:
        envelope = _sdk_envelope_dict(response)
        if isinstance(envelope, dict):
            _raise_if_envelope_error(envelope)
        try:
            text = getattr(response, "text", None)
        except Exception:  # noqa: BLE001 - Gemini raises when a chunk has no text part
            text = None
        if text is not None:
            return CollectedChat(
                text if isinstance(text, str) else text_of(text),
                None,
                getattr(response, "finish_reason", None),
            )
        raise IndexError("choices")
    choice = choices[0]
    message = getattr(choice, "message", None)
    content = getattr(message, "content", None) if message is not None else None
    if isinstance(content, list):
        content = text_of(content)
    reasoning = (
        (text_of(_field(message, "reasoning_content")) or text_of(_field(message, "reasoning")))
        if message is not None
        else ""
    )
    if _stream()._RECOVER_JSON_REASONING.get() and not (isinstance(content, str) and content.strip()) and reasoning:
        recovered = _extract_json_from_reasoning(reasoning)
        if recovered:
            content = recovered
    return CollectedChat(
        content,
        _sdk_usage(getattr(response, "usage", None)),
        getattr(choice, "finish_reason", None),
        getattr(response, "model", None) if isinstance(getattr(response, "model", None), str) else None,
        reasoning=reasoning,
    )


def _choice_text(choice: Any) -> tuple[str, str, Any]:
    delta = _field(choice, "delta") or {}
    message = _field(choice, "message") or {}
    content = text_of(_field(delta, "content"))
    if not content:
        content = text_of(_field(message, "content"))
    reasoning = text_of(_field(delta, "reasoning_content")) or text_of(_field(delta, "reasoning"))
    if not reasoning:
        reasoning = text_of(_field(message, "reasoning_content")) or text_of(_field(message, "reasoning"))
    return content, reasoning, _field(choice, "finish_reason")


def _output_text(output: Any) -> str:
    if isinstance(output, dict):
        text = output.get("text")
        if isinstance(text, str):
            return text
        return text_of(text)
    text = getattr(output, "text", None)
    return text if isinstance(text, str) else ""


def _output_finish(output: Any) -> Any:
    if isinstance(output, dict):
        return output.get("finish_reason")
    return getattr(output, "finish_reason", None)


def _field(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _gemini_text(chunk: Any) -> str:
    try:
        value = getattr(chunk, "text", None)
    except Exception:  # noqa: BLE001
        return ""
    return value if isinstance(value, str) else ""


def _usage(raw: Any) -> dict | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        data = {key: value for key, value in raw.items() if value is not None}
        return data or None
    data: dict[str, Any] = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens", "input_tokens", "output_tokens"):
        value = getattr(raw, key, None)
        if value is not None:
            data[key] = value
    if not data and hasattr(raw, "model_dump"):
        try:
            dumped = raw.model_dump()
        except Exception:  # noqa: BLE001
            dumped = None
        if isinstance(dumped, dict):
            data = {key: value for key, value in dumped.items() if value is not None}
    return data or None


def _sdk_usage(raw: Any) -> dict | None:
    usage = _usage(raw)
    if not usage:
        return None
    if any(key in usage for key in ("prompt_tokens", "completion_tokens", "total_tokens")):
        return {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        }
    return usage


def _flatten(body: Any) -> str:
    if body is None:
        return ""
    if isinstance(body, bytes):
        return body.decode("utf-8", "replace")
    if isinstance(body, str):
        return body
    try:
        return json.dumps(body, ensure_ascii=False)
    except TypeError:
        return str(body)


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


def _status_of(error: BaseException) -> int | None:
    for attr in ("status_code", "status", "http_status"):
        found = _coerce_status(getattr(error, attr, None))
        if found is not None:
            return found
    code = getattr(error, "code", None)
    if isinstance(code, int) and not isinstance(code, bool):
        found = _coerce_status(code)
        if found is not None:
            return found
    response = getattr(error, "response", None)
    if response is not None:
        return _coerce_status(getattr(response, "status_code", None))
    return None


_SYMBOLIC_ERROR_STATUS: dict[str, int] = {
    "invalid_request_error": 400,
    "invalid_api_key": 401,
    "authentication_error": 401,
    "insufficient_quota": 402,
    "insufficient_balance": 402,
    "billing_hard_limit_reached": 402,
    "permission_denied": 403,
    "model_not_found": 404,
    "not_found_error": 404,
    "rate_limit_exceeded": 429,
    "rate_limited": 429,
    "server_error": 500,
    "internal_error": 500,
    "service_unavailable": 503,
    "overloaded": 503,
    "overloaded_error": 503,
    "upstream_busy": 503,
}


def _symbolic_status(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    token = re.sub(r"[\s\-]+", "_", value.strip().lower())
    return _SYMBOLIC_ERROR_STATUS.get(token)


def _numeric_error_status(obj: Any) -> int | None:
    if not isinstance(obj, dict):
        return None
    for field in ("code", "status"):
        found = _coerce_status(obj.get(field))
        if found is not None and found >= 400:
            return found
    return None


def _symbolic_error_status(obj: Any) -> int | None:
    if not isinstance(obj, dict):
        return None
    for field in ("code", "status", "type"):
        mapped = _symbolic_status(obj.get(field))
        if mapped is not None and mapped != 400:
            return mapped
    return (
        _symbolic_status(obj.get("code"))
        or _symbolic_status(obj.get("status"))
        or _symbolic_status(obj.get("type"))
    )


def _status_of_error_object(err: Any, envelope: dict[str, Any] | None = None) -> int | None:
    numeric = _numeric_error_status(err) or _numeric_error_status(envelope)
    if numeric is not None:
        return numeric
    for candidate in (err, envelope):
        if isinstance(candidate, dict):
            for field in ("code", "status", "type"):
                mapped = _symbolic_status(candidate.get(field))
                if mapped is not None and mapped != 400:
                    return mapped
    return _symbolic_error_status(err) or _symbolic_error_status(envelope)

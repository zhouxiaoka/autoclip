"""Streaming OpenAI Responses API transport for Sign in with ChatGPT (SIWC).

All ChatGPT plan-usage requests must target POST /v1/responses with
``store=False`` and ``stream=True``, strip unsupported sampling/token controls,
handle Cloudflare HTTP 520 / transient 5xx retries, and trigger single-flight
token refresh on 401.
"""
from __future__ import annotations

import http.client
import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

import requests
import urllib3

from backend.core.failure_logging import failure_logger
from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted

logger = failure_logger(__name__)

MAX_RESPONSE_BYTES = 16 * 1024 * 1024
TRANSIENT_HTTP_STATUSES = frozenset({408, 502, 503, 504, 520, 521, 522, 524, 525, 526})
RETRY_BACKOFFS_SEC = (0.6, 1.5)

# 1x1 transparent PNG used for zero-cost optional vision capability self-probing.
_TINY_PNG_DATA_URI = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)

# Parameters known to be rejected or stripped on SIWC Responses API flows.
_STRIPPED_PARAMS = frozenset(
    {
        "temperature",
        "top_p",
        "max_tokens",
        "max_output_tokens",
        "max_completion_tokens",
        "presence_penalty",
        "frequency_penalty",
        "logprobs",
        "top_logprobs",
        "n",
        "stop",
        "stream",
        "store",
        "response_format",
    }
)


class ResponsesTransportError(RuntimeError):
    """Typed error from /v1/responses transport."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: Optional[int] = None,
        retryable: bool = False,
        body: Any = None,
        upstream_code: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.status_code = http_status
        self.retryable = retryable
        self.body = body
        self.upstream_code = upstream_code


class ResponsesModalityUnsupportedError(ResponsesTransportError):
    """Raised when the SIWC channel rejects multimodal image input on /v1/responses."""

    def __init__(self, message: str, *, http_status: Optional[int] = 400, body: Any = None) -> None:
        super().__init__(
            "vision_unsupported",
            message,
            http_status=http_status,
            retryable=False,
            body=body,
        )


@dataclass
class ResponsesResult:
    content: str
    usage: Optional[dict[str, Any]] = None
    model: Optional[str] = None
    finish_reason: Optional[str] = "stop"


def convert_chat_content_to_responses_parts(content: Any) -> Any:
    """Convert OpenAI Chat Completions message content (str or multimodal list) to Responses API input."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content)
    converted: list[dict[str, Any]] = []
    for part in content:
        if not isinstance(part, dict):
            converted.append({"type": "input_text", "text": str(part)})
            continue
        ptype = part.get("type")
        if ptype in ("text", "input_text"):
            converted.append({"type": "input_text", "text": str(part.get("text") or "")})
        elif ptype == "image_url":
            raw = part.get("image_url")
            url = raw.get("url") if isinstance(raw, dict) else raw
            if isinstance(url, str) and url:
                entry: dict[str, Any] = {"type": "input_image", "image_url": url}
                if isinstance(raw, dict) and raw.get("detail") in ("low", "high", "auto"):
                    entry["detail"] = raw["detail"]
                converted.append(entry)
        elif ptype == "input_image":
            converted.append(part)
        else:
            converted.append({"type": "input_text", "text": json.dumps(part, ensure_ascii=False)})
    return converted


def build_responses_payload(
    *,
    model: str,
    input_messages: list[dict[str, Any]],
    instructions: Optional[str] = None,
    extra_kwargs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Build a SIWC-safe /v1/responses payload with store=False and stream=True."""
    normalized_input: list[dict[str, Any]] = []
    for msg in input_messages:
        role = str(msg.get("role") or "user")
        normalized_input.append(
            {
                "role": role,
                "content": convert_chat_content_to_responses_parts(msg.get("content", "")),
            }
        )
    payload: dict[str, Any] = {
        "model": model,
        "input": normalized_input,
        "store": False,
        "stream": True,
    }
    if instructions:
        payload["instructions"] = instructions
    if extra_kwargs:
        for key, value in extra_kwargs.items():
            if key in _STRIPPED_PARAMS or value is None:
                continue
            if key in ("reasoning",):
                payload[key] = value
    return payload


def _extract_error_detail(raw_body: Any) -> tuple[str, str]:
    if isinstance(raw_body, dict):
        err = raw_body.get("error")
        if isinstance(err, dict):
            return str(err.get("code") or err.get("type") or "").lower(), str(err.get("message") or "")
        if isinstance(err, str):
            return err.lower(), str(raw_body.get("message") or err)
        return str(raw_body.get("code") or "").lower(), str(raw_body.get("message") or "")
    return "", str(raw_body or "")


def _is_modality_rejection(status_code: Optional[int], err_code: str, err_msg: str, has_images: bool) -> bool:
    if not has_images or status_code not in (400, 415, 422):
        return False
    haystack = f"{err_code} {err_msg}".lower()
    tokens = ("input_image", "image_url", "image", "vision", "multimodal", "modality")
    reject_hints = ("unsupported", "not support", "invalid", "disallowed", "not allowed", "forbidden")
    return any(t in haystack for t in tokens) and any(h in haystack for h in reject_hints)


def _classify_http_error(
    status_code: int,
    raw_body: Any,
    *,
    has_images: bool = False,
) -> ResponsesTransportError:
    err_code, err_msg = _extract_error_detail(raw_body)
    if _is_modality_rejection(status_code, err_code, err_msg, has_images):
        return ResponsesModalityUnsupportedError(
            "Current ChatGPT subscription channel does not support image input on this model.",
            http_status=status_code,
            body=raw_body,
        )
    if status_code == 401 or err_code in ("invalid_token", "invalid_grant", "token_expired"):
        return ResponsesTransportError(
            "subscription_reconnect",
            "ChatGPT session expired. Please sign in again.",
            http_status=status_code,
            retryable=False,
            body=raw_body,
            upstream_code=err_code,
        )
    if status_code == 429 or any(
        k in f"{err_code} {err_msg}".lower()
        for k in ("usage_limit", "insufficient_quota", "rate_limit", "quota")
    ):
        return ResponsesTransportError(
            "subscription_quota",
            "ChatGPT plan usage or rate limit reached. Please retry later or switch models.",
            http_status=status_code,
            retryable=False,
            body=raw_body,
            upstream_code=err_code,
        )
    if err_code in ("model_not_found", "model_not_available") or (
        status_code == 404 and any(k in f"{err_code} {err_msg}".lower() for k in ("model", "does not exist", "not found"))
    ):
        return ResponsesTransportError(
            "model_not_found",
            err_msg or f"ChatGPT model is unavailable (HTTP {status_code}).",
            http_status=status_code,
            retryable=False,
            body=raw_body,
            upstream_code=err_code or "model_not_found",
        )
    if status_code == 403 or err_code in ("access_denied", "permission_denied", "forbidden"):
        return ResponsesTransportError(
            "permission_denied",
            err_msg or f"ChatGPT model access denied (HTTP {status_code}).",
            http_status=status_code,
            retryable=False,
            body=raw_body,
            upstream_code=err_code or "permission_denied",
        )
    if status_code == 408:
        return ResponsesTransportError(
            "timeout",
            err_msg or "ChatGPT request timed out (HTTP 408).",
            http_status=status_code,
            retryable=True,
            body=raw_body,
            upstream_code=err_code or "request_timeout",
        )
    if status_code in TRANSIENT_HTTP_STATUSES or status_code >= 500:
        return ResponsesTransportError(
            "upstream_transient",
            f"ChatGPT service returned a temporary error (HTTP {status_code}).",
            http_status=status_code,
            retryable=True,
            body=raw_body,
            upstream_code=err_code,
        )
    return ResponsesTransportError(
        "upstream_error",
        err_msg or f"ChatGPT request failed (HTTP {status_code}).",
        http_status=status_code,
        retryable=False,
        body=raw_body,
        upstream_code=err_code,
    )


def _extract_completed_text(resp_obj: Any) -> str:
    if not isinstance(resp_obj, dict):
        return ""
    if isinstance(resp_obj.get("output_text"), str) and resp_obj["output_text"]:
        return resp_obj["output_text"]
    parts: list[str] = []
    for item in resp_obj.get("output") or []:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("text"), str) and item.get("type") in ("output_text", "text"):
            parts.append(item["text"])
        for content in item.get("content") or []:
            if isinstance(content, dict) and content.get("type") in ("output_text", "text"):
                text = content.get("text")
                if isinstance(text, str):
                    parts.append(text)
    return "".join(parts)


def _normalize_usage(usage: Any) -> Optional[dict[str, Any]]:
    if not isinstance(usage, dict):
        return None
    prompt_tokens = usage.get("input_tokens")
    completion_tokens = usage.get("output_tokens")
    total_tokens = usage.get("total_tokens")
    out: dict[str, Any] = {}
    if isinstance(prompt_tokens, int):
        out["prompt_tokens"] = prompt_tokens
        out["input_tokens"] = prompt_tokens
    if isinstance(completion_tokens, int):
        out["completion_tokens"] = completion_tokens
        out["output_tokens"] = completion_tokens
    if isinstance(total_tokens, int):
        out["total_tokens"] = total_tokens
    return out or None


def _parse_sse_response(response: requests.Response, *, model: str, has_images: bool) -> ResponsesResult:
    """Consume a /v1/responses SSE stream and require response.completed for success."""
    content_type = (response.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if content_type and content_type not in ("text/event-stream", "application/json"):
        raise ResponsesTransportError(
            "invalid_stream",
            f"Unexpected ChatGPT response content type: {content_type}",
            http_status=response.status_code,
            retryable=True,
        )

    # Fallback if a server returned plain JSON despite stream=True.
    if content_type == "application/json":
        try:
            body = response.json()
        except ValueError:
            raise ResponsesTransportError("invalid_stream", "Unreadable JSON response from ChatGPT.", retryable=True) from None
        if isinstance(body, dict) and body.get("error"):
            raise _classify_http_error(response.status_code, body, has_images=has_images)
        text = _extract_completed_text(body)
        return ResponsesResult(
            content=text,
            usage=_normalize_usage(body.get("usage") if isinstance(body, dict) else None),
            model=str(body.get("model") or model) if isinstance(body, dict) else model,
            finish_reason="stop",
        )

    chunks: list[str] = []
    total_bytes = 0
    completed = False
    usage: Optional[dict[str, Any]] = None
    resolved_model = model
    finish_reason = "stop"
    data_lines: list[str] = []

    def _append_text(piece: str) -> None:
        nonlocal total_bytes
        if not piece:
            return
        total_bytes += len(piece.encode("utf-8"))
        if total_bytes > MAX_RESPONSE_BYTES:
            raise ResponsesTransportError("response_too_large", "ChatGPT response exceeded size limit.")
        chunks.append(piece)

    def _finish_incomplete(resp_obj: Any) -> bool:
        nonlocal completed, usage, resolved_model, finish_reason
        details = resp_obj.get("incomplete_details") if isinstance(resp_obj, dict) else None
        reason = str(details.get("reason") or "").lower() if isinstance(details, dict) else ""
        if reason == "max_output_tokens":
            if not chunks:
                fallback = _extract_completed_text(resp_obj)
                if fallback:
                    _append_text(fallback)
            if chunks:
                if isinstance(resp_obj, dict):
                    usage = _normalize_usage(resp_obj.get("usage"))
                    if isinstance(resp_obj.get("model"), str) and resp_obj["model"]:
                        resolved_model = resp_obj["model"]
                finish_reason = "length"
                completed = True
                return True
        raise ResponsesTransportError(
            "response_incomplete",
            "ChatGPT stopped before completing the response.",
            http_status=response.status_code,
            retryable=True,
        )

    def process_event(raw_data: str) -> bool:
        nonlocal completed, usage, resolved_model
        stripped = raw_data.strip()
        if not stripped or stripped == "[DONE]":
            return False
        try:
            event = json.loads(stripped)
        except ValueError:
            raise ResponsesTransportError("invalid_stream", "Malformed event in ChatGPT response stream.", retryable=True) from None
        if not isinstance(event, dict):
            return False
        etype = event.get("type")
        if etype == "response.output_text.delta":
            delta = event.get("delta")
            if isinstance(delta, str):
                _append_text(delta)
            elif isinstance(delta, dict) and isinstance(delta.get("text"), str):
                _append_text(delta["text"])
        elif etype == "response.output_text.done":
            if not chunks and isinstance(event.get("text"), str) and event["text"]:
                _append_text(event["text"])
        elif etype in ("response.completed", "response.done"):
            resp_obj = event.get("response")
            if isinstance(resp_obj, dict):
                status = str(resp_obj.get("status") or "").lower()
                if status == "failed" or resp_obj.get("error"):
                    raise _classify_http_error(response.status_code, resp_obj, has_images=has_images)
                if status == "incomplete":
                    return _finish_incomplete(resp_obj)
            if not chunks:
                fallback = _extract_completed_text(resp_obj)
                if fallback:
                    _append_text(fallback)
            if isinstance(resp_obj, dict):
                usage = _normalize_usage(resp_obj.get("usage"))
                if isinstance(resp_obj.get("model"), str) and resp_obj["model"]:
                    resolved_model = resp_obj["model"]
            completed = True
            return True
        elif etype in ("response.failed", "error"):
            detail = event.get("response") if etype == "response.failed" else event
            raise _classify_http_error(response.status_code, detail, has_images=has_images)
        elif etype == "response.incomplete":
            return _finish_incomplete(event.get("response"))
        return False

    from backend.core.llm_stream import budget_watch
    from backend.core.project_cancellation import checkpoint

    # Decode raw bytes explicitly as UTF-8 instead of relying on requests' response.encoding:
    # - Missing Content-Type leaves encoding=None (iter_lines(decode_unicode=True) yields bytes -> TypeError).
    # - text/event-stream without charset defaults to ISO-8859-1 in requests -> UTF-8 mojibake.
    with budget_watch(response):
        for raw_line in response.iter_lines(decode_unicode=False):
            checkpoint()
            if raw_line is None:
                continue
            if isinstance(raw_line, (bytes, bytearray)):
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r")
            else:
                line = str(raw_line).rstrip("\r")
            if line == "":
                if data_lines:
                    if process_event("\n".join(data_lines)):
                        break
                    data_lines.clear()
                continue
            if line.startswith(":"):
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))
        checkpoint()

    if data_lines and not completed:
        process_event("\n".join(data_lines))

    if not completed:
        raise ResponsesTransportError(
            "stream_interrupted",
            "ChatGPT response stream ended before completion.",
            http_status=response.status_code,
            retryable=True,
        )

    return ResponsesResult(
        content="".join(chunks),
        usage=usage,
        model=resolved_model,
        finish_reason=finish_reason,
    )


def _normalize_timeout(timeout: float | tuple[float, float]) -> tuple[float, float]:
    """Accept either a read timeout float or an existing (connect, read) tuple."""
    if isinstance(timeout, tuple) and len(timeout) == 2:
        connect, read = float(timeout[0]), float(timeout[1])
        return (connect, read)
    read = float(timeout)
    return (min(15.0, read), read)


def _post_stream(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float | tuple[float, float],
) -> requests.Response:
    req_timeout = _normalize_timeout(timeout)
    try:
        return requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=req_timeout,
            stream=True,
            allow_redirects=False,
        )
    except (requests.exceptions.ProxyError, requests.exceptions.ConnectionError):
        session = requests.Session()
        session.trust_env = False
        try:
            return session.post(
                url,
                headers=headers,
                json=payload,
                timeout=req_timeout,
                stream=True,
                allow_redirects=False,
            )
        except Exception:
            session.close()
            raise


def _payload_has_images(payload: dict[str, Any]) -> bool:
    for item in payload.get("input") or []:
        content = item.get("content") if isinstance(item, dict) else None
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in ("input_image", "image_url"):
                    return True
    return False


def call_responses_stream(
    *,
    api_base: str,
    model: str,
    input_messages: list[dict[str, Any]],
    token_provider: Callable[[bool], str],
    instructions: Optional[str] = None,
    extra_kwargs: Optional[dict[str, Any]] = None,
    timeout: float | tuple[float, float] = 180.0,
) -> ResponsesResult:
    """Execute a streaming POST /v1/responses call with 401 refresh and bounded 520/5xx retries."""
    url = f"{api_base.rstrip('/')}/responses"
    payload = build_responses_payload(
        model=model,
        input_messages=input_messages,
        instructions=instructions,
        extra_kwargs=extra_kwargs,
    )
    has_images = _payload_has_images(payload)
    refreshed_on_401 = False
    transient_attempt = 0

    def _can_retry_transient() -> bool:
        from backend.core.job_budget import budget_expired
        from backend.core.project_cancellation import checkpoint
        checkpoint()
        return transient_attempt < len(RETRY_BACKOFFS_SEC) and not budget_expired()

    def _sleep_for_retry() -> bool:
        nonlocal transient_attempt
        if not _can_retry_transient():
            return False
        time.sleep(RETRY_BACKOFFS_SEC[transient_attempt])
        transient_attempt += 1
        from backend.core.job_budget import budget_expired
        from backend.core.project_cancellation import checkpoint
        checkpoint()
        return not budget_expired()

    from backend.core.job_budget import JobDurationExceeded, budget_expired
    from backend.core.project_cancellation import checkpoint

    while True:
        checkpoint()
        if budget_expired():
            raise JobDurationExceeded()
        token = token_provider(refreshed_on_401)
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        try:
            resp = _post_stream(url, headers, payload, timeout=timeout)
        except requests.exceptions.ConnectTimeout:
            if _sleep_for_retry():
                continue
            raise ResponsesTransportError("timeout", "ChatGPT response timed out.", retryable=True) from None
        except requests.exceptions.Timeout:
            raise ResponsesTransportError("timeout", "ChatGPT response timed out.", retryable=True) from None
        except (requests.RequestException, urllib3.exceptions.HTTPError, http.client.HTTPException):
            if _sleep_for_retry():
                continue
            raise ResponsesTransportError("network_error", "Could not reach ChatGPT.", retryable=True) from None
        except (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("SIWC /v1/responses post failed unexpectedly: exc=%s", type(exc).__name__)
            raise ResponsesTransportError(
                "transport_error",
                f"ChatGPT transport error ({type(exc).__name__}).",
                retryable=False,
            ) from None

        try:
            if resp.status_code == 401 and not refreshed_on_401:
                refreshed_on_401 = True
                continue
            if resp.status_code in TRANSIENT_HTTP_STATUSES and _sleep_for_retry():
                continue
            if resp.status_code < 200 or resp.status_code >= 300:
                try:
                    err_body: Any = resp.json()
                except ValueError:
                    err_body = resp.text[:1024]
                raise _classify_http_error(resp.status_code, err_body, has_images=has_images)
            return _parse_sse_response(resp, model=model, has_images=has_images)
        except requests.exceptions.Timeout:
            raise ResponsesTransportError("timeout", "ChatGPT response timed out.", retryable=True) from None
        except (requests.RequestException, urllib3.exceptions.HTTPError, http.client.HTTPException):
            if _sleep_for_retry():
                continue
            raise ResponsesTransportError(
                "stream_interrupted",
                "ChatGPT response stream ended before completion.",
                http_status=resp.status_code,
                retryable=True,
            ) from None
        except ResponsesTransportError as exc:
            if (
                exc.retryable
                and exc.code in ("stream_interrupted", "upstream_transient", "response_incomplete", "invalid_stream")
                and _sleep_for_retry()
            ):
                continue
            raise
        except (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "SIWC /v1/responses stream parse failed unexpectedly: exc=%s http_status=%s content_type=%s",
                type(exc).__name__,
                getattr(resp, "status_code", None),
                (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()[:64],
            )
            raise ResponsesTransportError(
                "invalid_stream",
                f"ChatGPT response stream failed ({type(exc).__name__}).",
                http_status=getattr(resp, "status_code", None),
                retryable=False,
            ) from None
        finally:
            try:
                resp.close()
            except Exception:  # noqa: BLE001
                pass


def probe_vision_support(
    *,
    access_token: str,
    model: str,
    api_base: str,
    timeout: float = 12.0,
) -> Optional[bool]:
    """Optional 1x1 PNG self-probe: True=supported, False=rejected modality, None=inconclusive."""
    try:
        call_responses_stream(
            api_base=api_base,
            model=model,
            input_messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "Reply OK."},
                        {"type": "input_image", "image_url": _TINY_PNG_DATA_URI, "detail": "low"},
                    ],
                }
            ],
            token_provider=lambda _force: access_token,
            timeout=timeout,
        )
        return True
    except ResponsesModalityUnsupportedError:
        return False
    except Exception:  # noqa: BLE001
        return None

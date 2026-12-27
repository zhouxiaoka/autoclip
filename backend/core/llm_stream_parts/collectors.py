"""SSE, OpenAI SDK, and requests stream collectors plus clip-job budget watchdog."""
from __future__ import annotations

import contextvars
import json
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from backend.core.failure_logging import failure_logger

from .io_helpers import (
    _content_type,
    _decode_line,
    _error_body,
    _flushable,
    _http_error,
    _is_json_http_body,
    _lines,
    _read_bounded,
)
from .parsers import (
    CollectedChat,
    StreamError,
    StreamRejected,
    _choice_text,
    _coerce_status,
    _extract_json_from_reasoning,
    _gemini_text,
    _output_finish,
    _output_text,
    _raise_if_envelope_error,
    _status_of_error_object,
    _usage,
    merge_text,
)

logger = failure_logger("backend.core.llm_stream")


def _stream():
    from backend.core import llm_stream

    return llm_stream


def collect_sse(lines: Any) -> CollectedChat:
    """Assemble one chat completion from SSE lines. A single JSON body also works."""
    s = _stream()
    if isinstance(lines, (str, bytes)):
        text = lines.decode("utf-8", "replace") if isinstance(lines, bytes) else lines
        stripped = text.lstrip()
        if stripped.startswith("{") and not stripped.startswith("data:"):
            return s.from_chat_json(json.loads(stripped))
        lines = text.splitlines()
    content = ""
    reasoning_buf = ""
    usage = None
    finish = None
    model = None
    saw_reasoning = False
    buffer: list[str] = []
    state = {"guard": 0.0, "kind": "", "note_at": 0.0, "note_chars": -1}

    def emit(parts: list[str]) -> bool:
        nonlocal content, reasoning_buf, usage, finish, model, saw_reasoning
        payload = "\n".join(parts).strip()
        if not payload:
            return False
        if payload == "[DONE]":
            return True
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError("invalid stream event") from exc
        if not isinstance(data, dict):
            raise ValueError("invalid stream event")
        if data.get("error"):
            err = data["error"]
            status = _status_of_error_object(err, data)
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise StreamError(str(message or err), status_code=status, body=data)
        _raise_if_envelope_error(data)
        if isinstance(data.get("model"), str):
            model = data["model"]
        mapped = _usage(data.get("usage"))
        if mapped:
            usage = mapped
        for choice in data.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            index = choice.get("index")
            if index not in (None, 0):
                continue
            piece, reasoning, reason = _choice_text(choice)
            if reason:
                finish = reason
            if reasoning:
                saw_reasoning = True
                reasoning_buf = merge_text(reasoning_buf, reasoning)
            if piece:
                content = merge_text(content, piece)
        s._note(state, chars=len(content), thinking=saw_reasoning and not content)
        return False

    for raw in lines:
        s._guard(state)
        line = _decode_line(raw)
        if line is None:
            continue
        if line == "":
            if buffer and emit(buffer):
                break
            buffer = []
            continue
        if line.startswith(":"):
            if buffer and _flushable(buffer) and emit(buffer):
                break
            if buffer and _flushable(buffer):
                buffer = []
            s._note(state, chars=len(content), thinking=not content)
            continue
        if line.startswith("data:"):
            value = line[5:]
            if value.startswith(" "):
                value = value[1:]
            if buffer and _flushable(buffer):
                if emit(buffer):
                    break
                buffer = []
            buffer.append(value)
            continue
    else:
        if buffer:
            emit(buffer)
    s._guard(state)
    if s._RECOVER_JSON_REASONING.get() and not (content or "").strip() and reasoning_buf:
        recovered = _extract_json_from_reasoning(reasoning_buf)
        if recovered:
            content = recovered
    return CollectedChat(content, usage, finish, model, reasoning=reasoning_buf)


def collect_sdk(response: Any) -> CollectedChat:
    """Read an SDK stream, or the completion object a host returned instead."""
    s = _stream()
    if not is_chunk_stream(response):
        return s.from_sdk_completion(response)
    if _is_json_http_body(response):
        with s.budget_watch(response):
            try:
                raw = response.response
                read = getattr(raw, "read", None)
                if callable(read):
                    read()
                data = raw.json()
            finally:
                s._close(response)
        if not isinstance(data, dict):
            raise ValueError("completion was not an object")
        _raise_if_envelope_error(data)
        return s.from_chat_json(data)
    with s.budget_watch(response):
        try:
            return _consume_chunks(response)
        finally:
            s._close(response)


def is_chunk_stream(response: Any) -> bool:
    if response is None or isinstance(response, (str, bytes, dict, list, tuple)):
        return False
    if getattr(response, "__stream__", None) is not None and hasattr(response, "__iter__"):
        return True
    if hasattr(response, "read") and hasattr(response, "readline") and not hasattr(response, "choices"):
        return False
    if hasattr(response, "status_code") and hasattr(response, "output") and not hasattr(response, "__next__"):
        return False
    if hasattr(response, "choices") and not hasattr(response, "__next__"):
        return False
    return hasattr(response, "__iter__") and hasattr(response, "__next__")


def read_completion_response(response: Any) -> dict[str, Any]:
    """HTTP body -> the chat JSON vision already understands."""
    s = _stream()
    with s.budget_watch(response):
        ctype = _content_type(response)
        if "text/event-stream" in ctype:
            return s.collect_sse(_lines(response)).as_completion()
        raw = _read_bounded(response)
        if isinstance(raw, str):
            text = raw
        else:
            text = raw.decode("utf-8-sig", "replace")
        stripped = text.lstrip()
        if stripped.startswith("data:") or stripped.startswith("event:") or stripped.startswith(":"):
            return s.collect_sse(text.splitlines()).as_completion()
        if not stripped:
            raise ValueError("empty completion")
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("completion was not an object")
        _raise_if_envelope_error(data)
        return data


def post_chat_completion(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: Any,
    refresh_timeout,
    post=None,
) -> CollectedChat:
    """POST ``stream: true``. One fallback to ``stream: false`` when the host refuses it."""
    import requests

    s = _stream()
    send = post or requests.post
    body = dict(payload)
    body["stream"] = True
    response = send(url, headers=headers, json=body, timeout=timeout, stream=True)
    rejected: BaseException | None = None
    try:
        with s.budget_watch(response):
            status = getattr(response, "status_code", 200)
            if status >= 400:
                err = _error_body(response)
                if body.get("stream") is True and s.stream_rejected(status, err):
                    rejected = _http_error(status, err)
                else:
                    raise _http_error(status, err)
            else:
                return s._collect_requests(response)
    finally:
        s._close(response)
    if rejected is None:
        raise RuntimeError("chat completion produced no response")
    from backend.core.llm_degrade import consume_chunk_call, single_attempt_cap_active

    if single_attempt_cap_active() or not consume_chunk_call():
        raise rejected
    logger.info("上游不接受 stream，改回整包响应再试一次")
    fallback = dict(body)
    fallback["stream"] = False
    again = send(url, headers=headers, json=fallback, timeout=refresh_timeout(), stream=False)
    try:
        status = getattr(again, "status_code", 200)
        if status >= 400:
            raise _http_error(status, _error_body(again))
        return s._collect_requests(again)
    finally:
        s._close(again)


def create_openai_chat(client: Any, payload: dict[str, Any], timeout: Any, refresh_timeout) -> Any:
    """SDK create. A stream rejection retries once as a single JSON completion."""
    s = _stream()

    def once(body: dict[str, Any], limit: Any) -> Any:
        call = {} if limit is None else {"timeout": limit}
        from backend.core.job_budget import budget_expired

        started = time.monotonic()
        if s._buffered_completion.get():
            with client.chat.completions.with_streaming_response.create(
                **{**body, "stream": False}, **call
            ) as response:
                with s.budget_watch(response.http_response):
                    return response.parse()
        try:
            return client.chat.completions.create(**body, **call)
        except Exception:
            if budget_expired():
                phase = "open_stream" if body.get("stream") else "completion"
                logger.warning(
                    "LLM deadline phase=%s elapsed_ms=%d abort=no_response_handle",
                    phase,
                    round((time.monotonic() - started) * 1000),
                )
            raise

    try:
        return once(payload, timeout)
    except Exception as error:  # noqa: BLE001
        if s._buffered_completion.get() or payload.get("stream") is not True or not s.exception_rejects_stream(error):
            raise
        from backend.core.llm_degrade import consume_chunk_call, single_attempt_cap_active

        if single_attempt_cap_active() or not consume_chunk_call():
            raise
        logger.info("上游不接受 stream，改回整包响应再试一次")
        fallback = dict(payload)
        fallback["stream"] = False
        return once(fallback, refresh_timeout())


@contextmanager
def budget_watch(response: Any) -> Iterator[None]:
    """Close a stalled stream once this clip job has spent its wall-clock cap."""
    from backend.core.job_budget import budget_expired, clip_job_active

    s = _stream()
    if response is None or not clip_job_active():
        yield
        return
    ctx = contextvars.copy_context()
    stop = threading.Event()
    started = time.monotonic()
    abort = "not_requested"

    def run() -> None:
        nonlocal abort
        while not stop.is_set():
            if ctx.run(budget_expired):
                abort = "in_progress"
                abort = s._abort_stream(response)
                return
            if stop.wait(0.25):
                return

    thread = threading.Thread(target=run, name="autoclip-llm-budget", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1.0)
        if budget_expired():
            raw = getattr(response, "response", response)
            status = getattr(raw, "status_code", None)
            logger.warning(
                "LLM deadline phase=response_body http_status=%s elapsed_ms=%d abort=%s",
                status if type(status) is int else "unavailable",
                round((time.monotonic() - started) * 1000),
                abort,
            )


def _consume_chunks(response: Any) -> CollectedChat:
    s = _stream()
    content = ""
    reasoning_buf = ""
    usage = None
    finish = None
    model = None
    saw_reasoning = False
    started = False
    state = {"guard": 0.0, "kind": "", "note_at": 0.0, "note_chars": -1}
    try:
        for chunk in response:
            s._guard(state)
            started = True
            if isinstance(getattr(chunk, "model", None), str):
                model = chunk.model
            mapped = _usage(getattr(chunk, "usage", None))
            if mapped:
                usage = mapped
            status = getattr(chunk, "status_code", None)
            if isinstance(status, int) and status != 200:
                code = getattr(chunk, "code", None)
                message = getattr(chunk, "message", None) or "stream error"
                raise StreamError(str(message), status_code=status, body={"code": code, "message": message})
            output = getattr(chunk, "output", None)
            choices = getattr(chunk, "choices", None)
            if choices:
                for choice in choices:
                    index = getattr(choice, "index", None)
                    if index not in (None, 0):
                        continue
                    piece, reasoning, reason = _choice_text(choice)
                    if reason:
                        finish = reason
                    if reasoning:
                        saw_reasoning = True
                        reasoning_buf = merge_text(reasoning_buf, reasoning)
                    if piece:
                        content = merge_text(content, piece)
            elif output is not None:
                piece = _output_text(output)
                reason = _output_finish(output)
                if reason:
                    finish = reason
                if piece:
                    content = merge_text(content, piece)
                mapped = _usage(getattr(chunk, "usage", None))
                if mapped:
                    usage = mapped
            else:
                piece = _gemini_text(chunk)
                if piece:
                    content = merge_text(content, piece)
                reason = getattr(chunk, "finish_reason", None)
                if reason:
                    finish = reason
            s._note(state, chars=len(content), thinking=saw_reasoning and not content)
    except StreamError:
        raise
    except Exception as error:  # noqa: BLE001
        if not started and s.exception_rejects_stream(error):
            raise StreamRejected(error) from error
        raise
    s._guard(state)
    if s._RECOVER_JSON_REASONING.get() and not (content or "").strip() and reasoning_buf:
        recovered = _extract_json_from_reasoning(reasoning_buf)
        if recovered:
            content = recovered
    return CollectedChat(content, usage, finish, model, reasoning=reasoning_buf)


def _collect_requests(response: Any) -> CollectedChat:
    s = _stream()
    ctype = _content_type(response)
    if "text/event-stream" in ctype:
        lines = response.iter_lines(decode_unicode=True) if hasattr(response, "iter_lines") else _lines(response)
        return s.collect_sse(lines)
    if hasattr(response, "json"):
        try:
            data = response.json()
        except Exception:  # noqa: BLE001
            data = None
        if isinstance(data, dict):
            _raise_if_envelope_error(data)
            return s.from_chat_json(data)
    text = getattr(response, "text", None)
    if text is None and hasattr(response, "content"):
        raw = response.content
        text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
    stripped = (text or "").lstrip()
    if stripped.startswith("data:") or stripped.startswith(":"):
        return s.collect_sse(stripped.splitlines())
    if stripped.startswith("{"):
        return s.from_chat_json(json.loads(stripped))
    low = stripped[:256].lower()
    if "text/html" in ctype or low.startswith(("<!doctype html", "<html", "<head", "<title")):
        status = _coerce_status(getattr(response, "status_code", None)) or 200
        raise StreamError("unexpected html completion", status_code=status, body=stripped[:512])
    raise ValueError("invalid completion")

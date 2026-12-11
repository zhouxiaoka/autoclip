"""Low-level HTTP stream reading, cancellation guards, progress notes, and socket abort helpers."""
from __future__ import annotations

import json
import time
from typing import Any

from backend.core.failure_logging import failure_logger

logger = failure_logger("backend.core.llm_stream")


def _stream():
    from backend.core import llm_stream

    return llm_stream


def _guard(state: dict[str, Any]) -> None:
    from backend.core.project_cancellation import checkpoint

    checkpoint()
    state["guard"] = state.get("guard", 0.0)


def _note(state: dict[str, Any], *, chars: int, thinking: bool) -> None:
    kind = "content" if chars > 0 else "thinking" if thinking else ""
    if not kind:
        return
    message = "模型思考中" if chars <= 0 else f"模型持续返回中（已接收 {chars} 字）"
    now = time.monotonic()
    if (
        kind == state.get("kind")
        and now - float(state.get("note_at") or 0) < 2
        and abs(chars - int(state.get("note_chars") or -1)) < 32
    ):
        return
    state["kind"] = kind
    state["note_at"] = now
    state["note_chars"] = chars
    try:
        from backend.core.project_cancellation import current
        from backend.services.simple_progress import note_activity

        project_id = current()
        if project_id:
            note_activity(project_id, message)
    except Exception:  # noqa: BLE001 - a progress write must not fail the completion
        logger.debug("流式进度未写入", exc_info=True)


def _lines(response: Any):
    readline = getattr(response, "readline", None)
    if not callable(readline):
        raw = _read_bounded(response)
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        yield from text.splitlines()
        return
    while True:
        try:
            line = readline()
        except AttributeError as error:
            if getattr(response, "fp", True) is None:
                raise ConnectionError("HTTP stream closed mid-read") from error
            raise
        if not line:
            break
        yield line


def _read_bounded(response: Any) -> bytes:
    read = getattr(response, "read", None)
    if not callable(read):
        return b""
    parts: list[bytes] = []
    while True:
        from backend.core.project_cancellation import checkpoint

        checkpoint()
        chunk = read(8192)
        if not chunk:
            break
        if isinstance(chunk, str):
            chunk = chunk.encode()
        parts.append(chunk)
    return b"".join(parts)


def _is_json_http_body(response: Any) -> bool:
    raw = getattr(response, "response", None)
    if raw is None or raw is response or not callable(getattr(raw, "json", None)):
        return False
    ctype = _content_type(raw)
    return bool(ctype) and "text/event-stream" not in ctype and "json" in ctype


def _content_type(response: Any) -> str:
    headers = getattr(response, "headers", None)
    if headers is None or not hasattr(headers, "get"):
        return ""
    value = headers.get("Content-Type") or headers.get("content-type") or ""
    return str(value).lower()


def _decode_line(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        line = raw.decode("utf-8", "replace")
    else:
        line = str(raw)
    return line.rstrip("\r\n")


def _flushable(buffer: list[str]) -> bool:
    if len(buffer) != 1:
        return False
    text = buffer[0].strip()
    if text == "[DONE]":
        return True
    if not text or not text.startswith("{"):
        return False
    try:
        json.loads(text)
    except json.JSONDecodeError:
        return False
    return True


def _error_body(response: Any) -> Any:
    try:
        return response.json()
    except Exception:  # noqa: BLE001
        text = getattr(response, "text", None)
        if text is None:
            return ""
        return {"message": text}


def _http_error(status: int, body: Any) -> RuntimeError:
    error = RuntimeError(str(body))
    error.status_code = status  # type: ignore[attr-defined]
    error.body = body  # type: ignore[attr-defined]
    return error


def _abort_stream(obj: Any) -> str:
    """Wake a blocked HTTP/1 SDK read before closing its response."""
    shutdown = False
    try:
        import socket

        raw = getattr(obj, "response", obj)
        extensions = getattr(raw, "extensions", {})
        if extensions.get("http_version") in (b"HTTP/1.0", b"HTTP/1.1"):
            network = extensions.get("network_stream")
            sock = network.get_extra_info("socket") if network is not None else None
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
                shutdown = True
    except Exception:  # noqa: BLE001
        pass
    closed = _stream()._close(obj)
    return "socket_shutdown" if shutdown else ("close_returned" if closed else "close_unconfirmed")


def _close(obj: Any) -> bool:
    close = getattr(obj, "close", None)
    if not callable(close):
        return False
    try:
        close()
        return True
    except Exception:  # noqa: BLE001
        return False

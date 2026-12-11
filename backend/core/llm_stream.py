"""Consume OpenAI-compatible streams so a long think does not sit on a silent socket
(Facade; implementation split into llm_stream_parts/).

Text and vision completions ask for ``stream: true`` and assemble the deltas.
A host that rejects the flag, or answers HTTP 200 with one JSON body, is read
as a normal completion. The clip-job budget still applies: each chunk checks
the cap, and a watchdog closes a stalled socket once the cap is already spent.
Connection probes stay non-stream; that path is owned by provider validation.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Iterator

from backend.core.failure_logging import failure_logger
from backend.core.llm_stream_parts.collectors import (
    _collect_requests,
    _consume_chunks,
    budget_watch,
    collect_sdk,
    collect_sse,
    create_openai_chat,
    is_chunk_stream,
    post_chat_completion,
    read_completion_response,
)
from backend.core.llm_stream_parts.io_helpers import (
    _abort_stream,
    _close,
    _content_type,
    _decode_line,
    _error_body,
    _flushable,
    _guard,
    _http_error,
    _is_json_http_body,
    _lines,
    _note,
    _read_bounded,
)
from backend.core.llm_stream_parts.parsers import (
    _REJECT_PHRASES,
    _REJECT_STATUS,
    _REQUIRED_PHRASES,
    _TRAILING_DECORATION,
    CollectedChat,
    StreamError,
    StreamRejected,
    _choice_text,
    _coerce_status,
    _extract_json_from_reasoning,
    _field,
    _flatten,
    _gemini_text,
    _output_finish,
    _output_text,
    _raise_if_envelope_error,
    _sdk_usage,
    _status_of,
    _status_of_error_object,
    _usage,
    exception_rejects_stream,
    from_chat_json,
    from_sdk_completion,
    merge_text,
    stream_rejected,
    text_of,
)

logger = failure_logger(__name__)

_RECOVER_JSON_REASONING: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "autoclip_recover_json_reasoning",
    default=False,
)

_buffered_completion = contextvars.ContextVar("buffered_completion", default=False)


@contextmanager
def recover_json_from_reasoning(enabled: bool = True) -> Iterator[None]:
    """Opt-in scope for JSON-expecting callers so plain-text calls never extract from reasoning."""
    token = _RECOVER_JSON_REASONING.set(bool(enabled))
    try:
        yield
    finally:
        _RECOVER_JSON_REASONING.reset(token)


@contextmanager
def buffered_completion():
    """Retry a stalled structured stream as one JSON body, scoped to this call."""
    token = _buffered_completion.set(True)
    try:
        yield
    finally:
        _buffered_completion.reset(token)


__all__ = [
    "CollectedChat",
    "StreamError",
    "StreamRejected",
    "_RECOVER_JSON_REASONING",
    "_REJECT_PHRASES",
    "_REJECT_STATUS",
    "_REQUIRED_PHRASES",
    "_TRAILING_DECORATION",
    "_abort_stream",
    "_buffered_completion",
    "_choice_text",
    "_close",
    "_coerce_status",
    "_collect_requests",
    "_consume_chunks",
    "_content_type",
    "_decode_line",
    "_error_body",
    "_extract_json_from_reasoning",
    "_field",
    "_flatten",
    "_flushable",
    "_gemini_text",
    "_guard",
    "_http_error",
    "_is_json_http_body",
    "_lines",
    "_note",
    "_output_finish",
    "_output_text",
    "_raise_if_envelope_error",
    "_read_bounded",
    "_sdk_usage",
    "_status_of",
    "_status_of_error_object",
    "_usage",
    "budget_watch",
    "buffered_completion",
    "collect_sdk",
    "collect_sse",
    "create_openai_chat",
    "exception_rejects_stream",
    "from_chat_json",
    "from_sdk_completion",
    "is_chunk_stream",
    "merge_text",
    "post_chat_completion",
    "read_completion_response",
    "recover_json_from_reasoning",
    "stream_rejected",
    "text_of",
]

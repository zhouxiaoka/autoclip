"""Unified structured run-log correlation context and thread context propagation.

Binds strict, redacted-safe identifiers (`project_id`, `job_id`, `attempt_id`,
`stage`) into a single `ContextVar` so every log line and Sentry breadcrumb along
`import -> download -> ASR -> Editorial v2 -> framing -> packaging -> render ->
automotion -> publish` can be grepped by correlation ID without ever logging
user text, credentials, or file paths.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from contextlib import contextmanager
import contextvars
from dataclasses import dataclass
import logging
import re
import threading
from typing import Any, TypeVar

T = TypeVar("T")

# Strict identifier token: UUIDs, hex/alphanumeric IDs, dotted/underscored stage names.
# Rejects spaces, paths, URLs, credentials, and free-form user text.
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def sanitize_context_id(value: object) -> str:
    """Return a validated correlation token or '' if missing/unsafe."""
    if value is None or isinstance(value, bool):
        return ""
    text = str(value).strip()
    if not text or not _SAFE_TOKEN_RE.fullmatch(text):
        return ""
    return text


@dataclass(frozen=True)
class RunLogContext:
    project_id: str = ""
    job_id: str = ""
    attempt_id: str = ""
    stage: str = ""

    def is_empty(self) -> bool:
        return not (self.project_id or self.job_id or self.attempt_id or self.stage)

    def format_prefix(self) -> str:
        parts: list[str] = []
        if self.project_id:
            parts.append(f"project={self.project_id}")
        if self.job_id:
            parts.append(f"job={self.job_id}")
        if self.attempt_id:
            parts.append(f"attempt={self.attempt_id}")
        if self.stage:
            parts.append(f"stage={self.stage}")
        return f"[{' '.join(parts)}]" if parts else ""


_EMPTY_CTX = RunLogContext()
_RUN_CTX: contextvars.ContextVar[RunLogContext] = contextvars.ContextVar(
    "autoclip_run_log_context",
    default=_EMPTY_CTX,
)


def get_run_context() -> RunLogContext:
    """Return the active `RunLogContext` for the current execution context."""
    return _RUN_CTX.get()


def format_run_context(ctx: RunLogContext | None = None) -> str:
    """Format the active (or provided) `RunLogContext` as a compact log prefix."""
    return (ctx or _RUN_CTX.get()).format_prefix()


def _record_sentry_breadcrumb(ctx: RunLogContext) -> None:
    """Attach a structured, ID-only breadcrumb when Sentry SDK is loaded."""
    if ctx.is_empty():
        return
    try:
        import sys
        sentry_sdk = sys.modules.get("sentry_sdk")
        if sentry_sdk is None:
            return
        data = {
            k: v
            for k, v in (
                ("project_id", ctx.project_id),
                ("job_id", ctx.job_id),
                ("attempt_id", ctx.attempt_id),
                ("stage", ctx.stage),
            )
            if v
        }
        sentry_sdk.add_breadcrumb(
            category="studio.run",
            message=ctx.stage or "run_context",
            level="info",
            data=data,
        )
    except Exception:  # noqa: BLE001 - telemetry must never interrupt production
        return


@contextmanager
def bind_run_context(
    *,
    project_id: object = None,
    job_id: object = None,
    attempt_id: object = None,
    stage: object = None,
) -> Iterator[RunLogContext]:
    """Merge non-None correlation fields into the active `RunLogContext`."""
    current = _RUN_CTX.get()
    merged = RunLogContext(
        project_id=sanitize_context_id(project_id) if project_id is not None else current.project_id,
        job_id=sanitize_context_id(job_id) if job_id is not None else current.job_id,
        attempt_id=sanitize_context_id(attempt_id) if attempt_id is not None else current.attempt_id,
        stage=sanitize_context_id(stage) if stage is not None else current.stage,
    )
    token = _RUN_CTX.set(merged)
    if merged != current:
        _record_sentry_breadcrumb(merged)
    try:
        yield merged
    finally:
        _RUN_CTX.reset(token)


class RunContextFilter(logging.Filter):
    """Attach structured `RunLogContext` attributes and compact prefix to every LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _RUN_CTX.get()
        record.project_id = ctx.project_id
        record.job_id = ctx.job_id
        record.attempt_id = ctx.attempt_id
        record.stage = ctx.stage
        if getattr(record, "_autoclip_ctx_attached", False):
            return True
        prefix = ctx.format_prefix()
        if not prefix:
            return True
        # Preserve uvicorn.access 5-tuple args shape for AccessFormatter.
        if record.name == "uvicorn.access" and isinstance(record.args, tuple) and len(record.args) == 5:
            return True
        record.msg = f"{prefix} {record.msg}"
        record._autoclip_ctx_attached = True
        return True


_CTX_FILTER = RunContextFilter()


def install_run_context_filter(*extra_loggers: logging.Logger) -> RunContextFilter:
    """Idempotently attach `RunContextFilter` to root and configured handlers."""
    root = logging.getLogger()
    if not any(isinstance(f, RunContextFilter) for f in root.filters):
        root.addFilter(_CTX_FILTER)
    for handler in root.handlers:
        if not any(isinstance(f, RunContextFilter) for f in handler.filters):
            handler.addFilter(_CTX_FILTER)
    for lg in extra_loggers:
        for handler in lg.handlers:
            if not any(isinstance(f, RunContextFilter) for f in handler.filters):
                handler.addFilter(_CTX_FILTER)
    return _CTX_FILTER


def submit_with_context(
    executor: Executor,
    fn: Callable[..., T],
    *args: Any,
    **kwargs: Any,
) -> Future[T]:
    """Submit `fn(*args, **kwargs)` to `executor` preserving the caller's `contextvars.Context`."""
    ctx = contextvars.copy_context()
    return executor.submit(ctx.run, fn, *args, **kwargs)


def start_thread_with_context(
    target: Callable[..., Any],
    *args: Any,
    name: str | None = None,
    daemon: bool = True,
    **kwargs: Any,
) -> threading.Thread:
    """Start a `threading.Thread` preserving the caller's `contextvars.Context`."""
    ctx = contextvars.copy_context()
    thread = threading.Thread(
        target=ctx.run,
        args=(target, *args),
        kwargs=kwargs,
        name=name,
        daemon=daemon,
    )
    thread.start()
    return thread

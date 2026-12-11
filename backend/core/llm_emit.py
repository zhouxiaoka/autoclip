"""Line A emitters for 1.5.7 success-rate events (Facade; split into llm_emit_parts/).

Schema and sanitizers stay in ``llm_telemetry``; classification stays in
``upstream_errors``. This module only posts allowlisted properties.
Keys, prompts, captions and full URLs never become event fields.
"""
from __future__ import annotations

import contextvars
import itertools
import logging
import threading
import time
import urllib.error
import urllib.request
from collections import deque

from backend.core import llm_telemetry as schema
from backend.core.failure_attribution import MODEL_ERROR_CODES, chain as _chain, record_of
from backend.core.llm_emit_parts.emitters import (
    _asr_provider_from_code,
    _count,
    _current_request_stage,
    _current_stage,
    _elapsed_ms,
    _http_status,
    _provider_base_url,
    _provider_label,
    _provider_name,
    _request_properties,
    _safe_model,
    _tokens_from_usage,
    _transcription_check,
    emit_asr_readiness_checked,
    emit_provider_validation_finished,
    emit_vision_request,
    observe_provider_call,
    request_finished,
    sent_vision_identity,
)
from backend.core.llm_emit_parts.run_state import (
    RequestRecord,
    _DegradeAcc,
    _RunAcc,
    _attach_record,
    _bind_degrade_run,
    _degrade_cell,
    _remember_run,
    _request_upstream_fallback,
    _sync_last_degrade,
    attribution,
    attribution_snapshot,
    bind_context,
    classify_run_upstream,
    configured_connection_fields,
    current_degrade_count,
    current_retry_count,
    failure_in_hand,
    failure_now,
    freeze_phase_identity,
    increment_degrade_count,
    is_model_error,
    normalize_failure_stage,
    normalize_request_stage,
    reset_degrade_count,
    reset_retry_count,
    run_snapshot,
    run_usage_checkpoint,
    sentry_tags_for_error,
    set_degrade_count,
    set_retry_count,
    track_run,
)
from backend.core.llm_emit_parts.transport import (
    Rejected,
    _drain_events,
    _post_event,
    _submit_event,
    wait_until_idle,
)

logger = logging.getLogger(__name__)

_retry_count: contextvars.ContextVar[int] = contextvars.ContextVar("llm_retry_count", default=0)
_retry_peak: contextvars.ContextVar[int] = contextvars.ContextVar("llm_retry_peak", default=0)


def begin_logical_call() -> None:
    """Mark the start of one logical model call (all its attempts share one retry peak)."""
    _retry_peak.set(0)


_degrade_run_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("llm_degrade_run_id", default=None)
_call_ctx: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("llm_call_ctx", default=None)
_run_acc: contextvars.ContextVar[_RunAcc | None] = contextvars.ContextVar("llm_run_acc", default=None)
_held_failure: contextvars.ContextVar[BaseException | None] = contextvars.ContextVar(
    "autoclip_held_failure", default=None
)

_DEGRADE_CAP = 32
_degrade_seq = itertools.count(1)
_degrade_registry_lock = threading.Lock()
_degrade_runs: dict[int, _DegradeAcc] = {}

_STAGE_ALIASES = {
    "INGEST": "ingest",
    "SUBTITLE": "subtitle",
    "ANALYZE": "analyze",
    "HIGHLIGHT": "analyze",
    "EXPORT": "render",
    "DONE": "render",
    "rendering": "render",
    "analysis": "analyze",
    "visual_analysis": "vision",
    "ai_cover": "other",
    "packaging": "render",
}
_OUTCOME_ALIASES = {
    "completed": "success",
    "ok": "success",
    "success": "success",
    "failed": "error",
    "error": "error",
}
_RESULT_ALIASES = {
    "ok": "success",
    "success": "success",
    "failed": "failed",
    "skipped": "skipped",
}

_RECORD_ATTR = "_autoclip_request_record"
ATTRIBUTION_SOURCE_REQUEST = "request"
ATTRIBUTION_SOURCE_PHASE = "phase"
ATTRIBUTION_SOURCE_LOCAL = "local"
ATTRIBUTION_SOURCES = frozenset({ATTRIBUTION_SOURCE_REQUEST, ATTRIBUTION_SOURCE_PHASE, ATTRIBUTION_SOURCE_LOCAL})

_EVENT_LIMIT = 64
_events: deque = deque()
_events_guard = threading.Lock()
_events_wake = threading.Event()
_events_idle = threading.Event()
_events_idle.set()
_events_sending = False
_events_worker: threading.Thread | None = None


__all__ = [
    "ATTRIBUTION_SOURCES",
    "ATTRIBUTION_SOURCE_LOCAL",
    "ATTRIBUTION_SOURCE_PHASE",
    "ATTRIBUTION_SOURCE_REQUEST",
    "MODEL_ERROR_CODES",
    "Rejected",
    "RequestRecord",
    "_DEGRADE_CAP",
    "_DegradeAcc",
    "_EVENT_LIMIT",
    "_OUTCOME_ALIASES",
    "_RECORD_ATTR",
    "_RESULT_ALIASES",
    "_RunAcc",
    "_STAGE_ALIASES",
    "_asr_provider_from_code",
    "_attach_record",
    "_bind_degrade_run",
    "_call_ctx",
    "_chain",
    "_count",
    "_current_request_stage",
    "_current_stage",
    "_degrade_cell",
    "_degrade_registry_lock",
    "_degrade_run_id",
    "_degrade_runs",
    "_degrade_seq",
    "_drain_events",
    "_elapsed_ms",
    "_events",
    "_events_guard",
    "_events_idle",
    "_events_sending",
    "_events_wake",
    "_events_worker",
    "_held_failure",
    "_http_status",
    "_post_event",
    "_provider_base_url",
    "_provider_label",
    "_provider_name",
    "_remember_run",
    "_request_properties",
    "_request_upstream_fallback",
    "_retry_count",
    "_retry_peak",
    "_run_acc",
    "_safe_model",
    "_submit_event",
    "_sync_last_degrade",
    "_tokens_from_usage",
    "_transcription_check",
    "attribution",
    "attribution_snapshot",
    "begin_logical_call",
    "bind_context",
    "classify_run_upstream",
    "configured_connection_fields",
    "current_degrade_count",
    "current_retry_count",
    "emit_asr_readiness_checked",
    "emit_provider_validation_finished",
    "emit_vision_request",
    "failure_in_hand",
    "failure_now",
    "freeze_phase_identity",
    "increment_degrade_count",
    "is_model_error",
    "normalize_failure_stage",
    "normalize_request_stage",
    "observe_provider_call",
    "record_of",
    "request_finished",
    "reset_degrade_count",
    "reset_retry_count",
    "run_snapshot",
    "run_usage_checkpoint",
    "schema",
    "sent_vision_identity",
    "sentry_tags_for_error",
    "set_degrade_count",
    "set_retry_count",
    "time",
    "track_run",
    "urllib",
    "wait_until_idle",
]

"""Per-run LLM telemetry state, retry/degrade counters, attribution, and Sentry tags."""
from __future__ import annotations

import contextvars
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from backend.core import llm_telemetry as schema
from backend.core.upstream_errors import UpstreamErrorType, classify_upstream_error, http_error_parts


def _emit():
    from backend.core import llm_emit

    return llm_emit


@dataclass
class _DegradeAcc:
    count: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)


@dataclass(frozen=True)
class RequestRecord:
    """ONE immutable record per model request."""

    seq: int
    role: str
    provider: str = ""
    config_source: str = ""
    model: str | None = None
    base_url_host: str | None = None
    outcome: str = ""
    http_status: int | None = None
    upstream_error_type: str | None = None
    failure_stage: str | None = None

    def attribution(self) -> dict[str, Any]:
        if not (self.provider and self.config_source):
            return {}
        out = {
            "provider": self.provider,
            "config_source": self.config_source,
            "model": self.model,
            "base_url_host": self.base_url_host,
            "http_status": self.http_status,
            "upstream_error_type": self.upstream_error_type,
            "failure_stage": self.failure_stage,
        }
        return {k: v for k, v in out.items() if v not in (None, "")}


@dataclass
class _RunAcc:
    calls: int = 0
    billable: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    last_retry: int = 0
    last_degrade: int = 0
    persisted_usage: dict = field(default_factory=dict)
    seq: int = 0
    phase_identity: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)


def _attach_record(error: BaseException | None, record: RequestRecord) -> None:
    """The failing request's record travels WITH its exception."""
    e = _emit()
    if error is None or isinstance(getattr(error, e._RECORD_ATTR, None), RequestRecord):
        return
    try:
        setattr(error, e._RECORD_ATTR, record)
    except (AttributeError, TypeError):
        pass
    from backend.core.failure_attribution import with_request_record

    with_request_record(error, record)


def _request_upstream_fallback(error: BaseException | None, http_status: int | None) -> str:
    name = type(error).__name__ if error is not None else None
    kind = classify_upstream_error(http_status, None, error_name=name).error_type.value
    return schema.sanitize_upstream_error_type(kind) or UpstreamErrorType.UNKNOWN.value


def normalize_failure_stage(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    aliases = _emit()._STAGE_ALIASES
    mapped = aliases.get(value) or aliases.get(value.upper()) or value
    return mapped if mapped in schema.FAILURE_STAGES else None


def normalize_request_stage(value: Any) -> str | None:
    if isinstance(value, str) and value in schema.LLM_REQUEST_STAGES:
        return value
    return normalize_failure_stage(value)


def classify_run_upstream(error: BaseException | None, http_status: int | None = None) -> str | None:
    """Run-level / Sentry tag. Skip unknown and timeout/connection without HTTP."""
    status = http_status
    body = None
    error_name = None
    if error is not None:
        found_status, body = http_error_parts(error)
        status = status or found_status
        error_name = type(error).__name__
    if status is None and error is None:
        return None
    classified = classify_upstream_error(status, body, error_name=error_name)
    kind = classified.error_type.value
    if kind == UpstreamErrorType.UNKNOWN.value:
        return None
    if status is None and kind in {
        UpstreamErrorType.TIMEOUT.value,
        UpstreamErrorType.CONNECTION.value,
    }:
        return None
    return schema.sanitize_upstream_error_type(kind)


def set_retry_count(value: int) -> contextvars.Token:
    e = _emit()
    return e._retry_count.set(e._count(value, 32))


def reset_retry_count(token: contextvars.Token) -> None:
    _emit()._retry_count.reset(token)


def current_retry_count() -> int:
    e = _emit()
    return e._count(e._retry_count.get(), 32)


def increment_degrade_count() -> int:
    e = _emit()
    cell = _degrade_cell()
    if cell is None:
        return 0
    with cell.lock:
        cell.count = e._count(cell.count + 1, e._DEGRADE_CAP)
        value = cell.count
    _sync_last_degrade(value)
    return value


def set_degrade_count(value: int) -> contextvars.Token:
    e = _emit()
    counted = e._count(value, e._DEGRADE_CAP)
    existing = e._degrade_run_id.get()
    cell, token = _bind_degrade_run()
    if cell is not None:
        with cell.lock:
            cell.count = counted
        _sync_last_degrade(counted)
    if token is None:
        token = e._degrade_run_id.set(existing if existing is not None else e._degrade_run_id.get())
    return token


def reset_degrade_count(token: contextvars.Token) -> None:
    e = _emit()
    leaving = e._degrade_run_id.get()
    e._degrade_run_id.reset(token)
    staying = e._degrade_run_id.get()
    if leaving is not None and leaving != staying:
        with e._degrade_registry_lock:
            e._degrade_runs.pop(leaving, None)


def current_degrade_count() -> int:
    e = _emit()
    cell = _degrade_cell()
    if cell is None:
        return 0
    with cell.lock:
        return e._count(cell.count, e._DEGRADE_CAP)


def _degrade_cell() -> _DegradeAcc | None:
    e = _emit()
    run_id = e._degrade_run_id.get()
    if run_id is None:
        return None
    with e._degrade_registry_lock:
        return e._degrade_runs.get(run_id)


def _bind_degrade_run() -> tuple[_DegradeAcc | None, contextvars.Token | None]:
    e = _emit()
    with e._degrade_registry_lock:
        run_id = e._degrade_run_id.get()
        if run_id is not None:
            return e._degrade_runs.get(run_id), None
        run_id = next(e._degrade_seq)
        cell = _DegradeAcc()
        e._degrade_runs[run_id] = cell
        return cell, e._degrade_run_id.set(run_id)


def _sync_last_degrade(value: int) -> None:
    acc = _emit()._run_acc.get()
    if acc is None:
        return
    acc.last_degrade = max(acc.last_degrade, value)


@contextmanager
def bind_context(
    *,
    provider: str = "",
    model: str = "",
    base_url: str = "",
    kind: str = "text",
    identity: dict | None = None,
):
    e = _emit()
    token = e._call_ctx.set(
        {
            "identity": dict(identity or {}),
            "provider": e._provider_name(provider) or "",
            "model": e._safe_model(model) or "",
            "base_url": base_url or "",
            "kind": kind if kind in schema.REQUEST_KINDS else "text",
        }
    )
    try:
        yield
    finally:
        e._call_ctx.reset(token)


@contextmanager
def track_run():
    e = _emit()
    run_id = next(e._degrade_seq)
    with e._degrade_registry_lock:
        e._degrade_runs[run_id] = _DegradeAcc()
    acc_token = e._run_acc.set(_RunAcc())
    peak_token = e._retry_peak.set(0)
    degrade_token = e._degrade_run_id.set(run_id)
    try:
        yield
    finally:
        e._run_acc.reset(acc_token)
        e._retry_peak.reset(peak_token)
        e._degrade_run_id.reset(degrade_token)
        with e._degrade_registry_lock:
            e._degrade_runs.pop(run_id, None)


def run_usage_checkpoint() -> dict | None:
    """Worker-local usage already persisted; advance only after a successful write."""
    acc = _emit()._run_acc.get()
    return acc.persisted_usage if acc is not None else None


@contextmanager
def failure_in_hand(error: BaseException | None):
    e = _emit()
    token = e._held_failure.set(error)
    try:
        yield
    finally:
        e._held_failure.reset(token)


def failure_now() -> BaseException | None:
    """The failure in hand: the exception being handled, else one held past its except (#397)."""
    return sys.exc_info()[1] or _emit()._held_failure.get()


def attribution_snapshot(
    error: BaseException | None = None,
    *,
    failure_stage: str | None = None,
    start_identity: dict | None = None,
    phase_identity: dict | None = None,
):
    from backend.core.failure_attribution import _paired_identity, build_attribution

    if error is None:
        error = failure_now()
    phase: dict[str, Any] = _paired_identity(phase_identity)
    acc = _emit()._run_acc.get()
    if not phase and acc is not None:
        with acc.lock:
            phase = dict(acc.phase_identity)
    return build_attribution(
        error,
        phase_identity=phase,
        start_identity=start_identity,
        failure_stage=failure_stage,
    )


def attribution(error: BaseException | None = None) -> dict[str, Any]:
    """The snapshot as fields ({} when there is none), via THE serializer."""
    from backend.core.failure_attribution import export_attribution

    return export_attribution(_emit().attribution_snapshot(error))


def is_model_error(error: BaseException | None) -> bool:
    """a thin wrapper; the one rule is ``failure_attribution.classify_failure``."""
    from backend.core.failure_attribution import FailureKind, classify_failure

    return classify_failure(error).kind is FailureKind.MODEL


def run_snapshot(
    project_id: str | None = None,
    *,
    error: BaseException | None = None,
    with_source: bool = False,
) -> dict[str, Any]:
    """Sanitized run-level fields for generation / production / Sentry tags."""
    from backend.core.failure_attribution import export_attribution

    e = _emit()
    acc = e._run_acc.get()
    fields = export_attribution(e.attribution_snapshot(error))
    raw: dict[str, Any] = {
        "provider": fields.get("provider"),
        "model": e._safe_model(fields.get("model")),
        "base_url_host": fields.get("base_url_host"),
        "config_source": fields.get("config_source"),
        "http_status": fields.get("http_status"),
        "upstream_error_type": fields.get("upstream_error_type"),
        "billable_calls_before_failure": acc.billable if acc else 0,
    }
    calls = acc.calls if acc else 0
    if calls:
        raw["llm_calls"] = calls
    prompt = acc.prompt_tokens if acc else 0
    if prompt:
        raw["prompt_tokens"] = prompt
    completion = acc.completion_tokens if acc else 0
    if completion:
        raw["completion_tokens"] = completion
    if acc and acc.reasoning_tokens:
        raw["reasoning_tokens"] = acc.reasoning_tokens
    retry = acc.last_retry if acc else 0
    if retry:
        raw["retry_count"] = retry
    degrade = current_degrade_count()
    if acc:
        degrade = max(degrade, acc.last_degrade)
    if degrade:
        raw["degrade_count"] = degrade
    if acc is not None:
        raw.update(
            llm_calls=calls,
            prompt_tokens=prompt,
            completion_tokens=completion,
            reasoning_tokens=acc.reasoning_tokens,
            retry_count=retry,
            degrade_count=degrade,
        )
    if fields.get("failure_stage"):
        raw["failure_stage"] = normalize_failure_stage(fields["failure_stage"])
    out = schema.sanitize_run_properties(raw)
    out.pop("success_rate_schema_version", None)
    if not (out.get("provider") and out.get("config_source")):
        for key in ("provider", "config_source", "model", "base_url_host"):
            out.pop(key, None)
    if with_source and fields.get("attribution_source"):
        out["attribution_source"] = fields["attribution_source"]
    return {
        key: value
        for key, value in out.items()
        if value not in (None, "", 0)
        or key == "billable_calls_before_failure"
        or (acc is not None and value == 0)
    }


def configured_connection_fields(*, role: str = "analysis") -> dict[str, Any]:
    """Current analysis/vision connection without keys or full URLs."""
    try:
        from backend.services import ai_model_settings as ai

        settings = ai.load()
        if not settings:
            return {}
        binding = (
            settings.vision
            if role == "vision" and getattr(settings, "vision", None)
            else getattr(settings, "analysis", None)
        )
        if not binding:
            return {}
        connection = next((c for c in settings.connections if c.id == binding.connection_id), None)
        if connection is None:
            return {}
        try:
            endpoint = ai.chat_endpoint(connection, binding.model)
        except Exception:  # noqa: BLE001
            endpoint = {}
        from backend.services.studio.failure_identity import connection_identity

        identity = connection_identity(connection, binding.model)
        return schema.sanitize_run_properties(
            {
                **identity,
                "model": _emit()._safe_model(binding.model),
                "base_url": endpoint.get("base_url"),
            }
        )
    except Exception:  # noqa: BLE001
        return {}


def sentry_tags_for_error(error: BaseException | None, phase: str) -> dict[str, str]:
    """Allowlisted string tags only."""
    from backend.core.failure_attribution import export_attribution

    tags: dict[str, str] = {}
    fields = export_attribution(_emit().attribution_snapshot(error))
    stage = normalize_failure_stage(fields.get("failure_stage") or phase)
    if fields.get("attribution_source"):
        tags["attribution_source"] = fields["attribution_source"]
    if stage:
        tags["failure_stage"] = stage
    values = {key: fields.get(key) for key in ("provider", "upstream_error_type", "base_url_host", "model")}
    for key, value in values.items():
        if not isinstance(value, str) or not value:
            continue
        if key == "model" and (not schema.MODEL_PATTERN.fullmatch(value) or "sk-" in value.lower()):
            continue
        if key == "base_url_host":
            if value != "local" and schema.hostname_of_base_url(value) != value:
                continue
        if key == "provider" and value not in schema.TELEMETRY_PROVIDERS:
            continue
        if key == "upstream_error_type" and schema.sanitize_upstream_error_type(value) is None:
            continue
        tags[key] = value
    status = fields.get("http_status")
    if isinstance(status, int) and 400 <= status <= 599:
        tags["http_status"] = str(status)
    return tags


def freeze_phase_identity(identity: dict | None) -> None:
    acc = _emit()._run_acc.get()
    if acc is None:
        return
    from backend.services.studio.failure_identity import PHASE_KEY, frozen_phase

    identity = identity if isinstance(identity, dict) else {}
    whole = frozen_phase(identity.get(PHASE_KEY)) or frozen_phase(identity)
    with acc.lock:
        acc.phase_identity = whole


def _remember_run(
    properties: dict[str, Any],
    role: str = "analysis",
    identity: dict | None = None,
    error: BaseException | None = None,
) -> None:
    from backend.services.studio.failure_identity import frozen

    e = _emit()
    pair = frozen(identity)
    status = properties.get("http_status")
    failed = properties.get("outcome") != "success"
    acc = e._run_acc.get()
    seq = 0
    if acc is not None:
        with acc.lock:
            acc.seq += 1
            seq = acc.seq
    record = RequestRecord(
        seq=seq,
        role=role,
        provider=pair.get("provider", ""),
        config_source=pair.get("config_source", ""),
        model=properties.get("model") or None,
        base_url_host=properties.get("base_url_host") or None,
        outcome=str(properties.get("outcome") or ""),
        http_status=status if isinstance(status, int) else None,
        upstream_error_type=(properties.get("upstream_error_type") or None) if failed else None,
        failure_stage=(properties.get("failure_stage") or None) if failed else None,
    )
    if failed:
        _attach_record(error, record)
    if acc is None:
        return
    retry = int(properties.get("retry_count") or 0)
    peak = e._retry_peak.get()
    delta = 0
    if retry > peak:
        delta = retry - peak
        e._retry_peak.set(retry)
    elif retry == 0:
        e._retry_peak.set(0)
    with acc.lock:
        acc.calls += 1
        acc.last_retry += delta
        acc.last_degrade = max(acc.last_degrade, int(properties.get("degrade_count") or 0))
        acc.prompt_tokens += int(properties.get("prompt_tokens") or 0)
        acc.completion_tokens += int(properties.get("completion_tokens") or 0)
        acc.reasoning_tokens += int(properties.get("reasoning_tokens") or 0)
        if not failed:
            acc.billable += 1

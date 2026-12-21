"""Wall-clock cap for one clip / generation job.

A single provider read may wait 600s and the SDK may retry it once. The manager
can retry that whole attempt again, and a job makes several calls. Without a
cap the Studio screen stays on 「正在制作可发布成片」. One production tracked
job and one render tracked job each get this budget, so boundaries, burned
captions, post copy, packaging and render model calls share it with the content
pipeline. Local Whisper and ffmpeg / HTML template encode are paused: they are
CPU work, not a slow provider, and must not consume the cap. Whisper's
own wall-clock cap lives in ``speech_recognizer`` (C2), not in a second
ContextVar here.
"""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, Optional

from backend.core.failure_codes import sentence

# One read is 600s. 20 minutes covers that read plus its SDK retry, then stops
# the next manager retry instead of stacking hours of 600s waits.
CLIP_JOB_BUDGET_SEC = 20 * 60
# Local models (Ollama / LM Studio) have ~15-30m p50 on consumer Windows GPUs/CPUs;
# give them a wider wall-clock cap so healthy local runs are not cut short mid-analysis.
LOCAL_CLIP_JOB_BUDGET_SEC = 60 * 60
# Progress-heartbeat keep-alive hard ceilings: healthy multi-chunk runs on long videos (#801)
# or local consumer GPUs can refresh their idle window as chunks complete, but never run forever.
CLOUD_MAX_HARD_BUDGET_SEC = 60 * 60
LOCAL_MAX_HARD_BUDGET_SEC = 180 * 60
CLOUD_HEARTBEAT_WINDOW_SEC = 15 * 60
LOCAL_HEARTBEAT_WINDOW_SEC = 40 * 60
# Per-stage consecutive systemic failure ceiling & per-job total LLM call hard cap (v1.8.1).
STAGE_CIRCUIT_BREAKER_THRESHOLD = 4
JOB_LLM_CALL_HARD_CAP = 180


class JobDurationExceeded(Exception):
    """The clip/generation job used its wall-clock budget. Not a single-request timeout."""

    def __init__(self) -> None:
        super().__init__(sentence("job_budget"))


class LLMCircuitOpenError(RuntimeError):
    """Raised when a stage hits consecutive systemic LLM failures or the job call cap is reached."""

    def __init__(self, message: str, *, stage: str = "", cause: Optional[BaseException] = None) -> None:
        super().__init__(message)
        self.stage = stage
        self.cause = cause


class _Budget:
    def __init__(
        self,
        seconds: float,
        started: float,
        *,
        hard_ceiling: Optional[float] = None,
        heartbeat_window: Optional[float] = None,
        extendable: bool = False,
        is_local: bool = False,
        preferred_models: Optional[dict[tuple[str, str], str]] = None,
        stage_consecutive_failures: Optional[dict[str, int]] = None,
        stage_circuit_errors: Optional[dict[str, BaseException]] = None,
        llm_call_count: Optional[list[int]] = None,
        lock: Optional[threading.Lock] = None,
    ) -> None:
        self.seconds = seconds
        self.started = started
        self.hard_ceiling = float(hard_ceiling) if hard_ceiling is not None else float(seconds)
        self.heartbeat_window = float(heartbeat_window) if heartbeat_window is not None else float(seconds)
        self.extendable = extendable
        self.is_local = is_local
        self.paused_at: Optional[float] = None
        self.pause_depth = 0
        self.preferred_models: dict[tuple[str, str], str] = preferred_models if preferred_models is not None else {}
        self.stage_consecutive_failures: dict[str, int] = (
            stage_consecutive_failures if stage_consecutive_failures is not None else {}
        )
        self.stage_circuit_errors: dict[str, BaseException] = (
            stage_circuit_errors if stage_circuit_errors is not None else {}
        )
        self.llm_call_count: list[int] = llm_call_count if llm_call_count is not None else [0]
        self._lock = lock if lock is not None else threading.Lock()

    def elapsed(self) -> float:
        end = self.paused_at if self.paused_at is not None else time.monotonic()
        return max(0.0, end - self.started)

    def remaining(self) -> float:
        return self.seconds - self.elapsed()

    def touch(self, extension_seconds: Optional[float] = None) -> None:
        with self._lock:
            if not self.extendable or self.pause_depth > 0:
                return
            elapsed = self.elapsed()
            if self.seconds - elapsed <= 0 or elapsed >= self.hard_ceiling:
                return
            window = float(extension_seconds) if extension_seconds is not None else self.heartbeat_window
            target = min(self.hard_ceiling, elapsed + max(0.0, window))
            if target > self.seconds:
                self.seconds = target

    def adapt_for_duration(self, source_duration_sec: float) -> None:
        with self._lock:
            if not self.extendable or not source_duration_sec or source_duration_sec <= 0:
                return
            if self.seconds - self.elapsed() <= 0:
                return
            scaled = _scaled_budget_for_duration(
                LOCAL_CLIP_JOB_BUDGET_SEC if self.is_local else CLIP_JOB_BUDGET_SEC,
                source_duration_sec,
                is_local=self.is_local,
            )
            target = min(self.hard_ceiling, scaled)
            if target > self.seconds:
                self.seconds = target


_current: ContextVar[Optional[_Budget]] = ContextVar("autoclip_clip_job_budget", default=None)


def _is_local_analysis_provider() -> bool:
    try:
        from backend.core.llm_providers import is_local_url
        from backend.services import ai_model_settings as ai
        settings = ai.load()
        binding = getattr(settings, "analysis", None)
        if binding and getattr(binding, "connection_id", None):
            conn = next((c for c in (getattr(settings, "connections", None) or ()) if getattr(c, "id", None) == binding.connection_id), None)
            if conn is not None:
                provider = (getattr(conn, "provider", None) or "").strip().lower()
                if provider in {"ollama", "lmstudio"}:
                    return True
                return is_local_url(getattr(conn, "base_url", None) or "")
    except Exception:  # noqa: BLE001
        pass
    try:
        from backend.core.llm_manager import get_llm_manager
        from backend.core.local_presets import is_local_model
        return bool(is_local_model(get_llm_manager().settings))
    except Exception:  # noqa: BLE001
        return False


def _scaled_budget_for_duration(base_seconds: float, source_duration_sec: Optional[float], *, is_local: bool) -> float:
    threshold = 1800.0 if is_local else 3600.0
    if source_duration_sec is None or source_duration_sec <= threshold:
        return float(base_seconds)
    extra_half_hours = (float(source_duration_sec) - threshold) / 1800.0
    step = (15 * 60.0) if is_local else (5 * 60.0)
    ceiling = float(LOCAL_MAX_HARD_BUDGET_SEC if is_local else CLOUD_MAX_HARD_BUDGET_SEC)
    return min(ceiling, float(base_seconds) + extra_half_hours * step)


def _env_budget_override(is_local: bool) -> Optional[float]:
    env_names = ("AUTOCLIP_LOCAL_CLIP_JOB_BUDGET_SEC", "AUTOCLIP_CLIP_JOB_BUDGET_SEC") if is_local else ("AUTOCLIP_CLIP_JOB_BUDGET_SEC",)
    for name in env_names:
        raw = os.getenv(name)
        if not raw:
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        if value > 0:
            return value
    return None


def clip_job_budget_seconds(*, local: Optional[bool] = None, source_duration_sec: Optional[float] = None) -> float:
    is_local = _is_local_analysis_provider() if local is None else bool(local)
    override = _env_budget_override(is_local)
    if override is not None:
        return override
    default = float(LOCAL_CLIP_JOB_BUDGET_SEC if is_local else CLIP_JOB_BUDGET_SEC)
    return _scaled_budget_for_duration(default, source_duration_sec, is_local=is_local)


def touch_clip_job_progress(extension_seconds: Optional[float] = None) -> None:
    """Record forward chunk/stage progress so healthy long/local runs stay alive up to hard ceiling."""
    budget = _current.get()
    if budget is not None:
        budget.touch(extension_seconds)


def adapt_clip_job_for_duration(source_duration_sec: Optional[float]) -> None:
    """Scale an active default clip-job budget once source video duration (>1h) is known."""
    budget = _current.get()
    if budget is not None and source_duration_sec:
        budget.adapt_for_duration(float(source_duration_sec))


def job_preferred_model(purpose: str, provider: str) -> Optional[str]:
    """Return a healthy same-provider failover model discovered earlier in this active clip job."""
    budget = _current.get()
    key = ((purpose or "").strip().lower(), (provider or "").strip().lower())
    if budget is None or not key[0] or not key[1]:
        return None
    with budget._lock:
        return budget.preferred_models.get(key)


def set_job_preferred_model(purpose: str, provider: str, model: str) -> None:
    """Remember a healthy same-provider failover model for the remainder of this active clip job only."""
    budget = _current.get()
    key = ((purpose or "").strip().lower(), (provider or "").strip().lower())
    chosen = (model or "").strip()
    if budget is None or not key[0] or not key[1] or not chosen:
        return
    with budget._lock:
        budget.preferred_models[key] = chosen


def ensure_llm_circuit_closed(stage: str) -> None:
    """Raise LLMCircuitOpenError if this stage has already tripped its consecutive-failure breaker."""
    budget = _current.get()
    if budget is None:
        return
    key = (stage or "other").strip().lower() or "other"
    with budget._lock:
        failures = budget.stage_consecutive_failures.get(key, 0)
        if failures >= STAGE_CIRCUIT_BREAKER_THRESHOLD:
            cause = budget.stage_circuit_errors.get(key)
            raise LLMCircuitOpenError(
                f"LLM circuit breaker open for stage '{key}' after {failures} consecutive failures",
                stage=key,
                cause=cause,
            )


def consume_job_llm_call() -> None:
    """Enforce the per-job hard ceiling on total outbound LLM calls."""
    budget = _current.get()
    if budget is None:
        return
    with budget._lock:
        if budget.llm_call_count[0] >= JOB_LLM_CALL_HARD_CAP:
            raise LLMCircuitOpenError(
                f"LLM job call hard cap ({JOB_LLM_CALL_HARD_CAP}) reached",
                stage="job",
            )
        budget.llm_call_count[0] += 1


def record_stage_llm_success(stage: str) -> None:
    """Reset the consecutive-failure counter for `stage` after any successful call."""
    budget = _current.get()
    if budget is None:
        return
    key = (stage or "other").strip().lower() or "other"
    with budget._lock:
        budget.stage_consecutive_failures[key] = 0
        budget.stage_circuit_errors.pop(key, None)


def record_stage_llm_failure(stage: str, error: BaseException) -> bool:
    """Increment the consecutive systemic failure count for `stage`; return True when breaker trips."""
    budget = _current.get()
    if budget is None:
        return False
    key = (stage or "other").strip().lower() or "other"
    with budget._lock:
        count = budget.stage_consecutive_failures.get(key, 0) + 1
        budget.stage_consecutive_failures[key] = count
        budget.stage_circuit_errors[key] = error
        return count >= STAGE_CIRCUIT_BREAKER_THRESHOLD


def clip_job_active() -> bool:
    return _current.get() is not None


def budget_expired() -> bool:
    budget = _current.get()
    return budget is not None and budget.remaining() <= 0


def ensure_clip_job_budget() -> None:
    """Raise when this job has already used its wall-clock budget. No-op outside a job."""
    if budget_expired():
        raise JobDurationExceeded()


def clip_job_read_timeout(default: float) -> float:
    """Shorten one provider read so it cannot run past the budget. Unchanged outside a job."""
    budget = _current.get()
    if budget is None or budget.pause_depth:
        return default
    left = budget.remaining()
    if left <= 0:
        raise JobDurationExceeded()
    return min(float(default), left)


def bind_clip_job(seconds: Optional[float] = None):
    """Start the budget if this task does not already have one. Nested binds are no-ops."""
    if _current.get() is not None:
        return None
    if seconds is not None:
        return _current.set(_Budget(float(seconds), time.monotonic(), extendable=False))
    is_local = _is_local_analysis_provider()
    override = _env_budget_override(is_local)
    if override is not None:
        return _current.set(_Budget(float(override), time.monotonic(), extendable=False, is_local=is_local))
    limit = float(clip_job_budget_seconds())
    ceiling = float(LOCAL_MAX_HARD_BUDGET_SEC if is_local else CLOUD_MAX_HARD_BUDGET_SEC)
    heartbeat = float(LOCAL_HEARTBEAT_WINDOW_SEC if is_local else CLOUD_HEARTBEAT_WINDOW_SEC)
    # Honor mocked/tightened default budgets (< 60s) without auto-extending them in unit tests.
    extendable = limit >= 60.0
    return _current.set(
        _Budget(
            limit,
            time.monotonic(),
            hard_ceiling=max(limit, ceiling) if extendable else limit,
            heartbeat_window=heartbeat,
            extendable=extendable,
            is_local=is_local,
        )
    )


def unbind_clip_job(token) -> None:
    if token is not None:
        _current.reset(token)


@contextmanager
def bound_clip_job(seconds: Optional[float] = None) -> Iterator[None]:
    token = bind_clip_job(seconds)
    try:
        yield
    finally:
        unbind_clip_job(token)


@contextmanager
def clip_step_budget(seconds: float, *, reserve_seconds: float = 0) -> Iterator[None]:
    """A tighter deadline for an optional step, without resetting the parent clock.

    Stream readers/watchdogs inherit this deadline. After the context restores
    the job budget, callers must check it before treating a step timeout as a
    fallback: expiration of the whole job is still terminal.
    """
    ensure_clip_job_budget()
    parent = _current.get()
    limit = min(float(seconds), max(0, parent.remaining() - reserve_seconds)) if parent is not None else float(seconds)
    token = _current.set(
        _Budget(
            limit,
            time.monotonic(),
            preferred_models=parent.preferred_models if parent is not None else None,
            stage_consecutive_failures=parent.stage_consecutive_failures if parent is not None else None,
            stage_circuit_errors=parent.stage_circuit_errors if parent is not None else None,
            llm_call_count=parent.llm_call_count if parent is not None else None,
            lock=parent._lock if parent is not None else None,
        )
    )
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def pause_clip_job_budget() -> Iterator[None]:
    """Freeze the provider/clip-job clock.

    Time inside this block does not consume the production or render budget.
    Local Whisper's own wall-clock cap lives in ``speech_recognizer`` (C2):
    about 3× the audio duration, or ``config.timeout`` when that is set.
    Model download uses this pause (so it still does not spend the provider
    budget) but is not on that Whisper transcribe clock.
    """
    budget = _current.get()
    if budget is None:
        yield
        return
    outermost = budget.pause_depth == 0
    if outermost:
        budget.paused_at = time.monotonic()
    budget.pause_depth += 1
    try:
        yield
    finally:
        budget.pause_depth -= 1
        if outermost:
            budget.started += time.monotonic() - (budget.paused_at or time.monotonic())
            budget.paused_at = None


@contextmanager
def suspend_clip_job_budget() -> Iterator[None]:
    """Hide the budget while a failure is written down.

    ``store.change`` stops a job that has already used its cap. The write that
    records that stop has to run with the cap out of the way, then the cap
    comes back for whoever bound it.
    """
    token = _current.set(None)
    try:
        yield
    finally:
        _current.reset(token)


def promote_if_budget_spent(error: BaseException) -> None:
    """A transport timeout that lands after the cap is the cap, not another retry."""
    if isinstance(error, JobDurationExceeded) or budget_expired():
        raise JobDurationExceeded() from None

"""Chunk scheduling plus compatibility helpers for the LLM admission gate.

The executor is intentionally a small demand scheduler, not the API limiter.
Each real outbound request is admitted by ``backend.core.llm_concurrency`` so
retry sleeps and window splitting never hold a provider slot.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ALL_COMPLETED, ThreadPoolExecutor, wait
from typing import Any, TypeVar

T = TypeVar('T')
CLOUD_WORKERS = 4
GEMINI_WORKERS = 1
MAX_SCHEDULER_WORKERS = 8


def _route():
    from backend.core.llm_concurrency import current_route

    return current_route()


def workers(*, provider: str | None = None, model: str | None = None,
            base_url: str | None = None) -> int:
    """Base ceiling before provider-bucket degradation is applied."""
    from backend.core.llm_concurrency import provider_safe_limit, requested_limit

    route = _route() if provider is None or model is None or base_url is None else {}
    provider = provider if provider is not None else route["provider"]
    model = model if model is not None else route["model"]
    base_url = base_url if base_url is not None else route["base_url"]
    return max(1, min(requested_limit(), provider_safe_limit(provider, model, base_url)))


def effective_workers(*, provider: str | None = None, model: str | None = None,
                      base_url: str | None = None) -> int:
    from backend.core.llm_concurrency import effective_limit

    route = _route() if provider is None or model is None or base_url is None else {}
    return effective_limit(
        provider if provider is not None else route["provider"],
        model if model is not None else route["model"],
        base_url if base_url is not None else route["base_url"],
    )


def note_rate_limited(*, provider: str | None = None, model: str | None = None,
                      base_url: str | None = None, credential: str | None = None,
                      wave_epoch: int | None = None) -> int:
    from backend.core.llm_concurrency import note_rate_limited as note

    route = _route() if provider is None or model is None or base_url is None else {}
    return note(
        provider if provider is not None else route["provider"],
        model if model is not None else route["model"],
        base_url if base_url is not None else route["base_url"],
        credential=credential,
        wave_epoch=wave_epoch,
    )


def reset_limiter() -> None:
    """Hard reset for tests/process teardown; production project starts do not call it."""
    from backend.core.llm_concurrency import reset_state

    reset_state()


def map_chunks(fn: Callable[[Any], T], items: Iterable[Any], *, stop_on_error: bool = False) -> list[T]:
    """Run independent items in order while leaving API admission to the gate.

    The pool is capped at the hard maximum rather than the current effective
    limit, so increasing settings can wake already queued callbacks immediately.
    """
    items = list(items)
    scheduler_limit = (
        max(1, min(workers(), effective_workers()))
        if stop_on_error
        else MAX_SCHEDULER_WORKERS
    )
    count = min(scheduler_limit, MAX_SCHEDULER_WORKERS, len(items))
    if count <= 1:
        return [fn(item) for item in items]
    from backend.core.llm_usage import run_in_context
    wrapped = run_in_context(fn)
    results: list[T | None] = [None] * len(items)
    errors: list[BaseException | None] = [None] * len(items)
    stopped = threading.Event()
    first_error: list[Exception] = []
    error_lock = threading.Lock()

    def run(index: int, item: Any) -> None:
        if stop_on_error and stopped.is_set():
            return
        try:
            if stop_on_error and stopped.is_set():
                return
            results[index] = wrapped(item)
        except Exception as error:  # noqa: BLE001 - wait for siblings, then re-raise
            errors[index] = error
            if stop_on_error:
                with error_lock:
                    if not first_error:
                        first_error.append(error)
                    stopped.set()

    with ThreadPoolExecutor(max_workers=count, thread_name_prefix='llm-chunk') as pool:
        pending = [pool.submit(run, index, item) for index, item in enumerate(items)]
        wait(pending, return_when=ALL_COMPLETED)
    first = first_error[0] if first_error else next((error for error in errors if error is not None), None)
    if first is not None:
        raise first
    return [item for item in results]  # type: ignore[misc]

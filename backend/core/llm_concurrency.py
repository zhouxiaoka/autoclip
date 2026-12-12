"""Process-wide admission control for outbound LLM inference requests.

The gate is deliberately separate from chunk scheduling. Retry backoff, prompt
parsing and recursive window splitting must not hold an API slot. Validation
probes and model-catalog requests use a bypass context because they are not
business inference traffic.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Iterator, Mapping
from urllib.parse import urlsplit, urlunsplit

DEFAULT_CONCURRENCY = 4
MAX_CONCURRENCY = 8
PROVIDER_SAFE_LOCAL = 1
PROVIDER_SAFE_GEMINI = 1
PROVIDER_SAFE_CLOUD = MAX_CONCURRENCY
RATE_LIMIT_RECOVERY_SEC = 30.0

_condition = threading.Condition()
_buckets: dict[tuple[str, str, str], "_Bucket"] = {}
_runtime_user_limit: int | None = None
_runtime_revision: int | None = None
_wave_sequence = 0
_bypass = contextvars.ContextVar("autoclip_llm_concurrency_bypass", default=False)
_monotonic = time.perf_counter


@dataclass
class _Bucket:
    in_use: int = 0
    degraded_limit: int | None = None
    last_rate_limit_at: float = 0.0
    epoch: int = 0
    last_rate_limit_wave: int | None = None


@dataclass(frozen=True)
class Lease:
    """Identity of the admission wave that issued one in-flight request."""

    epoch: int


def _allocate_wave_locked() -> int:
    global _wave_sequence
    _wave_sequence += 1
    return _wave_sequence


def _valid_limit(value: object) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 1 <= number <= MAX_CONCURRENCY else None


def _normalized_url(base_url: str | None) -> str:
    raw = (base_url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw if "://" in raw else "https://" + raw)
        host = (parsed.hostname or "").lower()
        port = f":{parsed.port}" if parsed.port else ""
        path = (parsed.path or "").rstrip("/")
        return urlunsplit((parsed.scheme.lower(), f"{host}{port}", path, "", ""))
    except Exception:  # noqa: BLE001 - malformed custom endpoint: use a digest only
        return raw.rstrip("/")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


def credential_identity(
    api_key: str | None,
    http_headers: Mapping[str, str] | None = None,
) -> str:
    """Stable account identity without exposing saved credentials in the bucket."""
    key = str(api_key or "")
    if http_headers:
        headers = json.dumps(
            {str(name): str(value) for name, value in http_headers.items()},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return "headers:" + _digest(key + "\0" + headers)
    return key


def _is_local_endpoint(base_url: str | None) -> bool:
    try:
        from backend.core.llm_providers import is_local_url

        return bool(is_local_url(base_url))
    except Exception:  # noqa: BLE001 - unavailable provider modules stay conservative
        return False


def provider_safe_limit(
    provider: str | None,
    model: str | None = None,
    base_url: str | None = None,
) -> int:
    """Hard safety ceiling for the route that will actually receive the request."""
    provider_key = (provider or "").strip().lower()
    model_key = (model or "").strip().lower()
    if provider_key in {"ollama", "lmstudio"} or _is_local_endpoint(base_url):
        return PROVIDER_SAFE_LOCAL
    if provider_key == "gemini" or model_key.startswith("gemini-"):
        return PROVIDER_SAFE_GEMINI
    return PROVIDER_SAFE_CLOUD


def requested_limit() -> int:
    """Environment override, then the saved user ceiling, then the cloud default."""
    configured = _valid_limit(os.getenv("AUTOCLIP_LLM_CONCURRENCY", "").strip())
    if configured is not None:
        return configured
    with _condition:
        runtime = _runtime_user_limit
    if runtime is not None:
        return runtime
    try:
        from backend.core.llm_manager import get_llm_manager

        saved = get_llm_manager().get_processing_setting(
            "llm_max_concurrency", DEFAULT_CONCURRENCY
        )
        return _valid_limit(saved) or DEFAULT_CONCURRENCY
    except Exception:  # noqa: BLE001 - an unreadable setting must not block all calls
        return DEFAULT_CONCURRENCY


def set_user_limit(value: int | None, *, revision: int | None = None) -> int:
    """Apply a newly saved user ceiling without interrupting existing leases."""
    global _runtime_revision, _runtime_user_limit
    if value is None:
        normalized = DEFAULT_CONCURRENCY
    else:
        normalized = _valid_limit(value)
        if normalized is None:
            raise ValueError("llm_max_concurrency must be between 1 and 8")
    with _condition:
        if revision is not None:
            revision = max(0, int(revision))
            if _runtime_revision is not None and revision < _runtime_revision:
                return _runtime_user_limit or normalized
            _runtime_revision = revision
        _runtime_user_limit = normalized
        _condition.notify_all()
    return normalized


def reset_state() -> None:
    """Test/process reset helper. Production project starts must not call this."""
    global _runtime_revision, _runtime_user_limit, _wave_sequence
    with _condition:
        _buckets.clear()
        _runtime_user_limit = None
        _runtime_revision = None
        _wave_sequence = 0
        _condition.notify_all()


def _bucket_key(
    provider: str | None,
    model: str | None,
    base_url: str | None,
    credential: str | None,
) -> tuple[str, str, str]:
    provider_key = (provider or "other").strip().lower() or "other"
    endpoint = _normalized_url(base_url)
    try:
        parsed = urlsplit(endpoint)
        if (parsed.hostname or "").lower() == "generativelanguage.googleapis.com":
            endpoint = f"https://{parsed.hostname}"
    except Exception:  # noqa: BLE001 - malformed endpoints still use their digest
        pass
    endpoint_key = _digest(endpoint)
    credential_key = _digest(str(credential or "")) if credential else ""
    # Models on one endpoint share an account-level quota; the model stays a
    # separate safety input but is not part of the bucket identity.
    return provider_key, endpoint_key, credential_key


def _bucket(key: tuple[str, str, str]) -> _Bucket:
    state = _buckets.get(key)
    if state is None:
        state = _Bucket(epoch=_allocate_wave_locked())
        _buckets[key] = state
    return state


def effective_limit(
    provider: str | None,
    model: str | None,
    base_url: str | None,
    *,
    credential: str | None = None,
    requested: int | None = None,
) -> int:
    """The displayed/admission ceiling; active demand is intentionally excluded."""
    env_value = _valid_limit(os.getenv("AUTOCLIP_LLM_CONCURRENCY", "").strip())
    requested_value = env_value if env_value is not None else (
        _valid_limit(requested) if requested is not None else requested_limit()
    )
    requested_value = requested_value or DEFAULT_CONCURRENCY
    safe = provider_safe_limit(provider, model, base_url)
    key = _bucket_key(provider, model, base_url, credential)
    with _condition:
        degraded = _bucket(key).degraded_limit
        _recover_if_due(_bucket(key))
        degraded = _bucket(key).degraded_limit
    if degraded is None:
        return max(1, min(requested_value, safe))
    return max(1, min(requested_value, safe, degraded))


def _recover_if_due(state: _Bucket) -> None:
    if state.degraded_limit is None or not state.last_rate_limit_at:
        return
    if _monotonic() - state.last_rate_limit_at < RATE_LIMIT_RECOVERY_SEC:
        return
    safe = MAX_CONCURRENCY
    state.degraded_limit = min(safe, state.degraded_limit + 1)
    state.last_rate_limit_at = _monotonic()


@contextlib.contextmanager
def llm_slot(
    *,
    provider: str | None,
    model: str | None,
    base_url: str | None,
    credential: str | None = None,
) -> Iterator[Lease]:
    """Acquire one real API request slot.

    The caller must place this around the outbound request only. Do not wrap a
    retry loop or a fan-out that waits for child threads.
    """
    if _bypass.get():
        yield Lease(-1)
        return
    key = _bucket_key(provider, model, base_url, credential)
    safe = provider_safe_limit(provider, model, base_url)
    while True:
        # Settings and LLMManager may acquire their own file locks. Resolve them
        # before taking the gate lock to avoid the settings-save AB-BA cycle.
        requested = requested_limit()
        acquired = False
        with _condition:
            env_value = _valid_limit(os.getenv("AUTOCLIP_LLM_CONCURRENCY", "").strip())
            if env_value is not None:
                requested = env_value
            elif _runtime_user_limit is not None:
                requested = _runtime_user_limit
            state = _bucket(key)
            _recover_if_due(state)
            allowed = min(requested, safe)
            if state.degraded_limit is not None:
                allowed = min(allowed, state.degraded_limit)
            allowed = max(1, allowed)
            if state.in_use < allowed:
                state.in_use += 1
                lease = Lease(state.epoch)
                acquired = True
            else:
                # The timeout only bounds cross-process settings refresh. The
                # condition releases the lock while waiting.
                _condition.wait(timeout=0.5)
        if acquired:
            break
        # Cancellation and budget checks happen outside the gate lock.
        from backend.core.job_budget import ensure_clip_job_budget
        from backend.core.project_cancellation import checkpoint

        checkpoint()
        ensure_clip_job_budget()
    try:
        from backend.core.job_budget import ensure_clip_job_budget
        from backend.core.project_cancellation import checkpoint

        checkpoint()
        ensure_clip_job_budget()
        yield lease
    finally:
        with _condition:
            state.in_use = max(0, state.in_use - 1)
            if state.in_use == 0:
                state.epoch = _allocate_wave_locked()
            _condition.notify_all()


def note_rate_limited(
    provider: str | None,
    model: str | None,
    base_url: str | None,
    *,
    credential: str | None = None,
    wave_epoch: int | None = None,
) -> int:
    """Halve a provider bucket once per admission wave.

    Requests admitted together carry the same lease epoch. Their simultaneous
    429 responses therefore reduce capacity once; only a later wave may halve
    the bucket again.
    """
    if _bypass.get():
        return effective_limit(
            provider,
            model,
            base_url,
            credential=credential,
        )
    key = _bucket_key(provider, model, base_url, credential)
    safe = provider_safe_limit(provider, model, base_url)
    requested = requested_limit()
    with _condition:
        state = _bucket(key)
        now = _monotonic()
        trigger_wave = state.epoch if wave_epoch is None else int(wave_epoch)
        if state.last_rate_limit_wave is not None and trigger_wave < state.last_rate_limit_wave:
            # A delayed 429 from an older admission wave must not reduce a
            # bucket that already processed a newer wave, nor extend its cooldown.
            return state.degraded_limit or max(1, min(requested, safe))
        if state.last_rate_limit_wave == trigger_wave:
            # Sibling requests admitted in the same wave carry the same lease
            # epoch. Only the first 429 starts the cooldown.
            return state.degraded_limit or max(1, min(requested, safe))
        _recover_if_due(state)
        allowed = min(requested, safe)
        if state.degraded_limit is not None:
            allowed = min(allowed, state.degraded_limit)
        state.degraded_limit = max(1, allowed // 2)
        state.last_rate_limit_at = now
        state.last_rate_limit_wave = trigger_wave
        # Advance this and every future admission beyond the wave that caused
        # the reduction; leases already in flight retain their old epoch.
        state.epoch = _allocate_wave_locked()
        _condition.notify_all()
        return state.degraded_limit


def note_success(
    provider: str | None,
    model: str | None,
    base_url: str | None,
    *,
    credential: str | None = None,
) -> None:
    key = _bucket_key(provider, model, base_url, credential)
    with _condition:
        _recover_if_due(_bucket(key))


def current_route() -> dict[str, str]:
    """Best-effort route used by legacy helpers that only pass one argument."""
    try:
        from backend.core.llm_manager import get_llm_manager

        manager = get_llm_manager()
        settings = manager.settings if isinstance(manager.settings, Mapping) else {}
        try:
            info = manager.get_current_provider_info() or {}
        except Exception:  # noqa: BLE001 - settings still identify the intended route
            info = {}
        provider = str(
            settings.get("connection_provider")
            or settings.get("cloud_preset")
            or settings.get("llm_provider_preset")
            or info.get("provider")
            or settings.get("llm_provider")
            or "other"
        )
        return {
            "provider": provider,
            "model": str(info.get("model") or settings.get("model_name") or ""),
            "base_url": str(
                info.get("base_url")
                or settings.get("openai_base_url")
                or settings.get("dashscope_base_url")
                or ""
            ),
        }
    except Exception:  # noqa: BLE001 - unknown route falls back to cloud policy
        return {"provider": "other", "model": "", "base_url": ""}


@contextlib.contextmanager
def bypass_llm_concurrency() -> Iterator[None]:
    """Validation probes and metadata discovery must not wait behind inference."""
    token = _bypass.set(True)
    try:
        yield
    finally:
        _bypass.reset(token)

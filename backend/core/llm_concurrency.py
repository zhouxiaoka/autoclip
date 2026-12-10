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
RATE_LIMIT_WAVE_COALESCE_SEC = 1.0

_condition = threading.Condition()
_buckets: dict[tuple[str, str, str], "_Bucket"] = {}
_runtime_user_limit: int | None = None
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


def set_user_limit(value: int | None) -> int:
    """Apply a newly saved user ceiling without interrupting existing leases."""
    global _runtime_user_limit
    if value is None:
        normalized = DEFAULT_CONCURRENCY
    else:
        normalized = _valid_limit(value)
        if normalized is None:
            raise ValueError("llm_max_concurrency must be between 1 and 8")
    with _condition:
        _runtime_user_limit = normalized
        _condition.notify_all()
    return normalized


def reset_state() -> None:
    """Test/process reset helper. Production project starts must not call this."""
    global _runtime_user_limit
    with _condition:
        _buckets.clear()
        _runtime_user_limit = None
        _condition.notify_all()


def _bucket_key(
    provider: str | None,
    model: str | None,
    base_url: str | None,
    credential: str | None,
) -> tuple[str, str, str]:
    provider_key = (provider or "other").strip().lower() or "other"
    endpoint_key = _digest(_normalized_url(base_url))
    credential_key = _digest((credential or "").strip()) if credential else ""
    # Models on one endpoint share an account-level quota; the model stays a
    # separate safety input but is not part of the bucket identity.
    return provider_key, endpoint_key, credential_key


def _bucket(key: tuple[str, str, str]) -> _Bucket:
    state = _buckets.get(key)
    if state is None:
        state = _Bucket()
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
    with _condition:
        state = _bucket(key)
        while True:
            _recover_if_due(state)
            allowed = min(requested_limit(), safe)
            if state.degraded_limit is not None:
                allowed = min(allowed, state.degraded_limit)
            allowed = max(1, allowed)
            if state.in_use < allowed:
                state.in_use += 1
                lease = Lease(state.epoch)
                break
            # A bounded wait lets a setting-file change in another process wake
            # the gate without requiring a cross-process notification channel.
            _condition.wait(timeout=0.5)
    try:
        yield lease
    finally:
        with _condition:
            state.in_use = max(0, state.in_use - 1)
            if state.in_use == 0:
                state.epoch += 1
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
    key = _bucket_key(provider, model, base_url, credential)
    safe = provider_safe_limit(provider, model, base_url)
    with _condition:
        state = _bucket(key)
        now = _monotonic()
        same_wave = (
            wave_epoch is not None
            and state.last_rate_limit_wave == wave_epoch
        )
        if wave_epoch is None and state.last_rate_limit_at:
            same_wave = now - state.last_rate_limit_at < RATE_LIMIT_WAVE_COALESCE_SEC
        if same_wave:
            state.last_rate_limit_at = now
            _condition.notify_all()
            return state.degraded_limit or max(1, min(requested_limit(), safe))
        _recover_if_due(state)
        allowed = min(requested_limit(), safe)
        if state.degraded_limit is not None:
            allowed = min(allowed, state.degraded_limit)
        state.degraded_limit = max(1, allowed // 2)
        state.last_rate_limit_at = now
        state.last_rate_limit_wave = wave_epoch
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

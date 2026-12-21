"""Cross-Provider Auto-Escape Chain (v1.7.0 Axe 5).

When the active primary provider exhausts its own retries and same-provider candidates
due to an account/outage error (401/402/403/429/502/503/504/timeout/connection/bad_endpoint),
attempts bounded failover across other *already-verified* (`validation_status == 'ok'`)
connections configured by the user:
  1. Verified backup cloud connections (certified tier first: deepseek/dashscope/seed/apimart)
  2. Verified local connections (ollama / lmstudio / local compatible)

Strictly bounded to MAX_CROSS_PROVIDER_HOPS (2), never mutates saved user settings,
and emits sanitized `llm_provider_failover` telemetry (`failover_from_provider` /
`failover_to_provider`) without ever logging keys or URLs.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from backend.core.job_budget import JobDurationExceeded, LLMCircuitOpenError
from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
from backend.core.upstream_errors import UpstreamErrorType, classify_exception, is_local_oom_error

logger = logging.getLogger(__name__)

MAX_CROSS_PROVIDER_HOPS = 2
BAD_ENDPOINT_TTL_SECONDS = 600.0
_bad_endpoint_lock = threading.Lock()
# (provider_slug, normalized_base_url, model) -> (expires_at_monotonic, backup_conn_id, backup_model)
_bad_endpoint_cache: dict[tuple[str, str, str], tuple[float, str, str]] = {}
_CERTIFIED_PROVIDERS = frozenset({'deepseek', 'dashscope', 'seed', 'apimart'})
_LOCAL_PROVIDERS = frozenset({'ollama', 'lmstudio'})
_FAILOVER_ERROR_TYPES = frozenset({
    UpstreamErrorType.INVALID_KEY,
    UpstreamErrorType.PERMISSION_DENIED,
    UpstreamErrorType.INSUFFICIENT_QUOTA,
    UpstreamErrorType.RATE_LIMITED,
    UpstreamErrorType.UPSTREAM_UNAVAILABLE,
    UpstreamErrorType.TIMEOUT,
    UpstreamErrorType.CONNECTION,
    UpstreamErrorType.BAD_ENDPOINT,
})


@dataclass(frozen=True)
class BackupCandidate:
    connection: Any
    provider_slug: str
    model: str
    tier_rank: int  # 0 = certified cloud, 1 = other cloud, 2 = local


def should_failover_across_providers(error: BaseException) -> bool:
    """True when primary provider is down / unauthorized / out of quota / rate-limited / local OOM."""
    if isinstance(error, (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded, LLMCircuitOpenError)):
        return False
    if is_local_oom_error(error):
        return True
    info = classify_exception(error)
    return info.error_type in _FAILOVER_ERROR_TYPES


def _bad_endpoint_key(provider: str, base_url: str, model: str) -> tuple[str, str, str]:
    return (
        (provider or '').strip().lower(),
        (base_url or '').strip().rstrip('/').lower(),
        (model or '').strip().lower(),
    )


def record_bad_endpoint_failover(
    provider: str,
    base_url: str,
    model: str,
    backup_connection_id: str,
    backup_model: str,
    *,
    ttl: float = BAD_ENDPOINT_TTL_SECONDS,
) -> None:
    """Remember that a primary (provider, base_url, model) returned 404/bad_endpoint and failed over."""
    key = _bad_endpoint_key(provider, base_url, model)
    if not key[0] and not key[1]:
        return
    with _bad_endpoint_lock:
        _bad_endpoint_cache[key] = (
            time.monotonic() + max(1.0, float(ttl)),
            (backup_connection_id or '').strip(),
            (backup_model or '').strip(),
        )


def get_bad_endpoint_bypass(provider: str, base_url: str, model: str) -> tuple[str, str] | None:
    """Return (backup_connection_id, backup_model) if this primary endpoint is blacklisted within TTL."""
    key = _bad_endpoint_key(provider, base_url, model)
    now = time.monotonic()
    with _bad_endpoint_lock:
        entry = _bad_endpoint_cache.get(key)
        if entry is None:
            return None
        expires_at, backup_id, backup_model = entry
        if now >= expires_at:
            _bad_endpoint_cache.pop(key, None)
            return None
        return (backup_id, backup_model)


def clear_bad_endpoint_bypass(provider: str, base_url: str, model: str) -> None:
    key = _bad_endpoint_key(provider, base_url, model)
    with _bad_endpoint_lock:
        _bad_endpoint_cache.pop(key, None)


def clear_bad_endpoint_cache() -> None:
    """Clear all bad-endpoint bypass entries (called on settings save and in tests)."""
    with _bad_endpoint_lock:
        _bad_endpoint_cache.clear()


def _pick_backup_model(connection: Any, settings: Any) -> str:
    """Choose a valid analysis model for a verified backup connection."""
    from backend.core.provider_presets import get_provider
    from backend.services.model_settings_source import is_incompatible_provider_model

    slug = (getattr(connection, 'catalog_provider_id', '') or getattr(connection, 'provider', '') or '').strip().lower()
    base_url = (getattr(connection, 'base_url', '') or '').strip()

    def _compatible(candidate: str) -> bool:
        return bool(candidate) and not is_incompatible_provider_model(slug, candidate, base_url)

    # If the user explicitly assigned this connection to vision or another language slot, prefer it.
    for slot_name in ('analysis', 'vision'):
        slot = getattr(settings, slot_name, None)
        if slot is not None and getattr(slot, 'connection_id', None) == connection.id and getattr(slot, 'model', ''):
            cand = str(slot.model).strip()
            if _compatible(cand):
                return cand

    # Check user's enabled_model_ids or custom_models.
    for mid in (getattr(connection, 'enabled_model_ids', None) or ()):
        if isinstance(mid, str) and _compatible(mid.strip()):
            return mid.strip()
    for custom in (getattr(connection, 'custom_models', None) or ()):
        if getattr(custom, 'enabled', True) and 'language' in (getattr(custom, 'types', None) or ('language',)):
            cid = str(getattr(custom, 'id', '') or '').strip()
            if _compatible(cid):
                return cid

    preset = get_provider(slug)
    if preset is not None:
        if preset.default_model and _compatible(preset.default_model):
            return preset.default_model
        candidates = (preset.candidates or {}).get('analysis') or ()
        for cand in candidates:
            if _compatible(cand):
                return cand
    return ''


def _connection_has_usable_auth(connection: Any) -> bool:
    from backend.core.llm_providers import is_local_url
    from backend.core.provider_presets import get_provider

    slug = (getattr(connection, 'provider', '') or '').strip().lower()
    if slug in _LOCAL_PROVIDERS:
        return bool((getattr(connection, 'base_url', '') or '').strip())
    if slug == 'chatgpt_subscription':
        return False  # OAuth subscription uses its own transport; skip for generic backup
    preset = get_provider(slug)
    if preset is not None and 'language' not in (preset.capabilities or ()):
        return False
    if is_local_url(getattr(connection, 'base_url', '') or ''):
        return True
    has_key = bool((getattr(connection, 'api_key', '') or '').strip())
    has_hdr = bool(getattr(connection, 'http_headers', None))
    return has_key or has_hdr


def backup_analysis_connections(
    settings: Any,
    active_connection_id: str | None = None,
    *,
    active_provider: str | None = None,
    max_hops: int = MAX_CROSS_PROVIDER_HOPS,
) -> list[BackupCandidate]:
    """Return ordered verified backup analysis connections: certified cloud -> other cloud -> local."""
    from backend.core.llm_providers import is_local_url

    if settings is None:
        return []
    connections = getattr(settings, 'connections', None) or []
    if len(connections) < 2:
        return []

    active_id = (active_connection_id or '').strip()
    if not active_id and getattr(settings, 'analysis', None) is not None:
        active_id = str(getattr(settings.analysis, 'connection_id', '') or '').strip()

    found: list[BackupCandidate] = []
    seen_ids: set[str] = set()
    for conn in connections:
        cid = str(getattr(conn, 'id', '') or '').strip()
        if not cid or cid == active_id or cid in seen_ids:
            continue
        if getattr(conn, 'validation_status', '') != 'ok':
            continue
        if getattr(conn, 'quota_exhausted_at', None):
            continue
        if not _connection_has_usable_auth(conn):
            continue
        model = _pick_backup_model(conn, settings)
        if not model:
            continue
        slug = (getattr(conn, 'catalog_provider_id', '') or getattr(conn, 'provider', '') or '').strip().lower()
        base_url = (getattr(conn, 'base_url', '') or '').strip()
        is_local = slug in _LOCAL_PROVIDERS or is_local_url(base_url)
        if is_local:
            tier = 2
        elif slug in _CERTIFIED_PROVIDERS:
            tier = 0
        else:
            tier = 1
        seen_ids.add(cid)
        found.append(BackupCandidate(connection=conn, provider_slug=slug or 'compatible', model=model, tier_rank=tier))

    found.sort(key=lambda item: item.tier_rank)
    return found[: max(0, max_hops)]


def _resolve_gemini_backup_base_url(base_url: str) -> str:
    """Lock backup Gemini endpoints to the official HTTPS Google host (CWE-522)."""
    from urllib.parse import urlparse
    from backend.core import gemini_transport
    from backend.core.provider_endpoint import locked_chat_url, official_chat_url

    official = official_chat_url('gemini') or 'https://generativelanguage.googleapis.com/v1beta/openai'
    locked = locked_chat_url('gemini', base_url) or official
    parsed = urlparse(locked)
    if (
        parsed.scheme != 'https'
        or parsed.username
        or parsed.password
        or not gemini_transport.is_official_gemini('gemini', locked)
    ):
        locked = official
    resolved = gemini_transport.native_root(locked)
    parsed_resolved = urlparse(resolved)
    if parsed_resolved.scheme != 'https' or not gemini_transport.is_official_gemini('gemini', resolved):
        raise ValueError('Gemini backup endpoint must use official HTTPS generativelanguage.googleapis.com')
    return resolved


def create_provider_for_backup(candidate: BackupCandidate):
    """Instantiate an isolated LLMProvider for a backup connection without mutating global settings."""
    from backend.core.cloud_presets import resolve_cloud_preset
    from backend.core.llm_providers import LLMProviderFactory, ProviderType
    from backend.core.provider_endpoint import (
        locked_chat_url,
        official_chat_url,
        resolve_dashscope_compatible_base_url,
    )
    from backend.core.provider_url import normalize_provider_base_url

    conn = candidate.connection
    raw_provider = (getattr(conn, 'provider', '') or 'compatible').strip().lower()
    api_key = (getattr(conn, 'api_key', '') or '').strip()
    base_url = (getattr(conn, 'base_url', '') or '').strip()
    extra_kwargs: dict[str, Any] = {}
    if getattr(conn, 'http_headers', None):
        extra_kwargs['http_headers'] = dict(conn.http_headers)
    if getattr(conn, 'extra_body', None):
        extra_kwargs['extra_body'] = dict(conn.extra_body)

    if raw_provider == 'dashscope':
        ptype = ProviderType.DASHSCOPE
        # Compatible mode is isolated per-instance (never mutates os.environ['DASHSCOPE_API_KEY']).
        extra_kwargs['mode'] = 'compatible'
        resolved_dashscope = resolve_dashscope_compatible_base_url(base_url)
        if resolved_dashscope:
            extra_kwargs['base_url'] = resolved_dashscope
    elif raw_provider == 'gemini':
        ptype = ProviderType.GEMINI
        extra_kwargs['base_url'] = _resolve_gemini_backup_base_url(base_url)
    elif raw_provider == 'siliconflow' and not base_url and not extra_kwargs:
        ptype = ProviderType.SILICONFLOW
    else:
        # OpenAI, cloud presets, local servers, compatible gateways, and Anthropic (OpenAI-compat /v1)
        # all execute through OpenAIProvider with normalized base URLs.
        ptype = ProviderType.OPENAI
        locked = locked_chat_url(raw_provider, base_url)
        if locked:
            base_url = locked
        elif not base_url:
            resolved = resolve_cloud_preset(raw_provider)
            if resolved is not None:
                base_url = resolved[1] or ''
            else:
                base_url = official_chat_url(raw_provider) or ''
        if base_url:
            norm_provider = 'compatible' if raw_provider == 'anthropic' else raw_provider
            base_url = normalize_provider_base_url(base_url, norm_provider)
            extra_kwargs['base_url'] = base_url
        extra_kwargs['is_custom_endpoint'] = raw_provider not in ('openai',)

    return LLMProviderFactory.create_provider(
        ptype,
        api_key or 'local',
        candidate.model,
        **extra_kwargs,
    )


def emit_provider_failover(from_provider: str, to_provider: str, *, reason: str = '') -> None:
    """Emit sanitized cross-provider failover telemetry (PostHog + log, zero secrets)."""
    src = (from_provider or 'unknown').strip().lower() or 'unknown'
    dst = (to_provider or 'unknown').strip().lower() or 'unknown'
    logger.warning('Cross-provider failover succeeded: %s -> %s (reason=%s)', src, dst, reason or 'upstream_error')
    try:
        from backend.core import llm_emit
        llm_emit._submit_event(
            'llm_provider_failover',
            {
                'failover_from_provider': src,
                'failover_to_provider': dst,
                **({'reason': reason[:64]} if reason else {}),
            },
        )
    except Exception:  # noqa: BLE001 - telemetry is strictly best-effort
        pass

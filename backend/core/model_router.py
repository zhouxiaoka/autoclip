"""Unified 1-Key capability router and runtime fallback executor.

Resolves ordered, deduplicated, modality-safe model candidate chains for each
capability (`analysis`, `vision`, `transcription`, `cover`) from `ModelSettings`
so creators only need to connect a single provider key while power users keep
full manual override precedence.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import Any, Generic, Literal, TypeVar

from backend.core.model_catalog import (
    DEFAULT_MODELS,
    is_image_model,
    is_non_chat_model,
    known_text_only,
    supports_vision,
)

logger = logging.getLogger("backend.core.model_router")

CapabilityName = Literal["analysis", "vision", "transcription", "cover"]
T = TypeVar("T")

_CLOUD_ASR_DEFAULTS: dict[str, tuple[str, ...]] = {
    "dashscope": ("qwen-audio-3.1-asr-flash", "qwen3-asr-flash", "paraformer-realtime-v2"),
    "openai": ("gpt-4o-mini-transcribe", "whisper-1"),
}

_PROVIDER_DISPLAY_NAMES: dict[str, str] = {
    "dashscope": "阿里云百炼",
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "gemini": "Google Gemini",
    "openrouter": "OpenRouter",
    "siliconflow": "硅基流动",
    "moonshot": "Moonshot",
    "zhipu": "智谱清言",
    "volcengine": "火山方舟",
    "ollama": "Ollama",
    "lmstudio": "LM Studio",
    "chatgpt_subscription": "ChatGPT",
    "compatible": "自定义服务商",
}

_NON_FALLBACK_CODES = frozenset({
    "authentication",
    "invalid_key",
    "forbidden",
    "permission_denied",
    "insufficient_quota",
    "bad_endpoint",
    "cancelled",
    "service_restarted",
})

_FALLBACK_CODES = frozenset({
    "model_not_found",
    "model_not_allowed",
    "rate_limited",
    "timeout",
    "model_timeout",
    "upstream_error",
    "server_error",
    "service_unavailable",
    "overloaded",
    "provider_error",
    "model_unavailable",
})

_MODEL_NOT_ALLOWED_PATTERNS = (
    "model_not_allowed",
    "model not allowed",
    "not allowed to use model",
    "not allowed to access model",
    "model is not enabled",
    "no access to model",
    "无权访问该模型",
    "模型无权限",
)

_VISION_ONLY_FALLBACK_CODES = frozenset({
    "vision_unsupported",
    "provider_model_mismatch",
    "invalid_input",
})


@dataclass(frozen=True)
class RouteCandidate:
    connection_id: str
    provider: str
    model_id: str
    reason: str
    is_local: bool = False


@dataclass(frozen=True)
class RouteExecutionResult(Generic[T]):
    value: T
    selected: RouteCandidate
    fallback_used: bool
    fallback_reason: str
    attempts: int


def _connection_ready(connection: Any) -> bool:
    provider = str(getattr(connection, "provider", "") or "")
    if provider in ("ollama", "lmstudio"):
        return True
    if provider == "chatgpt_subscription":
        oauth = getattr(connection, "oauth_status", None)
        if isinstance(oauth, dict) and oauth.get("connected"):
            return True
        conn_id = getattr(connection, "id", None)
        if conn_id:
            try:
                from backend.services import chatgpt_siwc
                if bool(chatgpt_siwc.get_status(conn_id).get("connected")):
                    return True
            except Exception:  # noqa: BLE001
                pass
    if getattr(connection, "api_key", None) or getattr(connection, "has_key", False):
        return True
    if provider == "compatible" and str(getattr(connection, "base_url", "") or "").strip():
        return True
    return False


def _primary_connection(settings: Any) -> Any | None:
    connections = list(getattr(settings, "connections", None) or [])
    analysis = getattr(settings, "analysis", None)
    if analysis and getattr(analysis, "connection_id", None):
        bound = next((c for c in connections if getattr(c, "id", None) == analysis.connection_id), None)
        if bound and _connection_ready(bound):
            return bound
    ready = [c for c in connections if _connection_ready(c)]
    validated = next((c for c in ready if getattr(c, "validation_status", None) == "ok"), None)
    return validated or (ready[0] if ready else None)


def _normalize_discovered(discovered_models: dict[str, list[Any]] | None, connection_id: str) -> list[dict[str, Any]]:
    if not discovered_models:
        return []
    raw = discovered_models.get(connection_id) or []
    entries: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, str):
            mid = item.strip()
            if mid:
                entries.append({"id": mid})
        elif isinstance(item, dict):
            mid = str(item.get("id") or "").strip()
            if mid:
                entries.append(item)
    return entries


def _is_eligible_analysis(model_id: str, entry: dict[str, Any] | None = None) -> bool:
    mid = (model_id or "").strip()
    if not mid or is_non_chat_model(mid):
        return False
    if entry is not None:
        if entry.get("analysis") is False:
            return False
        if entry.get("image") is True and entry.get("analysis") is not True:
            return False
        if entry.get("asr") is True and entry.get("analysis") is not True:
            return False
    return True


def _is_eligible_vision(
    connection: Any, model_id: str, entry: dict[str, Any] | None = None, explicit_capability: str | None = None,
) -> bool:
    mid = (model_id or "").strip()
    if not mid or is_non_chat_model(mid) or known_text_only(mid):
        return False
    if entry is not None:
        if entry.get("analysis") is False:
            return False
        if entry.get("capability") == "multimodal":
            return True
        if entry.get("capability") == "text":
            return False
    if explicit_capability == "multimodal":
        return True
    if explicit_capability == "text":
        return False
    if connection.provider == "compatible":
        # A bare ID on a relay does not establish image support. Bindings have
        # already consulted the registry; a bare discovery record has not.
        if entry is None:
            return False
        from backend.core.model_registry import lookup_capability
        return lookup_capability(connection, mid) == "multimodal"
    return supports_vision(mid, getattr(connection, "base_url", ""))


def _is_eligible_cover_image(model_id: str, entry: dict[str, Any] | None = None) -> bool:
    mid = (model_id or "").strip()
    if not mid:
        return False
    if entry is not None and entry.get("image") is True:
        return True
    return is_image_model(mid)


def _is_eligible_cloud_asr(model_id: str, entry: dict[str, Any] | None = None) -> bool:
    mid = (model_id or "").strip()
    if not mid:
        return False
    if entry is not None:
        return bool(entry.get("asr") and entry.get("asr_supported", True) and not entry.get("asr_preview"))
    low = mid.lower()
    return any(tok in low for tok in ("whisper", "asr", "transcribe", "paraformer"))


def _dedupe(candidates: list[RouteCandidate]) -> list[RouteCandidate]:
    seen: set[tuple[str, str, bool]] = set()
    out: list[RouteCandidate] = []
    for item in candidates:
        key = (item.connection_id, item.model_id.lower(), item.is_local)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _resolved_binding_capability(settings: Any, binding: Any) -> str | None:
    explicit = getattr(binding, "capability", None)
    if explicit in ("multimodal", "text"):
        return explicit
    try:
        from backend.services import ai_model_settings as ai
        return ai.capability(settings, binding)
    except Exception:  # noqa: BLE001
        return explicit


def _ordered_discovered_for_primary(
    primary: Any,
    discovered_models: dict[str, list[Any]] | None,
    purpose: str,
) -> list[dict[str, Any]]:
    """Order discovered models using Layer 1+2 dynamic sponsor/preset intersection + Layer 3 quality ranking."""
    entries = _normalize_discovered(discovered_models, primary.id)
    if not entries:
        return []
    from backend.core.provider_model_fetch import recommended_by_purpose

    by_id = {entry["id"]: entry for entry in entries}
    live_ids = list(by_id.keys())
    caps = {
        entry["id"]: str(entry["capability"])
        for entry in entries
        if isinstance(entry.get("capability"), str) and entry.get("capability")
    }
    recommended = recommended_by_purpose(
        str(getattr(primary, "provider", "") or "compatible"),
        live_ids,
        capabilities=caps,
        base_url=str(getattr(primary, "base_url", "") or ""),
        sponsor_id=str(getattr(primary, "catalog_provider_id", "") or ""),
        quality_fallback=True,
    ).get(purpose) or []
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for mid in recommended:
        if mid in by_id and mid not in seen:
            seen.add(mid)
            ordered.append(by_id[mid])
    for entry in entries:
        if entry["id"] not in seen:
            seen.add(entry["id"])
            ordered.append(entry)
    return ordered


def resolve_capability_chain(
    settings: Any,
    capability: CapabilityName,
    discovered_models: dict[str, list[Any]] | None = None,
) -> list[RouteCandidate]:
    """Pure resolver returning an ordered, deduplicated, modality-safe candidate list."""
    connections = {getattr(c, "id", ""): c for c in (getattr(settings, "connections", None) or []) if getattr(c, "id", "")}
    primary = _primary_connection(settings)
    candidates: list[RouteCandidate] = []

    if capability == "analysis":
        binding = getattr(settings, "analysis", None)
        if binding and getattr(binding, "model", None):
            conn = connections.get(getattr(binding, "connection_id", ""))
            if conn and _connection_ready(conn) and _is_eligible_analysis(binding.model):
                reason = "explicit_user" if getattr(binding, "model_source", None) == "user" else "configured_preset"
                candidates.append(RouteCandidate(conn.id, conn.provider, binding.model.strip(), reason))
        if primary is not None:
            preset_default = DEFAULT_MODELS.get(primary.provider, "")
            if preset_default and _is_eligible_analysis(preset_default):
                candidates.append(RouteCandidate(primary.id, primary.provider, preset_default, "provider_default"))
            for entry in _ordered_discovered_for_primary(primary, discovered_models, "analysis"):
                if _is_eligible_analysis(entry["id"], entry):
                    candidates.append(RouteCandidate(primary.id, primary.provider, entry["id"], "discovered_fallback"))
        return _dedupe(candidates)

    if capability == "vision":
        vision = getattr(settings, "vision", None)
        if vision and getattr(vision, "model", None):
            conn = connections.get(getattr(vision, "connection_id", ""))
            if conn and _connection_ready(conn) and _is_eligible_vision(
                conn, vision.model, explicit_capability=_resolved_binding_capability(settings, vision)
            ):
                reason = "explicit_user" if getattr(vision, "model_source", None) == "user" else "configured_preset"
                candidates.append(RouteCandidate(conn.id, conn.provider, vision.model.strip(), reason))
        analysis = getattr(settings, "analysis", None)
        if analysis and getattr(analysis, "model", None):
            conn = connections.get(getattr(analysis, "connection_id", ""))
            if conn and _connection_ready(conn) and _is_eligible_vision(
                conn, analysis.model, explicit_capability=_resolved_binding_capability(settings, analysis)
            ):
                candidates.append(
                    RouteCandidate(conn.id, conn.provider, analysis.model.strip(), "analysis_multimodal_reuse")
                )
        if primary is not None:
            for entry in _ordered_discovered_for_primary(primary, discovered_models, "vision"):
                if _is_eligible_vision(primary, entry["id"], entry):
                    candidates.append(RouteCandidate(primary.id, primary.provider, entry["id"], "discovered_fallback"))
        return _dedupe(candidates)

    if capability == "transcription":
        trans = getattr(settings, "transcription", None)
        if trans and getattr(trans, "provider", None) == "cloud" and getattr(trans, "model", None):
            conn = connections.get(getattr(trans, "connection_id", "") or "")
            if conn and _connection_ready(conn) and _is_eligible_cloud_asr(trans.model):
                reason = "explicit_user" if getattr(trans, "model_source", None) == "user" else "configured_preset"
                candidates.append(RouteCandidate(conn.id, conn.provider, trans.model.strip(), reason))
        if primary is not None:
            for entry in _ordered_discovered_for_primary(primary, discovered_models, "asr"):
                if _is_eligible_cloud_asr(entry["id"], entry):
                    candidates.append(RouteCandidate(primary.id, primary.provider, entry["id"], "discovered_fallback"))
            for model_id in _CLOUD_ASR_DEFAULTS.get(primary.provider, ()):
                candidates.append(RouteCandidate(primary.id, primary.provider, model_id, "provider_default"))
        local_provider = (
            getattr(trans, "provider", None)
            if trans and getattr(trans, "provider", None) in ("whisper_local", "sensevoice_local")
            else "whisper_local"
        )
        local_model = (
            getattr(trans, "model", None)
            if trans and getattr(trans, "provider", None) in ("whisper_local", "sensevoice_local") and getattr(trans, "model", None)
            else "base"
        )
        candidates.append(RouteCandidate("", local_provider, str(local_model), "local_default", is_local=True))
        return _dedupe(candidates)

    if capability == "cover":
        cover_enabled = bool(getattr(settings, "cover_enabled", False))
        cover = getattr(settings, "cover", None)
        if cover_enabled and cover and getattr(cover, "model", None):
            conn = connections.get(getattr(cover, "connection_id", ""))
            if conn and _connection_ready(conn) and _is_eligible_cover_image(cover.model):
                reason = "explicit_user" if getattr(cover, "model_source", None) == "user" else "configured_preset"
                candidates.append(RouteCandidate(conn.id, conn.provider, cover.model.strip(), reason))
        if cover_enabled and primary is not None:
            for entry in _ordered_discovered_for_primary(primary, discovered_models, "image"):
                if _is_eligible_cover_image(entry["id"], entry):
                    candidates.append(RouteCandidate(primary.id, primary.provider, entry["id"], "discovered_fallback"))
        candidates.append(RouteCandidate("", "local", "local_frame", "local_default", is_local=True))
        return _dedupe(candidates)

    return []


def _classify_fallback_reason(error: Exception, capability: CapabilityName) -> str | None:
    """Return a short fallback reason token if `error` is safe to fail over, else None."""
    from backend.core.job_budget import JobDurationExceeded
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception

    if isinstance(error, (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded)):
        return None

    direct_code = str(getattr(error, "code", None) or getattr(error, "error_code", None) or "").strip().lower()
    upstream_code = str(getattr(error, "upstream_error_type", None) or "").strip().lower()
    status_code = getattr(error, "status_code", None)
    error_text = str(error or "").lower()

    # Layer 4: model-level 403 model_not_allowed is safe to fail over to the next verified candidate
    # on the same provider, whereas account-level 403 permission_denied / invalid_key must not fail over.
    if direct_code == "model_not_allowed" or upstream_code == "model_not_allowed":
        return "model_not_allowed"
    if status_code == 403 and any(pat in error_text for pat in _MODEL_NOT_ALLOWED_PATTERNS):
        return "model_not_allowed"

    if direct_code in _NON_FALLBACK_CODES or upstream_code in _NON_FALLBACK_CODES:
        return None
    if status_code in (401, 402, 403):
        return None

    classified = classify_exception(error)
    if classified.error_type in {
        UpstreamErrorType.INVALID_KEY,
        UpstreamErrorType.PERMISSION_DENIED,
        UpstreamErrorType.INSUFFICIENT_QUOTA,
        UpstreamErrorType.BAD_ENDPOINT,
    }:
        return None

    if isinstance(error, TimeoutError) or classified.error_type == UpstreamErrorType.TIMEOUT:
        return "timeout"
    if status_code == 404 or direct_code == "model_not_found" or upstream_code == "model_not_found" or classified.error_type == UpstreamErrorType.MODEL_NOT_FOUND:
        return "model_not_found"
    if status_code == 429 or direct_code == "rate_limited" or upstream_code == "rate_limited" or classified.error_type == UpstreamErrorType.RATE_LIMITED:
        return "rate_limited"
    if isinstance(status_code, int) and 500 <= status_code < 600:
        return f"http_{status_code}"
    if classified.error_type in {UpstreamErrorType.UPSTREAM_UNAVAILABLE, UpstreamErrorType.CONNECTION}:
        return classified.error_type.value
    if direct_code in _FALLBACK_CODES:
        return direct_code
    if upstream_code in _FALLBACK_CODES:
        return upstream_code
    if capability == "vision":
        if status_code == 400 or direct_code in _VISION_ONLY_FALLBACK_CODES or upstream_code in _VISION_ONLY_FALLBACK_CODES:
            return upstream_code or direct_code or "vision_unsupported"
    return None


def execute_with_capability_fallback(
    candidates: list[RouteCandidate],
    invoke: Callable[[RouteCandidate], T],
    *,
    capability: CapabilityName,
    max_hops: int = 2,
) -> RouteExecutionResult[T]:
    """Invoke `candidates` in priority order with bounded fallback and structured RunLogContext logging."""
    if not candidates:
        raise ValueError(f"No route candidates available for capability={capability}")
    budget = max(1, 1 + max(0, int(max_hops)))
    window = candidates[:budget]
    last_reason = ""
    first_model = window[0].model_id

    for attempt_index, candidate in enumerate(window, start=1):
        try:
            value = invoke(candidate)
            fallback_used = attempt_index > 1
            if fallback_used:
                logger.info(
                    "router_fallback_used=true capability=%s from_model=%s to_model=%s router_fallback_reason=%s attempts=%d",
                    capability,
                    first_model,
                    candidate.model_id,
                    last_reason or "unknown",
                    attempt_index,
                )
            return RouteExecutionResult(
                value=value,
                selected=candidate,
                fallback_used=fallback_used,
                fallback_reason=last_reason if fallback_used else "",
                attempts=attempt_index,
            )
        except Exception as error:
            reason = _classify_fallback_reason(error, capability)
            if reason is None or attempt_index >= len(window):
                raise
            last_reason = reason
            next_candidate = window[attempt_index]
            logger.warning(
                "router_fallback_hop capability=%s from_model=%s next_model=%s router_fallback_reason=%s attempt=%d/%d",
                capability,
                candidate.model_id,
                next_candidate.model_id,
                reason,
                attempt_index,
                len(window),
            )
    raise AssertionError("Unreachable fallback loop exit")


def build_routing_summary(
    settings: Any,
    discovered_models: dict[str, list[Any]] | None = None,
) -> dict[str, Any]:
    """Build a concise capability readiness summary for `GET /api/v1/settings/ai-models`."""
    primary = _primary_connection(settings)
    analysis_chain = resolve_capability_chain(settings, "analysis", discovered_models)
    vision_chain = resolve_capability_chain(settings, "vision", discovered_models)
    trans_chain = resolve_capability_chain(settings, "transcription", discovered_models)
    cover_chain = resolve_capability_chain(settings, "cover", discovered_models)

    connected = bool(primary is not None and analysis_chain)
    provider_id = getattr(primary, "provider", None) if primary is not None else None
    provider_name = ""
    if primary is not None:
        pid = str(provider_id or "").strip()
        raw_name = str(getattr(primary, "name", "") or "").strip()
        friendly = _PROVIDER_DISPLAY_NAMES.get(pid, "")
        if friendly and (not raw_name or raw_name.lower() == pid.lower()):
            provider_name = friendly
        else:
            provider_name = raw_name or friendly or pid

    # Detect whether the user explicitly pinned different connections across slots
    primary_id = getattr(primary, "id", None) if primary is not None else None
    has_manual_overrides = bool(
        (getattr(settings, "vision", None) and getattr(settings.vision, "connection_id", None) != primary_id)
        or (getattr(settings, "cover_enabled", False) and getattr(settings, "cover", None) and getattr(settings.cover, "connection_id", None) != primary_id)
        or (getattr(settings, "transcription", None) and getattr(settings.transcription, "provider", None) == "cloud" and getattr(settings.transcription, "connection_id", None) != primary_id)
    )

    trans = getattr(settings, "transcription", None)
    cloud_trans = [c for c in trans_chain if not c.is_local]
    active_cloud_trans = bool(
        trans
        and getattr(trans, "provider", None) == "cloud"
        and getattr(trans, "model", None)
        and cloud_trans
    )
    ai_cover = [c for c in cover_chain if not c.is_local]

    return {
        "connected": connected,
        "primary_connection_id": primary_id,
        "primary_provider": provider_id,
        "primary_provider_name": provider_name,
        "has_manual_overrides": has_manual_overrides,
        "capabilities": {
            "analysis": {
                "status": "ready" if analysis_chain else "unconfigured",
                "mode": ("local" if provider_id in ("ollama", "lmstudio") else "cloud") if analysis_chain else "unconfigured",
                "candidate_count": len(analysis_chain),
            },
            "vision": {
                "status": "ready" if vision_chain else ("text_only_fallback" if connected else "unconfigured"),
                "mode": "multimodal" if vision_chain else ("subtitle_only" if connected else "unconfigured"),
                "candidate_count": len(vision_chain),
            },
            "transcription": {
                "status": "cloud_ready" if active_cloud_trans else "local_on_demand",
                "mode": "cloud" if active_cloud_trans else "local",
                "cloud_available": bool(cloud_trans),
                "candidate_count": len(trans_chain),
            },
            "cover": {
                "status": "ai_ready" if ai_cover else "local_frame",
                "mode": "ai" if ai_cover else "local_frame",
                "candidate_count": len(cover_chain),
            },
        },
    }

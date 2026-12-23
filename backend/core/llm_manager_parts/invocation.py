"""Single-call LLM invocation, route snapshot, cache replay, and missing-model recovery."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ..failure_logging import failure_logger
from ..llm_providers import LLMProvider, LLMResponse
from ..llm_telemetry import sanitize_exception_text

logger = failure_logger("backend.core.llm_manager")


def _mgr():
    from backend.core import llm_manager

    return llm_manager


@dataclass(frozen=True, repr=False)
class _CallRoute:
    provider: Optional[LLMProvider]
    settings: Dict[str, Any]
    info: Dict[str, Any]
    # provider + config_source of the connection this route was resolved from
    # (failure_identity.connection_identity), frozen with the route; never re-read from settings.
    identity: Dict[str, Any] = field(default_factory=dict)


def snapshot_call_route(mgr: Any) -> _CallRoute:
    """Refresh before candidate selection, then pin this run's connection."""
    with _mgr()._settings_lock:
        mgr._reload_if_settings_changed()
        try:
            info = mgr.get_current_provider_info() or {}
        except Exception:  # identity is optional; a configured provider can still run
            info = {}
        settings = mgr.settings if isinstance(getattr(mgr, "settings", None), dict) else {}
        identity = dict(getattr(mgr, "_route_identity", None) or {})
        return _CallRoute(getattr(mgr, "current_provider", None), dict(settings), dict(info), identity)


def analysis_endpoint(route: _CallRoute) -> tuple[str, str, str]:
    """Catalog slug, base URL, and key for one text-model substitution. The key is not logged."""
    from backend.core.model_recovery import analysis_catalog

    provider = route.provider
    info = route.info if isinstance(route.info, dict) else {}
    settings = route.settings if isinstance(route.settings, dict) else {}
    base = str(
        info.get("base_url")
        or settings.get("openai_base_url")
        or settings.get("dashscope_base_url")
        or getattr(provider, "base_url", "")
        or ""
    )
    base = normalize_provider_base_url(
        str(
            info.get("provider")
            or settings.get("connection_provider")
            or settings.get("llm_provider_preset")
            or settings.get("llm_provider")
            or ""
        ),
        base,
    )
    key = str(getattr(provider, "api_key", "") or "")
    if getattr(provider, "kwargs", {}).get("http_headers"):
        key = str(getattr(provider, "_configured_api_key", key) or "")
    catalog = analysis_catalog(
        identity=route.identity if isinstance(route.identity, dict) else {},
        base_url=base,
        named=(
            settings.get("connection_provider"),
            settings.get("cloud_preset"),
            settings.get("llm_provider_preset"),
            info.get("provider"),
        ),
    )
    return catalog, base, key


def normalize_provider_base_url(provider: str | None, base_url: str | None) -> str:
    """Use the actual official OpenAI endpoint when legacy settings omit it."""
    normalized = str(base_url or "")
    if not normalized and str(provider or "").strip().lower() == "openai":
        from backend.core.llm_providers import OPENAI_OFFICIAL_BASE_URL

        return OPENAI_OFFICIAL_BASE_URL
    return normalized


def rate_limit_bucket(
    route: _CallRoute,
    model: str | None,
    *,
    provider_override: str | None = None,
) -> tuple[str, str, str, str]:
    """Provider, model, endpoint, and credential identity for the admission gate."""
    provider = getattr(route, "provider", None)
    route_info = getattr(route, "info", None)
    route_settings = getattr(route, "settings", None)
    info = route_info if isinstance(route_info, dict) else {}
    settings = route_settings if isinstance(route_settings, dict) else {}
    provider_key = str(
        provider_override
        or info.get("provider")
        or settings.get("connection_provider")
        or settings.get("llm_provider_preset")
        or settings.get("llm_provider")
        or ""
    )
    backend_provider = str(
        info.get("backend_provider")
        or settings.get("llm_provider")
        or provider_key
    ).strip().lower()
    info_base_url = str(info.get("base_url") or "")
    provider_base_url = str(getattr(provider, "base_url", "") or "")
    if info_base_url:
        selected_base_url = info_base_url
    elif provider_base_url:
        selected_base_url = provider_base_url
    elif backend_provider == "dashscope":
        selected_base_url = str(settings.get("dashscope_base_url") or "")
    else:
        selected_base_url = str(settings.get("openai_base_url") or "")
    base_url = normalize_provider_base_url(
        provider_key,
        selected_base_url,
    )
    configured_api_key = getattr(provider, "_configured_api_key", None)
    credential_value = (
        configured_api_key
        if configured_api_key is not None
        else getattr(provider, "api_key", "")
    )
    from backend.core.llm_concurrency import credential_identity

    credential = credential_identity(
        str(credential_value or ""),
        getattr(provider, "kwargs", {}).get("http_headers") if provider is not None else None,
    )
    return provider_key, str(model or ""), base_url, credential


def invoke_text(
    route: _CallRoute,
    prompt: str,
    input_data: Any,
    model_override: Any,
    kwargs: Dict[str, Any],
    *,
    retry_managed: bool = False,
) -> tuple[LLMResponse, str]:
    from backend.core import llm_telemetry
    from backend.core.llm_concurrency import llm_slot, note_rate_limited, note_success
    from backend.core.llm_degrade import (
        bind_model_substitution,
        bind_request_model,
        bound_request_model,
    )
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception

    provider, settings, info = route.provider, route.settings, route.info
    allow_substitute = settings.get("model_source") != "user"
    with bind_request_model(model_override), bind_model_substitution(allow_substitute):
        chosen = bound_request_model(str(info.get("model") or getattr(provider, "model_name", "") or ""))
        provider_key, limit_model, base_url, credential = rate_limit_bucket(route, chosen)
        with llm_telemetry.bind_context(
            provider=provider_key,
            model=chosen,
            base_url=base_url,
            kind="text",
            identity=route.identity,
        ):
            lease = None
            with llm_slot(
                provider=provider_key,
                model=limit_model,
                base_url=base_url,
                credential=credential,
            ) as lease:
                try:
                    from backend.core.llm_providers_parts.openai_compat import OpenAIProvider

                    call_kwargs = {**kwargs, "_recovery_managed": True} if isinstance(provider, OpenAIProvider) else kwargs
                    response = provider.call(prompt, input_data, **call_kwargs)
                except Exception as error:
                    is_rate_limited = (
                        classify_exception(error).error_type is UpstreamErrorType.RATE_LIMITED
                    )
                    if is_rate_limited:
                        setattr(error, "_llm_wave_epoch", lease.epoch)
                        note_rate_limited(
                            provider_key,
                            limit_model,
                            base_url,
                            credential=credential,
                            wave_epoch=lease.epoch,
                        )
                        setattr(error, "_llm_rate_limit_recorded", True)
                    raise
                else:
                    note_success(
                        provider_key,
                        limit_model,
                        base_url,
                        credential=credential,
                    )
    return response, chosen


def _is_official_preset_endpoint(catalog: str, base_url: str) -> bool:
    """True only when ``base_url`` targets the official host declared for ``catalog`` (#1269 same-host guard)."""
    from urllib.parse import urlparse

    from backend.core import provider_presets

    slug = (catalog or "").strip().lower()
    if not slug or slug == "compatible":
        return False
    host = (urlparse(str(base_url or "")).hostname or "").strip().lower()
    if slug == "openai" and (not base_url or host == "api.openai.com"):
        return True
    preset = provider_presets.get_provider(slug)
    if preset is None or not preset.base_url:
        return False
    preset_host = (urlparse(preset.base_url).hostname or "").strip().lower()
    return bool(preset_host and host == preset_host)


def retry_missing_text_model(
    mgr: Any,
    error: Exception,
    route: _CallRoute,
    prompt: str,
    input_data: Any,
    kwargs: Dict[str, Any],
    *,
    asked: str,
    sent: str,
) -> tuple[LLMResponse, str]:
    """One substitute when the text model is gone. Does not write settings."""
    from backend.core import llm_telemetry
    from backend.core.llm_degrade import consume_chunk_call
    from backend.core.model_recovery import (
        preset_analysis_hints,
        remember_model,
        resolve_available_analysis_model,
    )
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception

    if classify_exception(error).error_type is not UpstreamErrorType.MODEL_NOT_FOUND:
        raise error
    if not consume_chunk_call():
        raise error
    catalog, base, key = mgr._analysis_endpoint(route)
    headers = getattr(route.provider, "kwargs", {}).get("http_headers")
    auth_options = {"extra_headers": headers} if headers else {}
    failed = sent or asked
    official_preset = _is_official_preset_endpoint(catalog, base)

    candidates: list[str] = []
    excluded_lower = {m.lower() for m in (asked, sent, failed) if m}

    def _add_candidate(model_id: str | None) -> None:
        cleaned = str(model_id or "").strip()
        if cleaned and cleaned.lower() not in excluded_lower and cleaned not in candidates:
            candidates.append(cleaned)

    # 1. Live /models discovery (source of truth for openai, gemini, seed, and compatible gateways).
    _add_candidate(
        resolve_available_analysis_model(
            base_url=base,
            api_key=key,
            provider=catalog,
            failed_model=failed,
            exclude=(asked, sent),
            **auth_options,
        )
    )

    # 2. Same-host / same-key configured fallback chain.
    if not candidates:
        try:
            from backend.core.model_router import resolve_capability_chain
            from backend.services import ai_model_settings as ai

            saved_settings = ai.load()
            if saved_settings:
                matching_conn_ids = {
                    c.id
                    for c in saved_settings.connections
                    if (c.base_url or "").rstrip("/") == (base or "").rstrip("/")
                    and (c.api_key or "") == (key or "")
                }
                for cand in resolve_capability_chain(saved_settings, "analysis"):
                    if cand.connection_id in matching_conn_ids and cand.model_id.lower() not in excluded_lower:
                        _add_candidate(cand.model_id)
                        break
        except Exception:  # noqa: BLE001 - router fallback is best-effort
            pass

    # 3. Official preset safe ladder (same-host verified only: openai, gemini, seed, etc.) when live list is empty.
    if not candidates and official_preset:
        hints = preset_analysis_hints(catalog, exclude=(asked, sent, failed), limit=1)
        if hints:
            _add_candidate(hints[0])

    if not candidates:
        raise error

    alt = candidates[0]
    token = llm_telemetry.set_retry_count(llm_telemetry.current_retry_count() + 1)
    try:
        response, chosen = mgr._invoke_text(route, prompt, input_data, alt, kwargs)
    except Exception as sub_err:
        try:
            setattr(sub_err, "_model_recovery_attempted", True)
        except Exception:  # noqa: BLE001
            pass
        raise
    else:
        remember_model(catalog, base, key, asked, alt, purpose="analysis", **auth_options)
        logger.info(
            "router_fallback_used=true capability=analysis from_model=%s to_model=%s router_fallback_reason=model_not_found",
            failed,
            alt,
        )
        return response, chosen
    finally:
        llm_telemetry.reset_retry_count(token)


def call_text(mgr: Any, prompt: str, input_data: Any = None, **kwargs: Any) -> str:
    """调用LLM。设了 AUTOCLIP_LLM_CACHE_DIR 时按 sha1(prompt+input) 录制 / 回放，给回归集用。"""
    from backend.core.model_recovery import remembered_model
    from backend.core.project_cancellation import checkpoint

    override = kwargs.pop("model", None)
    route = kwargs.pop("_route", None)
    retry_managed = bool(kwargs.pop("_retry_managed", False))
    checkpoint()
    route = route or mgr._snapshot_call_route()
    provider, info = route.provider, route.info
    cache_path = _mgr()._llm_cache_path(prompt, input_data)
    if cache_path is not None and cache_path.exists():
        logger.info("LLM 缓存命中")
        return cache_path.read_text(encoding="utf-8")
    if not provider:
        init_error = (info.get("init_error_type") if isinstance(info, dict) else None) or getattr(
            mgr, "_init_error_type", None
        )
        if init_error:
            raise RuntimeError(f"LLM提供商初始化失败 ({init_error})，请检查服务商配置或重启应用")
        raise ValueError("未配置LLM提供商，请自备 API Key 并到「设置 → 服务商与模型」填写")

    saved = str(info.get("model") or getattr(provider, "model_name", "") or "").strip()
    asked = str(override).strip() if isinstance(override, str) and str(override).strip() else saved
    catalog, base, key = mgr._analysis_endpoint(route)
    from backend.core.failure_codes import UserFacingError
    from backend.services.model_settings_source import provider_model_mismatch_message

    configured_provider = (
        str(
            route.settings.get("connection_provider")
            or route.settings.get("cloud_preset")
            or route.settings.get("llm_provider_preset")
            or (info.get("provider") if isinstance(info, dict) else "")
            or ""
        )
        .strip()
        .lower()
    )
    mismatch_msg = provider_model_mismatch_message(configured_provider, asked, base)
    if mismatch_msg:
        raise UserFacingError(mismatch_msg, code="invalid_input")
    headers = getattr(provider, "kwargs", {}).get("http_headers")
    auth_options = {"extra_headers": headers} if headers else {}
    allow_substitute = route.settings.get("model_source") != "user"
    cached = (
        remembered_model(catalog, base, key, asked, purpose="analysis", **auth_options)
        if asked and allow_substitute
        else None
    )
    if cached:
        override = cached
    sent = cached or asked
    try:
        try:
            response, chosen = mgr._invoke_text(
                route,
                prompt,
                input_data,
                override,
                kwargs,
                retry_managed=retry_managed,
            )
        except Exception as error:
            from backend.core.llm_degrade import single_attempt_cap_active

            if not allow_substitute or single_attempt_cap_active():
                raise
            response, chosen = mgr._retry_missing_text_model(
                error, route, prompt, input_data, kwargs, asked=asked, sent=sent
            )
        content = response.content
        from backend.core import llm_usage

        llm_usage.set_last_finish_reason(getattr(response, "finish_reason", None))
        llm_usage.record(
            response.model or chosen,
            response.usage,
            prompt_chars=len(provider._build_full_input(prompt, input_data)),
            completion_chars=len(content or ""),
        )
        if cache_path is not None:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(content, encoding="utf-8")
        return content
    except Exception as e:
        from backend.core.job_budget import promote_if_budget_spent

        promote_if_budget_spent(e)
        logger.error("LLM调用失败: %s", sanitize_exception_text(e))
        raise _mgr().log_safe_exception(e) from None

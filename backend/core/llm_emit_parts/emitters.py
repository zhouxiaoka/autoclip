"""LLM request, vision, ASR readiness, and provider-validation event emitters."""
from __future__ import annotations

import logging
from typing import Any

from backend.core import llm_telemetry as schema

logger = logging.getLogger("backend.core.llm_emit")


def _emit():
    from backend.core import llm_emit

    return llm_emit


def _request_properties(
    *,
    provider,
    model,
    base_url,
    kind,
    stage,
    http_status,
    upstream_error_type,
    prompt_tokens,
    completion_tokens,
    reasoning_tokens,
    retries,
    degrades,
    duration_ms,
    outcome,
    finish_reason,
    failure_stage,
    error,
) -> dict[str, Any]:
    e = _emit()
    ctx = e._call_ctx.get() or {}
    status = http_status if isinstance(http_status, int) else None
    if status is None and error is not None:
        status = _http_status(error)
    outcome_value = e._OUTCOME_ALIASES.get(str(outcome or ""), "error")
    upstream = schema.sanitize_upstream_error_type(upstream_error_type)
    if upstream is None and (error is not None or status is not None):
        upstream = e.classify_run_upstream(error, status)
    if outcome_value == "error" and upstream is None:
        upstream = e._request_upstream_fallback(error, status)
    raw = {
        "provider": _provider_name(provider or ctx.get("provider")),
        "model": _safe_model(model or ctx.get("model")),
        "base_url": base_url or ctx.get("base_url"),
        "kind": kind if kind in schema.REQUEST_KINDS else (ctx.get("kind") or "text"),
        "stage": e.normalize_request_stage(stage or _current_request_stage()) or "other",
        "http_status": status,
        "upstream_error_type": upstream,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
        "retry_count": retries if retries is not None else e.current_retry_count(),
        "degrade_count": degrades if degrades is not None else e.current_degrade_count(),
        "duration_ms": duration_ms,
        "outcome": outcome_value,
        "finish_reason": finish_reason,
    }
    properties = schema.sanitize_llm_request_properties(raw)
    if properties.get("outcome") == "error":
        failed_stage = e.normalize_failure_stage(failure_stage or stage or _current_stage()) or "other"
        properties["failure_stage"] = failed_stage
    return properties


def request_finished(
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    kind: str = "text",
    stage: str | None = None,
    http_status: int | None = None,
    upstream_error_type: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    reasoning_tokens: int | None = None,
    retries: int | None = None,
    degrades: int | None = None,
    duration_ms: int | float = 0,
    outcome: str = "success",
    finish_reason: str | None = None,
    failure_stage: str | None = None,
    error: BaseException | None = None,
    identity: dict | None = None,
) -> dict[str, Any]:
    """Sanitize one request, update the run accumulator, and post llm_request_finished."""
    e = _emit()
    try:
        properties = _request_properties(
            provider=provider,
            model=model,
            base_url=base_url,
            kind=kind,
            stage=stage,
            http_status=http_status,
            upstream_error_type=upstream_error_type,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            retries=retries,
            degrades=degrades,
            duration_ms=duration_ms,
            outcome=outcome,
            finish_reason=finish_reason,
            failure_stage=failure_stage,
            error=error,
        )
        if not identity:
            from backend.services.studio.failure_identity import sent_identity

            identity = sent_identity(properties.get("provider"), base_url, properties.get("model"))
        e._remember_run(
            properties, role="vision" if kind == "vision" else "analysis", identity=identity, error=error
        )
        e._submit_event(schema.EVENT_LLM_REQUEST_FINISHED, properties)
        return properties
    except Exception:  # noqa: BLE001 - telemetry must not break a model call
        logger.warning("llm_request_finished was not recorded")
        return {}


def observe_provider_call(provider: Any, impl: Any, prompt: str, input_data: Any = None, **kwargs: Any):
    """Wrap LLMProvider.call. ``prompt`` / ``input_data`` stay in the callee only."""
    e = _emit()
    started = e.time.monotonic()
    identity = dict((e._call_ctx.get() or {}).get("identity") or {})
    base_url = _provider_base_url(provider)
    from backend.core.llm_degrade import bound_request_model

    model = bound_request_model(getattr(provider, "model_name", None))
    name = _provider_label(provider, base_url)
    if not identity:
        from backend.services.studio.failure_identity import sent_identity

        identity = sent_identity(name, base_url, model)
    try:
        response = impl(provider, prompt, input_data, **kwargs)
    except Exception as error:
        e.request_finished(
            provider=name,
            model=model,
            base_url=base_url,
            kind="text",
            stage=_current_request_stage(),
            http_status=_http_status(error),
            error=error,
            retries=e.current_retry_count(),
            duration_ms=_elapsed_ms(started),
            outcome="error",
            failure_stage=_current_stage(),
            identity=identity,
        )
        raise
    usage = getattr(response, "usage", None) if response is not None else None
    prompt_tokens, completion_tokens, reasoning_tokens = _tokens_from_usage(usage)
    e.request_finished(
        provider=name,
        model=model,
        base_url=base_url,
        kind="text",
        stage=_current_request_stage(),
        http_status=200,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        reasoning_tokens=reasoning_tokens,
        retries=e.current_retry_count(),
        duration_ms=_elapsed_ms(started),
        outcome="success",
        finish_reason=getattr(response, "finish_reason", None),
        identity=identity,
    )
    return response


def emit_vision_request(
    *,
    config: dict | None,
    started: float,
    error: BaseException | None = None,
    result: Any = None,
    retries: int = 0,
    identity: dict | None = None,
) -> dict[str, Any]:
    """vision_call success and failure both go through here."""
    e = _emit()
    try:
        config = config or {}
        usage = result.get("usage") if isinstance(result, dict) else None
        prompt_tokens, completion_tokens, reasoning_tokens = _tokens_from_usage(usage)
        finish_reason = None
        if isinstance(result, dict):
            try:
                finish_reason = ((result.get("choices") or [{}])[0] or {}).get("finish_reason")
            except (TypeError, IndexError, AttributeError):
                finish_reason = None
        outcome = "error" if error is not None else "success"
        identity = identity or config.get("identity") or sent_vision_identity(config)
        return e.request_finished(
            provider=identity.get("provider"),
            model=config.get("model"),
            base_url=config.get("base_url"),
            kind="vision",
            stage=_current_request_stage() or "vision",
            error=error,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            retries=retries,
            duration_ms=_elapsed_ms(started),
            outcome=outcome,
            finish_reason=finish_reason,
            failure_stage=_current_stage() if outcome == "error" else None,
            http_status=_http_status(error) if error is not None else 200,
            identity=identity,
        )
    except Exception:  # noqa: BLE001
        logger.warning("vision llm_request_finished was not recorded")
        return {}


def emit_asr_readiness_checked(
    *,
    provider: str | None = None,
    code: str | None = None,
    has_subtitle: bool = False,
    blocked: bool | None = None,
    quota_precheck: str | None = None,
) -> dict[str, Any]:
    """asr_readiness_checked. Frontend also emits this; backend covers API/MCP/old UI."""
    e = _emit()
    try:
        if provider is None or code is None or blocked is None:
            check = _transcription_check()
            code = code or check.get("code")
            provider = provider or check.get("provider") or _asr_provider_from_code(code)
            if blocked is None:
                blocked = (check.get("ok") is False) and not has_subtitle
        if quota_precheck is None:
            try:
                from backend.core.quota_precheck import check_for_analysis_settings

                quota_precheck, _ = check_for_analysis_settings()
            except Exception:  # noqa: BLE001
                quota_precheck = None
        properties = schema.sanitize_asr_readiness_properties(
            {
                "provider": _asr_provider_from_code(code, provider),
                "code": code,
                "has_subtitle": bool(has_subtitle),
                "blocked": bool(blocked),
                **({"quota_precheck": quota_precheck} if quota_precheck else {}),
            }
        )
        e._submit_event(schema.EVENT_ASR_READINESS_CHECKED, properties)
        return properties
    except Exception:  # noqa: BLE001
        logger.warning("asr_readiness_checked was not recorded")
        return {}


def emit_provider_validation_finished(
    *,
    provider: str | None = None,
    base_url: str | None = None,
    result: str = "failed",
    error_type: str | None = None,
    error: BaseException | None = None,
    probe_kind: str | None = None,
    trial_context_ok: bool | None = None,
    trial_rate_limited: bool | None = None,
    trial_json_ok: bool | None = None,
    trial_avg_ms: int | None = None,
) -> dict[str, Any]:
    """Reserved hook for settings-page validation (line B)."""
    e = _emit()
    try:
        raw = {
            "provider": _provider_name(provider),
            "base_url": base_url,
            "result": e._RESULT_ALIASES.get(str(result or ""), "failed"),
            "upstream_error_type": (
                schema.sanitize_upstream_error_type(error_type) or e.classify_run_upstream(error)
            ),
            "probe_kind": probe_kind,
            "trial_context_ok": trial_context_ok,
            "trial_rate_limited": trial_rate_limited,
            "trial_json_ok": trial_json_ok,
            "trial_avg_ms": trial_avg_ms,
        }
        properties = schema.sanitize_provider_validation_properties(raw)
        e._submit_event(schema.EVENT_PROVIDER_VALIDATION_FINISHED, properties)
        return properties
    except Exception:  # noqa: BLE001
        logger.warning("provider_validation_finished was not recorded")
        return {}


def _current_request_stage() -> str:
    try:
        from backend.core import llm_usage

        return _emit().normalize_request_stage(llm_usage._stage.get()) or "other"
    except Exception:  # noqa: BLE001
        return "other"


def _current_stage() -> str | None:
    try:
        from backend.core import llm_usage

        stage = _emit().normalize_failure_stage(llm_usage._stage.get())
        return stage if stage and stage != "other" else None
    except Exception:  # noqa: BLE001
        return None


def _elapsed_ms(started: float) -> int:
    try:
        elapsed = int((_emit().time.monotonic() - started) * 1000)
    except Exception:  # noqa: BLE001
        return 0
    return max(0, min(3_600_000, elapsed))


def _tokens_from_usage(usage: Any) -> tuple[int | None, int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None, None
    prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
    completion = usage.get("completion_tokens", usage.get("output_tokens"))
    details = (
        usage.get("completion_tokens_details")
        if isinstance(usage.get("completion_tokens_details"), dict)
        else {}
    )
    reasoning = usage.get("reasoning_tokens", details.get("reasoning_tokens") if details else None)

    def _one(value: Any) -> int | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        number = int(value)
        return number if number >= 0 else None

    return _one(prompt), _one(completion), _one(reasoning)


def _provider_base_url(provider: Any) -> str:
    url = getattr(provider, "base_url", None) or ""
    if url:
        return str(url)
    name = type(provider).__name__
    if name == "GeminiProvider":
        return "https://generativelanguage.googleapis.com"
    if name == "OpenAIProvider":
        from backend.core.llm_providers import OPENAI_OFFICIAL_BASE_URL

        return OPENAI_OFFICIAL_BASE_URL
    return ""


def _provider_label(provider: Any, base_url: str) -> str:
    ctx = _emit()._call_ctx.get() or {}
    bound = _provider_name(ctx.get("provider"))
    if bound and bound != "other":
        return bound
    name = type(provider).__name__
    if name == "DashScopeProvider":
        return "dashscope"
    if name == "GeminiProvider":
        return "gemini"
    if name == "SiliconFlowProvider":
        return "siliconflow"
    host = schema.hostname_of_base_url(base_url) or ""
    try:
        from backend.core.cloud_presets import is_api88_host
        from backend.core.provider_presets import iter_providers

        if is_api88_host(host):
            return "api88"
        for preset in iter_providers():
            if host and preset.base_url and schema.hostname_of_base_url(preset.base_url) == host:
                return _provider_name(preset.id) or "other"
    except Exception:  # noqa: BLE001
        pass
    if host in {"api.openai.com", ""}:
        return "openai"
    if host.endswith("aliyuncs.com"):
        return "dashscope"
    if host == "local":
        return "ollama"
    return "compatible"


def sent_vision_identity(config: dict | None) -> dict:
    """identity of the vision config actually sent (no settings read)."""
    config = config or {}
    from backend.services.studio.failure_identity import sent_identity

    base = config.get("base_url") if isinstance(config.get("base_url"), str) else ""
    label = config.get("provider") or _provider_label(object(), base)
    return sent_identity(label, base, config.get("model"))


def _transcription_check() -> dict[str, Any]:
    try:
        from backend.services.studio.readiness import report

        check = (report().get("checks") or {}).get("transcription") or {}
        return check if isinstance(check, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _asr_provider_from_code(code: Any, provider: Any = None) -> str:
    named = schema.sanitize_provider(str(provider or "").strip().lower(), allow_asr=True)
    if named:
        return named
    text = str(code or "")
    if text.startswith("sensevoice"):
        return "sensevoice_local"
    if text.startswith("cloud"):
        return "cloud"
    return "whisper_local"


def _safe_model(value: Any) -> str | None:
    cleaned = schema.sanitize_model(value if isinstance(value, str) else None)
    if cleaned and "sk-" in cleaned.lower():
        return None
    return cleaned


def _provider_name(value: Any) -> str | None:
    return schema.sanitize_provider(str(value or "").strip().lower())


def _http_status(error: BaseException | None) -> int | None:
    if error is None:
        return None
    from backend.pipeline.failures import http_status_of

    status = http_status_of(error)
    return status if isinstance(status, int) and 100 <= status <= 599 else None


def _count(value: Any, cap: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, min(cap, value))

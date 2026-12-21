"""Retry loop, same-provider preset degradation, and cross-provider failover."""
from __future__ import annotations

import time
from typing import Any

from ..failure_logging import failure_logger

logger = failure_logger("backend.core.llm_manager")


def backup_credential(backup: Any) -> str:
    """Use the saved connection credential, not a provider factory sentinel."""
    connection = getattr(backup, "connection", None)
    from backend.core.llm_concurrency import credential_identity

    return credential_identity(
        str(getattr(connection, "api_key", "") or ""),
        getattr(connection, "http_headers", None),
    )


def call_with_retry(
    mgr: Any,
    prompt: str,
    input_data: Any = None,
    max_retries: int = 3,
    *,
    allow_backup_connections: bool = True,
    **kwargs: Any,
) -> str:
    """Retry on the original connection, then use verified backups when allowed."""
    from backend.core import llm_telemetry, llm_usage
    from backend.core.job_budget import (
        JobDurationExceeded,
        LLMCircuitOpenError,
        consume_job_llm_call,
        ensure_llm_circuit_closed,
        record_stage_llm_failure,
        record_stage_llm_success,
        set_job_preferred_model,
    )
    from backend.core.llm_degrade import (
        call_note_same_provider_degrade,
        candidates_for_call,
        chunk_call_budget,
        chunk_http_remaining,
        chunk_last_error,
        consume_chunk_call,
        http_attempts_per_call,
        remember_chunk_error,
        resolve_model_source,
        routing_provider_id,
        should_degrade_to_next,
        single_attempt_cap_active,
        timeout_fail_fast_active,
    )
    from backend.core.llm_emit import begin_logical_call
    from backend.core.llm_retry import (
        backoff_seconds,
        classify_for_retry as classify_http,
        max_attempts_for,
    )
    from backend.core.llm_telemetry import sanitize_model
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    from backend.core.provider_failover import (
        backup_analysis_connections,
        clear_bad_endpoint_bypass,
        create_provider_for_backup,
        emit_provider_failover,
        get_bad_endpoint_bypass,
        record_bad_endpoint_failover,
        should_failover_across_providers,
    )
    from backend.core.result_retry import classify_for_retry as classify_result
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception

    response_validator = kwargs.pop("response_validator", None)
    route = kwargs.pop("_route", None) or mgr._snapshot_call_route()
    settings = route.settings
    source = resolve_model_source(settings)
    candidates = candidates_for_call(settings)
    provider_slug = routing_provider_id(settings)
    active_conn_id = str(settings.get("connection_id") or "")
    from_slug = (
        str(
            settings.get("llm_provider_preset")
            or settings.get("connection_provider")
            or settings.get("llm_provider")
            or "unknown"
        )
        .strip()
        .lower()
    )
    cached_backups: list[Any] | None = None

    def _failover_backups() -> list[Any]:
        nonlocal cached_backups
        if not allow_backup_connections:
            return []
        if cached_backups is None:
            from backend.services import ai_model_settings as ai_mod

            try:
                doc = ai_mod.load()
            except Exception:  # noqa: BLE001
                doc = None
            cached_backups = list(
                backup_analysis_connections(doc, active_conn_id, active_provider=from_slug)
            )
        return cached_backups

    last_error: Exception | None = None
    attempt = 0
    stage_name = llm_usage.current_stage()
    ensure_llm_circuit_closed(stage_name)
    primary_model = str(candidates[0] if candidates else settings.get("model_name") or "")
    primary_base_url = str(settings.get("base_url") or "")
    _CIRCUIT_BREAKER_ERROR_TYPES = frozenset({
        UpstreamErrorType.UPSTREAM_UNAVAILABLE,
        UpstreamErrorType.TIMEOUT,
        UpstreamErrorType.CONNECTION,
        UpstreamErrorType.BAD_ENDPOINT,
        UpstreamErrorType.UNKNOWN,
        UpstreamErrorType.INVALID_KEY,
        UpstreamErrorType.PERMISSION_DENIED,
        UpstreamErrorType.INSUFFICIENT_QUOTA,
        UpstreamErrorType.RATE_LIMITED,
    })

    def _invoke_backup(backup: Any) -> str:
        from backend.core.llm_concurrency import llm_slot, note_rate_limited
        from backend.core.job_budget import (
            JobDurationExceeded,
            ensure_clip_job_budget,
            promote_if_budget_spent,
        )
        from backend.core.project_cancellation import checkpoint
        from backend.services.studio.failure_identity import connection_identity

        from .invocation import normalize_provider_base_url

        checkpoint()
        ensure_clip_job_budget()
        consume_job_llm_call()
        backup_provider = None
        try:
            backup_provider = create_provider_for_backup(backup)
            backup_base_url = str(
                getattr(backup_provider, "base_url", "")
                or getattr(backup.connection, "base_url", "")
                or ""
            )
            backup_base_url = normalize_provider_base_url(
                backup.provider_slug,
                backup_base_url,
            )
            backup_key = backup_credential(backup)
            try:
                backup_identity = connection_identity(backup.connection, backup.model)
            except Exception:  # noqa: BLE001
                backup_identity = {}
            with llm_telemetry.bind_context(
                provider=backup.provider_slug,
                model=backup.model,
                base_url=backup_base_url,
                kind="text",
                identity=backup_identity,
            ):
                with llm_slot(
                    provider=backup.provider_slug,
                    model=backup.model,
                    base_url=backup_base_url,
                    credential=backup_key,
                ) as backup_lease:
                    try:
                        backup_response = backup_provider.call(
                            prompt,
                            input_data,
                            **kwargs,
                        )
                    except Exception as backup_error:
                        if (
                            classify_exception(backup_error).error_type
                            is UpstreamErrorType.RATE_LIMITED
                        ):
                            setattr(
                                backup_error,
                                "_llm_wave_epoch",
                                backup_lease.epoch,
                            )
                            note_rate_limited(
                                backup.provider_slug,
                                backup.model,
                                backup_base_url,
                                credential=backup_key,
                                wave_epoch=backup_lease.epoch,
                            )
                            setattr(
                                backup_error,
                                "_llm_rate_limit_recorded",
                                True,
                            )
                        raise
            content = (
                backup_response.content
                if hasattr(backup_response, "content")
                else str(backup_response)
            )
            build_input = getattr(backup_provider, "_build_full_input", None)
            if callable(build_input):
                prompt_chars = len(build_input(prompt, input_data))
            else:
                prompt_chars = len(str(prompt or "")) + (
                    len(str(input_data)) if input_data is not None else 0
                )
            llm_usage.set_last_finish_reason(getattr(backup_response, "finish_reason", None))
            llm_usage.record(
                getattr(backup_response, "model", None) or backup.model,
                getattr(backup_response, "usage", None),
                prompt_chars=prompt_chars,
                completion_chars=len(content or ""),
            )
            if callable(response_validator):
                response_validator(content)
            return content
        except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted, LLMCircuitOpenError):
            raise
        except Exception as exc:
            promote_if_budget_spent(exc)
            raise
        finally:
            if backup_provider is not None:
                close_fn = getattr(backup_provider, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:  # noqa: BLE001
                        pass
                else:
                    sdk_client = getattr(backup_provider, "client", None)
                    sdk_close = getattr(sdk_client, "close", None) if sdk_client is not None else None
                    if callable(sdk_close):
                        try:
                            sdk_close()
                        except Exception:  # noqa: BLE001
                            pass

    begin_logical_call()  # E2: all attempts of this call share one retry peak
    bypass = (
        get_bad_endpoint_bypass(from_slug, primary_base_url, primary_model)
        if allow_backup_connections
        else None
    )
    if bypass is not None:
        preferred_backup_id, _ = bypass
        backups = list(_failover_backups())
        backups.sort(key=lambda b: 0 if str(getattr(b.connection, "id", "")) == preferred_backup_id else 1)
        for backup in backups:
            try:
                content = _invoke_backup(backup)
                record_stage_llm_success(stage_name)
                return content
            except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted, LLMCircuitOpenError):
                raise
            except Exception as bypass_err:  # noqa: BLE001
                logger.warning(
                    "Blacklisted-404 bypass to %s failed (%s); falling back to normal routing",
                    backup.provider_slug,
                    llm_telemetry.sanitize_exception_text(bypass_err),
                )
        clear_bad_endpoint_bypass(from_slug, primary_base_url, primary_model)

    with chunk_call_budget():
        for index, model in enumerate(candidates):
            while True:
                from backend.core.job_budget import ensure_clip_job_budget

                ensure_clip_job_budget()
                ensure_llm_circuit_closed(stage_name)
                if not consume_chunk_call():
                    raise last_error or chunk_last_error() or RuntimeError("llm chunk call budget exhausted")
                consume_job_llm_call()
                token = llm_telemetry.set_retry_count(attempt)
                try:
                    raw_response = mgr.call(
                        prompt,
                        input_data,
                        model=model,
                        _route=route,
                        _retry_managed=True,
                        **kwargs,
                    )
                    if callable(response_validator):
                        response_validator(raw_response)
                    if index > 0 and model and provider_slug:
                        set_job_preferred_model("analysis", provider_slug, str(model))
                    record_stage_llm_success(stage_name)
                    return raw_response
                except Exception as error:
                    from backend.core.job_budget import JobDurationExceeded, promote_if_budget_spent

                    if isinstance(error, (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted, LLMCircuitOpenError)):
                        raise
                    promote_if_budget_spent(error)
                    last_error = error
                    remember_chunk_error(error)
                    info, status, retry_after = classify_http(error)
                    result_kind, result_retryable = classify_result(error)
                    if (
                        info.error_type is UpstreamErrorType.RATE_LIMITED
                        and not getattr(error, "_llm_rate_limit_recorded", False)
                    ):
                        from backend.core.llm_concurrency import current_route, note_rate_limited

                        from .invocation import rate_limit_bucket

                        limit_provider, limit_model, limit_base, limit_credential = rate_limit_bucket(
                            route,
                            str(model or settings.get("model_name") or ""),
                            provider_override=provider_slug or None,
                        )
                        if not limit_provider or (not limit_model and not limit_base):
                            fallback_route = current_route()
                            limit_provider = fallback_route["provider"]
                            limit_model = fallback_route["model"]
                            limit_base = fallback_route["base_url"]
                        note_rate_limited(
                            limit_provider,
                            limit_model,
                            limit_base,
                            credential=limit_credential,
                            wave_epoch=getattr(error, "_llm_wave_epoch", None),
                        )
                    retryable = bool(info.retryable or result_retryable)
                    kind = result_kind if result_retryable else info.error_type.value
                    if single_attempt_cap_active() or (
                        info.error_type is UpstreamErrorType.TIMEOUT and timeout_fail_fast_active()
                    ):
                        budget = 1
                    elif result_retryable and not info.retryable:
                        from backend.core.result_retry import MAX_ATTEMPTS

                        budget = min(MAX_ATTEMPTS, max(1, max_retries))
                    else:
                        budget = max_attempts_for(info.error_type, max(1, max_retries))
                    failover_reserve = (
                        http_attempts_per_call()
                        if (should_failover_across_providers(error) and _failover_backups())
                        else 0
                    )
                    more = index + 1 < len(candidates)
                    can_degrade = (
                        source == "preset"
                        and more
                        and not getattr(error, "_model_recovery_attempted", False)
                        and should_degrade_to_next(error)
                        and chunk_http_remaining() >= http_attempts_per_call() + failover_reserve
                    )
                    if can_degrade:
                        if retryable and attempt >= budget - 1:
                            if attempt:
                                logger.error(
                                    "LLM调用在%s次后失败（%s，retryable=%s）。",
                                    attempt + 1,
                                    kind,
                                    retryable,
                                )
                            can_degrade = False
                            break
                        logger.warning(
                            "upstream/model failure (%s) on %s, trying next same-provider candidate",
                            kind,
                            sanitize_model(str(model or "")) or "model",
                        )
                        call_note_same_provider_degrade(mgr)
                        if retryable and info.retryable:
                            delay = backoff_seconds(retry_after, attempt)
                            logger.warning(
                                "第%s次调用失败（%s，http=%s），%.1fs 后切换候选模型重试: %s",
                                attempt + 1,
                                kind,
                                status,
                                delay,
                                llm_telemetry.sanitize_exception_text(error),
                            )
                            time.sleep(delay)
                        attempt += 1
                        break
                    if (
                        not retryable
                        or attempt >= budget - 1
                        or (failover_reserve and chunk_http_remaining() < http_attempts_per_call() + failover_reserve)
                    ):
                        if attempt:
                            logger.error(
                                "LLM调用在%s次后失败（%s，retryable=%s）。",
                                attempt + 1,
                                kind,
                                retryable,
                            )
                        break
                    delay = backoff_seconds(retry_after, attempt) if info.retryable else (2**attempt)
                    logger.warning(
                        "第%s次调用失败（%s，http=%s），%.1fs 后重试: %s",
                        attempt + 1,
                        kind,
                        status,
                        delay,
                        llm_telemetry.sanitize_exception_text(error),
                    )
                    time.sleep(delay)
                    attempt += 1
                finally:
                    llm_telemetry.reset_retry_count(token)
            if last_error is not None and not can_degrade:
                break

        if last_error is not None:
            if should_failover_across_providers(last_error):
                from backend.core.job_budget import (
                    JobDurationExceeded,
                    promote_if_budget_spent,
                )

                for backup in _failover_backups():
                    if not consume_chunk_call():
                        break
                    try:
                        content = _invoke_backup(backup)
                        call_note_same_provider_degrade(mgr)
                        reason_type = classify_http(last_error)[0].error_type
                        emit_provider_failover(
                            from_slug,
                            backup.provider_slug,
                            reason=reason_type.value,
                        )
                        if reason_type is UpstreamErrorType.BAD_ENDPOINT:
                            record_bad_endpoint_failover(
                                from_slug,
                                primary_base_url,
                                primary_model,
                                str(getattr(backup.connection, "id", "") or ""),
                                backup.model,
                            )
                        record_stage_llm_success(stage_name)
                        return content
                    except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted, LLMCircuitOpenError):
                        raise
                    except Exception as backup_err:  # noqa: BLE001
                        promote_if_budget_spent(backup_err)
                        logger.warning(
                            "Cross-provider failover to %s failed: %s",
                            backup.provider_slug,
                            llm_telemetry.sanitize_exception_text(backup_err),
                        )
                        continue
            err_type = classify_http(last_error)[0].error_type
            if err_type in _CIRCUIT_BREAKER_ERROR_TYPES:
                tripped = record_stage_llm_failure(stage_name, last_error)
                if tripped:
                    logger.error(
                        "LLM stage circuit breaker tripped for '%s' after consecutive %s failures",
                        stage_name,
                        err_type.value,
                    )
            raise last_error
        raise RuntimeError("LLM candidate loop exhausted")

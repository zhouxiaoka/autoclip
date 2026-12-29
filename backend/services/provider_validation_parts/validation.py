"""Connection validation, SIWC validation, model list fetch, and probe/trial orchestration."""
from __future__ import annotations

from typing import Literal, Optional
from urllib.parse import urlparse

from backend.core.provider_endpoint import (
    hint_provider_for_key,
    is_console_host,
    normalize_provider_base_url,
)
from backend.core.provider_model_fetch import AccountModelList, list_account_models
from backend.core.upstream_errors import (
    ClassifiedUpstreamError,
    UpstreamErrorType,
    classify_upstream_error,
)
from backend.services import ai_model_settings as ai_models
from backend.services.provider_validation_parts.probe import _probe_json_ok
from backend.services.provider_validation_parts.types_and_errors import (
    IMAGE_MODEL_IN_ANALYSIS,
    IMAGE_MODEL_IN_ANALYSIS_HINT,
    JSON_INCOMPATIBLE,
    MODEL_NOT_LISTED_WARNING,
    PROBE_JSON_PROMPT,
    ValidationResult,
    _as_type,
    _custom_or_local_compat,
    _failed,
    _host,
    _json_incompatible_error,
    _local_service_down,
    _models_unsupported,
    _ok,
    _recommended_analysis_model,
    _with_detail,
)


def _pv():
    from backend.services import provider_validation

    return provider_validation


def validate_connection(
    connection: ai_models.Connection,
    model: str,
    *,
    purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
) -> ValidationResult:
    # Analysis/vision chat probe must never fire for a pure image/T2I id (#565).
    if purpose == 'analysis':
        from backend.core.model_catalog import is_image_model

        if is_image_model(model):
            recommend = _recommended_analysis_model(connection)
            base = ''
            try:
                base = ai_models.chat_endpoint(connection, model or 'unused')['base_url']
            except Exception:  # noqa: BLE001
                base = connection.base_url or ''
            return ValidationResult(
                ok=False,
                result='failed',
                # Like vision_unsupported: persistable upstream class is 'unknown'; code carries the miss.
                error_type='unknown',
                hint_key=IMAGE_MODEL_IN_ANALYSIS_HINT,
                recommended={'analysis': [recommend]} if recommend else {},
                capability_error_code=IMAGE_MODEL_IN_ANALYSIS,
                normalized_base_url=base,
                base_url_host=_host(base) if base else '',
                empty_key=False,
                # No trial lights: leave trial_* as None so the UI only shows validationCopy.
                probe_kind='quick',
            )
    resolved = ai_models.resolve_secret(connection, ai_models.for_editing())
    result = _validate_resolved(resolved, model, purpose=purpose)
    result.empty_key = False if resolved.provider == 'chatgpt_subscription' else not (resolved.api_key or '').strip()
    return _local_service_down(result, result.normalized_base_url)


def _validate_chatgpt_subscription(
    resolved: ai_models.Connection,
    model: str,
    *,
    purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
) -> ValidationResult:
    from backend.core.openai_responses_transport import (
        ResponsesTransportError,
        call_responses_stream,
        probe_vision_support,
    )
    from backend.services import chatgpt_siwc

    base = chatgpt_siwc.get_config().api_base
    if purpose in ('cover', 'transcription'):
        return ValidationResult(
            ok=False,
            result='failed',
            error_type='permission_denied',
            hint_key='ChatGPT 订阅不支持 AI 生图封面或云端转写，请使用本地转写与默认排版封面，或改用标准 API Key',
            normalized_base_url=base,
            base_url_host=_host(base),
            empty_key=False,
            probe_kind='quick',
        )
    try:
        items = chatgpt_siwc.list_models(resolved.id)
        models = [item['id'] for item in items if item.get('id')]
    except chatgpt_siwc.SIWCError as exc:
        err_type = (
            UpstreamErrorType.INSUFFICIENT_QUOTA
            if exc.code == 'subscription_quota'
            else UpstreamErrorType.INVALID_KEY
            if exc.code in ('subscription_reconnect', 'access_denied')
            else UpstreamErrorType.CONNECTION
        )
        return _failed(_as_type(err_type), base, None, [], http_status=exc.http_status)

    selected = (model or '').strip() or (models[0] if models else '')
    if not selected:
        return _failed(UpstreamErrorType.MODEL_NOT_FOUND, base, None, models)

    try:
        siwc_res = call_responses_stream(
            api_base=base,
            model=selected,
            input_messages=[{'role': 'user', 'content': PROBE_JSON_PROMPT}],
            token_provider=lambda force: chatgpt_siwc.ensure_access_token(resolved.id, force_refresh=force),
            timeout=20.0,
        )
    except (chatgpt_siwc.SIWCError, ResponsesTransportError) as exc:
        if exc.code == 'subscription_quota':
            classified = _as_type(UpstreamErrorType.INSUFFICIENT_QUOTA)
        elif exc.code == 'subscription_reconnect':
            classified = _as_type(UpstreamErrorType.INVALID_KEY)
        elif exc.code in ('access_denied', 'permission_denied'):
            classified = _as_type(UpstreamErrorType.PERMISSION_DENIED)
        elif exc.code == 'model_not_found':
            classified = _as_type(UpstreamErrorType.MODEL_NOT_FOUND)
        elif exc.code == 'timeout':
            classified = _as_type(UpstreamErrorType.TIMEOUT)
        elif exc.code == 'upstream_transient':
            classified = _as_type(UpstreamErrorType.UPSTREAM_UNAVAILABLE)
        elif exc.code in ('network_error', 'stream_interrupted'):
            classified = _as_type(UpstreamErrorType.CONNECTION)
        else:
            raw_body = getattr(exc, 'body', None)
            classified = classify_upstream_error(exc.http_status, raw_body)
            if classified.error_type is UpstreamErrorType.UNKNOWN and exc.http_status is None:
                classified = _as_type(UpstreamErrorType.UNKNOWN)
        upstream_code = getattr(exc, 'upstream_code', '') or (exc.code if exc.code not in ('upstream_error',) else '')
        return _failed(
            _with_detail(classified, http_status=exc.http_status, upstream_code=upstream_code),
            base,
            None,
            models,
            http_status=exc.http_status,
        )

    if not _probe_json_ok(getattr(siwc_res, 'content', '') or ''):
        alternatives = [m for m in models if m != selected][:3]
        return _failed(
            _json_incompatible_error(200),
            base,
            None,
            models,
            recommended={'analysis': alternatives} if alternatives else {},
            http_status=200,
        )

    # Best-effort 1x1 vision probe; never blocks validation.
    try:
        token = chatgpt_siwc.ensure_access_token(resolved.id)
        probe_vision_support(access_token=token, model=selected, api_base=base, timeout=10.0)
    except Exception:  # noqa: BLE001
        pass

    result = _ok(base, None, models)
    result.validated_model = selected
    result.empty_key = False
    return result


def _validate_resolved(
    resolved: ai_models.Connection,
    model: str,
    *,
    purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
) -> ValidationResult:
    pv = _pv()
    if resolved.provider == 'chatgpt_subscription':
        return _validate_chatgpt_subscription(resolved, model, purpose=purpose)
    hint = hint_provider_for_key(resolved.api_key)
    if hint == resolved.provider:
        hint = None
    if resolved.provider == 'compatible' and resolved.base_url:
        normalized = normalize_provider_base_url(resolved.base_url, resolved.provider)
        base = normalized.url
        if 'console_host' in normalized.warnings:
            return _failed(UpstreamErrorType.BAD_ENDPOINT, base, hint)
    else:
        base = ai_models.chat_endpoint(resolved, model or 'unused')['base_url']
    if purpose == 'cover' and resolved.image_base_url:
        base = ai_models.image_endpoint(resolved)['base_url']
    host = urlparse(base).hostname or ''
    if is_console_host(host):
        return _failed(UpstreamErrorType.BAD_ENDPOINT, base, hint)
    if resolved.provider == 'compatible' and not base:
        return _failed(UpstreamErrorType.BAD_ENDPOINT, base, hint)
    api_key = resolved.api_key or ''
    from backend.core.custom_request_options import request_options

    options = request_options(resolved)
    models, models_error, fetched = pv._get_models(base, api_key, resolved.provider, **({'options': options} if options else {}))
    list_known = models_error is None
    advisory = _custom_or_local_compat(resolved, base)
    if models_error and advisory and _models_unsupported(models_error, fetched):
        # Gateways that omit /models: keep the chat probe (or, for image/audio, do not
        # fail the test solely because the list URL is missing).
        models_error = None
        list_known = False
        extras = dict(recommended={}, truncated=False, message_key='')
    else:
        extras = dict(recommended=fetched.recommended, truncated=fetched.truncated, message_key=fetched.message_key)
    if models_error:
        return _failed(
            models_error,
            base,
            hint,
            models,
            **extras,
            http_status=getattr(fetched, 'http_status', 0) or None,
            network_kind=getattr(fetched, 'network_kind', ''),
        )
    if not (model or '').strip():
        return _failed(UpstreamErrorType.MODEL_NOT_FOUND, base, hint, models, **extras)
    selected = model.strip()
    if purpose in ('cover', 'transcription'):
        # Check authenticated account access, not paid image/audio generation. Never
        # send non-chat models to chat/completions or infer access from a catalog.
        # Bailian's three adapted sync ASR models are omitted from /models but still
        # transcribe, so a successful list fetch is enough for those ids.
        # A missing list endpoint is not that check: do not hard-fail solely for it.
        from backend.core.asr_model_catalog import DASHSCOPE_SYNC

        adapted = purpose == 'transcription' and resolved.provider == 'dashscope' and selected in DASHSCOPE_SYNC
        account_ids = getattr(fetched, 'account_ids', None)
        available = account_ids if account_ids is not None else models
        if selected not in available and not adapted:
            if not list_known:
                return _ok(base, hint, models, **extras)
            return _failed(UpstreamErrorType.MODEL_NOT_FOUND, base, hint, models, **extras)
        return _ok(base, hint, models, **extras)
    # Analysis: a successful list that omits the name is a warning. The chat probe
    # still decides ok/failed. Cover/transcription keep MODEL_NOT_FOUND above.
    warning = ''
    if list_known and not fetched.truncated and advisory and selected not in models:
        warning = MODEL_NOT_LISTED_WARNING
    probe_error = pv._probe(base, api_key, selected, provider=resolved.provider, **({'options': options} if options else {}))
    validated_model = ''
    probe_capability_code = getattr(probe_error, 'capability_error_code', '') if probe_error else ''
    probe_http_status = getattr(probe_error, 'http_status', None) if probe_error else None
    is_auto_healable_failure = bool(
        probe_error
        and (
            probe_error.error_type
            in (
                UpstreamErrorType.MODEL_NOT_FOUND,
                UpstreamErrorType.BAD_ENDPOINT,
                UpstreamErrorType.PERMISSION_DENIED,
                UpstreamErrorType.INSUFFICIENT_QUOTA,
                UpstreamErrorType.RATE_LIMITED,
                UpstreamErrorType.UPSTREAM_UNAVAILABLE,
                UpstreamErrorType.TIMEOUT,
            )
            or probe_capability_code == JSON_INCOMPATIBLE
            or probe_http_status == 400
        )
    )
    if is_auto_healable_failure and list_known and models:
        from backend.core.provider_presets import get_provider

        preset = get_provider(resolved.provider)
        preset_defaults = {preset.default_model, *(preset.candidates.get('analysis') or ())} if preset else set()
        preset_defaults.discard('')
        recommended_analysis = list(extras.get('recommended', {}).get('analysis') or [])
        auto_eligible = preset_defaults | set(recommended_analysis)
        if selected in auto_eligible:
            live_candidates: list[str] = []
            for m in recommended_analysis:
                if m in models and m != selected and m not in live_candidates:
                    live_candidates.append(m)
            from backend.core import gemini_transport

            if gemini_transport.is_official_gemini(resolved.provider, base):
                from backend.core.llm_providers import gemini_fallback_candidates

                # Prefer fast, active 3.x fallback tiers ahead of retired 2.5-flash when probing.
                if 'gemini-2.5-flash' in live_candidates:
                    live_candidates.remove('gemini-2.5-flash')
                for m in gemini_fallback_candidates(selected, probe_http_status or 404):
                    if m in models and m != selected and m not in live_candidates:
                        live_candidates.append(m)
                for m in ('gemini-3.5-flash-lite', 'gemini-3.8-flash'):
                    if m in models and m != selected and m not in live_candidates:
                        live_candidates.append(m)
            if (
                preset
                and preset.default_model
                and preset.default_model in models
                and preset.default_model != selected
                and preset.default_model not in live_candidates
            ):
                live_candidates.append(preset.default_model)
            if not live_candidates:
                live_candidates = [m for m in models if m != selected][:2]
            for fallback_model in live_candidates[:6]:
                fb_err = pv._probe(base, api_key, fallback_model, provider=resolved.provider, **({'options': options} if options else {}))
                if fb_err is None:
                    probe_error = None
                    validated_model = fallback_model
                    warning = ''
                    break
    if probe_error:
        # Provide actionable same-provider alternatives (excluding the failed model) for 1-click autofix.
        rec = dict(extras.get('recommended') or {})
        existing_analysis = [m for m in (rec.get('analysis') or []) if m != selected]
        if not existing_analysis:
            from backend.core.provider_presets import candidates_for

            preset_pool = [m for m in candidates_for(resolved.provider, 'analysis') if m != selected]
            if list_known and models:
                model_set = set(models)
                live_pool = [m for m in preset_pool if m in model_set]
                if not live_pool:
                    from backend.core.model_catalog import is_image_model, is_non_chat_family

                    live_pool = [m for m in models if m != selected and not is_image_model(m) and not is_non_chat_family(m)]
                existing_analysis = live_pool[:3]
            else:
                existing_analysis = preset_pool[:3]
        if existing_analysis:
            rec['analysis'] = existing_analysis
        else:
            rec.pop('analysis', None)
        extras = {**extras, 'recommended': rec}
        return _failed(
            probe_error,
            base,
            hint,
            models,
            **extras,
            http_status=getattr(probe_error, 'http_status', None),
            network_kind=getattr(probe_error, 'network_kind', ''),
        )
    ok_res = _ok(base, hint, models, **extras, warning=warning)
    if validated_model:
        ok_res.validated_model = validated_model
    return ok_res


def resolve_fetch_base(connection: ai_models.Connection) -> tuple[str, Optional[ClassifiedUpstreamError]]:
    """Same address rules as ``validate_connection``, without the chat probe."""
    if connection.provider == 'compatible' and connection.base_url:
        normalized = normalize_provider_base_url(connection.base_url)
        if 'console_host' in normalized.warnings:
            return normalized.url, _as_type(UpstreamErrorType.BAD_ENDPOINT)
        return normalized.url, None
    base = ai_models.chat_endpoint(connection, 'unused')['base_url']
    if is_console_host(urlparse(base).hostname or ''):
        return base, _as_type(UpstreamErrorType.BAD_ENDPOINT)
    if connection.provider == 'compatible' and not base:
        return base, _as_type(UpstreamErrorType.BAD_ENDPOINT)
    return base, None


def fetch_list_for_connection(connection: ai_models.Connection, *, http=None) -> AccountModelList:
    """Custom-provider / settings 'fetch list': ``/models`` + preset intersection."""
    resolved = ai_models.resolve_secret(connection, ai_models.for_editing())
    if resolved.provider == 'chatgpt_subscription':
        from backend.services import chatgpt_siwc

        base = chatgpt_siwc.get_config().api_base
        try:
            items = chatgpt_siwc.list_models(resolved.id)
            ids = [item['id'] for item in items if item.get('id')]
            return AccountModelList(
                ok=True,
                source='account',
                models=ids,
                recommended={'analysis': ids[:3]} if ids else {},
                base_url_host=_host(base),
            )
        except chatgpt_siwc.SIWCError as exc:
            from backend.core.provider_model_fetch import FETCH_LIST_FAILED

            return AccountModelList(
                ok=False,
                source='empty',
                error_type='invalid_key' if exc.code == 'subscription_reconnect' else 'connection',
                hint_key=exc.message,
                message_key=FETCH_LIST_FAILED,
                base_url_host=_host(base),
            )
    base, pre = resolve_fetch_base(resolved)
    if pre:
        from backend.core.provider_model_fetch import FETCH_LIST_FAILED

        return AccountModelList(
            ok=False,
            source='empty',
            error_type=pre.error_type.value,
            hint_key=pre.hint_key,
            message_key=FETCH_LIST_FAILED,
            base_url_host=_host(base),
        )
    return list_account_models(
        base_url=base,
        api_key=resolved.api_key or '',
        provider=resolved.provider,
        http=http,
        **({'extra_headers': resolved.http_headers} if resolved.http_headers else {}),
    )


def validate_connection_with_probe(
    connection: ai_models.Connection,
    model: str,
    *,
    purpose: Literal['analysis', 'cover', 'transcription'] = 'analysis',
    probe_kind: Literal['quick', 'trial'] = 'quick',
    language: str = 'zh',
) -> ValidationResult:
    """Quick ``_probe`` (default) or F2 trial run after the same address/list checks."""
    pv = _pv()
    result = pv.validate_connection(connection, model, purpose=purpose)
    result.probe_kind = probe_kind
    if probe_kind != 'trial' or purpose != 'analysis':
        return result
    if not result.ok:
        # Address / key / kind already failed — skip the expensive trial.
        # image_model_in_analysis leaves trial_* unset (no fake three lights).
        if result.capability_error_code != IMAGE_MODEL_IN_ANALYSIS:
            result.trial_passed = False
            result.trial_context_ok = False
            result.trial_json_ok = False
            result.trial_rate_limited = False
        return result
    resolved = ai_models.resolve_secret(connection, ai_models.for_editing())
    base = result.normalized_base_url or ai_models.chat_endpoint(resolved, model)['base_url']
    from backend.core.custom_request_options import request_options

    options = request_options(resolved)
    trial_model = (result.validated_model or model).strip()
    trial = pv.trial_run(
        base,
        resolved.api_key or '',
        trial_model,
        language=language,
        provider=resolved.provider,
        connection_id=resolved.id,
        **({'options': options} if options else {}),
    )
    result.probe_kind = 'trial'
    result.trial_context_ok = trial['trial_context_ok']
    result.trial_rate_limited = trial['trial_rate_limited']
    result.trial_json_ok = trial['trial_json_ok']
    result.trial_avg_ms = trial['trial_avg_ms']
    result.trial_estimate_requests = trial['trial_estimate_requests']
    result.trial_estimate_minutes = trial['trial_estimate_minutes']
    result.trial_passed = trial['trial_passed']
    result.trial_failure_reason = str(trial.get('trial_failure_reason') or '')
    result.trial_failure_status = trial.get('trial_failure_status')
    # Trial failures do not flip ok/result — save stays allowed (yellow badge only).
    return result

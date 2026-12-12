"""Vision transport, retry/failover, frame step-down, and telemetry emission."""
from __future__ import annotations

import inspect
import json
from contextlib import contextmanager
from http.client import HTTPException

from backend.core.failure_codes import UserFacingError
from backend.core.llm_stream import StreamError


def _intel():
    from backend.services.studio import intelligence as m
    return m


def _vision_call_accepts(param_name: str) -> bool:
    try:
        sig = inspect.signature(_intel().vision_call)
    except (TypeError, ValueError):
        return False
    return param_name in sig.parameters or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )


def vision_call_at(phase, content):
    intel = _intel()
    try:
        kwargs = {}
        if phase in ('scan', 'refine'):
            kwargs['allow_event_list'] = True
            if intel._vision_call_accepts('allow_frame_stepdown'):
                kwargs['allow_frame_stepdown'] = True
        elif intel._vision_call_accepts('allow_frame_stepdown'):
            # Indexed frame phases (`game_outcomes`, `game_chapter`) cite ordinal frame numbers
            # against the caller's timestamp list, so keep their frame count intact.
            kwargs['allow_frame_stepdown'] = False
        return intel.vision_call(content, **kwargs)
    except intel.VisionRequestError as error:
        error.phase = phase
        raise


def _http_error_detail(error) -> str:
    cached = getattr(error, "_autoclip_detail", None)
    if isinstance(cached, str):
        return cached
    try:
        detail = error.read(4096).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        detail = ""
    try:
        error._autoclip_detail = detail
    except Exception:  # noqa: BLE001
        pass
    return detail


def _rejects_vision_400(detail: str) -> bool:
    low = (detail or '').lower()
    return any(tok in low for tok in _intel()._VISION_REJECT_400_TOKENS)


@contextmanager
def vision_degrade_hook(callback):
    """Run ``callback(parsed_value, error)`` inside vision_call before llm_request_finished emits."""
    intel = _intel()
    token = intel._vision_before_emit_hook.set(callback)
    try:
        yield
    finally:
        intel._vision_before_emit_hook.reset(token)


def _step_down_vision_frames(content) -> list | None:
    """Halve image frames in a heavy multi-frame vision payload (preserving first, last, and prompts)."""
    if not isinstance(content, list):
        return None
    img_indices = [
        idx for idx, part in enumerate(content)
        if isinstance(part, dict) and part.get('type') == 'image_url'
    ]
    if len(img_indices) < 12:
        return None
    keep_img = {img_indices[0], img_indices[-1]}
    for pos in range(0, len(img_indices), 2):
        keep_img.add(img_indices[pos])
    drop_indices: set[int] = set()
    for idx in img_indices:
        if idx not in keep_img:
            drop_indices.add(idx)
            # Drop the immediately preceding per-frame timestamp label paired with this dropped frame.
            if idx > 0 and (idx - 1) not in keep_img:
                prev = content[idx - 1]
                if isinstance(prev, dict) and prev.get('type') == 'text' and len(str(prev.get('text') or '')) <= 48:
                    drop_indices.add(idx - 1)
    return [part for idx, part in enumerate(content) if idx not in drop_indices]


def vision_call(content, config=None, *, allow_event_list=False, allow_frame_stepdown=True):
    intel = _intel()
    from backend.core.project_cancellation import checkpoint
    checkpoint()  # the project was deleted: no more paid calls for it (RC156 #12)
    from backend.services.studio.vision_settings import effective
    config = config or effective()
    key, base, model = config.get('api_key', ''), config['base_url'], config['model']
    from backend.core.llm_concurrency import credential_identity
    credential = credential_identity(key, config.get('http_headers'))
    from backend.core.llm_emit import sent_vision_identity
    # the frozen identity, else the config actually being sent (never re-read settings).
    identity = config.get('identity') or sent_vision_identity(config)
    if not base or not model:
        raise UserFacingError('当前模型只能处理文字，不能看画面。请到「设置 → 服务商与模型」换一个能看图的模型，或改用字幕分析。')
    from backend.services.model_settings_source import provider_model_mismatch_message
    mismatch_msg = provider_model_mismatch_message(config.get('provider') or '', model, base)
    if mismatch_msg:
        raise intel.VisionRequestError(
            'invalid_input',
            mismatch_msg,
            upstream_error_type='provider_model_mismatch',
        )
    from backend.core.llm_providers import (
        _ollama_thinking_chat_kwargs,
        asks_for_max_completion_tokens,
        disables_qwen_thinking,
        gemini_fallback_candidates,
        guarded_chat_kwargs,
        is_local_url,
        to_max_completion_tokens,
        token_param_kwargs,
    )
    from backend.core.model_recovery import provider_for_endpoint, remember_model, remembered_model, resolve_available_model

    saved_model = model
    provider = provider_for_endpoint({'base_url': base, 'identity': identity})
    auth_options = {'extra_headers': config['http_headers']} if config.get('http_headers') else {}
    allow_substitute = config.get('model_source') != 'user'
    cached = remembered_model(provider, base, key, saved_model, **auth_options) if allow_substitute else None
    if cached:
        model = cached
    from backend.core.job_budget import job_preferred_model
    sticky_vision = job_preferred_model('vision', provider) if allow_substitute else None
    if sticky_vision and sticky_vision != model:
        model = sticky_vision
    initial_model = model
    from backend.core.model_catalog import known_text_only
    native = intel.gemini_transport.is_official_gemini(config.get('provider', ''), base)
    is_siwc = config.get('auth_mode') == 'oauth_siwc'

    tried_strip_gemini_thinking = False
    user_extra_body = config.get('extra_body') if isinstance(config.get('extra_body'), dict) else {}
    user_req_opts = config.get('request_options') if isinstance(config.get('request_options'), dict) else {}
    user_set_gemini_thinking = any(
        k in src
        for src in (config, user_extra_body, user_req_opts)
        for k in ('thinking_budget', 'thinking_level', 'thinkingConfig', 'thinking_config')
    )

    def build_body(name):
        max_tokens = int(config['max_tokens']) if config.get('max_tokens') else (1000 if config.get('quick_screening') else 4000)
        payload = {'model': name, 'messages': [{'role': 'user', 'content': content}], 'max_tokens': max_tokens}
        # Structured visual observation must finish within the bounded request budget.
        # Other compatible providers must not receive Seed-specific parameters.
        if name.lower().startswith('doubao-seed'):
            payload['thinking'] = {'type': 'disabled'}
        if disables_qwen_thinking(name, base):
            # Qwen3.5–3.8 on Bailian think by default (RC156 Win QA #18); allowlist only, see llm_providers.
            payload['enable_thinking'] = False
        if native and not user_set_gemini_thinking and not tried_strip_gemini_thinking:
            from backend.core.llm_providers import gemini_low_thinking_kwargs
            payload.update(gemini_low_thinking_kwargs(name))
        elif not native:
            payload = _ollama_thinking_chat_kwargs(base, guarded_chat_kwargs(base, payload))
        # Long vision thinks keep the socket alive. A refusal or a JSON 2xx is read in load().
        payload['stream'] = True
        from backend.core.custom_request_options import apply_chat_options
        from backend.core.llm_providers import http_chat_body
        return http_chat_body(token_param_kwargs(name, base, apply_chat_options(payload, config)))

    body = build_body(model)
    from backend.core.custom_request_options import merge_headers
    headers = merge_headers({**({'Authorization': 'Bearer ' + key} if key else {}), 'Content-Type': 'application/json'}, config.get('http_headers'))

    def request(payload):
        if native:
            url, native_headers, native_body = intel.gemini_transport.request(base, key, payload)
            return intel.urllib.request.Request(url, data=json.dumps(native_body).encode(), headers=native_headers)
        return intel.urllib.request.Request(base.rstrip('/') + '/chat/completions', data=json.dumps(payload).encode(), headers=headers)

    def _consume_vision_call() -> bool:
        from backend.core.llm_degrade import consume_chunk_call
        try:
            return bool(consume_chunk_call(cost=1))
        except TypeError:
            return bool(consume_chunk_call())

    vision_slot_epoch = {'value': None}

    def load(payload):
        from backend.core.job_budget import clip_job_read_timeout, ensure_clip_job_budget
        from backend.core.llm_concurrency import llm_slot
        from backend.core.llm_stream import read_completion_response, stream_rejected

        def _send_once(body):
            checkpoint()
            ensure_clip_job_budget()
            timeout = clip_job_read_timeout(float(config.get('timeout', 180)))
            if is_siwc:
                from backend.core.openai_responses_transport import (
                    ResponsesModalityUnsupportedError,
                    ResponsesTransportError,
                    call_responses_stream,
                )
                from backend.services import chatgpt_siwc
                conn_id = str(config.get('connection_id') or 'chatgpt_subscription')
                try:
                    res = call_responses_stream(
                        api_base=base,
                        model=model,
                        input_messages=[{'role': 'user', 'content': content}],
                        token_provider=lambda force: chatgpt_siwc.ensure_access_token(conn_id, force_refresh=force),
                        timeout=timeout,
                    )
                except ResponsesModalityUnsupportedError as exc:
                    raise failure(
                        'vision_unsupported',
                        '当前 ChatGPT 订阅通道不支持图片输入，已自动退回字幕分析或请改用支持视觉的 API 模型。',
                        exc.http_status,
                    ) from None
                except (chatgpt_siwc.SIWCError, ResponsesTransportError) as exc:
                    if exc.code == 'timeout':
                        raise TimeoutError(exc.message) from None
                    if exc.code == 'subscription_reconnect' or exc.http_status in (401, 403):
                        raise failure('authentication', exc.message, exc.http_status) from None
                    if exc.code == 'subscription_quota' or exc.http_status == 402:
                        raise failure(
                            'provider_error',
                            exc.message,
                            exc.http_status,
                            upstream_error_type='insufficient_quota',
                        ) from None
                    if exc.http_status in (400, 422):
                        low_msg = (exc.message or '').lower()
                        if any(tok in low_msg for tok in ('image', 'vision', 'multimodal', 'unsupported', 'media')):
                            raise failure(
                                'vision_unsupported',
                                '当前 ChatGPT 订阅通道不支持图片输入，已自动退回字幕分析或请改用支持视觉的 API 模型。',
                                exc.http_status,
                            ) from None
                        raise failure('provider_error', exc.message, exc.http_status) from None
                    siwc_code = (
                        'rate_limited' if exc.http_status == 429
                        else 'provider_error' if (exc.http_status and exc.http_status >= 500)
                        else 'connection'
                    )
                    transient = (
                        exc.http_status in (408, 429, 500, 502, 503, 504, 520, 524)
                        or exc.code in ('connection', 'provider_error', 'invalid_stream', 'stream_error', 'upstream_unavailable')
                    )
                    if transient:
                        raise _SIWCRetryableVisionError(siwc_code, exc.message, exc.http_status) from None
                    raise failure(siwc_code, exc.message, exc.http_status) from None
                return {
                    'choices': [{'message': {'content': res.content}, 'finish_reason': res.finish_reason or 'stop'}],
                    'usage': res.usage,
                    'model': res.model or model,
                }
            from backend.services.obs import billing
            if billing.is_obs():
                return billing.chat('vision', base, body, key, timeout)
            opener = intel.urllib.request.urlopen
            if config.get('http_headers'):
                from backend.core.custom_request_options import no_redirect_open
                opener = no_redirect_open
            with opener(request(body), timeout=timeout) as response:
                result = read_completion_response(response)
                return intel.gemini_transport.completion(result) if native else result

        def once(body):
            with llm_slot(
                provider=str(provider or ''),
                model=model,
                base_url=base,
                credential=credential,
            ) as lease:
                vision_slot_epoch['value'] = lease.epoch
                return _send_once(body)

        try:
            return once(payload)
        except intel.urllib.error.HTTPError as error:
            detail = intel._http_error_detail(error)
            if payload.get('stream') is True and stream_rejected(error.code, detail) and _consume_vision_call():
                error.close()
                fallback = dict(payload)
                fallback['stream'] = False
                return once(fallback)
            raise

    started = intel.time.monotonic()
    _telem = {'retries': 0, 'result': None, 'parsed': None, 'error': None}
    from backend.core.llm_emit import begin_logical_call
    begin_logical_call()  # E2: each vision call counts its own retry once

    def failure(code, message, status=None, *, upstream_error_type=None):
        return intel.VisionRequestError(
            code,
            message,
            elapsed_seconds=intel.time.monotonic() - started,
            http_status=status,
            upstream_error_type=upstream_error_type,
        )

    def note_vision_rate_limit():
        from backend.core.llm_concurrency import note_rate_limited

        note_rate_limited(
            str(provider or ''),
            model,
            base,
            credential=credential,
            wave_epoch=vision_slot_epoch['value'],
        )

    class _SIWCRetryableVisionError(Exception):
        def __init__(self, code: str, message: str, status: int | None = None):
            super().__init__(message)
            self.code = code
            self.message = message
            self.status = status

    # A 400 that already consumed the body (max_tokens probe) must still be classifiable.
    read_detail = {'text': None}
    tried_substitute = False
    tried_frame_stepdown = False
    tried_transient_retry = False
    tried_gemini_models: set[str] = {model.removeprefix('models/').strip().lower()}
    pending_gemini_models: list[str] = []
    tried_preset_models: set[str] = {model.strip().lower()}
    preset_candidates = ()
    if allow_substitute and not is_siwc:
        from backend.core.llm_degrade import same_provider_candidates
        preset_candidates = same_provider_candidates(provider, saved_model, purpose='vision')

    def _next_preset_vision_candidate() -> str | None:
        if not allow_substitute or is_siwc or not preset_candidates:
            return None
        checkpoint()
        from backend.core.job_budget import budget_expired
        from backend.core.llm_degrade import call_note_same_provider_degrade, single_attempt_cap_active
        if budget_expired() or single_attempt_cap_active():
            return None
        for cand in preset_candidates:
            norm = cand.strip().lower()
            if norm and norm not in tried_preset_models:
                if not _consume_vision_call():
                    return None
                tried_preset_models.add(norm)
                call_note_same_provider_degrade()
                return cand
        return None

    switched_for_missing_or_unsupported = False
    from backend.core.llm_degrade import (
        chunk_call_budget,
        chunk_last_error,
        remember_chunk_error,
        single_attempt_cap_active,
        timeout_fail_fast_active,
    )
    try:
        with chunk_call_budget():
            if not _consume_vision_call():
                prev_err = chunk_last_error()
                if isinstance(prev_err, intel.VisionRequestError):
                    raise prev_err
                raise failure('provider_error', '视觉模型调用次数已达上限，请稍后重试', upstream_error_type='upstream_unavailable')
            while True:
                read_detail['text'] = None
                try:
                    try:
                        result = load(body)
                    except intel.urllib.error.HTTPError as error:
                        detail = intel._http_error_detail(error)
                        read_detail['text'] = detail
                        if error.code == 400 and 'max_tokens' in body and asks_for_max_completion_tokens(detail) and _consume_vision_call():
                            error.close()
                            read_detail['text'] = None
                            # One retry with the parameter the provider asked for; never more.
                            _telem['retries'] += 1
                            body = to_max_completion_tokens(body)
                            result = load(body)
                        elif (
                            error.code == 400
                            and not intel._rejects_vision_400(detail)
                            and any(k in body for k in ('enable_thinking', 'thinking', 'think', 'reasoning_effort'))
                            and _consume_vision_call()
                        ):
                            error.close()
                            read_detail['text'] = None
                            _telem['retries'] += 1
                            body = {k: v for k, v in body.items() if k not in ('enable_thinking', 'thinking', 'think', 'reasoning_effort')}
                            result = load(body)
                            from backend.core.llm_providers import record_thinking_param_rejection
                            record_thinking_param_rejection(base, model)
                        elif error.code == 400 and is_local_url(base) and body.get('stream') is True and _consume_vision_call():
                            error.close()
                            read_detail['text'] = None
                            _telem['retries'] += 1
                            body = {**body, 'stream': False}
                            result = load(body)
                        else:
                            raise
                except _SIWCRetryableVisionError as error:
                    from backend.core.job_budget import JobDurationExceeded, budget_expired
                    if error.code == 'rate_limited':
                        note_vision_rate_limit()
                    if budget_expired():
                        raise JobDurationExceeded() from None
                    if allow_frame_stepdown and not tried_frame_stepdown and not single_attempt_cap_active():
                        reduced = intel._step_down_vision_frames(content)
                        if reduced is not None and _consume_vision_call():
                            tried_frame_stepdown = True
                            content = reduced
                            _telem['retries'] += 1
                            intel.logger.warning('SIWC vision transient error (%s); retrying once with reduced frames', error.code)
                            checkpoint()
                            body = build_body(model)
                            continue
                    if not tried_transient_retry and not single_attempt_cap_active() and _consume_vision_call():
                        tried_transient_retry = True
                        _telem['retries'] += 1
                        intel.logger.warning('SIWC vision transient error (%s); retrying once after backoff', error.code)
                        checkpoint()
                        intel.time.sleep(1.0)
                        continue
                    raise failure(error.code, error.message, error.status) from None
                except TimeoutError:
                    from backend.core.job_budget import JobDurationExceeded, budget_expired
                    if budget_expired():
                        raise JobDurationExceeded() from None
                    if not timeout_fail_fast_active() and not single_attempt_cap_active():
                        if allow_frame_stepdown and not tried_frame_stepdown:
                            reduced = intel._step_down_vision_frames(content)
                            if reduced is not None and _consume_vision_call():
                                tried_frame_stepdown = True
                                content = reduced
                                _telem['retries'] += 1
                                intel.logger.warning('Vision call timed out; retrying once with reduced frame count')
                                body = build_body(model)
                                continue
                        alt_preset = _next_preset_vision_candidate()
                        if alt_preset:
                            _telem['retries'] += 1
                            model = alt_preset
                            body = build_body(model)
                            continue
                    raise failure('timeout', '视觉模型响应超时，请稍后重试；原素材已保留。', upstream_error_type='timeout') from None
                except intel.urllib.error.HTTPError as error:
                    status = error.code
                    if status == 429:
                        note_vision_rate_limit()
                    if read_detail['text'] is not None:
                        detail = read_detail['text']
                    else:
                        detail = intel._http_error_detail(error)
                    error.close()
                    from backend.core.llm_retry import studio_code_for
                    from backend.core.upstream_errors import UpstreamErrorType, classify_upstream_error
                    info = classify_upstream_error(status, detail)
                    # Official Gemini: if a 3.x/4.x model rejects thinkingLevel/thinkingBudget with HTTP 400, strip and retry once.
                    if (
                        native
                        and status == 400
                        and not tried_strip_gemini_thinking
                        and ('thinking_level' in body or 'thinking_budget' in body)
                        and any(tok in (detail or '').lower() for tok in ('thinking', 'thinkingconfig', 'thinkinglevel', 'thinkingbudget'))
                        and _consume_vision_call()
                    ):
                        tried_strip_gemini_thinking = True
                        _telem['retries'] += 1
                        body = build_body(model)
                        continue
                    # Official Gemini retired preset / 2.5->3.x 404 or clip-job 429(rate-limit)/503 fallback.
                    if native and (
                        status in (404, 503)
                        or (status == 429 and info.error_type is not UpstreamErrorType.INSUFFICIENT_QUOTA)
                    ):
                        from backend.core.job_budget import clip_job_active
                        fresh_candidates = [
                            c for c in gemini_fallback_candidates(
                                model,
                                status,
                                active_clip_job=bool(clip_job_active() or config.get('quick_screening')),
                            )
                            if c not in tried_gemini_models and c not in pending_gemini_models
                        ]
                        if fresh_candidates:
                            pending_gemini_models.extend(fresh_candidates)
                        next_gemini = next((c for c in pending_gemini_models if c not in tried_gemini_models), None)
                        if next_gemini and not single_attempt_cap_active() and _consume_vision_call():
                            pending_gemini_models.remove(next_gemini)
                            model = next_gemini
                            tried_gemini_models.add(model)
                            _telem['retries'] += 1
                            body = build_body(model)
                            continue
                    # Bounded single transient retry on 502/503/504 during an active clip job.
                    if status in (502, 503, 504) and not tried_transient_retry and not single_attempt_cap_active():
                        from backend.core.job_budget import JobDurationExceeded, budget_expired, clip_job_active
                        if clip_job_active() and not budget_expired() and _consume_vision_call():
                            tried_transient_retry = True
                            _telem['retries'] += 1
                            intel.logger.warning('Vision call hit transient HTTP %s; retrying once', status)
                            checkpoint()
                            intel.time.sleep(1.0)
                            checkpoint()
                            if budget_expired():
                                raise JobDurationExceeded() from None
                            continue
                    # The saved id is gone, or rejected image input on a preset model.
                    # Ask the account's live /models list first (source of truth), then fall back to preset candidates.
                    vision_400_unsupported = (status == 400 and intel._rejects_vision_400(detail))
                    if (
                        allow_substitute
                        and not tried_substitute
                        and (info.error_type is UpstreamErrorType.MODEL_NOT_FOUND or vision_400_unsupported)
                    ):
                        tried_substitute = True
                        alt = resolve_available_model(
                            base_url=base, api_key=key, provider=provider,
                            failed_model=model, exclude=(saved_model, model), **auth_options,
                        )
                        if alt and alt != model and _consume_vision_call():
                            switched_for_missing_or_unsupported = True
                            tried_preset_models.add(alt.strip().lower())
                            _telem['retries'] += 1
                            model = alt
                            body = build_body(model)
                            continue
                    # On HTTP 400 (non-vision-rejection), try frame stepdown first if multi-frame.
                    if (
                        status == 400
                        and not vision_400_unsupported
                        and info.error_type not in {
                            UpstreamErrorType.INVALID_KEY,
                            UpstreamErrorType.INSUFFICIENT_QUOTA,
                            UpstreamErrorType.PERMISSION_DENIED,
                            UpstreamErrorType.BAD_ENDPOINT,
                        }
                        and allow_frame_stepdown
                        and not tried_frame_stepdown
                        and not single_attempt_cap_active()
                    ):
                        reduced = intel._step_down_vision_frames(content)
                        if reduced is not None and _consume_vision_call():
                            tried_frame_stepdown = True
                            content = reduced
                            _telem['retries'] += 1
                            intel.logger.warning('Vision call hit HTTP 400; retrying once with reduced frame count')
                            body = build_body(model)
                            continue
                    # Same-provider preset failover on non-auth/non-quota 400, 408, 429, 502/503/504/524
                    # (MODEL_NOT_FOUND is handled by live /models substitution above, never blind preset guesses;
                    # context-length and content-moderation 400s stay on the current model).
                    from backend.core.llm_degrade import _is_non_degradable_400
                    non_auth_quota_failover = (
                        info.error_type not in {
                            UpstreamErrorType.INVALID_KEY,
                            UpstreamErrorType.INSUFFICIENT_QUOTA,
                            UpstreamErrorType.PERMISSION_DENIED,
                            UpstreamErrorType.BAD_ENDPOINT,
                            UpstreamErrorType.MODEL_NOT_FOUND,
                        }
                        and (
                            status in (408, 429, 502, 503, 504, 524)
                            or (status == 400 and not _is_non_degradable_400(detail, error))
                        )
                    )
                    if non_auth_quota_failover:
                        alt_preset = _next_preset_vision_candidate()
                        if alt_preset:
                            if vision_400_unsupported:
                                switched_for_missing_or_unsupported = True
                            _telem['retries'] += 1
                            model = alt_preset
                            body = build_body(model)
                            continue
                    if vision_400_unsupported:
                        raise failure(
                            'vision_unsupported',
                            '当前模型不支持图片输入，已自动退回字幕分析或请改用支持视觉的模型。',
                            status,
                            upstream_error_type=info.error_type.value,
                        ) from None
                    if status == 429:
                        message = '视觉模型请求过于频繁，请稍后手动重试；不会自动重复请求'
                    else:
                        message = info.hint_key or f'视觉模型请求失败（HTTP {status}），请检查视觉模型设置后重试'
                    raise failure(
                        studio_code_for(info.error_type, status),
                        message,
                        status,
                        upstream_error_type=info.error_type.value,
                    ) from None
                except StreamError as error:
                    from backend.core.llm_retry import studio_code_for
                    from backend.core.upstream_errors import UpstreamErrorType, classify_upstream_error
                    status = error.status_code
                    if status == 429:
                        note_vision_rate_limit()
                    detail = error.body if isinstance(error.body, (str, dict)) else str(error)
                    info = classify_upstream_error(status, detail)
                    from backend.core.llm_degrade import _is_non_degradable_400
                    if info.error_type not in {
                        UpstreamErrorType.INVALID_KEY,
                        UpstreamErrorType.INSUFFICIENT_QUOTA,
                        UpstreamErrorType.PERMISSION_DENIED,
                        UpstreamErrorType.BAD_ENDPOINT,
                    } and (
                        status in (408, 429, 502, 503, 504, 524)
                        or (status == 400 and not _is_non_degradable_400(detail, error))
                    ):
                        alt_preset = _next_preset_vision_candidate()
                        if alt_preset:
                            _telem['retries'] += 1
                            model = alt_preset
                            body = build_body(model)
                            continue
                    message = info.hint_key or '视觉模型请求失败，请检查视觉模型设置后重试'
                    raise failure(
                        studio_code_for(info.error_type, status),
                        message,
                        status,
                        upstream_error_type=info.error_type.value,
                    ) from None
                except intel.urllib.error.URLError as error:
                    if isinstance(error.reason, TimeoutError):
                        from backend.core.job_budget import JobDurationExceeded, budget_expired
                        if budget_expired():
                            raise JobDurationExceeded() from None
                        if not timeout_fail_fast_active() and not single_attempt_cap_active():
                            if allow_frame_stepdown and not tried_frame_stepdown:
                                reduced = intel._step_down_vision_frames(content)
                                if reduced is not None and _consume_vision_call():
                                    tried_frame_stepdown = True
                                    content = reduced
                                    _telem['retries'] += 1
                                    intel.logger.warning('Vision connection timed out; retrying once with reduced frame count')
                                    body = build_body(model)
                                    continue
                            alt_preset = _next_preset_vision_candidate()
                            if alt_preset:
                                _telem['retries'] += 1
                                model = alt_preset
                                body = build_body(model)
                                continue
                        raise failure('timeout', '视觉模型连接超时，请检查网络后重试；原素材已保留', upstream_error_type='timeout') from None
                    if (
                        isinstance(error.reason, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, EOFError, HTTPException))
                        and not tried_transient_retry
                        and not single_attempt_cap_active()
                    ):
                        from backend.core.job_budget import JobDurationExceeded, budget_expired, clip_job_active
                        if clip_job_active() and not budget_expired() and _consume_vision_call():
                            tried_transient_retry = True
                            _telem['retries'] += 1
                            intel.logger.warning('Vision URLError connection reset (%s); retrying once', type(error.reason).__name__)
                            checkpoint()
                            intel.time.sleep(1.0)
                            checkpoint()
                            if budget_expired():
                                raise JobDurationExceeded() from None
                            continue
                    raise failure('connection', '无法连接视觉模型，请检查接口地址与网络后重试', upstream_error_type='connection') from None
                except (OSError, EOFError, HTTPException):
                    if not tried_transient_retry and not single_attempt_cap_active():
                        from backend.core.job_budget import JobDurationExceeded, budget_expired, clip_job_active
                        if clip_job_active() and not budget_expired() and _consume_vision_call():
                            tried_transient_retry = True
                            _telem['retries'] += 1
                            intel.logger.warning('Vision connection dropped transiently; retrying once')
                            checkpoint()
                            intel.time.sleep(1.0)
                            checkpoint()
                            if budget_expired():
                                raise JobDurationExceeded() from None
                            continue
                    raise failure('connection', '视觉模型连接中断，请稍后重试；原素材已保留', upstream_error_type='connection') from None
                except (ValueError, UnicodeError):
                    alt_preset = _next_preset_vision_candidate()
                    if alt_preset:
                        _telem['retries'] += 1
                        model = alt_preset
                        body = build_body(model)
                        continue
                    raise failure('invalid_response', '视觉模型返回了无法解析的响应，请检查接口兼容性后重试', upstream_error_type='invalid_response') from None
                _telem['result'] = result
                from backend.core import llm_usage
                llm_usage.record(model, result.get('usage') if isinstance(result, dict) else None, kind='vision',
                                 prompt_chars=sum(len(part.get('text', '')) for part in content if isinstance(part, dict)),
                                 completion_chars=len(str(((result.get('choices') or [{}])[0].get('message') or {}).get('content') or '')) if isinstance(result, dict) else 0,
                                 images=sum(1 for part in content if isinstance(part, dict) and part.get('type') == 'image_url'))
                try:
                    choice = result['choices'][0]
                    if choice.get('finish_reason') == 'length':
                        if known_text_only(model):
                            from backend.services.provider_validation import VISION_BLOCK_MESSAGE
                            raise UserFacingError(VISION_BLOCK_MESSAGE)
                        raise failure('output_truncated', '视觉模型输出被截断，本次未生成完整结果；请尝试较短素材或其他视觉模型', upstream_error_type='output_truncated')
                    if choice.get('finish_reason') == 'content_filter' or choice.get('message', {}).get('refusal'):
                        raise failure('refused', '视觉模型未处理这段素材，请检查素材或更换模型', upstream_error_type='content_filter')
                    value = intel.decode_json(choice['message']['content'])
                    # Some compatible models return the requested events as a bare array.
                    # Only scan/refinement declare that meaning; other stages remain strict.
                    if allow_event_list and isinstance(value, list) and all(isinstance(item, dict) for item in value):
                        value = {'events': value}
                    if not isinstance(value, dict):
                        raise ValueError('Expected a JSON object')
                    if model != saved_model and switched_for_missing_or_unsupported:
                        remember_model(provider, base, key, saved_model, model, purpose='vision', **auth_options)
                    if model != initial_model:
                        from backend.core.job_budget import set_job_preferred_model
                        set_job_preferred_model('vision', provider, model)
                    _telem['parsed'] = value
                    from backend.core.llm_concurrency import note_success

                    note_success(
                        str(provider or ''),
                        model,
                        base,
                        credential=credential,
                    )
                    return value
                except (intel.VisionRequestError, UserFacingError):
                    raise
                except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                    alt_preset = _next_preset_vision_candidate()
                    if alt_preset:
                        _telem['retries'] += 1
                        model = alt_preset
                        body = build_body(model)
                        continue
                    raise failure('invalid_response', '视觉模型未返回完整的结构化结果，请检查模型兼容性后重试', upstream_error_type='invalid_response') from None
    except Exception as error:
        remember_chunk_error(error)
        _telem['error'] = error
        raise
    finally:
        from backend.core import llm_usage
        from backend.core.llm_telemetry import emit_vision_request
        err = _telem['error']
        elapsed = getattr(err, 'elapsed_seconds', None)
        if elapsed is None:
            try:
                elapsed = intel.time.monotonic() - started
            except StopIteration:
                elapsed = 0.0
        elapsed = round(float(elapsed), 2)
        images_count = sum(1 for part in content if isinstance(part, dict) and part.get('type') == 'image_url')
        stage_name = llm_usage.current_stage()
        res_obj = _telem['result'] if isinstance(_telem['result'], dict) else {}
        usage_obj = res_obj.get('usage') if isinstance(res_obj.get('usage'), dict) else {}
        comp_chars = len(str(((res_obj.get('choices') or [{}])[0].get('message') or {}).get('content') or '')) if res_obj else 0
        if err is None:
            intel.logger.info(
                "Vision call completed: stage=%s model=%s images=%d prompt_tokens=%s completion_tokens=%s completion_chars=%d elapsed_s=%.2f",
                stage_name, model, images_count,
                usage_obj.get('prompt_tokens', usage_obj.get('input_tokens')),
                usage_obj.get('completion_tokens', usage_obj.get('output_tokens')),
                comp_chars, elapsed,
            )
        else:
            intel.logger.warning(
                "Vision call failed: stage=%s model=%s images=%d error_type=%s error_code=%s http_status=%s completion_tokens=%s completion_chars=%d elapsed_s=%.2f",
                stage_name, model, images_count, type(err).__name__,
                getattr(err, 'code', ''), getattr(err, 'http_status', None),
                usage_obj.get('completion_tokens', usage_obj.get('output_tokens')),
                comp_chars, elapsed,
            )
        before_emit = intel._vision_before_emit_hook.get()
        if callable(before_emit):
            try:
                before_emit(_telem['parsed'], _telem['error'])
            except Exception:  # noqa: BLE001 - degrade hooks must never drop request telemetry
                intel.logger.warning("Vision before-emit hook failed", exc_info=True)
        sent = config if model == config.get('model') else {**config, 'model': model}
        emit_vision_request(config=sent, started=started, error=_telem['error'], result=_telem['result'], retries=_telem['retries'], identity=identity)

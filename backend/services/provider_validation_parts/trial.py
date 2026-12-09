"""F2 trial run: real step1 outline prompt + sample SRT, 3x structured JSON stability checks."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from backend.core.llm_providers import is_local_url
from backend.core.upstream_errors import UpstreamErrorType, classify_upstream_error
from backend.services.provider_validation_parts.probe import (
    _chat_headers,
    _completion_text,
    _has_reasoning_output,
    _non_stream_completion,
    _rejects_probe_thinking_400,
    _response_format_400,
)

TRIAL_ATTEMPTS = 3
TRIAL_GAP_SEC = 1.0
TRIAL_TIMEOUT = 90.0
TRIAL_MAX_TOKENS = 2048
TRIAL_REASONING_MAX_TOKENS = 4096
# ~30 min CN speech transcript size used for the estimate line.
TRIAL_ESTIMATE_30MIN_CHARS = 10_000
_TRIAL_JSON_SUFFIX = (
    "\n\n【试跑输出约束】请只输出一个 JSON 对象，不要 Markdown 代码块，不要解释。"
    "格式：{\"topics\":[{\"title\":\"话题名\",\"subtopics\":[\"子话题1\",\"子话题2\"]}]}。"
)

_PROMPTS_DIR = Path(__file__).resolve().parents[2] / 'prompts'
_OUTLINE_PROMPT_PATH = Path(__file__).resolve().parents[2] / 'prompt' / '大纲.txt'


def _pv():
    from backend.services import provider_validation

    return provider_validation


def _load_trial_sample(*, language: str = 'zh') -> str:
    name = 'trial_sample_zh.srt' if language != 'en' else 'trial_sample_en.srt'
    path = _PROMPTS_DIR / name
    if not path.is_file():
        # Fallback: tiny inline stub so tests without fixtures still exercise the path.
        return "1\n00:00:00,000 --> 00:00:03,000\n试跑样例字幕。\n"
    return path.read_text(encoding='utf-8')


def _load_outline_prompt() -> str:
    if _OUTLINE_PROMPT_PATH.is_file():
        return _OUTLINE_PROMPT_PATH.read_text(encoding='utf-8')
    return (
        "你是视频大纲分析师。根据输入字幕提取话题大纲。"
        "输入为 JSON：{\"text\": \"...\"}。"
    )


def _srt_plain_text(srt: str) -> str:
    """Strip indices and timestamps; keep dialogue lines for the outline input."""
    lines: list[str] = []
    for raw in srt.splitlines():
        line = raw.strip()
        if not line or line.isdigit():
            continue
        if '-->' in line:
            continue
        lines.append(line)
    return '\n'.join(lines)


def _parse_trial_json(text: str) -> bool:
    """True when the body is parseable JSON with at least one topic title."""
    from backend.services.studio.intelligence import decode_json

    raw = (text or '').strip()
    if not raw:
        return False
    try:
        data = decode_json(raw)
    except Exception:  # noqa: BLE001
        return False
    if isinstance(data, list):
        return any(isinstance(item, dict) and isinstance(item.get('title'), str) and item['title'].strip() for item in data)
    if isinstance(data, dict):
        topics = data.get('topics') or data.get('outline') or data.get('outlines')
        if isinstance(topics, list):
            return any(isinstance(item, dict) and isinstance(item.get('title'), str) and item['title'].strip() for item in topics)
        if isinstance(data.get('title'), str) and data['title'].strip():
            return True
    return False


def _is_context_error(status: int | None, body: str) -> bool:
    blob = (body or '').lower()
    if 'context_length' in blob or 'maximum context' in blob or 'context window' in blob:
        return True
    if 'too many tokens' in blob or 'token limit' in blob:
        return True
    return False


def _trial_estimate(avg_ms: int) -> tuple[int, float]:
    """N chunks for ~30 min material; M minutes = avg_ms × N / concurrency / 60000."""
    import math

    try:
        from backend.pipeline.settings import effective_chunk_size

        chunk = max(1000, int(effective_chunk_size()))
    except Exception:  # noqa: BLE001
        chunk = 5000
    try:
        from backend.pipeline.concurrency import workers

        concurrency = max(1, int(workers()))
    except Exception:  # noqa: BLE001
        concurrency = 4
    n = max(1, math.ceil(TRIAL_ESTIMATE_30MIN_CHARS / chunk))
    minutes = round((avg_ms * n / concurrency) / 60_000, 1)
    return n, minutes


def _trial_once(
    base: str,
    api_key: str,
    model: str,
    full_input: str,
    provider: str = 'compatible',
    *,
    options=None,
    connection_id: str = 'chatgpt_subscription',
) -> dict:
    """One chat completion for the trial. Returns timing + classification flags."""
    import time

    if provider == 'chatgpt_subscription':
        from backend.core.openai_responses_transport import ResponsesTransportError, call_responses_stream
        from backend.services import chatgpt_siwc

        started = time.monotonic()
        try:
            res = call_responses_stream(
                api_base=base,
                model=model,
                input_messages=[{'role': 'user', 'content': full_input}],
                token_provider=lambda force: chatgpt_siwc.ensure_access_token(connection_id, force_refresh=force),
                timeout=TRIAL_TIMEOUT,
            )
            ms = int((time.monotonic() - started) * 1000)
            json_ok = _parse_trial_json(res.content)
            return {
                'ms': ms,
                'ok_http': True,
                'context_error': False,
                'rate_limited': False,
                'json_ok': json_ok,
                'status': 200,
                'failure_reason': '' if json_ok else 'invalid_json',
            }
        except (chatgpt_siwc.SIWCError, ResponsesTransportError) as exc:
            ms = int((time.monotonic() - started) * 1000)
            return {
                'ms': ms,
                'ok_http': False,
                'context_error': False,
                'rate_limited': exc.code == 'subscription_quota' or exc.http_status == 429,
                'json_ok': False,
                'status': exc.http_status,
                'failure_reason': 'timeout' if exc.code == 'timeout' else ('http_error' if exc.http_status else 'connection'),
            }
    import httpx

    from backend.core import gemini_transport
    from backend.core.custom_request_options import apply_chat_options
    from backend.core.llm_providers import (
        _ollama_thinking_chat_kwargs,
        asks_for_max_completion_tokens,
        guarded_chat_kwargs,
        http_chat_body,
        to_max_completion_tokens,
        token_param_kwargs,
    )
    from backend.core.provider_model_fetch import _should_retry_direct_without_proxy

    payload = http_chat_body(
        token_param_kwargs(
            model,
            base,
            _ollama_thinking_chat_kwargs(
                base,
                guarded_chat_kwargs(
                    base,
                    apply_chat_options(
                        {
                            'model': model,
                            'messages': [{'role': 'user', 'content': full_input}],
                            'max_tokens': TRIAL_MAX_TOKENS,
                        },
                        options or {},
                    ),
                ),
            ),
        )
    )
    payload['stream'] = False
    # Prefer JSON object mode when the gateway understands it; ignore 400 and retry once without.
    payload['response_format'] = {'type': 'json_object'}
    url = base.rstrip('/') + '/chat/completions'
    headers = _chat_headers(api_key, options)
    native = gemini_transport.is_official_gemini(provider, base)
    if native:
        from backend.core.llm_providers import gemini_low_thinking_kwargs

        for k, v in gemini_low_thinking_kwargs(model).items():
            payload.setdefault(k, v)
        url, headers, payload = gemini_transport.request(base, api_key, payload)
    started = time.monotonic()
    use_env_proxy = not is_local_url(base)

    def _run_trial_http(trust_env: bool):
        nonlocal payload
        with httpx.Client(timeout=TRIAL_TIMEOUT, trust_env=trust_env) as client:
            resp = client.post(url, json=payload, headers=headers)
            if (
                native
                and resp.status_code == 400
                and isinstance(payload.get('generationConfig'), dict)
                and 'thinkingConfig' in payload['generationConfig']
                and _rejects_probe_thinking_400(resp.text or '')
            ):
                gen_cfg = {k: v for k, v in payload['generationConfig'].items() if k != 'thinkingConfig'}
                stripped_native = (
                    {**payload, 'generationConfig': gen_cfg}
                    if gen_cfg
                    else {k: v for k, v in payload.items() if k != 'generationConfig'}
                )
                payload = stripped_native
                resp = client.post(url, json=stripped_native, headers=headers)
            if resp.status_code == 400 and 'max_tokens' in payload and asks_for_max_completion_tokens(resp.text or ''):
                payload = to_max_completion_tokens(payload)
                resp = client.post(url, json=payload, headers=headers)
            if resp.status_code == 400 and 'response_format' in payload and _response_format_400(resp.text or ''):
                payload.pop('response_format', None)
                resp = client.post(url, json=payload, headers=headers)
            # Older local servers (Ollama / LM Studio) or strict relays may reject thinking flags with HTTP 400 (D#695).
            thinking_keys = ('think', 'enable_thinking', 'thinking', 'reasoning_effort')
            if (
                resp.status_code == 400
                and any(key in payload for key in thinking_keys)
                and (_rejects_probe_thinking_400(resp.text or '') or is_local_url(base))
            ):
                stripped = {k: v for k, v in payload.items() if k not in thinking_keys}
                retry_resp = client.post(url, json=stripped, headers=headers)
                if retry_resp.status_code < 400:
                    payload = stripped
                    if is_local_url(base):
                        from backend.core.llm_providers import record_thinking_param_rejection

                        record_thinking_param_rejection(base, model)
                    resp = retry_resp
                elif _rejects_probe_thinking_400(resp.text or ''):
                    payload = stripped
                    resp = retry_resp
            if resp.status_code == 400 and 'response_format' in payload and is_local_url(base):
                payload.pop('response_format', None)
                resp = client.post(url, json=payload, headers=headers)
            # Thinking/reasoning models (e.g. Qwen 3.5, Gemma 4, Kimi K3) can spend TRIAL_MAX_TOKENS
            # inside reasoning_content before emitting JSON; retry once with a larger token cap.
            if resp.status_code == 200 and not native:
                try:
                    first_parsed = resp.json()
                except Exception:  # noqa: BLE001
                    first_parsed = None
                if (
                    first_parsed is not None
                    and not _non_stream_completion(first_parsed)
                    and _has_reasoning_output(first_parsed)
                ):
                    token_key = 'max_completion_tokens' if 'max_completion_tokens' in payload else 'max_tokens'
                    if int(payload.get(token_key) or 0) < TRIAL_REASONING_MAX_TOKENS:
                        retry_payload = dict(payload)
                        retry_payload[token_key] = TRIAL_REASONING_MAX_TOKENS
                        resp = client.post(url, json=retry_payload, headers=headers)
            return resp

    try:
        try:
            response = _run_trial_http(use_env_proxy)
        except httpx.RequestError as first_exc:
            if _should_retry_direct_without_proxy(first_exc, use_env_proxy):
                try:
                    response = _run_trial_http(False)
                except httpx.RequestError:
                    raise first_exc
            else:
                raise
    except httpx.TimeoutException:
        return {
            'ms': int((time.monotonic() - started) * 1000),
            'ok_http': False,
            'rate_limited': False,
            'context_error': False,
            'json_ok': False,
            'status': None,
            'failure_reason': 'timeout',
        }
    except httpx.RequestError:
        return {
            'ms': int((time.monotonic() - started) * 1000),
            'ok_http': False,
            'rate_limited': False,
            'context_error': False,
            'json_ok': False,
            'status': None,
            'failure_reason': 'connection',
        }
    ms = int((time.monotonic() - started) * 1000)
    status = response.status_code
    text = response.text or ''
    rate_limited = status == 429
    context_error = _is_context_error(status, text[:4000])
    if status >= 400:
        if native:
            info = classify_upstream_error(status, text)
            rate_limited = info.error_type == UpstreamErrorType.RATE_LIMITED
        reason = 'context_length' if context_error else ('' if rate_limited else 'http_error')
        return {
            'ms': ms,
            'ok_http': False,
            'rate_limited': rate_limited,
            'context_error': context_error,
            'json_ok': False,
            'status': status,
            'failure_reason': reason,
        }
    content = ''
    try:
        parsed = response.json()
        if native:
            parsed = gemini_transport.completion(parsed)
        choices = parsed.get('choices') if isinstance(parsed, dict) else None
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            content = _completion_text(choices[0].get('message'))
    except Exception:  # noqa: BLE001
        content = '' if native else text
    json_ok = _parse_trial_json(content)
    return {
        'ms': ms,
        'ok_http': True,
        'rate_limited': rate_limited,
        'context_error': context_error,
        'json_ok': json_ok,
        'status': status,
        'failure_reason': '' if json_ok else 'invalid_json',
    }


def trial_run(
    base: str,
    api_key: str,
    model: str,
    *,
    language: str = 'zh',
    sleep=None,
    provider: str = 'compatible',
    options=None,
    connection_id: str = 'chatgpt_subscription',
) -> dict:
    """Send the sample SRT through the real outline prompt three times (1s apart).

    Returns a dict of trial_* fields suitable for merging onto ``ValidationResult``.
    Does not raise on upstream failure — callers map flags into the API payload.
    """
    import json as _json
    import time

    pv = _pv()
    sleeper = sleep or time.sleep
    srt = _load_trial_sample(language=language)
    plain = _srt_plain_text(srt)
    prompt = _load_outline_prompt() + _TRIAL_JSON_SUFFIX
    # Match LLMProvider._build_full_input compact JSON shape used by step1.
    full_input = f"{prompt}\n\n输入内容：\n{_json.dumps({'text': plain}, ensure_ascii=False)}"
    attempts: list[dict] = []
    for index in range(TRIAL_ATTEMPTS):
        attempts.append(
            _trial_once(
                base,
                api_key,
                model,
                full_input,
                provider=provider,
                connection_id=connection_id,
                **({'options': options} if options else {}),
            )
        )
        if index + 1 < TRIAL_ATTEMPTS:
            sleeper(pv.TRIAL_GAP_SEC)
    latencies = [a['ms'] for a in attempts]
    avg_ms = int(round(sum(latencies) / max(1, len(latencies))))
    context_ok = all(not a['context_error'] and a['ok_http'] for a in attempts)
    rate_limited = any(a['rate_limited'] for a in attempts)
    json_ok = all(a['json_ok'] for a in attempts)
    n, minutes = _trial_estimate(avg_ms)
    # Rate limit is a warning (⚠), not a hard fail for trial_passed yellow badge —
    # spec: any ✗ shows yellow. Rate ⚠ counts as not fully passed.
    trial_passed = bool(context_ok and json_ok and not rate_limited)
    if context_ok and json_ok and rate_limited:
        trial_passed = False
    if not context_ok or not json_ok:
        trial_passed = False
    failure_reason = ''
    failure_status: Optional[int] = None
    if not trial_passed:
        reasons = [str(a.get('failure_reason') or '') for a in attempts]
        for candidate in ('context_length', 'timeout', 'connection', 'http_error', 'invalid_json'):
            if candidate in reasons:
                failure_reason = candidate
                break
        if failure_reason in ('http_error', 'context_length'):
            for a in attempts:
                st = a.get('status')
                if a.get('failure_reason') == failure_reason and isinstance(st, int) and 400 <= st <= 599:
                    failure_status = st
                    break
    return {
        'probe_kind': 'trial',
        'trial_context_ok': context_ok,
        'trial_rate_limited': rate_limited,
        'trial_json_ok': json_ok,
        'trial_avg_ms': avg_ms,
        'trial_estimate_requests': n,
        'trial_estimate_minutes': minutes,
        'trial_passed': trial_passed,
        'trial_failure_reason': failure_reason,
        'trial_failure_status': failure_status,
        'attempts': attempts,
    }

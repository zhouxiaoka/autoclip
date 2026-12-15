"""Google Gemini native transport provider and bounded model fallback chain."""
import json
from typing import Any, List

from backend.core import gemini_transport
from backend.core.failure_attribution import ProviderTransportError
from backend.core.failure_logging import failure_logger
from backend.core.llm_providers_parts.base import (
    LLMProvider,
    LLMResponse,
    ModelInfo,
    ProviderType,
    _catalog_model_infos,
)
from backend.core.llm_providers_parts.http_and_guards import (
    LLM_CONNECT_TIMEOUT_SEC,
    LLM_READ_TIMEOUT_SEC,
)
from backend.core.llm_retry import retry_after_from_error
from backend.core.llm_telemetry import (
    log_safe_exception,
    sanitize_exception_text,
    sanitize_model,
)
from backend.core.upstream_errors import http_error_parts

logger = failure_logger("backend.core.llm_providers")

_GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"


def _lp():
    from backend.core import llm_providers

    return llm_providers


def _attach_gemini_error_body(error: BaseException) -> None:
    """google-genai keeps the JSON on ``details`` / ``response``, not ``body``.

    ``http_error_parts`` reads those attributes. Copy a structured body onto the
    exception too, so a later wrapper that only forwards ``body`` still classifies
    PerMinute vs PerDay.
    """
    if getattr(error, "body", None) not in (None, "", b""):
        return
    details = getattr(error, "details", None)
    body = details if isinstance(details, (dict, list)) and details else None
    if body is None:
        _status, found = http_error_parts(error)
        if isinstance(found, (dict, list)) and found:
            body = found
    if body is None:
        return
    try:
        error.body = body  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - a slotted SDK error still classifies via details
        return


def gemini_low_thinking_kwargs(model: str) -> dict[str, Any]:
    """Low-latency thinkingConfig hints for official Gemini models (2.5 uses budget=0; 3.x/4.x use level=LOW)."""
    bare = (model or "").removeprefix("models/").strip().lower()
    if bare.startswith("gemini-2.5-flash"):
        return {"thinking_budget": 0}
    if bare.startswith(("gemini-3.", "gemini-3-", "gemini-4.", "gemini-4-")):
        return {"thinking_level": "LOW"}
    return {}


def _is_gemini_thinking_400(response: Any) -> bool:
    if getattr(response, "status_code", None) != 400:
        return False
    text = (getattr(response, "text", "") or "").lower()
    return any(tok in text for tok in ("thinking", "thinkingconfig", "thinkinglevel", "thinkingbudget"))


def gemini_fallback_candidates(
    model: str,
    status: int | None,
    *,
    active_clip_job: bool = False,
) -> tuple[str, ...]:
    """Bounded official-Gemini fallback hints sourced from ``provider_presets.json``.

    Used as the secondary hint when live ``/models`` is unavailable on 404, and for
    429/503 clip-job resilience across sibling Flash tiers.
    """
    from backend.core.model_recovery import preset_analysis_hints

    bare = (model or "").removeprefix("models/").strip().lower()
    if not bare.startswith("gemini-"):
        return ()
    all_hints = preset_analysis_hints("gemini", exclude=(bare,), limit=12)
    # Prefer active non-preview Flash tiers from catalog ahead of retired 2.5 tiers.
    active = [c for c in all_hints if not c.lower().startswith("gemini-2.5-") and "preview" not in c.lower()]
    pool = active or list(all_hints)
    lites = [c for c in pool if "lite" in c.lower()]
    regulars = [c for c in pool if "lite" not in c.lower()]
    # Primary -> Lite -> Secondary ordering (e.g. 3.8-flash -> 3.5-flash-lite -> 3.7-flash).
    primary_lite_secondary = regulars[:1] + lites[:1] + regulars[1:] + lites[1:]
    # Lite-first ordering for sibling 3.x 404 and 429/503 clip-job resilience.
    lite_first = lites + regulars
    if status == 404:
        if bare.startswith(("gemini-3.", "gemini-3-")):
            return tuple(lite_first[:2])
        return tuple(primary_lite_secondary[:3])
    if status == 429 and active_clip_job:
        return tuple(lite_first[:1])
    if status == 503 and active_clip_job:
        return tuple(lite_first[:2])
    return ()


class GeminiProvider(LLMProvider):
    """Google Gemini提供商"""

    def __init__(self, api_key: str, model_name: str = _GEMINI_DEFAULT_MODEL, **kwargs):
        super().__init__(api_key, model_name, **kwargs)
        self.base_url = kwargs.get("base_url") or "https://generativelanguage.googleapis.com/v1beta"

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        """调用Gemini API"""
        import requests

        lp = _lp()
        try:
            full_input = self._build_full_input(prompt, input_data)

            model = self.request_model()
            original_model = model
            is_official = gemini_transport.is_official_gemini("gemini", self.base_url)
            from backend.core.model_recovery import (
                model_substitution_permitted,
                remember_model,
                remembered_model,
                resolve_404_substitute,
            )

            provider_source = str((getattr(self, "kwargs", None) or {}).get("model_source") or "").strip().lower()
            allow_substitute = model_substitution_permitted(provider_source)
            if is_official and allow_substitute:
                cached = remembered_model("gemini", self.base_url, self.api_key, original_model, purpose="analysis")
                if cached:
                    model = cached
            from backend.core.job_budget import clip_job_active, clip_job_read_timeout
            from backend.core.llm_stream import budget_watch

            def _send(target_model: str, *, allow_thinking_hint: bool = True):
                payload = {
                    "model": target_model,
                    "messages": [{"role": "user", "content": full_input}],
                    "temperature": kwargs.get("temperature"),
                    "top_p": kwargs.get("top_p"),
                    "max_tokens": kwargs.get("max_tokens"),
                    "max_completion_tokens": kwargs.get("max_completion_tokens"),
                    "response_format": kwargs.get("response_format"),
                }
                added_thinking_hint = False
                if kwargs.get("thinking_budget") is not None:
                    payload["thinking_budget"] = kwargs["thinking_budget"]
                elif kwargs.get("thinking_level") is not None:
                    payload["thinking_level"] = kwargs["thinking_level"]
                elif allow_thinking_hint and clip_job_active():
                    hint = gemini_low_thinking_kwargs(target_model)
                    if hint:
                        payload.update(hint)
                        added_thinking_hint = True
                url, headers, body = gemini_transport.request(self.base_url, self.api_key, payload)
                timeout = clip_job_read_timeout(LLM_READ_TIMEOUT_SEC)
                req_timeout = (min(LLM_CONNECT_TIMEOUT_SEC, timeout), timeout)

                def _read_post(post_fn):
                    with post_fn(
                        url,
                        headers=headers,
                        json=body,
                        auth=gemini_transport.native_auth,
                        timeout=req_timeout,
                        stream=True,
                    ) as response:
                        with budget_watch(response):
                            response_body = response.content
                            response.raise_for_status()
                            return gemini_transport.completion(json.loads(response_body))

                try:
                    return _read_post(requests.post)
                except requests.HTTPError as http_exc:
                    if added_thinking_hint and _is_gemini_thinking_400(getattr(http_exc, "response", None)):
                        return _send(target_model, allow_thinking_hint=False)
                    raise
                except requests.exceptions.RequestException as first_exc:
                    if not lp._should_retry_direct_without_proxy(first_exc, self.base_url):
                        raise
                    logger.info("Gemini 系统代理连接失败，尝试直连重试一次 (%s)", sanitize_model(target_model))
                    with requests.Session() as direct_session:
                        direct_session.trust_env = False
                        try:
                            return _read_post(direct_session.post)
                        except requests.HTTPError as direct_http_exc:
                            if added_thinking_hint and _is_gemini_thinking_400(getattr(direct_http_exc, "response", None)):
                                return _send(target_model, allow_thinking_hint=False)
                            raise
                        except requests.exceptions.RequestException:
                            raise first_exc from None

            try:
                result = _send(model)
            except requests.HTTPError as err:
                status = getattr(getattr(err, "response", None), "status_code", None)
                is_official = gemini_transport.is_official_gemini("gemini", self.base_url)
                last_err: requests.HTTPError = err
                result = None
                tried: list[str] = [model]
                if original_model not in tried:
                    tried.append(original_model)
                # 1. On 404, query account's live /models FIRST (source of truth) before preset hints.
                if status == 404 and is_official and allow_substitute:
                    live_alt = resolve_404_substitute(
                        provider="gemini",
                        base_url=self.base_url,
                        api_key=self.api_key,
                        failed_model=model,
                        exclude=tuple(tried),
                        model_source=provider_source,
                        allow_preset_hint=False,
                    )
                    if live_alt and live_alt not in tried:
                        tried.append(live_alt)
                        logger.info(
                            "Gemini 模型 %s 返回 404，已从账号实时 /models 发现可用模型 %s 并自动重试",
                            sanitize_model(model),
                            sanitize_model(live_alt),
                        )
                        try:
                            result = _send(live_alt)
                            model = live_alt
                            if live_alt != original_model:
                                remember_model("gemini", self.base_url, self.api_key, original_model, live_alt, purpose="analysis")
                        except requests.HTTPError as live_err:
                            last_err = live_err
                            live_status = getattr(getattr(live_err, "response", None), "status_code", None)
                            if live_status not in (404, 503) and not (live_status == 429 and clip_job_active()):
                                raise
                # 2. Fall back to preset hints (offline /models on 404, or 429/503 clip-job resilience).
                if result is None:
                    fallbacks = (
                        gemini_fallback_candidates(model, status, active_clip_job=clip_job_active())
                        if is_official and (status != 404 or allow_substitute)
                        else ()
                    )
                    for candidate in fallbacks:
                        if candidate in tried:
                            continue
                        tried.append(candidate)
                        logger.info(
                            "Gemini 模型 %s 返回 HTTP %s，自动回退至 %s 重试",
                            sanitize_model(model),
                            status,
                            candidate,
                        )
                        try:
                            result = _send(candidate)
                            model = candidate
                            if status == 404 and is_official and candidate != original_model:
                                remember_model("gemini", self.base_url, self.api_key, original_model, candidate, purpose="analysis")
                            break
                        except requests.HTTPError as fb_err:
                            last_err = fb_err
                            fb_status = getattr(getattr(fb_err, "response", None), "status_code", None)
                            if fb_status not in (404, 503) and not (fb_status == 429 and clip_job_active()):
                                raise
                if result is None:
                    raise last_err
            choice = result["choices"][0]
            return LLMResponse(
                content=choice["message"]["content"],
                model=model,
                usage=result["usage"],
                finish_reason=choice["finish_reason"],
            )

        except Exception as e:
            from backend.core.job_budget import promote_if_budget_spent

            promote_if_budget_spent(e)
            _attach_gemini_error_body(e)
            if isinstance(e, (requests.Timeout, requests.ConnectionError, requests.HTTPError)):
                status, body = http_error_parts(e)
                transport = ProviderTransportError(
                    type(e).__name__,
                    http_status=status,
                    timed_out=isinstance(e, requests.Timeout),
                )
                transport.body = (
                    body
                    if status is not None
                    else ("timeout" if isinstance(e, requests.Timeout) else "connection error")
                )
                transport.retry_after = retry_after_from_error(e)
                e = transport
            logger.error(f"Gemini调用失败: {sanitize_exception_text(e)}")
            raise log_safe_exception(e) from None

    def test_connection(self) -> bool:
        """测试Gemini连接"""
        try:
            response = self.call("测试", max_tokens=10)
            if response and str(response.content or "").strip():
                return True
            return False
        except Exception as e:
            logger.error(f"Gemini连接测试失败: {sanitize_exception_text(e)}")
            return False

    def get_available_models(self) -> List[ModelInfo]:
        """获取Gemini可用模型（内置常用名单；设置页会再按账号实时拉取）"""
        return _catalog_model_infos(ProviderType.GEMINI)

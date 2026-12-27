"""OpenAI & OpenAI-compatible provider plus Ollama /api/tags precheck and 404 model fallback."""
import os
import re
import time
from typing import Any, List, Optional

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
    LLM_SDK_MAX_RETRIES,
    OPENAI_COMPATIBLE_PLACEHOLDER_KEY,
    OPENAI_OFFICIAL_BASE_URL,
    _budget_request_timeout,
    _ollama_thinking_chat_kwargs,
    _openai_timeout,
    _rejects_response_format_400,
    _rejects_thinking_param,
    _strip_thinking_extra_body,
    asks_for_max_completion_tokens,
    guarded_chat_kwargs,
    is_local_url,
    normalize_base_url,
    record_thinking_param_rejection,
    to_max_completion_tokens,
    uses_max_completion_tokens,
)
from backend.core.llm_telemetry import (
    hostname_of_base_url,
    log_safe_exception,
    sanitize_exception_text,
    sanitize_model,
)

logger = failure_logger("backend.core.llm_providers")

_OLLAMA_TAGS_TTL_SEC = 30.0
_OLLAMA_EMBED_MARKERS = ("embed", "bge-", "mxbai", "nomic-embed", "snowflake-arctic-embed")


def _lp():
    from backend.core import llm_providers

    return llm_providers


def _ollama_origin(base_url: Optional[str]) -> Optional[str]:
    if not base_url or not is_local_url(base_url):
        return None
    from urllib.parse import urlparse

    parsed = urlparse(str(base_url).strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    if parsed.port == 11434 or "ollama" in parsed.netloc.lower():
        return f"{parsed.scheme}://{parsed.netloc}"
    return None


def _ollama_installed_models(base_url: Optional[str]) -> tuple[str, ...]:
    """Fetch installed Ollama model names from /api/tags with a 30s TTL cache (fail-open)."""
    origin = _ollama_origin(base_url)
    if not origin:
        return ()
    lp = _lp()
    now = time.monotonic()
    cached = lp._OLLAMA_TAGS_CACHE.get(origin)
    if cached and (now - cached[0]) < _OLLAMA_TAGS_TTL_SEC:
        return cached[1]
    try:
        import requests

        resp = requests.get(f"{origin}/api/tags", timeout=2.0)
        if resp.status_code != 200:
            return ()
        payload = resp.json() or {}
        names = tuple(
            str(item.get("name") or "").strip()
            for item in (payload.get("models") or [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        )
        lp._OLLAMA_TAGS_CACHE[origin] = (now, names)
        return names
    except Exception:  # noqa: BLE001 - fail-open if Ollama /api/tags is unavailable
        return ()


def _match_ollama_installed_model(requested: str, installed: tuple[str, ...]) -> Optional[str]:
    """Return requested if installed, else best matching installed chat model (or None)."""
    req = (requested or "").strip()
    if not req or not installed:
        return None
    lower_map = {m.lower(): m for m in installed}
    if req.lower() in lower_map:
        return lower_map[req.lower()]
    if f"{req.lower()}:latest" in lower_map:
        return lower_map[f"{req.lower()}:latest"]
    req_base = req.lower().split(":", 1)[0]
    chat_models = [m for m in installed if not any(tok in m.lower() for tok in _OLLAMA_EMBED_MARKERS)]
    if not chat_models:
        return None
    for m in chat_models:
        if m.lower().split(":", 1)[0] == req_base:
            return m
    return chat_models[0]


def _fallback_model_for_404(base_url: Optional[str], current_model: str) -> Optional[str]:
    """Resolve one safe fallback model after a 404 model_not_found (Ollama tags or official OpenAI hint).

    For live ``/models`` discovery across OpenAI and OpenAI-compatible gateways, callers use
    ``backend.core.model_recovery.resolve_404_substitute``.
    """
    installed = _ollama_installed_models(base_url)
    if installed:
        matched = _match_ollama_installed_model(current_model, installed)
        if matched and matched.lower() != (current_model or "").strip().lower():
            return matched
    try:
        from urllib.parse import urlparse

        from backend.core.model_recovery import preset_analysis_hints

        host = (urlparse(str(base_url or "")).hostname or "").lower()
        if not base_url or host == "api.openai.com":
            hints = preset_analysis_hints("openai", exclude=(current_model,), limit=1)
            if hints:
                return hints[0]
    except Exception:  # noqa: BLE001
        return None
    return None


_MODEL_SPECIFIC_400_RE = re.compile(
    r"\bmodel\b(?:(?!\b(?:parameter|param|field|argument|option)\b).){0,80}"
    r"\b(?:not\s+found|does\s+not\s+exist|not\s+exist|is\s+not\s+found)\b"
)
_PARAM_MISSING_400_RE = re.compile(
    r"\b(?:parameter|param|field|argument|option)\b.{0,80}"
    r"\b(?:does\s+not\s+exist|not\s+found|is\s+not\s+found)\b"
)
_MODEL_SPECIFIC_PHRASES = (
    "model_not_found",
    "model not exist",
    "模型不存在",
    "no available channel",
    "没有可用渠道",
)


def _is_model_not_found_error(error: Exception) -> bool:
    status = getattr(error, "status_code", None)
    if status == 404:
        return True
    from backend.core.upstream_errors import (
        _coerce_body,
        _error_fields,
        _retired_deployment,
        http_error_parts,
    )

    parsed_status, body = http_error_parts(error)
    effective_status = status if status is not None else parsed_status
    if effective_status == 404:
        return True
    if effective_status not in {400, None}:
        return False

    payload, text = _coerce_body(body)
    code, kind, message = _error_fields(payload, text)
    blob = " ".join(part for part in (code, kind, message, text.lower()) if part)
    tokens = {code, kind, code.replace(".", ""), kind.replace(".", "")}
    if tokens & {"model_not_found", "model_not_available"}:
        return True
    if _retired_deployment(code, kind, blob):
        return True
    if effective_status == 400 and (
        _rejects_thinking_param(error)
        or asks_for_max_completion_tokens(error)
        or _rejects_response_format_400(error)
    ):
        return False
    if "not_found" in tokens and ("model" in blob or "模型" in blob) and not _PARAM_MISSING_400_RE.search(blob):
        return True
    if _PARAM_MISSING_400_RE.search(blob):
        return False
    if any(phrase in blob for phrase in _MODEL_SPECIFIC_PHRASES):
        return True
    return bool(_MODEL_SPECIFIC_400_RE.search(blob))


class OpenAIProvider(LLMProvider):
    """OpenAI 及一切 OpenAI 兼容接口（智谱、DeepSeek、OpenRouter、Ollama、vLLM、LM Studio 等）

    通过 `base_url` 指向兼容服务即可复用；为空时走 OpenAI 官方地址。
    """

    def __init__(self, api_key: str, model_name: str = "gpt-4o-mini", **kwargs):
        super().__init__(api_key, model_name, **kwargs)
        lp = _lp()
        self.base_url = normalize_base_url(kwargs.get("base_url") or os.getenv("OPENAI_BASE_URL"))
        self._configured_api_key = api_key
        self.is_custom_endpoint = bool(self.base_url) and self.base_url != OPENAI_OFFICIAL_BASE_URL
        if not api_key and (self.is_custom_endpoint or kwargs.get("http_headers")):
            api_key = OPENAI_COMPATIBLE_PLACEHOLDER_KEY
            self.api_key = api_key
        try:
            import openai

            client_kwargs = {
                "api_key": api_key,
                "max_retries": LLM_SDK_MAX_RETRIES,
                "timeout": _openai_timeout(LLM_READ_TIMEOUT_SEC, connect=LLM_CONNECT_TIMEOUT_SEC),
            }
            if self.base_url:
                client_kwargs["base_url"] = self.base_url
                http_client = lp.make_openai_http_client(self.base_url)
                if http_client is not None:
                    client_kwargs["http_client"] = http_client
            if kwargs.get("http_headers"):
                custom_headers = dict(kwargs["http_headers"])

                def apply_headers(request):
                    # Apply after the SDK builds its defaults; HTTPX replaces case-insensitively.
                    if not self._configured_api_key:
                        request.headers.pop("Authorization", None)  # no synthetic bearer for header-only auth
                    request.headers.update(custom_headers)

                # Custom authorization headers must not follow a redirect to another endpoint.
                client_kwargs["http_client"] = lp._openai_http_client(
                    trust_env=not is_local_url(self.base_url),
                    follow_redirects=False,
                    event_hooks={"request": [apply_headers]},
                )
            self._http_client = client_kwargs.get("http_client")
            self.client = openai.OpenAI(**client_kwargs)
        except ImportError:
            raise ImportError("请安装openai: pip install openai")

    def close(self) -> None:
        """Deterministically close the OpenAI SDK client and its underlying httpx.Client pool."""
        client = getattr(self, "client", None)
        if client is not None and callable(getattr(client, "close", None)):
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        http_client = getattr(self, "_http_client", None)
        if http_client is not None and callable(getattr(http_client, "close", None)):
            try:
                http_client.close()
            except Exception:  # noqa: BLE001
                pass

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        """调用OpenAI API"""
        lp = _lp()
        ephemeral_closables: List[Any] = []
        recovery_managed = bool(kwargs.pop("_recovery_managed", False))
        try:
            model = self.request_model()
            original_model = model
            from backend.core.model_recovery import (
                analysis_catalog,
                model_substitution_permitted,
                remember_model,
                remembered_model,
                resolve_404_substitute,
            )

            provider_kwargs = getattr(self, "kwargs", None) or {}
            provider_source = str(provider_kwargs.get("model_source") or "").strip().lower()
            allow_substitute = model_substitution_permitted(provider_source)
            extra_headers = provider_kwargs.get("http_headers")
            auth_options = {"extra_headers": extra_headers} if extra_headers else {}
            base_url = getattr(self, "base_url", None)
            is_custom = getattr(self, "is_custom_endpoint", bool(base_url) and base_url != OPENAI_OFFICIAL_BASE_URL)
            configured_key = getattr(self, "_configured_api_key", getattr(self, "api_key", "") or "")
            effective_base = base_url or OPENAI_OFFICIAL_BASE_URL
            recovery_catalog = analysis_catalog(
                identity={"provider": provider_kwargs.get("provider") or ("openai" if not is_custom else "")},
                base_url=effective_base,
            )
            installed_ollama = _ollama_installed_models(base_url)
            if installed_ollama:
                resolved_local = _match_ollama_installed_model(model, installed_ollama)
                if resolved_local and resolved_local.lower() != model.lower():
                    logger.info(
                        "本地 Ollama 未安装 %s，自动改用已安装模型 %s",
                        sanitize_model(model),
                        sanitize_model(resolved_local),
                    )
                    model = resolved_local
            elif allow_substitute and not is_local_url(base_url):
                cached = remembered_model(
                    recovery_catalog,
                    effective_base,
                    configured_key,
                    original_model,
                    purpose="analysis",
                    **auth_options,
                )
                if cached:
                    model = cached
            full_input = self._build_full_input(prompt, input_data)
            from backend.core.custom_request_options import apply_chat_options

            base_request = apply_chat_options(
                {
                    "model": model,
                    "messages": [{"role": "user", "content": full_input}],
                    **{key: value for key, value in kwargs.items() if key != "stream"},
                },
                getattr(self, "kwargs", {}),
            )

            def _build_chat_payload(target_model: str) -> dict[str, Any]:
                built = lp.token_param_kwargs(
                    target_model,
                    self.base_url,
                    _ollama_thinking_chat_kwargs(
                        self.base_url,
                        guarded_chat_kwargs(
                            self.base_url,
                            {**base_request, "model": target_model},
                        ),
                    ),
                )
                built["stream"] = True
                return built

            # A long think used to die on a silent socket. Stream when the host
            # can; a refusal or a single JSON body is assembled the same way.
            payload = _build_chat_payload(model)
            from backend.core.llm_degrade import single_attempt_cap_active
            from backend.core.llm_stream import collect_sdk, create_openai_chat
            from backend.core.llm_usage import current_stage

            request_timeout = _budget_request_timeout(LLM_READ_TIMEOUT_SEC)
            single_attempt = single_attempt_cap_active()
            client = self.client
            if single_attempt or (request_timeout is not None and current_stage() == "packaging"):
                # SDK retries reuse the original read timeout. A second POST can consume
                # the time reserved for captions or violate single_attempt_cap (e.g. AutoMotion).
                client = client.with_options(max_retries=0)
            effective_payload = payload
            stripped_thinking = False
            substituted_model: Optional[str] = None
            try:
                response = create_openai_chat(
                    client, payload, request_timeout, lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC)
                )
            except Exception as error:  # noqa: BLE001 - retry targeted HTTP 400 or stale-proxy connection once
                if single_attempt:
                    raise
                if lp._should_retry_direct_without_proxy(error, self.base_url) and not getattr(self, "kwargs", {}).get("http_headers"):
                    try:
                        import openai

                        direct_http = lp._openai_http_client(trust_env=False)
                        ephemeral_closables.append(direct_http)
                        direct_kwargs = {
                            "api_key": self.api_key,
                            "max_retries": 0,
                            "timeout": _openai_timeout(LLM_READ_TIMEOUT_SEC, connect=LLM_CONNECT_TIMEOUT_SEC),
                            "http_client": direct_http,
                        }
                        if self.base_url:
                            direct_kwargs["base_url"] = self.base_url
                        direct_client = openai.OpenAI(**direct_kwargs)
                        ephemeral_closables.append(direct_client)
                        logger.info("系统代理连接失败，尝试直连重试一次 (%s)", sanitize_model(model))
                        response = create_openai_chat(
                            direct_client,
                            payload,
                            _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                            lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                        )
                    except Exception:
                        raise error from None
                else:
                    retry_payload = None
                    if (
                        payload.get("max_tokens") is not None
                        and getattr(error, "status_code", None) == 400
                        and asks_for_max_completion_tokens(error)
                    ):
                        retry_payload = to_max_completion_tokens(payload)
                        logger.info("模型 %s 不支持 max_tokens，改用 max_completion_tokens 重试一次", sanitize_model(model))
                    elif (
                        getattr(error, "status_code", None) == 400
                        and "response_format" in payload
                        and _rejects_response_format_400(error)
                    ):
                        retry_payload = {k: v for k, v in payload.items() if k != "response_format"}
                        logger.info("接口拒绝 response_format 参数，移除后重试一次 (%s)", sanitize_model(model))
                    elif (
                        getattr(error, "status_code", None) == 400
                        and not _is_model_not_found_error(error)
                        and (
                            _strip_thinking_extra_body(payload) is not None
                            or _rejects_thinking_param(error)
                            or is_local_url(self.base_url)
                        )
                    ):
                        retry_payload = _strip_thinking_extra_body(payload)
                        if retry_payload is not None:
                            stripped_thinking = True
                            logger.info("接口拒绝关闭思考参数，移除 thinking/enable_thinking 后重试一次 (%s)", sanitize_model(model))
                        elif is_local_url(self.base_url) and payload.get("stream") is True:
                            retry_payload = {**payload, "stream": False}
                            logger.info("本地接口返回 400，改用非流式重试一次 (%s)", sanitize_model(model))
                        elif is_local_url(self.base_url) and "response_format" in payload:
                            retry_payload = {k: v for k, v in payload.items() if k != "response_format"}
                            logger.info("本地接口返回 400，移除 response_format 后重试一次 (%s)", sanitize_model(model))
                    elif _is_model_not_found_error(error) and allow_substitute and not recovery_managed:
                        fallback_model: Optional[str] = None
                        if is_local_url(self.base_url):
                            fallback_model = _fallback_model_for_404(self.base_url, model)
                        else:
                            fallback_model = resolve_404_substitute(
                                provider=recovery_catalog,
                                base_url=effective_base,
                                api_key=configured_key,
                                failed_model=model,
                                exclude=(original_model, model),
                                model_source=provider_source,
                                allow_preset_hint=(not is_custom),
                                **auth_options,
                            )
                        if fallback_model:
                            retry_payload = _build_chat_payload(fallback_model)
                            substituted_model = fallback_model
                            logger.warning(
                                "模型 %s 返回 model_not_found，自动回退模型 %s 重试一次",
                                sanitize_model(model),
                                sanitize_model(fallback_model),
                            )
                    if retry_payload is None:
                        raise
                    # The manager reserved the first SDK call, not this compatibility
                    # resend. Reserve its SDK retries too before issuing another request.
                    from backend.core.llm_degrade import consume_chunk_call

                    if not consume_chunk_call():
                        raise
                    effective_payload = retry_payload
                    try:
                        response = create_openai_chat(
                            client,
                            effective_payload,
                            _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                            lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                        )
                    except Exception as retry_err:
                        fallback_stripped = (
                            _strip_thinking_extra_body(effective_payload)
                            if (
                                substituted_model is not None
                                and not stripped_thinking
                                and getattr(retry_err, "status_code", None) == 400
                                and not _is_model_not_found_error(retry_err)
                            )
                            else None
                        )
                        if fallback_stripped is not None and consume_chunk_call():
                            stripped_thinking = True
                            effective_payload = fallback_stripped
                            logger.info(
                                "回退模型接口拒绝关闭思考参数，移除 thinking/enable_thinking 后重试一次 (%s)",
                                sanitize_model(substituted_model),
                            )
                            response = create_openai_chat(
                                client,
                                effective_payload,
                                _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                                lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                            )
                        elif (
                            stripped_thinking
                            and is_local_url(self.base_url)
                            and getattr(retry_err, "status_code", None) == 400
                            and effective_payload.get("stream") is True
                            and consume_chunk_call()
                        ):
                            logger.info("本地接口移除思考参数后仍返回 400，改用非流式重试一次 (%s)", sanitize_model(model))
                            effective_payload = {**effective_payload, "stream": False}
                            response = create_openai_chat(
                                client,
                                effective_payload,
                                _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                                lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                            )
                        else:
                            raise
                    if stripped_thinking:
                        record_thinking_param_rejection(self.base_url, substituted_model or model)
                    if substituted_model:
                        model = substituted_model
                        if not is_local_url(self.base_url) and substituted_model != original_model:
                            remember_model(
                                recovery_catalog,
                                effective_base,
                                configured_key,
                                original_model,
                                substituted_model,
                                purpose="analysis",
                                **auth_options,
                            )
            collected = collect_sdk(response)
            # Some OpenAI-compatible gateways (e.g. PoYo) accept stream=true with HTTP 200
            # but immediately close an empty SSE stream in <500ms. Retry once non-streaming
            # while keeping the corrected payload and job deadline watchdog intact.
            if (
                not single_attempt
                and effective_payload.get("stream") is True
                and not (collected.content or "").strip()
                and collected.finish_reason not in ("length", "content_filter")
            ):
                from backend.core.llm_degrade import consume_chunk_call
                from backend.core.llm_stream import buffered_completion

                if consume_chunk_call():
                    logger.info("流式响应返回空正文，改用非流式整包重试一次 (%s)", sanitize_model(model))
                    non_stream_payload = {**effective_payload, "stream": False}
                    use_buffered = hasattr(getattr(getattr(client, "chat", None), "completions", None), "with_streaming_response")
                    if use_buffered:
                        with buffered_completion():
                            retry_resp = create_openai_chat(
                                client,
                                non_stream_payload,
                                _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                                lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                            )
                    else:
                        retry_resp = create_openai_chat(
                            client,
                            non_stream_payload,
                            _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                            lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                        )
                    collected = collect_sdk(retry_resp)
            usage = collected.usage
            if usage:
                logger.info(
                    "LLM usage model=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s",
                    sanitize_model(model),
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens"),
                    usage.get("total_tokens"),
                )

            return LLMResponse(
                content=collected.content,
                usage=usage,
                model=model,
                finish_reason=collected.finish_reason,
            )

        except Exception as e:
            from backend.core.job_budget import promote_if_budget_spent

            promote_if_budget_spent(e)
            logger.error("OpenAI调用失败: %s", sanitize_exception_text(e))
            raise log_safe_exception(e) from None
        finally:
            for closable in reversed(ephemeral_closables):
                close_fn = getattr(closable, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:  # noqa: BLE001
                        pass

    def test_connection(self) -> bool:
        """测试OpenAI / 兼容接口连接"""
        try:
            # 官方 OpenAI 才校验 key 格式；兼容服务的 key 五花八门（甚至不需要）
            if not self.is_custom_endpoint:
                if not self.api_key or len(self.api_key.strip()) < 10:
                    logger.error("OpenAI API Key为空或过短")
                    return False
                if not self.api_key.startswith("sk-"):
                    logger.warning("OpenAI API Key格式可能不正确，期望以'sk-'开头")

            # 真实小请求：额度只剩一点时 max_tokens=1 也能通过。推理型号的输出上限也算推理 token。
            response = self.call("测试", max_tokens=256 if uses_max_completion_tokens(self.model_name, self.base_url) else 16)
            return bool(response and str(response.content or "").strip())
        except Exception as e:
            logger.error(
                "OpenAI连接测试失败 (base_url_host=%s): %s",
                hostname_of_base_url(self.base_url or OPENAI_OFFICIAL_BASE_URL),
                sanitize_exception_text(e),
            )
            return False

    def get_available_models(self) -> List[ModelInfo]:
        """获取OpenAI可用模型（内置常用名单；兼容接口的型号以服务端 `/models` 为准）"""
        return _catalog_model_infos(ProviderType.OPENAI)

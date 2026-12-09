"""DashScope, SiliconFlow, and ChatGPT Subscription (SIWC) LLM providers."""
import os
from typing import Any, List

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
    DASHSCOPE_CN_COMPATIBLE_BASE_URL,
    DASHSCOPE_INTL_COMPATIBLE_BASE_URL,
    LLM_READ_TIMEOUT_SEC,
    QWEN_HYBRID_THINKING_MODELS,
    _http_timeout,
    _native_llm_response,
    disables_qwen_thinking,
    normalize_base_url,
)
from backend.core.llm_telemetry import (
    hostname_of_base_url,
    log_safe_exception,
    sanitize_exception_text,
    sanitize_model,
)

logger = failure_logger("backend.core.llm_providers")


class DashScopeProvider(LLMProvider):
    """阿里DashScope提供商"""

    def __init__(self, api_key: str, model_name: str = "qwen-plus", **kwargs):
        super().__init__(api_key, model_name, **kwargs)
        # 国际站（alibabacloud.com，#45）的 key 只能打 dashscope-intl 域名；native SDK 的地址是进程级全局变量，
        # 所以有自定义 base_url 时一律走 OpenAI 兼容模式，按实例隔离
        custom_base_url = normalize_base_url(kwargs.get("base_url") or os.getenv("DASHSCOPE_BASE_URL", ""))
        # 模式切换: native (SDK Generation.call) | compatible (OpenAI兼容)
        self.mode = (kwargs.get("mode") or os.getenv("DASHSCOPE_MODE") or ("compatible" if custom_base_url else "native")).lower()
        # 兼容模式 base_url
        self.base_url = custom_base_url or DASHSCOPE_CN_COMPATIBLE_BASE_URL
        self.is_international = self.base_url == DASHSCOPE_INTL_COMPATIBLE_BASE_URL
        # 原生模式 SDK
        self._ds_generation = None
        if self.mode == "native":
            try:
                from dashscope import Generation

                self._ds_generation = Generation
            except ImportError:
                raise ImportError("请安装dashscope: pip install dashscope")

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        """调用DashScope API（mode: native|compatible）"""
        model = self.request_model()
        logger.info(
            "[DashScope] mode=%s model=%s base_url_host=%s",
            self.mode,
            sanitize_model(model),
            hostname_of_base_url(self.base_url) if self.mode == "compatible" else "sdk-generation",
        )
        if self.mode == "native":
            old_api_key = os.getenv("DASHSCOPE_API_KEY")
            os.environ["DASHSCOPE_API_KEY"] = self.api_key
            try:
                full_input = self._build_full_input(prompt, input_data)
                call_kwargs = {key: value for key, value in kwargs.items() if key != "stream"}
                if (model or "").strip().lower() in QWEN_HYBRID_THINKING_MODELS:
                    # 原生 SDK 只连百炼；清单内的混合思考模型关掉默认思考（见 QWEN_HYBRID_THINKING_MODELS）
                    call_kwargs.setdefault("enable_thinking", False)
                result = self._native_completion(model, full_input, call_kwargs)
                if isinstance(result, LLMResponse):
                    return result
                return _native_llm_response(result, model)
            except Exception as e:
                from backend.core.job_budget import promote_if_budget_spent

                promote_if_budget_spent(e)
                logger.error(f"DashScope(native)调用失败: {sanitize_exception_text(e)}")
                raise log_safe_exception(e) from None
            finally:
                if old_api_key is not None:
                    os.environ["DASHSCOPE_API_KEY"] = old_api_key
                elif "DASHSCOPE_API_KEY" in os.environ:
                    del os.environ["DASHSCOPE_API_KEY"]
        else:
            # compatible
            try:
                full_input = self._build_full_input(prompt, input_data)
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                }
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": full_input}],
                }
                payload.update({k: v for k, v in kwargs.items() if v is not None and k != "stream"})
                if disables_qwen_thinking(model, self.base_url):
                    payload.setdefault("enable_thinking", False)  # 原始 HTTP 请求：顶层参数
                url = f"{self.base_url}/chat/completions"
                from backend.core.llm_stream import post_chat_completion

                timeout = _http_timeout(LLM_READ_TIMEOUT_SEC)
                collected = post_chat_completion(
                    url,
                    headers=headers,
                    payload=payload,
                    timeout=timeout,
                    refresh_timeout=lambda: _http_timeout(LLM_READ_TIMEOUT_SEC),
                )
                return LLMResponse(
                    content=collected.content,
                    usage=collected.usage,
                    model=model,
                    finish_reason=collected.finish_reason,
                )
            except Exception as e:
                from backend.core.job_budget import promote_if_budget_spent

                promote_if_budget_spent(e)
                logger.error(f"DashScope(compatible)调用失败: {sanitize_exception_text(e)}")
                raise log_safe_exception(e) from None

    def _native_completion(self, model: str, full_input: str, call_kwargs: dict) -> Any:
        """Prefer a live stream. A refusal or a single JSON response uses the old parser."""
        from backend.core.llm_degrade import consume_chunk_call
        from backend.core.llm_stream import StreamRejected, collect_sdk, is_chunk_stream, stream_rejected

        def issue(stream: bool) -> Any:
            return self._ds_generation.call(
                model=model,
                prompt=full_input,
                api_key=self.api_key,
                stream=stream,
                **call_kwargs,
            )

        resp = issue(True)
        if is_chunk_stream(resp):
            try:
                collected = collect_sdk(resp)
            except StreamRejected as rejected:
                if not consume_chunk_call():
                    raise rejected.error
                logger.info("上游不接受 stream，改回整包响应再试一次")
                resp = issue(False)
            else:
                usage = collected.usage or {}
                if not usage:
                    shaped = None
                elif "input_tokens" in usage or "output_tokens" in usage:
                    shaped = {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")}
                else:
                    shaped = usage
                return LLMResponse(
                    content=collected.content or "",
                    usage=shaped,
                    model=model,
                    finish_reason=collected.finish_reason,
                )
        status = getattr(resp, "status_code", None)
        body = {"code": getattr(resp, "code", None), "message": getattr(resp, "message", None)}
        if isinstance(status, int) and status != 200 and stream_rejected(status, body) and consume_chunk_call():
            logger.info("上游不接受 stream，改回整包响应再试一次")
            resp = issue(False)
        return resp

    def test_connection(self) -> bool:
        """测试DashScope连接"""
        try:
            if not self.api_key or len(self.api_key.strip()) < 10:
                logger.error("API Key为空或过短")
                return False

            if not self.api_key.startswith("sk-"):
                logger.warning("API Key格式可能不正确，期望以'sk-'开头")

            try:
                response = self.call("测试", max_tokens=1)
                if response and str(response.content or "").strip():
                    logger.info("DashScope API连接测试成功")
                    return True
                logger.error("DashScope API测试返回空响应")
                return False
            except Exception as e:
                logger.error(f"DashScope API测试失败: {sanitize_exception_text(e)}")
                return False
        except Exception as e:
            logger.error(f"DashScope连接测试失败: {sanitize_exception_text(e)}")
            return False

    def get_available_models(self) -> List[ModelInfo]:
        """获取DashScope可用模型（内置常用名单；设置页会再按账号实时拉取）"""
        return _catalog_model_infos(ProviderType.DASHSCOPE)


class SiliconFlowProvider(LLMProvider):
    """硅基流动提供商"""

    def __init__(self, api_key: str, model_name: str = "Qwen/Qwen2.5-7B-Instruct", **kwargs):
        super().__init__(api_key, model_name, **kwargs)
        self.base_url = "https://api.siliconflow.cn/v1"

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        """调用硅基流动API"""
        try:
            full_input = self._build_full_input(prompt, input_data)

            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }

            model = self.request_model()
            data = {
                "model": model,
                "messages": [{"role": "user", "content": full_input}],
                **{key: value for key, value in kwargs.items() if key != "stream"},
            }
            from backend.core.llm_stream import post_chat_completion

            timeout = _http_timeout(LLM_READ_TIMEOUT_SEC)
            collected = post_chat_completion(
                f"{self.base_url}/chat/completions",
                headers=headers,
                payload=data,
                timeout=timeout,
                refresh_timeout=lambda: _http_timeout(LLM_READ_TIMEOUT_SEC),
            )

            return LLMResponse(
                content=collected.content,
                usage=collected.usage,
                model=model,
                finish_reason=collected.finish_reason,
            )

        except Exception as e:
            from backend.core.job_budget import promote_if_budget_spent

            promote_if_budget_spent(e)
            logger.error(f"硅基流动调用失败: {sanitize_exception_text(e)}")
            raise log_safe_exception(e) from None

    def test_connection(self) -> bool:
        """测试硅基流动连接"""
        try:
            response = self.call("测试", max_tokens=10)
            if response and str(response.content or "").strip():
                return True
            return False
        except Exception as e:
            logger.error(f"硅基流动连接测试失败: {sanitize_exception_text(e)}")
            return False

    def get_available_models(self) -> List[ModelInfo]:
        """获取硅基流动可用模型（内置常用名单；设置页会再按账号实时拉取）"""
        return _catalog_model_infos(ProviderType.SILICONFLOW)


class ChatGPTSubscriptionProvider(LLMProvider):
    """Sign in with ChatGPT (SIWC) 订阅提供商（走官方 /v1/responses 流式接口）。"""

    def __init__(self, api_key: str = "", model_name: str = "gpt-5", **kwargs):
        super().__init__(api_key or "", model_name, **kwargs)
        self.connection_id = str(kwargs.get("connection_id") or "chatgpt_subscription")
        from backend.services import chatgpt_siwc

        self.base_url = str(kwargs.get("base_url") or chatgpt_siwc.get_config().api_base).rstrip("/")

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        from backend.core.openai_responses_transport import ResponsesTransportError, call_responses_stream
        from backend.services import chatgpt_siwc

        model = self.request_model()
        full_input = self._build_full_input(prompt, input_data)
        timeout = _http_timeout(LLM_READ_TIMEOUT_SEC)
        try:
            result = call_responses_stream(
                api_base=self.base_url,
                model=model,
                input_messages=[{"role": "user", "content": full_input}],
                token_provider=lambda force: chatgpt_siwc.ensure_access_token(self.connection_id, force_refresh=force),
                extra_kwargs=kwargs,
                timeout=timeout,
            )
            return LLMResponse(
                content=result.content,
                usage=result.usage,
                model=result.model or model,
                finish_reason=result.finish_reason,
            )
        except (chatgpt_siwc.SIWCError, ResponsesTransportError) as exc:
            from backend.core.job_budget import promote_if_budget_spent

            promote_if_budget_spent(exc)
            inferred_status = exc.http_status
            if inferred_status is None:
                if exc.code == "subscription_reconnect":
                    inferred_status = 401
                elif exc.code == "subscription_quota":
                    inferred_status = 429
                elif exc.code in ("access_denied", "permission_denied"):
                    inferred_status = 403
                elif exc.code == "model_not_found":
                    inferred_status = 404
                elif exc.code == "upstream_transient":
                    inferred_status = 503
            transport = ProviderTransportError(
                exc.message,
                http_status=inferred_status,
                timed_out=(exc.code == "timeout"),
            )
            raw_body = getattr(exc, "body", None)
            _siwc_connection_codes = frozenset({
                "network_error",
                "stream_interrupted",
                "discovery_failed",
                "identity_verification_unavailable",
                "invalid_stream",
                "response_incomplete",
                "transport_error",
            })
            if exc.code in _siwc_connection_codes or (inferred_status is None and getattr(exc, "retryable", False)):
                transport.body = "connection error"
            elif isinstance(raw_body, dict) and raw_body:
                transport.body = raw_body
            else:
                upstream_code = getattr(exc, "upstream_code", "") or exc.code
                transport.body = {"error": {"code": upstream_code, "message": exc.message}}
            logger.error(
                "ChatGPT Subscription 调用失败: %s (code=%s http_status=%s)",
                sanitize_exception_text(transport),
                exc.code,
                inferred_status,
            )
            raise log_safe_exception(transport) from None
        except Exception as e:
            from backend.core.job_budget import promote_if_budget_spent

            promote_if_budget_spent(e)
            logger.error("ChatGPT Subscription 调用失败: %s (exc=%s)", sanitize_exception_text(e), type(e).__name__)
            raise log_safe_exception(e) from None

    def test_connection(self) -> bool:
        try:
            response = self.call("Reply OK.")
            return bool(response and str(response.content or "").strip())
        except Exception as e:
            logger.error("ChatGPT Subscription 连接测试失败: %s", sanitize_exception_text(e))
            return False

    def get_available_models(self) -> List[ModelInfo]:
        from backend.services import chatgpt_siwc

        try:
            items = chatgpt_siwc.list_models(self.connection_id)
        except Exception:  # noqa: BLE001
            return []
        return [
            ModelInfo(
                name=item["id"],
                display_name=item.get("display_name") or item["id"],
                provider=ProviderType.CHATGPT_SUBSCRIPTION,
                max_tokens=128000,
            )
            for item in items
        ]

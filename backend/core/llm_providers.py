"""
多模型提供商统一接口
支持OpenAI、Gemini、硅基流动、阿里DashScope等
"""
import json
import os
import re
import threading
import time
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Union
from enum import Enum
from dataclasses import dataclass
from pathlib import Path

from backend.core import gemini_transport
from backend.core.failure_attribution import ProviderTransportError
from backend.core.llm_retry import retry_after_from_error
from backend.core.llm_telemetry import hostname_of_base_url, sanitize_exception_text, sanitize_model, log_safe_exception
from backend.core.failure_logging import failure_logger
from backend.core.upstream_errors import http_error_parts

logger = failure_logger(__name__)

class ProviderType(Enum):
    """模型提供商类型"""
    DASHSCOPE = "dashscope"  # 阿里通义千问
    OPENAI = "openai"        # OpenAI
    CHATGPT_SUBSCRIPTION = "chatgpt_subscription"  # Sign in with ChatGPT 订阅
    GEMINI = "gemini"        # Google Gemini
    SILICONFLOW = "siliconflow"  # 硅基流动

@dataclass
class ModelInfo:
    """模型信息"""
    name: str
    display_name: str
    provider: ProviderType
    max_tokens: int
    cost_per_token: Optional[float] = None
    description: Optional[str] = None

@dataclass
class LLMResponse:
    """LLM响应"""
    content: str
    usage: Optional[Dict[str, Any]] = None
    model: Optional[str] = None
    finish_reason: Optional[str] = None

def _catalog_model_infos(provider_type: "ProviderType") -> List[ModelInfo]:
    """从 model_catalog 的内置名单生成 ModelInfo，避免各 provider 再手写一份过期列表。"""
    from backend.core.model_catalog import curated_models
    return [
        ModelInfo(name=name, display_name=name, provider=provider_type, max_tokens=128000)
        for name in curated_models(provider_type.value)
    ]


class LLMProvider(ABC):
    """LLM提供商抽象基类"""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        raw = cls.__dict__.get('call')
        if raw is None or getattr(raw, '_llm_telemetry', False):
            return

        def wrapped(self, prompt: str, input_data: Any = None, **call_kwargs):
            from backend.core.llm_telemetry import observe_provider_call
            from backend.services.obs.billing import is_obs
            method = LLMProvider._obs_call if is_obs() else raw
            return observe_provider_call(self, method, prompt, input_data, **call_kwargs)

        wrapped._llm_telemetry = True  # type: ignore[attr-defined]
        cls.call = wrapped  # type: ignore[method-assign]
    
    def __init__(self, api_key: str, model_name: str, **kwargs):
        self.api_key = api_key
        self.model_name = model_name
        self.kwargs = kwargs

    def _obs_call(self, prompt, input_data=None, **kwargs):
        from backend.services.obs.billing import CallPaused, chat
        from backend.core.llm_stream import from_chat_json
        from backend.core.provider_endpoint import official_chat_url
        base = getattr(self, 'base_url', '')
        if not base:
            if isinstance(self, OpenAIProvider):
                base = OPENAI_OFFICIAL_BASE_URL
            elif isinstance(self, GeminiProvider):
                base = official_chat_url('gemini') or ''
        if not base:
            raise CallPaused('OBS requires a configured chat endpoint', code='bad_endpoint')
        model = self.request_model()
        payload = token_param_kwargs(model, base, _ollama_thinking_chat_kwargs(base, guarded_chat_kwargs(base, {
            **kwargs, 'stream': True, 'model': model,
            'messages': [{'role': 'user', 'content': self._build_full_input(prompt, input_data)}],
        })))
        result = from_chat_json(chat('analysis', base, payload, self.api_key, _http_timeout(180)))
        return LLMResponse(result.content, result.usage, model, result.finish_reason)

    def request_model(self) -> str:
        """Model for this request only. Never writes ``self.model_name``."""
        from backend.core.llm_degrade import bound_request_model
        return bound_request_model(self.model_name)
    
    @abstractmethod
    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        """
        调用模型API
        
        Args:
            prompt: 提示词
            input_data: 输入数据
            **kwargs: 其他参数
            
        Returns:
            LLMResponse: 模型响应
        """
        pass
    
    @abstractmethod
    def test_connection(self) -> bool:
        """
        测试API连接
        
        Returns:
            bool: 连接是否成功
        """
        pass
    
    @abstractmethod
    def get_available_models(self) -> List[ModelInfo]:
        """
        获取可用模型列表
        
        Returns:
            List[ModelInfo]: 可用模型列表
        """
        pass
    
    def close(self) -> None:
        """Release underlying HTTP connection pools if any (default no-op)."""
        return None

    def _build_full_input(self, prompt: str, input_data: Any = None) -> str:
        """构建完整的输入"""
        if input_data:
            if isinstance(input_data, (dict, list, tuple)):
                # Compact JSON: indentation adds ~10 tokens per subtitle row for no gain.
                return f"{prompt}\n\n输入内容：\n{json.dumps(input_data, ensure_ascii=False, default=str)}"
            else:
                return f"{prompt}\n\n输入内容：\n{input_data}"
        return prompt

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
        logger.info("[DashScope] mode=%s model=%s base_url_host=%s",
                    self.mode, sanitize_model(model),
                    hostname_of_base_url(self.base_url) if self.mode == "compatible" else "sdk-generation")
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
                # 以前读超时只有 30 秒：长字幕的挑片调用必然超时。与 OpenAIProvider 保持一致。
                # Streaming keeps the socket alive; the read timeout is still the idle cap,
                # shortened to whatever the clip job has left.
                from backend.core.llm_stream import post_chat_completion
                timeout = _http_timeout(LLM_READ_TIMEOUT_SEC)
                collected = post_chat_completion(
                    url, headers=headers, payload=payload, timeout=timeout,
                    refresh_timeout=lambda: _http_timeout(LLM_READ_TIMEOUT_SEC),
                )
                return LLMResponse(
                    content=collected.content, usage=collected.usage, model=model,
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
            # 首先验证API Key格式
            if not self.api_key or len(self.api_key.strip()) < 10:
                logger.error("API Key为空或过短")
                return False
            
            # 检查API Key格式（DashScope API Key通常是sk-开头）
            if not self.api_key.startswith("sk-"):
                logger.warning("API Key格式可能不正确，期望以'sk-'开头")
                # 不直接返回False，因为有些API Key可能格式不同
            
            # 使用简单的测试调用，避免复杂的API验证
            try:
                # 直接调用call方法进行测试
                response = self.call("测试", max_tokens=1)
                if response and str(response.content or "").strip():
                    logger.info("DashScope API连接测试成功")
                    return True
                else:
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

OPENAI_OFFICIAL_BASE_URL = "https://api.openai.com/v1"
# 本地/自建 OpenAI 兼容服务（Ollama、vLLM、LM Studio 等）通常不校验 key，但 SDK 要求非空
OPENAI_COMPATIBLE_PLACEHOLDER_KEY = "EMPTY"
# 通义千问 OpenAI 兼容接口：中国站 / 国际站（alibabacloud.com 开通的 key 只能打国际站，#45）
DASHSCOPE_CN_COMPATIBLE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DASHSCOPE_INTL_COMPATIBLE_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"


def normalize_base_url(base_url: Optional[str]) -> str:
    """去掉空白与结尾的 `/`，空值返回空串（表示使用官方地址）"""
    return (base_url or "").strip().rstrip("/")


def is_local_url(url: Optional[str]) -> bool:
    """
    是否指向本机 / 局域网（Ollama、LM Studio、vLLM 常见部署位置）。
    这类地址绝不该走系统代理：macOS 上 httpx 会读系统代理设置（Clash / Surge 等），
    把 localhost 请求也送进代理，结果就是 502 / 超时，用户完全摸不着头脑。
    """
    if not url:
        return False
    try:
        from urllib.parse import urlparse
        import ipaddress
        host = (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return False
    if host in ("localhost", "0.0.0.0", "host.docker.internal") or host.endswith(".local") or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def _openai_timeout(read: float, *, connect: float):
    """Build a Timeout compatible with the installed openai SDK (httpx2 on openai>=3, httpx on older)."""
    try:
        import openai
        timeout_cls = getattr(openai, "Timeout", None)
        if timeout_cls is not None:
            return timeout_cls(read, connect=connect)
    except ImportError:
        pass
    try:
        import httpx
        return httpx.Timeout(read, connect=connect)
    except ImportError:  # pragma: no cover - httpx/httpx2 ships with openai
        return read


def _openai_http_client(**kwargs):
    """Build an HTTP client compatible with openai.OpenAI(http_client=...)."""
    try:
        import openai
        client_cls = getattr(openai, "DefaultHttpxClient", None)
        if client_cls is not None:
            return client_cls(**kwargs)
    except ImportError:
        pass
    import httpx
    return httpx.Client(**kwargs)


def _has_system_proxy() -> bool:
    try:
        import urllib.request
        return bool(urllib.request.getproxies())
    except Exception:  # noqa: BLE001
        return False


def _is_proxy_connect_error(error: BaseException) -> bool:
    try:
        import httpx
        if isinstance(error, (httpx.ProxyError, httpx.ConnectError, httpx.ConnectTimeout)):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        import requests
        if isinstance(error, (requests.exceptions.ProxyError, requests.exceptions.ConnectionError)):
            return True
    except Exception:  # noqa: BLE001
        pass
    name = type(error).__name__.lower()
    if any(tok in name for tok in ("proxyerror", "connecterror", "apiconnectionerror")):
        return True
    cause = getattr(error, "__cause__", None)
    return isinstance(cause, BaseException) and cause is not error and _is_proxy_connect_error(cause)


def _should_retry_direct_without_proxy(error: BaseException, base_url: Optional[str]) -> bool:
    """Match provider_validation: retry once with trust_env=False when a stale system proxy breaks a cloud call."""
    if is_local_url(base_url):
        return False
    return _is_proxy_connect_error(error) and _has_system_proxy()


def make_openai_http_client(base_url: Optional[str]):
    """本地地址 → 不信任环境 / 系统代理的 HTTP 客户端；其它返回 None（用 SDK 默认）。"""
    if not is_local_url(base_url):
        return None
    try:
        return _openai_http_client(trust_env=False)
    except Exception:  # noqa: BLE001
        return None


# DeepSeek 思考模式默认开启（effort 为 high），推理 token 按输出计费，单次输出上限 384K。
# 切片分析只要结构化结果。不关的话，几小时字幕、分块多步调用，账单会明显高于可见回答。
DEEPSEEK_COMPLETION_TOKEN_CAP = 16384


def is_deepseek_endpoint(base_url: Optional[str]) -> bool:
    return "api.deepseek.com" in (base_url or "").lower()


def deepseek_chat_kwargs(base_url: Optional[str], request: Dict[str, Any]) -> Dict[str, Any]:
    """关掉官方 DeepSeek 的默认思考模式，并给未指定的输出加上限。

    调用方已经传入的 max_tokens（例如连接测试的 1）保持不变。
    非 api.deepseek.com 的兼容接口不改请求体，避免把 thinking 字段发给不认识它的服务。
    """
    if not is_deepseek_endpoint(base_url):
        return request
    guarded = dict(request)
    extra = dict(guarded.get("extra_body") or {})
    extra.setdefault("thinking", {"type": "disabled"})
    guarded["extra_body"] = extra
    if guarded.get("max_tokens") is None:
        guarded["max_tokens"] = DEEPSEEK_COMPLETION_TOKEN_CAP
    return guarded


# 百炼（DashScope）上的 Qwen3.5–3.8 混合思考模型默认开启思考，推理 token 按输出计费，而且很慢：
# RC156 Win QA #18 里 qwen3.8-flash 一次挑片调用 43,055 个输出 token 只换来 255 个字的回答，用了 578 秒。
# 切片 / 边界 / 包装都只要结构化结果，所以和 DeepSeek 一样按请求关掉思考（enable_thinking=false）。
# 只对下面这张显式清单生效（来源：百炼文档「深度思考」https://help.aliyun.com/zh/model-studio/deep-thinking
# 的“混合思考模式，默认开启思考模式”各系列，以及「视觉理解」https://help.aliyun.com/zh/model-studio/vision）：
# - 仅思考模式的型号（qwen3.8-2.4t-a95b、qwen3.7-max-preview、qwen3.7-max-2026-05-17、qwq-plus、*-thinking*）
#   传 false 会被拒（400），不在清单里；
# - 默认就不思考的型号（qwen-plus / qwen-flash / qwen-turbo / qwen3-max、qwen3-vl-plus / qwen3-vl-flash）不需要，保持原样；
# - 开源 Qwen3（qwen3-32b 等）与 Omni 系列另有流式限制，不碰；
# - 不在清单里的型号、不是百炼地址的兼容接口（中转 / 代理 / 本地），请求体一律不变。
QWEN_HYBRID_THINKING_MODELS = frozenset({
    # Qwen4
    "qwen4-max",
    # Qwen3.8
    "qwen3.8-max", "qwen3.8-max-0902", "qwen3.8-flash", "qwen3.8-27b",
    # Qwen3.7（qwen3.7-max-preview / qwen3.7-max-2026-05-17 仅思考，不在这里）
    "qwen3.7-max", "qwen3.7-max-2026-05-20", "qwen3.7-max-2026-06-08",
    "qwen3.7-plus", "qwen3.7-plus-2026-05-26", "qwen3.7-flash", "qwen3.7-flash-2026-07-15",
    # Qwen3.6
    "qwen3.6-max-preview", "qwen3.6-plus", "qwen3.6-plus-2026-04-02", "qwen3.6-flash", "qwen3.6-flash-2026-04-16",
    # Qwen3.5
    "qwen3.5-plus", "qwen3.5-plus-2026-02-15", "qwen3.5-flash", "qwen3.5-flash-2026-02-23",
    "qwen3.5-397b-a17b", "qwen3.5-122b-a10b", "qwen3.5-27b", "qwen3.5-35b-a3b",
})


def is_dashscope_endpoint(base_url: Optional[str]) -> bool:
    """百炼官方地址：dashscope[-intl/-us…].aliyuncs.com 与业务空间专属的 *.maas.aliyuncs.com。

    空地址不算（OpenAIProvider 的空地址是 OpenAI 官方）；中转、代理、本地服务都不算。
    """
    from urllib.parse import urlparse
    raw = (base_url or "").strip()
    if not raw:
        return False
    host = (urlparse(raw if "://" in raw else "https://" + raw).hostname or "").lower()
    if host.endswith(".maas.aliyuncs.com"):
        return True
    return host.endswith(".aliyuncs.com") and host.split(".", 1)[0].startswith("dashscope")


def disables_qwen_thinking(model: Optional[str], base_url: Optional[str]) -> bool:
    """这次请求要不要带 enable_thinking=false：清单里的 Qwen 混合思考模型 + 百炼地址。"""
    return (model or "").strip().lower() in QWEN_HYBRID_THINKING_MODELS and is_dashscope_endpoint(base_url)


def dashscope_chat_kwargs(base_url: Optional[str], request: Dict[str, Any]) -> Dict[str, Any]:
    """OpenAI SDK 请求：清单内模型在 extra_body 里关掉思考；调用方自己给了 enable_thinking 就不改。"""
    if not disables_qwen_thinking(request.get("model"), base_url):
        return request
    guarded = dict(request)
    extra = dict(guarded.get("extra_body") or {})
    extra.setdefault("enable_thinking", False)
    guarded["extra_body"] = extra
    return guarded


_KNOWN_THINKING_RELAY_HOSTS = frozenset({
    "apimart.ai",
    "88api.ai",
    "infistar.ai",
    "infistar.cc",
    "siliconflow.cn",
    "openrouter.ai",
    "poyo.ai",
    "cometapi.com",
    "novita.ai",
})


def is_known_thinking_relay(base_url: Optional[str]) -> bool:
    """Known preset OpenAI-compatible gateways that route Qwen/DeepSeek hybrid thinking models."""
    from urllib.parse import urlparse
    raw = (base_url or "").strip()
    if not raw:
        return False
    host = (urlparse(raw if "://" in raw else "https://" + raw).hostname or "").lower()
    return any(host == suffix or host.endswith("." + suffix) for suffix in _KNOWN_THINKING_RELAY_HOSTS)


def relay_thinking_chat_kwargs(base_url: Optional[str], request: Dict[str, Any]) -> Dict[str, Any]:
    """Disable default deep thinking for allowlisted Qwen/DeepSeek models on known preset relays.

    Unknown custom proxies remain unchanged so strict proxies never receive unexpected keys.
    If a known relay rejects the thinking parameter with HTTP 400, OpenAIProvider.call() strips
    it and retries once.
    """
    if not is_known_thinking_relay(base_url):
        return request
    raw_model = (request.get("model") or "").strip().lower()
    bare_model = raw_model.rsplit("/", 1)[-1]
    if thinking_param_rejected(base_url, bare_model):
        return request
    if bare_model in QWEN_HYBRID_THINKING_MODELS:
        guarded = dict(request)
        extra = dict(guarded.get("extra_body") or {})
        extra.setdefault("enable_thinking", False)
        guarded["extra_body"] = extra
        return guarded
    if bare_model.startswith("deepseek-") and "reasoner" not in bare_model and "r1" not in bare_model and "thinking" not in bare_model:
        guarded = dict(request)
        extra = dict(guarded.get("extra_body") or {})
        extra.setdefault("thinking", {"type": "disabled"})
        guarded["extra_body"] = extra
        if guarded.get("max_tokens") is None:
            guarded["max_tokens"] = DEEPSEEK_COMPLETION_TOKEN_CAP
        return guarded
    return request


_thinking_rejection_lock = threading.Lock()
_THINKING_REJECTION_TTL_SEC = 600.0
_THINKING_PARAM_REJECTED: dict[tuple[str, str], float] = {}


def _thinking_rejection_key(base_url: Optional[str], model: Optional[str]) -> tuple[str, str]:
    bare = (model or "").strip().lower().rsplit("/", 1)[-1]
    return (normalize_base_url(base_url), bare)


def thinking_param_rejected(base_url: Optional[str], model: Optional[str]) -> bool:
    key = _thinking_rejection_key(base_url, model)
    now = time.monotonic()
    with _thinking_rejection_lock:
        recorded = _THINKING_PARAM_REJECTED.get(key)
        if recorded is None:
            return False
        if now - recorded >= _THINKING_REJECTION_TTL_SEC:
            _THINKING_PARAM_REJECTED.pop(key, None)
            return False
        return True


def record_thinking_param_rejection(base_url: Optional[str], model: Optional[str]) -> None:
    key = _thinking_rejection_key(base_url, model)
    if not key[0] and not key[1]:
        return
    with _thinking_rejection_lock:
        _THINKING_PARAM_REJECTED[key] = time.monotonic()


def clear_thinking_param_rejection_cache() -> None:
    with _thinking_rejection_lock:
        _THINKING_PARAM_REJECTED.clear()


def _ollama_thinking_chat_kwargs(base_url: Optional[str], request: Dict[str, Any]) -> Dict[str, Any]:
    """Disable default deep thinking on local Ollama hybrid models (Qwen3/3.5, Gemma4) for structured JSON steps.

    Sends both Ollama's OpenAI-compatible ``reasoning_effort: "none"`` and extension ``think: False``
    so thinking is disabled across Ollama versions. If an older Ollama or local server rejects either
    parameter with HTTP 400, OpenAIProvider.call() / vision_call() strips them, caches the rejection
    for ``(base_url, model)``, and retries once.
    """
    if not is_local_url(base_url):
        return request
    raw_model = (request.get("model") or "").strip().lower()
    bare_model = raw_model.rsplit("/", 1)[-1]
    if not bare_model.startswith(("qwen3", "gemma4", "deepseek-r1", "qwq")):
        return request
    if thinking_param_rejected(base_url, bare_model):
        return request
    guarded = dict(request)
    extra = dict(guarded.get("extra_body") or {})
    extra.setdefault("think", False)
    if "reasoning_effort" not in guarded:
        extra.setdefault("reasoning_effort", "none")
    guarded["extra_body"] = extra
    return guarded


def _strip_thinking_extra_body(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    keys = ("enable_thinking", "thinking", "think", "reasoning_effort")
    extra = payload.get("extra_body")
    has_extra = isinstance(extra, dict) and any(k in extra for k in keys)
    has_top = any(k in payload for k in keys)
    if not has_extra and not has_top:
        return None
    cleaned = {k: v for k, v in payload.items() if k not in keys}
    if has_extra:
        stripped_extra = {k: v for k, v in extra.items() if k not in keys}
        if stripped_extra:
            cleaned["extra_body"] = stripped_extra
        else:
            cleaned.pop("extra_body", None)
    return cleaned


def _rejects_thinking_param(error: Any) -> bool:
    if getattr(error, "status_code", None) != 400:
        return False
    text = str(error or "").lower()
    return any(tok in text for tok in (
        "enable_thinking", "thinking", "think", "reasoning_effort", "reasoning",
        "extra_body", "unrecognized", "unknown parameter", "unsupported",
    ))


def _rejects_response_format_400(error: Any) -> bool:
    if getattr(error, "status_code", None) != 400:
        return False
    text = str(error or "").lower()
    return any(tok in text for tok in (
        "response_format", "json_object", "json_schema", "structured output",
    ))


def guarded_chat_kwargs(base_url: Optional[str], request: Dict[str, Any]) -> Dict[str, Any]:
    """所有 OpenAI 兼容文字请求都经过这里：DeepSeek、百炼 Qwen 与已知预设中转站思考开关。"""
    return relay_thinking_chat_kwargs(base_url, dashscope_chat_kwargs(base_url, deepseek_chat_kwargs(base_url, request)))


def http_chat_body(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Raw HTTP JSON. The OpenAI SDK merges ``extra_body``; httpx/requests do not.

    Connection probes and other direct posts must send ``enable_thinking`` /
    ``thinking`` at the top level, or Qwen and DeepSeek keep their default thinking.
    """
    body = {key: value for key, value in payload.items() if key != "extra_body"}
    extra = payload.get("extra_body")
    if isinstance(extra, dict):
        for key, value in extra.items():
            body.setdefault(key, value)
    return body


def _http_timeout(default_read: float):
    """``(connect, read)`` for one chat POST. The read shrinks to the job budget."""
    from backend.core.job_budget import clip_job_read_timeout
    read = clip_job_read_timeout(default_read)
    return (min(LLM_CONNECT_TIMEOUT_SEC, read), read)


def _native_llm_response(resp: Any, model: str) -> LLMResponse:
    if resp and getattr(resp, "status_code", 200) == 200:
        output = getattr(resp, "output", None)
        if output is not None and getattr(output, "text", None) is not None:
            usage = getattr(resp, "usage", None)
            return LLMResponse(
                content=output.text,
                usage={"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")} if usage else None,
                model=model,
                finish_reason=getattr(output, "finish_reason", None),
            )
        logger.warning("API请求成功，但输出为空。")
        return LLMResponse(content="")
    code = getattr(resp, "code", "N/A")
    message = getattr(resp, "message", "未知API错误")
    error = RuntimeError(str(message))
    error.status_code = getattr(resp, "status_code", None)
    error.body = {"code": code, "message": message}
    raise error


def _budget_request_timeout(default_read: float):
    """Per-request read timeout while a clip job is running. ``None`` outside a job."""
    from backend.core.job_budget import clip_job_active, clip_job_read_timeout
    if not clip_job_active():
        return None
    read = clip_job_read_timeout(default_read)
    return _openai_timeout(read, connect=min(LLM_CONNECT_TIMEOUT_SEC, read))


# OpenAI 官方的推理型号（o 系列、gpt-5 及以后）不认 max_tokens，返回 400 要求改用
# max_completion_tokens（#333）。官方地址上的已知型号直接改名；其它情况（中转、Azure 等）
# 等服务端 400 点名这个参数时再改名重试一次。DeepSeek / 百炼 / Ollama 等兼容接口请求体不变。
_COMPLETION_TOKEN_MODEL = re.compile(r"^(?:o\d+|gpt-(?:[5-9]|\d{2,}))(?:[.\-]|$)")


def is_official_openai(base_url: Optional[str]) -> bool:
    url = normalize_base_url(base_url)
    return not url or "api.openai.com" in url.lower()


def uses_max_completion_tokens(model: Optional[str], base_url: Optional[str]) -> bool:
    name = (model or "").strip().lower().split("/")[-1]
    return is_official_openai(base_url) and bool(_COMPLETION_TOKEN_MODEL.match(name))


def to_max_completion_tokens(request: Dict[str, Any]) -> Dict[str, Any]:
    """把请求里的 max_tokens 改名为 max_completion_tokens；没有 max_tokens 时原样返回。"""
    if request.get("max_tokens") is None:
        return request
    renamed = dict(request)
    value = renamed.pop("max_tokens")
    renamed.setdefault("max_completion_tokens", value)
    return renamed


def asks_for_max_completion_tokens(message: Any) -> bool:
    """400 的错误信息是否在说：不支持 max_tokens，请用 max_completion_tokens。"""
    text = str(message or "")
    return "max_tokens" in text and "max_completion_tokens" in text


def token_param_kwargs(model: Optional[str], base_url: Optional[str], request: Dict[str, Any]) -> Dict[str, Any]:
    return to_max_completion_tokens(request) if uses_max_completion_tokens(model, base_url) else request


# OpenAI SDK 默认读超时 600 秒、自动重试 2 次（超时也重试）。挑片外面还有一次「带原因重试」，
# 大纲走 call_with_retry 的 3 次，叠起来一个窗口最坏能等一个小时。这里写明超时，并把 SDK 自身的重试降到 1 次
# （保留对 429 / 5xx / 断线的一次退避重试），其余交给外层按业务语义重试。
LLM_READ_TIMEOUT_SEC = 600.0
LLM_CONNECT_TIMEOUT_SEC = 15.0
LLM_SDK_MAX_RETRIES = 1


_OLLAMA_TAGS_CACHE: Dict[str, tuple[float, tuple[str, ...]]] = {}
_OLLAMA_TAGS_TTL_SEC = 30.0
_OLLAMA_EMBED_MARKERS = ("embed", "bge-", "mxbai", "nomic-embed", "snowflake-arctic-embed")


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
    now = time.monotonic()
    cached = _OLLAMA_TAGS_CACHE.get(origin)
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
        _OLLAMA_TAGS_CACHE[origin] = (now, names)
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
    """Resolve one safe fallback model after a 404 model_not_found (Ollama tags or cloud preset)."""
    installed = _ollama_installed_models(base_url)
    if installed:
        matched = _match_ollama_installed_model(current_model, installed)
        if matched and matched.lower() != (current_model or "").strip().lower():
            return matched
    try:
        from urllib.parse import urlparse
        from backend.core import provider_presets
        host = (urlparse(str(base_url or "")).hostname or "").lower()
        for preset in provider_presets.iter_providers():
            preset_host = (urlparse(str(preset.base_url or "")).hostname or "").lower()
            if (host and preset_host and host == preset_host) or (not base_url and preset.id == "openai"):
                for cand in provider_presets.candidates_for(preset.id, "analysis"):
                    if cand and cand.lower() != (current_model or "").strip().lower():
                        return cand
    except Exception:  # noqa: BLE001
        return None
    return None


def _is_model_not_found_error(error: Exception) -> bool:
    status = getattr(error, "status_code", None)
    if status == 404:
        return True
    msg = str(error).lower()
    return "model_not_found" in msg or ("model" in msg and "not found" in msg)


class OpenAIProvider(LLMProvider):
    """OpenAI 及一切 OpenAI 兼容接口（智谱、DeepSeek、OpenRouter、Ollama、vLLM、LM Studio 等）

    通过 `base_url` 指向兼容服务即可复用；为空时走 OpenAI 官方地址。
    """
    
    def __init__(self, api_key: str, model_name: str = "gpt-4o-mini", **kwargs):
        super().__init__(api_key, model_name, **kwargs)
        self.base_url = normalize_base_url(kwargs.get("base_url") or os.getenv("OPENAI_BASE_URL"))
        self._configured_api_key = api_key
        self.is_custom_endpoint = bool(self.base_url) and self.base_url != OPENAI_OFFICIAL_BASE_URL
        if not api_key and (self.is_custom_endpoint or kwargs.get('http_headers')):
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
                http_client = make_openai_http_client(self.base_url)
                if http_client is not None:
                    client_kwargs["http_client"] = http_client
            if kwargs.get('http_headers'):
                custom_headers = dict(kwargs['http_headers'])

                def apply_headers(request):
                    # Apply after the SDK builds its defaults; HTTPX replaces case-insensitively.
                    if not self._configured_api_key:
                        request.headers.pop('Authorization', None)  # no synthetic bearer for header-only auth
                    request.headers.update(custom_headers)
                # Custom authorization headers must not follow a redirect to another endpoint.
                client_kwargs['http_client'] = _openai_http_client(
                    trust_env=not is_local_url(self.base_url),
                    follow_redirects=False,
                    event_hooks={'request': [apply_headers]},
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
        ephemeral_closables: List[Any] = []
        try:
            model = self.request_model()
            installed_ollama = _ollama_installed_models(self.base_url)
            if installed_ollama:
                resolved_local = _match_ollama_installed_model(model, installed_ollama)
                if resolved_local and resolved_local.lower() != model.lower():
                    logger.info(
                        "本地 Ollama 未安装 %s，自动改用已安装模型 %s",
                        sanitize_model(model),
                        sanitize_model(resolved_local),
                    )
                    model = resolved_local
            full_input = self._build_full_input(prompt, input_data)
            from backend.core.custom_request_options import apply_chat_options
            payload = token_param_kwargs(model, self.base_url, _ollama_thinking_chat_kwargs(self.base_url, guarded_chat_kwargs(self.base_url, apply_chat_options({
                "model": model,
                "messages": [{"role": "user", "content": full_input}],
                **{key: value for key, value in kwargs.items() if key != "stream"},
            }, getattr(self, 'kwargs', {})))))
            # A long think used to die on a silent socket. Stream when the host
            # can; a refusal or a single JSON body is assembled the same way.
            payload["stream"] = True
            from backend.core.llm_stream import collect_sdk, create_openai_chat
            from backend.core.llm_usage import current_stage
            request_timeout = _budget_request_timeout(LLM_READ_TIMEOUT_SEC)
            client = self.client
            if request_timeout is not None and current_stage() == 'packaging':
                # SDK retries reuse the original read timeout. A second POST can consume
                # the time reserved for captions before a stream handle even exists.
                client = client.with_options(max_retries=0)
            effective_payload = payload
            stripped_thinking = False
            try:
                response = create_openai_chat(
                    client, payload, request_timeout, lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC))
            except Exception as error:  # noqa: BLE001 - retry targeted HTTP 400 or stale-proxy connection once
                if _should_retry_direct_without_proxy(error, self.base_url) and not getattr(self, "kwargs", {}).get("http_headers"):
                    try:
                        import openai
                        direct_http = _openai_http_client(trust_env=False)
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
                    if payload.get("max_tokens") is not None and getattr(error, "status_code", None) == 400 \
                            and asks_for_max_completion_tokens(error):
                        retry_payload = to_max_completion_tokens(payload)
                        logger.info("模型 %s 不支持 max_tokens，改用 max_completion_tokens 重试一次", sanitize_model(model))
                    elif (
                        getattr(error, "status_code", None) == 400
                        and "response_format" in payload
                        and _rejects_response_format_400(error)
                    ):
                        retry_payload = {k: v for k, v in payload.items() if k != "response_format"}
                        logger.info("接口拒绝 response_format 参数，移除后重试一次 (%s)", sanitize_model(model))
                    elif getattr(error, "status_code", None) == 400 and (
                        _strip_thinking_extra_body(payload) is not None
                        or _rejects_thinking_param(error)
                        or is_local_url(self.base_url)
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
                    elif _is_model_not_found_error(error):
                        fallback_model = _fallback_model_for_404(self.base_url, model)
                        if fallback_model:
                            retry_payload = {**payload, "model": fallback_model}
                            logger.warning(
                                "模型 %s 返回 model_not_found，自动回退主力模型 %s 重试一次",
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
                            client, effective_payload,
                            _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                            lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC))
                    except Exception as retry_err:
                        if (
                            stripped_thinking
                            and is_local_url(self.base_url)
                            and getattr(retry_err, "status_code", None) == 400
                            and effective_payload.get("stream") is True
                            and consume_chunk_call()
                        ):
                            logger.info("本地接口移除思考参数后仍返回 400，改用非流式重试一次 (%s)", sanitize_model(model))
                            effective_payload = {**effective_payload, "stream": False}
                            response = create_openai_chat(
                                client, effective_payload,
                                _budget_request_timeout(LLM_READ_TIMEOUT_SEC),
                                lambda: _budget_request_timeout(LLM_READ_TIMEOUT_SEC))
                        else:
                            raise
                    if stripped_thinking:
                        record_thinking_param_rejection(self.base_url, model)
            collected = collect_sdk(response)
            # Some OpenAI-compatible gateways (e.g. PoYo) accept stream=true with HTTP 200
            # but immediately close an empty SSE stream in <500ms. Retry once non-streaming
            # while keeping the corrected payload and job deadline watchdog intact.
            if (
                effective_payload.get("stream") is True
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
            logger.error("OpenAI连接测试失败 (base_url_host=%s): %s",
                         hostname_of_base_url(self.base_url or OPENAI_OFFICIAL_BASE_URL),
                         sanitize_exception_text(e))
            return False
    
    def get_available_models(self) -> List[ModelInfo]:
        """获取OpenAI可用模型（内置常用名单；兼容接口的型号以服务端 `/models` 为准）"""
        return _catalog_model_infos(ProviderType.OPENAI)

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
        from backend.core.upstream_errors import http_error_parts
        _status, found = http_error_parts(error)
        if isinstance(found, (dict, list)) and found:
            body = found
    if body is None:
        return
    try:
        error.body = body  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - a slotted SDK error still classifies via details
        return


_GEMINI_RETIRED_PRESET_MODELS = frozenset({
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
})
_GEMINI_FALLBACK_MODEL = "gemini-2.5-flash"
_GEMINI_LITE_FALLBACK_MODEL = "gemini-2.5-flash-lite"
_GEMINI_3X_PRIMARY_FALLBACK = "gemini-3.8-flash"
_GEMINI_3X_SECONDARY_FALLBACK = "gemini-3.7-flash"
_GEMINI_3X_LITE_FALLBACK = "gemini-3.5-flash-lite"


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
    """Bounded official-Gemini fallback chain for 404 model retirement and 429/503 clip-job resilience."""
    bare = (model or "").removeprefix("models/").strip().lower()
    if not bare.startswith("gemini-"):
        return ()
    if status == 404:
        if bare.startswith(("gemini-4.", "gemini-4-")):
            pool = (_GEMINI_3X_PRIMARY_FALLBACK, _GEMINI_3X_LITE_FALLBACK, _GEMINI_3X_SECONDARY_FALLBACK)
            return tuple(c for c in pool if c != bare)[:3]
        if bare in _GEMINI_RETIRED_PRESET_MODELS or bare.startswith(("gemini-3.", "gemini-3-")):
            # Gemini 2.5 retired for new keys on 2026-12-01; stay on active 3.x Flash tiers first.
            pool = (_GEMINI_3X_LITE_FALLBACK, _GEMINI_3X_PRIMARY_FALLBACK, _GEMINI_3X_SECONDARY_FALLBACK)
            return tuple(c for c in pool if c != bare)[:2]
        if bare.startswith("gemini-2.5-"):
            # Google retired Gemini 2.5 for new keys on 2026-12-01; fall back across 3.x Flash tiers
            # so a transient 503 on gemini-3.8-flash still has two sibling tiers to recover through.
            pool = (_GEMINI_3X_PRIMARY_FALLBACK, _GEMINI_3X_LITE_FALLBACK, _GEMINI_3X_SECONDARY_FALLBACK)
            return tuple(c for c in pool if c != bare)[:3]
        return ()
    if status == 429 and active_clip_job:
        pool = (
            (_GEMINI_LITE_FALLBACK_MODEL, _GEMINI_3X_LITE_FALLBACK)
            if bare.startswith("gemini-2.5-")
            else (_GEMINI_3X_LITE_FALLBACK, _GEMINI_LITE_FALLBACK_MODEL)
        )
        return tuple(c for c in pool if c != bare)[:1]
    if status == 503 and active_clip_job:
        pool = (
            (_GEMINI_LITE_FALLBACK_MODEL, _GEMINI_3X_LITE_FALLBACK, _GEMINI_3X_SECONDARY_FALLBACK)
            if bare == _GEMINI_FALLBACK_MODEL
            else (_GEMINI_3X_LITE_FALLBACK, _GEMINI_3X_SECONDARY_FALLBACK, _GEMINI_LITE_FALLBACK_MODEL)
        )
        return tuple(c for c in pool if c != bare)[:2]
    return ()


class GeminiProvider(LLMProvider):
    """Google Gemini提供商"""
    
    def __init__(self, api_key: str, model_name: str = _GEMINI_FALLBACK_MODEL, **kwargs):
        super().__init__(api_key, model_name, **kwargs)
        self.base_url = kwargs.get('base_url') or 'https://generativelanguage.googleapis.com/v1beta'

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        """调用Gemini API"""
        import requests

        try:
            full_input = self._build_full_input(prompt, input_data)

            model = self.request_model()
            original_model = model
            is_official = gemini_transport.is_official_gemini('gemini', self.base_url)
            if is_official:
                from backend.core.model_recovery import remembered_model
                cached = remembered_model('gemini', self.base_url, self.api_key, original_model, purpose='analysis')
                if cached:
                    model = cached
            from backend.core.job_budget import clip_job_active, clip_job_read_timeout
            from backend.core.llm_stream import budget_watch

            def _send(target_model: str, *, allow_thinking_hint: bool = True):
                payload = {
                    'model': target_model,
                    'messages': [{'role': 'user', 'content': full_input}],
                    'temperature': kwargs.get('temperature'),
                    'top_p': kwargs.get('top_p'),
                    'max_tokens': kwargs.get('max_tokens'),
                    'max_completion_tokens': kwargs.get('max_completion_tokens'),
                    'response_format': kwargs.get('response_format'),
                }
                added_thinking_hint = False
                if kwargs.get('thinking_budget') is not None:
                    payload['thinking_budget'] = kwargs['thinking_budget']
                elif kwargs.get('thinking_level') is not None:
                    payload['thinking_level'] = kwargs['thinking_level']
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
                    if added_thinking_hint and _is_gemini_thinking_400(getattr(http_exc, 'response', None)):
                        return _send(target_model, allow_thinking_hint=False)
                    raise
                except requests.exceptions.RequestException as first_exc:
                    if not _should_retry_direct_without_proxy(first_exc, self.base_url):
                        raise
                    logger.info("Gemini 系统代理连接失败，尝试直连重试一次 (%s)", sanitize_model(target_model))
                    with requests.Session() as direct_session:
                        direct_session.trust_env = False
                        try:
                            return _read_post(direct_session.post)
                        except requests.HTTPError as direct_http_exc:
                            if added_thinking_hint and _is_gemini_thinking_400(getattr(direct_http_exc, 'response', None)):
                                return _send(target_model, allow_thinking_hint=False)
                            raise
                        except requests.exceptions.RequestException:
                            raise first_exc from None

            try:
                result = _send(model)
            except requests.HTTPError as err:
                status = getattr(getattr(err, 'response', None), 'status_code', None)
                is_official = gemini_transport.is_official_gemini('gemini', self.base_url)
                fallbacks = (
                    gemini_fallback_candidates(model, status, active_clip_job=clip_job_active())
                    if is_official
                    else ()
                )
                if not fallbacks:
                    raise
                last_err: requests.HTTPError = err
                result = None
                for candidate in fallbacks:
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
                            from backend.core.model_recovery import remember_model
                            remember_model('gemini', self.base_url, self.api_key, original_model, candidate, purpose='analysis')
                        break
                    except requests.HTTPError as fb_err:
                        last_err = fb_err
                        fb_status = getattr(getattr(fb_err, 'response', None), 'status_code', None)
                        if fb_status not in (404, 503) and not (fb_status == 429 and clip_job_active()):
                            raise
                if result is None:
                    raise last_err
            choice = result['choices'][0]
            return LLMResponse(
                content=choice['message']['content'],
                model=model,
                usage=result['usage'],
                finish_reason=choice['finish_reason'],
            )

        except Exception as e:
            from backend.core.job_budget import promote_if_budget_spent
            promote_if_budget_spent(e)
            _attach_gemini_error_body(e)
            if isinstance(e, (requests.Timeout, requests.ConnectionError, requests.HTTPError)):
                status, body = http_error_parts(e)
                transport = ProviderTransportError(type(e).__name__, http_status=status,
                                                   timed_out=isinstance(e, requests.Timeout))
                transport.body = body if status is not None else (
                    'timeout' if isinstance(e, requests.Timeout) else 'connection error')
                transport.retry_after = retry_after_from_error(e)
                e = transport
            logger.error(f"Gemini调用失败: {sanitize_exception_text(e)}")
            raise log_safe_exception(e) from None
    
    def test_connection(self) -> bool:
        """测试Gemini连接"""
        try:
            # 使用简单的测试提示
            response = self.call("测试", max_tokens=10)
            # 检查响应是否有效
            if response and str(response.content or "").strip():
                return True
            return False
        except Exception as e:
            logger.error(f"Gemini连接测试失败: {sanitize_exception_text(e)}")
            return False
    
    def get_available_models(self) -> List[ModelInfo]:
        """获取Gemini可用模型（内置常用名单；设置页会再按账号实时拉取）"""
        return _catalog_model_infos(ProviderType.GEMINI)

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
                "Content-Type": "application/json"
            }
            
            model = self.request_model()
            data = {
                "model": model,
                "messages": [{"role": "user", "content": full_input}],
                **{key: value for key, value in kwargs.items() if key != "stream"},
            }
            # Same idle cap as the other text calls, shortened while a clip job is running.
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
            # 使用简单的测试提示
            response = self.call("测试", max_tokens=10)
            # 检查响应是否有效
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
            _SIWC_CONNECTION_CODES = frozenset({
                "network_error",
                "stream_interrupted",
                "discovery_failed",
                "identity_verification_unavailable",
                "invalid_stream",
                "response_incomplete",
                "transport_error",
            })
            if exc.code in _SIWC_CONNECTION_CODES or (inferred_status is None and getattr(exc, "retryable", False)):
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


class LLMProviderFactory:
    """LLM提供商工厂"""
    
    _providers = {
        ProviderType.DASHSCOPE: DashScopeProvider,
        ProviderType.OPENAI: OpenAIProvider,
        ProviderType.CHATGPT_SUBSCRIPTION: ChatGPTSubscriptionProvider,
        ProviderType.GEMINI: GeminiProvider,
        ProviderType.SILICONFLOW: SiliconFlowProvider,
    }
    
    @classmethod
    def create_provider(cls, provider_type: ProviderType, api_key: str, model_name: str, **kwargs) -> LLMProvider:
        """创建提供商实例"""
        if provider_type not in cls._providers:
            raise ValueError(f"不支持的提供商类型: {provider_type}")
        
        provider_class = cls._providers[provider_type]
        return provider_class(api_key, model_name, **kwargs)
    
    @classmethod
    def get_all_available_models(cls) -> Dict[ProviderType, List[ModelInfo]]:
        """获取所有提供商的可用模型"""
        models = {}
        for provider_type, provider_class in cls._providers.items():
            try:
                # 创建临时实例来获取模型列表
                temp_provider = provider_class("dummy_key", "dummy_model")
                models[provider_type] = temp_provider.get_available_models()
            except Exception as e:
                logger.warning(f"无法获取{provider_type.value}的模型列表: {sanitize_exception_text(e)}")
                models[provider_type] = []
        return models

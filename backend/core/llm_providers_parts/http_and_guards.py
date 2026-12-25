"""HTTP client/proxy helpers, timeout budgets, thinking-mode guards, and token-param adapters."""
import re
import threading
import time
from typing import Any, Dict, Optional

from backend.core.failure_logging import failure_logger
from backend.core.llm_providers_parts.base import LLMResponse

logger = failure_logger("backend.core.llm_providers")


def _lp():
    from backend.core import llm_providers

    return llm_providers


OPENAI_OFFICIAL_BASE_URL = "https://api.openai.com/v1"
# 本地/自建 OpenAI 兼容服务（Ollama、vLLM、LM Studio 等）通常不校验 key，但 SDK 要求非空
OPENAI_COMPATIBLE_PLACEHOLDER_KEY = "EMPTY"
# 通义千问 OpenAI 兼容接口：中国站 / 国际站（alibabacloud.com 开通的 key 只能打国际站，#45）
DASHSCOPE_CN_COMPATIBLE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DASHSCOPE_INTL_COMPATIBLE_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"

# OpenAI SDK 默认读超时 600 秒、自动重试 2 次（超时也重试）。挑片外面还有一次「带原因重试」，
# 大纲走 call_with_retry 的 3 次，叠起来一个窗口最坏能等一个小时。这里写明超时，并把 SDK 自身的重试降到 1 次
# （保留对 429 / 5xx / 断线的一次退避重试），其余交给外层按业务语义重试。
LLM_READ_TIMEOUT_SEC = 600.0
LLM_CONNECT_TIMEOUT_SEC = 15.0
LLM_SDK_MAX_RETRIES = 1


def normalize_base_url(base_url: Optional[str]) -> str:
    """去掉空白与结尾的 `/`，空值返回空串（表示使用官方地址）"""
    return (base_url or "").strip().rstrip("/")


def is_local_url(url: Optional[str]) -> bool:
    """是否指向本机 / 局域网（Ollama、LM Studio、vLLM 常见部署位置）。

    这类地址绝不该走系统代理：macOS 上 httpx 会读系统代理设置（Clash / Surge 等），
    把 localhost 请求也送进代理，结果就是 502 / 超时，用户完全摸不着头脑。
    """
    if not url:
        return False
    try:
        import ipaddress
        from urllib.parse import urlparse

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
        return _lp()._openai_http_client(trust_env=False)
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
    "xindu.xyz",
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


def _thinking_rejection_key(base_url: Optional[str], model: Optional[str]) -> tuple[str, str]:
    bare = (model or "").strip().lower().rsplit("/", 1)[-1]
    return (normalize_base_url(base_url), bare)


def thinking_param_rejected(base_url: Optional[str], model: Optional[str]) -> bool:
    lp = _lp()
    key = _thinking_rejection_key(base_url, model)
    now = time.monotonic()
    with _thinking_rejection_lock:
        recorded = lp._THINKING_PARAM_REJECTED.get(key)
        if recorded is None:
            return False
        if now - recorded >= _THINKING_REJECTION_TTL_SEC:
            lp._THINKING_PARAM_REJECTED.pop(key, None)
            return False
        return True


def record_thinking_param_rejection(base_url: Optional[str], model: Optional[str]) -> None:
    lp = _lp()
    key = _thinking_rejection_key(base_url, model)
    if not key[0] and not key[1]:
        return
    with _thinking_rejection_lock:
        lp._THINKING_PARAM_REJECTED[key] = time.monotonic()


def clear_thinking_param_rejection_cache() -> None:
    lp = _lp()
    with _thinking_rejection_lock:
        lp._THINKING_PARAM_REJECTED.clear()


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

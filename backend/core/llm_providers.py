"""多模型提供商统一接口门面（组合 `llm_providers_parts/` 子模块）。"""
from typing import Dict, List

from backend.core import gemini_transport  # noqa: F401
from backend.core.failure_logging import failure_logger
from backend.core.llm_providers_parts.base import (  # noqa: F401
    LLMProvider,
    LLMResponse,
    ModelInfo,
    ProviderType,
    _catalog_model_infos,
)
from backend.core.llm_providers_parts.gemini import (  # noqa: F401
    _GEMINI_3X_LITE_FALLBACK,
    _GEMINI_3X_PRIMARY_FALLBACK,
    _GEMINI_3X_SECONDARY_FALLBACK,
    _GEMINI_FALLBACK_MODEL,
    _GEMINI_LITE_FALLBACK_MODEL,
    _GEMINI_RETIRED_PRESET_MODELS,
    GeminiProvider,
    _attach_gemini_error_body,
    _is_gemini_thinking_400,
    gemini_fallback_candidates,
    gemini_low_thinking_kwargs,
)
from backend.core.llm_providers_parts.http_and_guards import (  # noqa: F401
    _COMPLETION_TOKEN_MODEL,
    _KNOWN_THINKING_RELAY_HOSTS,
    _THINKING_REJECTION_TTL_SEC,
    DASHSCOPE_CN_COMPATIBLE_BASE_URL,
    DASHSCOPE_INTL_COMPATIBLE_BASE_URL,
    DEEPSEEK_COMPLETION_TOKEN_CAP,
    LLM_CONNECT_TIMEOUT_SEC,
    LLM_READ_TIMEOUT_SEC,
    LLM_SDK_MAX_RETRIES,
    OPENAI_COMPATIBLE_PLACEHOLDER_KEY,
    OPENAI_OFFICIAL_BASE_URL,
    QWEN_HYBRID_THINKING_MODELS,
    _budget_request_timeout,
    _has_system_proxy,
    _http_timeout,
    _is_proxy_connect_error,
    _native_llm_response,
    _ollama_thinking_chat_kwargs,
    _openai_http_client,
    _openai_timeout,
    _rejects_response_format_400,
    _rejects_thinking_param,
    _should_retry_direct_without_proxy,
    _strip_thinking_extra_body,
    _thinking_rejection_key,
    _thinking_rejection_lock,
    asks_for_max_completion_tokens,
    clear_thinking_param_rejection_cache,
    dashscope_chat_kwargs,
    deepseek_chat_kwargs,
    disables_qwen_thinking,
    guarded_chat_kwargs,
    http_chat_body,
    is_dashscope_endpoint,
    is_deepseek_endpoint,
    is_known_thinking_relay,
    is_local_url,
    is_official_openai,
    make_openai_http_client,
    normalize_base_url,
    record_thinking_param_rejection,
    relay_thinking_chat_kwargs,
    thinking_param_rejected,
    to_max_completion_tokens,
    token_param_kwargs,
    uses_max_completion_tokens,
)
from backend.core.llm_providers_parts.openai_compat import (  # noqa: F401
    _OLLAMA_EMBED_MARKERS,
    _OLLAMA_TAGS_TTL_SEC,
    OpenAIProvider,
    _fallback_model_for_404,
    _is_model_not_found_error,
    _match_ollama_installed_model,
    _ollama_installed_models,
    _ollama_origin,
)
from backend.core.llm_providers_parts.other_providers import (  # noqa: F401
    ChatGPTSubscriptionProvider,
    DashScopeProvider,
    SiliconFlowProvider,
)
from backend.core.llm_telemetry import sanitize_exception_text

logger = failure_logger(__name__)

# Shared process-level caches kept on the facade so tests can inspect/clear them directly.
_THINKING_PARAM_REJECTED: dict[tuple[str, str], float] = {}
_OLLAMA_TAGS_CACHE: Dict[str, tuple[float, tuple[str, ...]]] = {}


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
                temp_provider = provider_class("dummy_key", "dummy_model")
                models[provider_type] = temp_provider.get_available_models()
            except Exception as e:
                logger.warning(f"无法获取{provider_type.value}的模型列表: {sanitize_exception_text(e)}")
                models[provider_type] = []
        return models

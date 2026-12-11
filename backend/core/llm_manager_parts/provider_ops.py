"""Provider initialization, endpoint resolution, connection testing, and model listing."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..failure_logging import failure_logger
from ..llm_providers import ProviderType
from ..llm_telemetry import (
    hostname_of_base_url,
    log_safe_exception,
    sanitize_exception_text,
    sanitize_model,
)

logger = failure_logger("backend.core.llm_manager")

_API_KEY_FIELDS = {
    ProviderType.DASHSCOPE: "dashscope_api_key",
    ProviderType.OPENAI: "openai_api_key",
    ProviderType.GEMINI: "gemini_api_key",
    ProviderType.SILICONFLOW: "siliconflow_api_key",
}


def _mgr():
    from backend.core import llm_manager

    return llm_manager


def initialize_provider(mgr: Any) -> None:
    """初始化当前提供商"""
    mgr._init_error_type = None
    try:
        provider_type = ProviderType(mgr.settings.get("llm_provider", "dashscope"))
        model_name = mgr.settings.get("model_name", "qwen-plus")

        cloud_preset = mgr.settings.get("cloud_preset")
        if mgr.settings.get("llm_provider_preset"):
            api_key = ""
        elif cloud_preset:
            from backend.core.cloud_presets import CLOUD_PRESETS

            api_key = mgr.settings.get(CLOUD_PRESETS[cloud_preset].api_key_setting, "")
        else:
            api_key = mgr._get_api_key_for_provider(provider_type)
        provider_kwargs = mgr._get_provider_kwargs(provider_type)
        from backend.core.gemini_transport import is_official_gemini

        if is_official_gemini(mgr.settings.get("connection_provider"), provider_kwargs.get("base_url", "")):
            provider_type = ProviderType.GEMINI

        if (
            api_key
            or provider_type == ProviderType.CHATGPT_SUBSCRIPTION
            or (provider_type == ProviderType.OPENAI and provider_kwargs.get("base_url"))
        ):
            mgr.current_provider = _mgr().LLMProviderFactory.create_provider(
                provider_type, api_key or "", model_name, **provider_kwargs
            )
            logger.info(
                "已初始化%s提供商，模型: %s, base_url_host: %s",
                provider_type.value,
                sanitize_model(model_name),
                hostname_of_base_url(provider_kwargs.get("base_url")),
            )
        else:
            logger.warning(f"未找到{provider_type.value}的API密钥")
            mgr.current_provider = None

    except Exception as e:
        logger.error("初始化提供商失败: %s", sanitize_exception_text(e))
        mgr._init_error_type = type(e).__name__
        mgr.current_provider = None


def get_provider_kwargs(mgr: Any, provider_type: ProviderType) -> Dict[str, Any]:
    """提供商构造参数：OpenAI 兼容接口的 base_url；通义千问国际站也复用同一个字段（走兼容模式）"""
    if provider_type == ProviderType.CHATGPT_SUBSCRIPTION:
        base_url = (mgr.settings.get("openai_base_url") or "").strip()
        connection_id = (mgr.settings.get("siwc_connection_id") or "chatgpt_subscription").strip()
        return {
            "connection_id": connection_id,
            **({"base_url": base_url} if base_url else {}),
        }
    if provider_type == ProviderType.OPENAI:
        base_url = (mgr.settings.get("openai_base_url") or "").strip()
        from backend.core.custom_request_options import request_options

        options = request_options(getattr(mgr, "_custom_request_options", None) or {})
        if base_url or options:
            return {**({"base_url": base_url} if base_url else {}), **options}
    if provider_type == ProviderType.DASHSCOPE:
        base_url = (mgr.settings.get("dashscope_base_url") or "").strip()
        if base_url:
            return {"base_url": base_url, "mode": "compatible"}
    return {}


def openai_compatible_endpoint(mgr: Any) -> Optional[Dict[str, str]]:
    """当前文本模型对应的 OpenAI 兼容 Chat Completions 地址、key、模型。"""
    from backend.core.llm_providers import (
        DASHSCOPE_CN_COMPATIBLE_BASE_URL,
        OPENAI_OFFICIAL_BASE_URL,
        normalize_base_url,
    )

    mgr._reload_if_settings_changed()
    s = mgr.settings
    provider = s.get("llm_provider", "dashscope")
    model = (s.get("model_name") or "").strip()
    if provider == "openai":
        cloud_preset = s.get("cloud_preset")
        if s.get("llm_provider_preset"):
            key = ""
        elif cloud_preset:
            from backend.core.cloud_presets import CLOUD_PRESETS

            key = s.get(CLOUD_PRESETS[cloud_preset].api_key_setting, "")
        else:
            key = s.get("openai_api_key", "")
        base = normalize_base_url(s.get("openai_base_url")) or OPENAI_OFFICIAL_BASE_URL
    elif provider == "dashscope":
        key = s.get("dashscope_api_key", "")
        base = normalize_base_url(s.get("dashscope_base_url")) or DASHSCOPE_CN_COMPATIBLE_BASE_URL
    elif provider == "gemini":
        key = s.get("gemini_api_key", "")
        from backend.core.provider_endpoint import official_chat_url

        base = official_chat_url("gemini")
    elif provider == "siliconflow":
        from backend.core.model_catalog import SILICONFLOW_BASE_URL

        key = s.get("siliconflow_api_key", "")
        base = SILICONFLOW_BASE_URL
    else:
        return None
    if not model:
        return None
    return {
        "base_url": base,
        "api_key": key or "",
        "model": model,
        "provider": s.get("connection_provider") or provider,
    }


def get_api_key_for_provider(mgr: Any, provider_type: ProviderType) -> Optional[str]:
    """获取指定提供商的API密钥"""
    key_name = _API_KEY_FIELDS.get(provider_type)
    if key_name:
        return mgr.settings.get(key_name, "")
    return None


def set_provider(
    mgr: Any,
    provider_type: ProviderType,
    api_key: str,
    model_name: str,
    base_url: Optional[str] = None,
) -> None:
    """设置提供商"""
    try:
        provider_settings = {
            "llm_provider": provider_type.value,
            "model_name": model_name,
        }
        key_name = _API_KEY_FIELDS.get(provider_type)
        if key_name:
            provider_settings[key_name] = api_key
        if provider_type == ProviderType.OPENAI and base_url is not None:
            provider_settings["openai_base_url"] = base_url
        mgr.update_settings(provider_settings)
        logger.info("已切换到%s提供商，模型: %s", provider_type.value, sanitize_model(model_name))
    except Exception as e:
        logger.error("设置提供商失败: %s", sanitize_exception_text(e))
        raise log_safe_exception(e) from None


def test_provider_connection(
    provider_type: ProviderType, api_key: str, model_name: str, **provider_kwargs: Any
) -> bool:
    """测试提供商连接"""
    try:
        provider = _mgr().LLMProviderFactory.create_provider(
            provider_type, api_key, model_name, **provider_kwargs
        )
        return provider.test_connection()
    except Exception as e:
        logger.error(f"测试{provider_type.value}连接失败: {sanitize_exception_text(e)}")
        return False


def get_current_provider_info(mgr: Any) -> Dict[str, Any]:
    """获取当前提供商信息"""
    mgr._reload_if_settings_changed()
    provider_value = mgr.settings.get("llm_provider", "dashscope")
    try:
        provider_type = ProviderType(provider_value)
    except ValueError:
        return {"provider": provider_value, "model": None, "available": False}
    model_name = mgr.settings.get("model_name", "qwen-plus")
    preset = mgr.settings.get("llm_provider_preset")
    cloud_preset = mgr.settings.get("cloud_preset")
    info = {
        "provider": preset or cloud_preset or provider_type.value,
        "backend_provider": provider_type.value,
        "model": model_name,
        "available": mgr.current_provider is not None,
        "display_name": mgr._get_provider_display_name(provider_type),
    }
    if preset:
        from backend.core.local_presets import preset_display_name

        info["display_name"] = preset_display_name(preset) or info["display_name"]
    if cloud_preset:
        from backend.core.cloud_presets import cloud_preset_display_name

        info["display_name"] = cloud_preset_display_name(cloud_preset) or info["display_name"]
    base_url = mgr._get_provider_kwargs(provider_type).get("base_url")
    if base_url:
        info["base_url"] = base_url
    if mgr.settings.get("connection_provider"):
        info["provider"] = mgr.settings["connection_provider"]
        info["display_name"] = mgr.settings["connection_name"]
    if getattr(mgr, "_init_error_type", None) and mgr.current_provider is None:
        info["init_error_type"] = mgr._init_error_type
    return info


def get_provider_display_name(provider_type: ProviderType) -> str:
    """获取提供商显示名称"""
    display_names = {
        ProviderType.DASHSCOPE: "阿里通义千问",
        ProviderType.OPENAI: "OpenAI / 兼容接口",
        ProviderType.CHATGPT_SUBSCRIPTION: "ChatGPT 订阅",
        ProviderType.GEMINI: "Google Gemini",
        ProviderType.SILICONFLOW: "硅基流动",
    }
    return display_names.get(provider_type, provider_type.value)


def get_all_available_models() -> Dict[str, List[Dict[str, Any]]]:
    """获取所有可用模型"""
    all_models = _mgr().LLMProviderFactory.get_all_available_models()
    result = {}
    for provider_type, models in all_models.items():
        result[provider_type.value] = [
            {
                "name": model.name,
                "display_name": model.display_name,
                "max_tokens": model.max_tokens,
                "description": model.description,
            }
            for model in models
        ]
    return result

"""
LLM管理器 - 统一管理多个模型提供商（Facade，核心实现按职责拆至 llm_manager_parts/）
"""
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..services.config_sync_service import config_sync_service
from .failure_logging import failure_logger
from .llm_manager_parts import invocation as _invocation
from .llm_manager_parts import provider_ops as _provider_ops
from .llm_manager_parts import retry_failover as _retry_failover
from .llm_manager_parts import settings_loader as _settings
from .llm_manager_parts.invocation import _CallRoute
from .llm_providers import (
    LLMProvider,
    LLMProviderFactory,
    LLMResponse,
    ModelInfo,
    ProviderType,
)
from .llm_telemetry import (
    hostname_of_base_url,
    log_safe_exception,
    sanitize_exception_text,
    sanitize_model,
)

logger = failure_logger(__name__)

# Serialize refresh/snapshot only; network calls remain concurrent.
_settings_lock = threading.RLock()


class LLMManager:
    """LLM管理器"""

    _ENV_KEY_FALLBACKS = _settings.ENV_KEY_FALLBACKS

    def __init__(self, settings_file: Optional[Path] = None):
        self._sync_config_if_needed()
        self.settings_file = settings_file or self._get_default_settings_file()
        self.current_provider: Optional[LLMProvider] = None
        self._init_error_type: Optional[str] = None
        self._settings_mtime: Optional[tuple] = None
        self._settings_stat: Optional[tuple] = None
        self._settings_hash = None
        self.settings = self._load_settings()
        self._initialize_provider()

    def _current_settings_stat(self):
        return _settings.current_settings_stat(self)

    def _current_settings_mtime(self):
        return _settings.current_settings_mtime(self)

    def _current_settings_hash(self):
        return _settings.current_settings_hash(self)

    def _reload_if_settings_changed(self) -> None:
        return _settings.reload_if_settings_changed(self)

    def _snapshot_call_route(self) -> _CallRoute:
        return _invocation.snapshot_call_route(self)

    def _get_default_settings_file(self) -> Path:
        return _settings.get_default_settings_file()

    def _sync_config_if_needed(self):
        return _settings.sync_config_if_needed()

    def _load_settings(self) -> Dict[str, Any]:
        return _settings.load_settings(self)

    def _apply_local_preset(self, settings: Dict[str, Any]) -> None:
        return _settings.apply_local_preset(settings)

    def _apply_cloud_preset(self, settings: Dict[str, Any]) -> None:
        return _settings.apply_cloud_preset(settings)

    def _apply_env_fallbacks(self, settings: Dict[str, Any]) -> None:
        return _settings.apply_env_fallbacks(self, settings)

    def _file_specifies(self, *field_names: str) -> bool:
        return _settings.file_specifies(self, *field_names)

    def _save_settings(self):
        return _settings.save_settings(self)

    def _initialize_provider(self):
        return _provider_ops.initialize_provider(self)

    def _get_provider_kwargs(self, provider_type: ProviderType) -> Dict[str, Any]:
        return _provider_ops.get_provider_kwargs(self, provider_type)

    def get_processing_setting(self, name: str, default: Any = None) -> Any:
        """设置页「切片参数」（min_score_threshold / chunk_size / max_clips_per_collection），随 settings.json 热重载"""
        self._reload_if_settings_changed()
        value = self.settings.get(name)
        return default if value is None else value

    def openai_compatible_endpoint(self) -> Optional[Dict[str, str]]:
        return _provider_ops.openai_compatible_endpoint(self)

    def _get_api_key_for_provider(self, provider_type: ProviderType) -> Optional[str]:
        return _provider_ops.get_api_key_for_provider(self, provider_type)

    def update_settings(self, new_settings: Dict[str, Any]):
        """更新设置"""
        with _settings_lock:
            self.settings.update(new_settings)
            self._save_settings()
            self._initialize_provider()

    def set_provider(
        self,
        provider_type: ProviderType,
        api_key: str,
        model_name: str,
        base_url: Optional[str] = None,
    ):
        return _provider_ops.set_provider(self, provider_type, api_key, model_name, base_url=base_url)

    def _analysis_endpoint(self, route: _CallRoute) -> tuple[str, str, str]:
        return _invocation.analysis_endpoint(route)

    def _invoke_text(
        self,
        route: _CallRoute,
        prompt: str,
        input_data: Any,
        model_override,
        kwargs,
        *,
        retry_managed: bool = False,
    ) -> tuple[LLMResponse, str]:
        return _invocation.invoke_text(
            route,
            prompt,
            input_data,
            model_override,
            kwargs,
            retry_managed=retry_managed,
        )

    def _retry_missing_text_model(
        self,
        error: Exception,
        route: _CallRoute,
        prompt: str,
        input_data: Any,
        kwargs,
        *,
        asked: str,
        sent: str,
    ) -> tuple[LLMResponse, str]:
        return _invocation.retry_missing_text_model(
            self, error, route, prompt, input_data, kwargs, asked=asked, sent=sent
        )

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> str:
        return _invocation.call_text(self, prompt, input_data, **kwargs)

    def call_with_retry(
        self, prompt: str, input_data: Any = None, max_retries: int = 3, **kwargs
    ) -> str:
        return _retry_failover.call_with_retry(
            self, prompt, input_data, max_retries=max_retries, **kwargs
        )

    def note_same_provider_degrade(self) -> int:
        """hook: increment ``degrade_count`` when switching to the next candidate."""
        return note_same_provider_degrade()

    def test_provider_connection(
        self, provider_type: ProviderType, api_key: str, model_name: str, **provider_kwargs
    ) -> bool:
        return _provider_ops.test_provider_connection(provider_type, api_key, model_name, **provider_kwargs)

    def get_current_provider_info(self) -> Dict[str, Any]:
        return _provider_ops.get_current_provider_info(self)

    def _get_provider_display_name(self, provider_type: ProviderType) -> str:
        return _provider_ops.get_provider_display_name(provider_type)

    def get_all_available_models(self) -> Dict[str, List[Dict[str, Any]]]:
        return _provider_ops.get_all_available_models()

    def parse_json_response(self, response: str) -> Any:
        """解析JSON响应（保持与原LLMClient的兼容性）"""
        if not self.current_provider:
            raise ValueError("未配置LLM提供商")
        from ..utils.llm_client import LLMClient

        return LLMClient().parse_json_response(response)


def note_same_provider_degrade() -> int:
    """Increment the run/request ``degrade_count``. Safe if telemetry is absent."""
    try:
        from backend.core import llm_telemetry

        return llm_telemetry.increment_degrade_count()
    except Exception:  # noqa: BLE001 - telemetry must not break fallback
        return 0


def _llm_cache_path(prompt: str, input_data: Any) -> Optional[Path]:
    """AUTOCLIP_LLM_CACHE_DIR 设了才启用；CI / eval 回放用。"""
    root = os.getenv("AUTOCLIP_LLM_CACHE_DIR")
    if not root:
        return None
    payload = json.dumps({"p": prompt, "i": input_data}, ensure_ascii=False, sort_keys=True, default=str)
    return Path(root) / f"{hashlib.sha1(payload.encode('utf-8')).hexdigest()}.txt"


_llm_manager: Optional[LLMManager] = None


def get_llm_manager() -> LLMManager:
    """获取全局LLM管理器实例"""
    global _llm_manager
    if _llm_manager is None:
        _llm_manager = LLMManager()
    return _llm_manager


def initialize_llm_manager(settings_file: Optional[Path] = None) -> LLMManager:
    """初始化LLM管理器"""
    global _llm_manager
    _llm_manager = LLMManager(settings_file)
    return _llm_manager


__all__ = [
    "LLMManager",
    "LLMProvider",
    "LLMProviderFactory",
    "LLMResponse",
    "ModelInfo",
    "ProviderType",
    "_CallRoute",
    "_llm_cache_path",
    "_llm_manager",
    "_settings_lock",
    "config_sync_service",
    "get_llm_manager",
    "hostname_of_base_url",
    "initialize_llm_manager",
    "log_safe_exception",
    "note_same_provider_degrade",
    "sanitize_exception_text",
    "sanitize_model",
]

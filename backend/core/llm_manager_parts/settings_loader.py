"""Settings loading, hot-reload, preset resolution, and provider initialization."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict

from ..failure_logging import failure_logger
from ..llm_telemetry import sanitize_exception_text

logger = failure_logger("backend.core.llm_manager")

# Docker / 本地脚本模式没有设置页可用，只能靠环境变量（env.example 里也是这么写的），
# 但此前这里只读 settings.json，导致 API_DASHSCOPE_API_KEY 等变量形同虚设。
ENV_KEY_FALLBACKS: Dict[str, tuple[str, ...]] = {
    "dashscope_api_key": ("API_DASHSCOPE_API_KEY", "DASHSCOPE_API_KEY"),
    "openai_api_key": ("API_OPENAI_API_KEY", "OPENAI_API_KEY"),
    "gemini_api_key": ("API_GEMINI_API_KEY", "GEMINI_API_KEY"),
    "siliconflow_api_key": ("API_SILICONFLOW_API_KEY", "SILICONFLOW_API_KEY"),
    "deepseek_api_key": ("API_DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY"),
    "kimi_api_key": ("API_KIMI_API_KEY", "MOONSHOT_API_KEY", "KIMI_API_KEY"),
    "glm_api_key": ("API_GLM_API_KEY", "ZHIPU_API_KEY", "GLM_API_KEY"),
    "grok_api_key": ("API_GROK_API_KEY", "XAI_API_KEY", "GROK_API_KEY"),
    "infistar_api_key": ("API_INFISTAR_API_KEY", "INFISTAR_API_KEY"),
    "api88_api_key": ("API_API88_API_KEY", "API88_API_KEY"),
    "apimart_api_key": ("API_APIMART_API_KEY", "APIMART_API_KEY"),
    "cometapi_api_key": ("API_COMETAPI_API_KEY", "COMETAPI_API_KEY"),
    "novita_api_key": ("API_NOVITA_API_KEY", "NOVITA_API_KEY"),
    "poyo_api_key": ("API_POYO_API_KEY", "POYO_API_KEY"),
    "seed_api_key": ("API_SEED_API_KEY", "ARK_API_KEY", "VOLCENGINE_API_KEY", "DOUBAO_API_KEY"),
}


def _mgr():
    from backend.core import llm_manager

    return llm_manager


def current_settings_stat(mgr: Any):
    from backend.services.ai_model_settings import path as ai_path

    def stat_sig(path):
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size, st.st_ino, st.st_ctime_ns)
        except OSError:
            return None

    return (stat_sig(mgr.settings_file), stat_sig(ai_path()))


def current_settings_mtime(mgr: Any):
    return tuple(sig[0] if sig is not None else None for sig in mgr._current_settings_stat())


def current_settings_hash(mgr: Any):
    from backend.services.ai_model_settings import path as ai_path

    def digest(path):
        try:
            return hashlib.sha256(path.read_bytes()).digest()
        except OSError:
            return None

    return (digest(mgr.settings_file), digest(ai_path()))


def reload_if_settings_changed(mgr: Any) -> None:
    """设置页保存后 settings.json 会变；API 进程与 Celery worker 都要在下一次调用时拿到新配置，
    而不是等重启。先构建新配置与提供商再原子切换，避免并发读取看到空值；仅在明确配置无效（ValueError）
    时清空旧提供商防止继续调用已删除连接，瞬时读取异常（OSError）则保留上一个可用路由。"""
    with _mgr()._settings_lock:
        stat_sig = mgr._current_settings_stat()
        mtime = mgr._current_settings_mtime()
        prev_stat = getattr(mgr, "_settings_stat", None)
        if mtime != mgr._settings_mtime or (prev_stat is not None and stat_sig != prev_stat):
            logger.info("检测到 settings.json 变化，重新加载 LLM 配置")
            prev_provider = mgr.current_provider
            prev_settings = mgr.settings
            prev_identity = getattr(mgr, "_route_identity", None)
            prev_options = getattr(mgr, "_custom_request_options", None)
            prev_mtime = mgr._settings_mtime
            prev_hash = mgr._settings_hash
            try:
                new_settings = mgr._load_settings()
            except ValueError:
                # Explicitly broken/removed connection must not keep billing the previous provider.
                mgr.current_provider = None
                raise
            except OSError:
                # Transient disk/lock read error: keep the previously working route intact.
                mgr.current_provider = prev_provider
                mgr.settings = prev_settings
                mgr._route_identity = prev_identity
                mgr._custom_request_options = prev_options
                mgr._settings_mtime = prev_mtime
                mgr._settings_stat = prev_stat
                mgr._settings_hash = prev_hash
                raise
            mgr.settings = new_settings
            mgr._initialize_provider()


def get_default_settings_file() -> Path:
    """获取默认设置文件路径"""
    app_dir = os.getenv("AUTOCLIP_APP_DIR")
    if app_dir:
        return Path(app_dir) / "settings.json"

    # 与设置 API 写入的位置保持同一来源（path_utils.get_data_directory），
    # 否则设置页保存到 A、这里读 B，切换 provider 永远不生效
    try:
        from ..path_utils import get_data_directory

        return get_data_directory() / "settings.json"
    except Exception as e:  # noqa: BLE001
        logger.warning(f"无法通过 path_utils 定位 settings.json，回退到旧逻辑: {sanitize_exception_text(e)}")

    default_app_dir = Path.home() / "Library" / "Application Support" / "AutoClip"
    default_settings = default_app_dir / "settings.json"
    if default_settings.exists():
        return default_settings

    project_data_dir = Path(__file__).resolve().parent.parent.parent.parent / "data"
    project_settings = project_data_dir / "settings.json"
    if project_settings.exists():
        return project_settings

    return default_settings


def sync_config_if_needed() -> None:
    """检查并同步配置"""
    svc = _mgr().config_sync_service
    try:
        if svc.is_sync_needed():
            logger.info("检测到客户端配置更新，开始同步...")
            if svc.sync_from_client():
                logger.info("配置同步完成")
            else:
                logger.warning("配置同步失败")
    except Exception as e:
        logger.error(f"配置同步检查失败: {sanitize_exception_text(e)}")


def load_settings(mgr: Any) -> Dict[str, Any]:
    """加载设置"""
    default_settings = {
        "llm_provider": "dashscope",
        "dashscope_api_key": "",
        "openai_api_key": "",
        # OpenAI 兼容接口地址；空 = 官方。环境变量 OPENAI_BASE_URL 作为兜底
        "openai_base_url": os.getenv("OPENAI_BASE_URL", ""),
        # 通义千问国际站（dashscope-intl）；空 = 中国站。Docker 用 DASHSCOPE_BASE_URL
        "dashscope_base_url": os.getenv("DASHSCOPE_BASE_URL", ""),
        "gemini_api_key": "",
        "siliconflow_api_key": "",
        "deepseek_api_key": "",
        "kimi_api_key": "",
        "glm_api_key": "",
        "grok_api_key": "",
        "infistar_api_key": "",
        "api88_api_key": "",
        "apimart_api_key": "",
        "cometapi_api_key": "",
        "novita_api_key": "",
        "poyo_api_key": "",
        "seed_api_key": "",
        "model_name": "qwen-plus",
        "chunk_size": 5000,
        "min_score_threshold": 0.7,
        "max_clips_per_collection": 5,
    }

    if mgr.settings_file.exists():
        try:
            from backend.core.secret_store import unseal_secret

            data_dir = mgr.settings_file.parent
            with open(mgr.settings_file, "r", encoding="utf-8") as f:
                saved_settings = json.load(f)

                if "api" in saved_settings and "api_keys" in saved_settings["api"]:
                    api = saved_settings["api"]
                    api_keys = api["api_keys"]
                    default_settings.update(
                        {
                            "dashscope_api_key": unseal_secret(api_keys.get("dashscope", ""), data_dir=data_dir),
                            "openai_api_key": unseal_secret(api_keys.get("openai", ""), data_dir=data_dir),
                            "gemini_api_key": unseal_secret(api_keys.get("gemini", ""), data_dir=data_dir),
                            "siliconflow_api_key": unseal_secret(api_keys.get("siliconflow", ""), data_dir=data_dir),
                            "deepseek_api_key": unseal_secret(api_keys.get("deepseek", ""), data_dir=data_dir),
                            "kimi_api_key": unseal_secret(api_keys.get("kimi", ""), data_dir=data_dir),
                            "glm_api_key": unseal_secret(api_keys.get("glm", ""), data_dir=data_dir),
                            "grok_api_key": unseal_secret(api_keys.get("grok", ""), data_dir=data_dir),
                            "infistar_api_key": unseal_secret(api_keys.get("infistar", ""), data_dir=data_dir),
                            "api88_api_key": unseal_secret(api_keys.get("api88", ""), data_dir=data_dir),
                            "apimart_api_key": unseal_secret(api_keys.get("apimart", ""), data_dir=data_dir),
                            "cometapi_api_key": unseal_secret(api_keys.get("cometapi", ""), data_dir=data_dir),
                            "novita_api_key": unseal_secret(api_keys.get("novita", ""), data_dir=data_dir),
                            "poyo_api_key": unseal_secret(api_keys.get("poyo", ""), data_dir=data_dir),
                            "seed_api_key": unseal_secret(api_keys.get("seed", ""), data_dir=data_dir),
                            "model_name": api.get("api_model", "qwen-plus"),
                        }
                    )
                    if api.get("api_provider"):
                        default_settings["llm_provider"] = api["api_provider"]
                    if api.get("api_base_url"):
                        if default_settings["llm_provider"] == "dashscope":
                            default_settings["dashscope_base_url"] = api["api_base_url"]
                        else:
                            default_settings["openai_base_url"] = api["api_base_url"]
                    processing = saved_settings.get("processing") or {}
                    for src, dst in (
                        ("processing_min_score", "min_score_threshold"),
                        ("processing_chunk_size", "chunk_size"),
                        ("processing_max_clips", "max_clips_per_collection"),
                    ):
                        if processing.get(src) is not None:
                            default_settings[dst] = processing[src]
                else:
                    unsealed_flat = {
                        k: (unseal_secret(v, data_dir=data_dir) if k.endswith("_api_key") and isinstance(v, str) else v)
                        for k, v in saved_settings.items()
                    }
                    default_settings.update(unsealed_flat)

        except Exception as e:
            logger.warning(f"加载设置文件失败: {sanitize_exception_text(e)}")

    # The settings editor can migrate inactive, explicitly saved accounts. Do not
    # turn keys supplied only by the process environment into persisted accounts.
    mgr.stored_legacy_providers = tuple(
        field.removesuffix("_api_key")
        for field in mgr._ENV_KEY_FALLBACKS
        if isinstance(default_settings.get(field), str) and default_settings[field].strip()
    )
    mgr._apply_env_fallbacks(default_settings)
    mgr._apply_local_preset(default_settings)
    mgr._apply_cloud_preset(default_settings)
    route_identity: Dict[str, Any] = {}
    custom_request_options = {}
    from backend.services import ai_model_settings as ai

    try:
        configured = ai.load()
    except Exception:
        raise ValueError("已保存的模型配置需要修复，请到「设置 → 服务商与模型」修复并保存后再生成。") from None
    if configured is not None:
        binding = ai.require_analysis(configured)
        connection = ai.connection_for(configured, binding)
        endpoint = ai.chat_endpoint(connection, binding.model)
        from backend.core.custom_request_options import request_options
        from backend.services.studio.failure_identity import connection_identity

        route_identity = connection_identity(connection, binding.model)
        custom_request_options = request_options(endpoint)
        source = getattr(binding, "model_source", None) or getattr(binding, "source", None)
        if source not in ("preset", "user"):
            source = "user"
        default_settings.update(
            llm_provider="chatgpt_subscription" if connection.provider == "chatgpt_subscription" else "openai",
            cloud_preset=None,
            llm_provider_preset=None,
            openai_api_key=endpoint["api_key"],
            openai_base_url=endpoint["base_url"],
            siwc_connection_id=connection.id if connection.provider == "chatgpt_subscription" else "",
            model_name=binding.model,
            connection_provider=connection.provider,
            connection_name=connection.name,
            model_source=source,
            chunk_size=configured.chunk_size,
            min_score_threshold=configured.min_score_threshold,
            max_clips_per_collection=configured.max_clips_per_collection,
        )
        try:
            from backend.core.llm_concurrency import set_user_limit

            set_user_limit(
                configured.llm_max_concurrency,
                revision=configured.revision,
            )
        except Exception:  # noqa: BLE001 - provider loading remains authoritative on gate errors
            pass
    mgr._route_identity = route_identity  # kept off settings: settings.json is saved verbatim
    mgr._custom_request_options = custom_request_options  # header secrets must stay out of legacy settings
    # Failed loads must remain retryable; never mark a broken assignment as loaded.
    mgr._settings_stat = mgr._current_settings_stat()
    mgr._settings_mtime = tuple(sig[0] if sig is not None else None for sig in mgr._settings_stat)
    mgr._settings_hash = None
    return default_settings


def apply_local_preset(settings: Dict[str, Any]) -> None:
    """`ollama` / `lmstudio` 这类本地预设 → openai + 默认 base_url（见 core/local_presets.py）"""
    from backend.core.local_presets import LOCAL_PRESETS, resolve_provider

    provider, base_url, preset = resolve_provider(settings.get("llm_provider"), settings.get("openai_base_url"))
    settings["llm_provider"] = provider
    settings["llm_provider_preset"] = preset
    if preset:
        settings["openai_base_url"] = base_url
        if not settings.get("model_name") or settings.get("model_name") == "qwen-plus":
            default_model = LOCAL_PRESETS[preset].default_model
            if default_model:
                settings["model_name"] = default_model


def apply_cloud_preset(settings: Dict[str, Any]) -> None:
    """deepseek / seed / kimi / glm / grok / infistar → openai + 官方地址，用各家自己的 key。"""
    from backend.core.cloud_presets import resolve_cloud_preset
    from backend.core.model_catalog import curated_models, default_model_for

    resolved = resolve_cloud_preset(settings.get("llm_provider"), settings.get("openai_base_url"))
    settings["cloud_preset"] = None
    if not resolved:
        return
    _provider, base_url, preset = resolved
    settings["llm_provider"] = "openai"
    settings["cloud_preset"] = preset.key
    settings["openai_base_url"] = base_url
    current = (settings.get("model_name") or "").strip()
    own = curated_models(preset.key)
    if not own:
        if not current and preset.default_model:
            settings["model_name"] = preset.default_model
        return
    known = set(curated_models())
    if not current or current == "qwen-plus" or (current in known and current not in own):
        settings["model_name"] = preset.default_model or default_model_for(preset.key)


def apply_env_fallbacks(mgr: Any, settings: Dict[str, Any]) -> None:
    for setting_name, env_names in mgr._ENV_KEY_FALLBACKS.items():
        if settings.get(setting_name):
            continue
        for env_name in env_names:
            value = os.getenv(env_name, "").strip()
            if value:
                settings[setting_name] = value
                break

    file_has_provider = mgr._file_specifies("api_provider", "llm_provider")
    env_provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    if env_provider and not file_has_provider:
        settings["llm_provider"] = env_provider
    env_model = os.getenv("API_MODEL_NAME", "").strip() or os.getenv("LLM_MODEL", "").strip()
    if env_model and not mgr._file_specifies("api_model", "model_name"):
        settings["model_name"] = env_model


def file_specifies(mgr: Any, *field_names: str) -> bool:
    """settings.json（客户端嵌套格式或旧平铺格式）里是否显式写了某个字段"""
    try:
        if not mgr.settings_file.exists():
            return False
        with open(mgr.settings_file, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
    api = data.get("api", {}) if isinstance(data, dict) else {}
    return any(bool(api.get(name)) or bool(data.get(name)) for name in field_names)


def save_settings(mgr: Any) -> None:
    """保存设置"""
    mgr.settings_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(mgr.settings_file, "w", encoding="utf-8") as f:
            json.dump(mgr.settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"保存设置失败: {sanitize_exception_text(e)}")
        raise

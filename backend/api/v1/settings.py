"""
设置管理API端点
为Desktop客户端提供设置管理功能
"""

import os
import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional, Literal
from fastapi import APIRouter, HTTPException, Depends, Body, Query
from pydantic import BaseModel, ConfigDict, Field, validator

logger = logging.getLogger(__name__)

from backend import __version__
from backend.core.llm_telemetry import sanitize_exception_text
from backend.core.desktop_config import get_desktop_config, is_desktop_mode, DesktopConfig, save_desktop_config
from backend.core.settings_auth import require_settings_access

router = APIRouter(prefix="/settings", tags=["settings"], dependencies=[Depends(require_settings_access)])

from .settings_ollama import (  # noqa: E402, F401
    OllamaPullRequest,
    _pick_recommended_ollama_model,
    ollama_detect_local,
    ollama_pull_model,
    register_routes as _register_ollama_routes,
)
from .settings_privacy import (  # noqa: E402, F401
    AnalyticsConsent,
    AnalyticsIdentity,
    PrivacySettings,
    get_privacy,
    put_analytics_consent,
    put_analytics_identity,
    put_privacy,
    register_routes as _register_privacy_routes,
)
from .settings_subscriptions import (  # noqa: E402, F401
    SubscriptionDisconnectRequest,
    SubscriptionStartRequest,
    _emit_subscription_auth_event,
    cancel_chatgpt_subscription_sign_in,
    disconnect_chatgpt_subscription,
    get_chatgpt_subscription_status,
    poll_chatgpt_subscription_sign_in,
    register_routes as _register_subscription_routes,
    start_chatgpt_subscription_sign_in,
)

_register_ollama_routes(router)
_register_privacy_routes(router)
_register_subscription_routes(router)

from backend.services import ai_model_settings as ai_models
from backend.services import labs_settings, output_branding, output_captions


@router.get('/output-branding')
def get_output_branding():
    return output_branding.load_settings()


@router.put('/output-branding')
def set_output_branding(body: output_branding.BrandingSettings):
    return output_branding.save_settings(body)


@router.get('/output-captions')
def get_output_captions():
    return output_captions.load_settings()


@router.put('/output-captions')
def set_output_captions(body: output_captions.CaptionSettings):
    return output_captions.save_settings(body)


@router.get('/labs')
def get_labs_settings():
    return {
        **labs_settings.load_settings().model_dump(),
        'labs_ui_forced': labs_settings.is_labs_ui_forced(),
    }


@router.put('/labs')
def set_labs_settings(body: labs_settings.LabsSettings):
    return labs_settings.save_settings(body)


@router.get('/ai-models')
def get_ai_models():
    return ai_models.public(ai_models.for_editing())


@router.get('/sponsor-promo')
def get_sponsor_promo(
    trigger: Optional[Literal['startup', 'settings', 'interval', 'resume']] = None,
    after: int = 0,
    wait: float = 0,
    locale: Optional[str] = None,
):
    """Chooser order and service notices. Does not read or write model settings.

    ``wait`` is one bounded read for a revision newer than ``after``. It does not start another fetch.
    """
    from backend.core.sponsor_promo_client import get_client
    client = get_client()
    if wait > 0:
        return client.wait_for_change(after, min(wait, 3), locale=locale)
    return client.view(trigger=trigger or 'settings', locale=locale)


class ModelSettingsUpdate(ai_models.ModelSettings):
    edited_fields: set[str] | None = None


@router.put('/ai-models')
def put_ai_models(body: ModelSettingsUpdate):
    try:
        saved = ai_models.save(body, edited_fields=body.edited_fields)
        from backend.core import quota_precheck
        from backend.core.llm_concurrency import set_user_limit

        set_user_limit(
            saved.get('llm_max_concurrency', 4),
            revision=saved.get('revision'),
        )
        quota_precheck.clear_cache()
        return saved
    except ai_models.SettingsConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        from backend.core.log_redaction import redact_text
        raise HTTPException(status_code=422, detail=redact_text(str(exc))) from exc


class ConnectionModelsRequest(BaseModel):
    connection: ai_models.Connection
    refresh: bool = False


@router.post('/ai-models/discover')
async def discover_connection_models(body: ConnectionModelsRequest):
    from backend.core.model_registry import discover
    try:
        connection = ai_models.resolve_secret(body.connection, ai_models.for_editing())
        return await discover(connection, body.refresh)
    except ValueError as exc:
        from backend.core.log_redaction import redact_text
        raise HTTPException(status_code=422, detail=redact_text(str(exc))) from exc


class ConnectionTestRequest(BaseModel):
    connection: ai_models.Connection
    model: str = Field(min_length=1, max_length=200)
    vision: bool = False
    purpose: Literal['analysis', 'vision', 'cover', 'transcription'] = 'analysis'
    probe_kind: Literal['quick', 'trial'] = 'quick'
    language: Literal['zh', 'en'] = 'zh'



@router.post('/ai-models/fetch-list')
def fetch_connection_model_list(body: Any = Body(default=None)):
    """Custom-provider and settings 'fetch list': GET /models, intersect, backfill.

    Never returns keys, full URLs, or upstream response text.
    """
    from backend.services.provider_validation import fetch_list_for_connection
    try:
        request = ConnectionModelsRequest.model_validate(body)
        connection = ai_models.resolve_secret(request.connection, ai_models.for_editing())
        return fetch_list_for_connection(connection).as_api()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid provider connection") from exc
    except Exception:
        from backend.core.provider_model_fetch import FETCH_LIST_FAILED
        from backend.core.upstream_errors import hint_key_for
        return {
            'ok': False, 'success': False, 'models': [], 'recommended': {},
            'truncated': False, 'source': 'empty', 'error_type': 'unknown',
            'hint_key': hint_key_for('unknown'), 'message_key': FETCH_LIST_FAILED,
            'base_url_host': 'unknown',
        }


@router.post('/ai-models/test')
def test_connection_assignment(body: ConnectionTestRequest):
    from backend.services.provider_validation import validate_connection, validate_connection_with_probe
    source = None
    try:
        connection = ai_models.resolve_secret(body.connection, ai_models.for_editing())
        from backend.services.studio.failure_identity import config_source as _config_source
        source = _config_source(connection.provider, connection.base_url, body.model)
        if body.purpose in ('cover', 'transcription'):
            result = validate_connection(connection, body.model, purpose=body.purpose)
            if body.purpose == 'cover' and connection.image_base_url:
                # The normalised image endpoint must not replace the chat address.
                result.normalized_base_url = connection.base_url
        else:
            # F2: trial probe is analysis-only; vision path stays on quick then vision probe below.
            probe = body.probe_kind if body.purpose == 'analysis' else 'quick'
            result = validate_connection_with_probe(
                connection, body.model,
                purpose='analysis',
                probe_kind=probe,
                language=body.language,
            )
        if result.ok:
            from backend.core import quota_precheck
            quota_precheck.clear_cache()
        if (body.vision or body.purpose == 'vision') and body.purpose in ('analysis', 'vision') and result.ok:
            from backend.services.studio.vision_settings import test, VisionSettingsInput
            from backend.core.connection_test_codes import safe_http_status, vision_error_code
            from backend.core.failure_codes import UserFacingError
            from backend.services.studio.intelligence import VisionRequestError
            from backend.services.provider_validation import VISION_BLOCK_MESSAGE
            tested_model = (getattr(result, 'validated_model', '') or body.model).strip()
            endpoint = ai_models.chat_endpoint(connection, tested_model)
            from backend.services.studio.failure_identity import connection_identity
            from backend.services.studio.vision_settings import testing_identity
            # the tested connection's own identity, never inferred from its hostname.
            vision = None
            vision_status = None
            try:
                with testing_identity(connection_identity(connection, tested_model)):
                    vision_input = VisionSettingsInput(mode='custom', **endpoint)
                    if endpoint.get('auth_mode') == 'oauth_siwc':
                        vision = test(
                            vision_input,
                            auth_mode='oauth_siwc',
                            connection_id=str(endpoint.get('connection_id') or connection.id),
                        )
                    else:
                        vision = test(vision_input)
            except VisionRequestError as exc:
                vision_status = exc.http_status
                if (
                    exc.http_status in (401, 402, 403, 429)
                    or (exc.http_status is not None and 500 <= exc.http_status <= 599)
                    or exc.code in ('timeout', 'connection')
                ):
                    raise
            except (UserFacingError, ValueError):
                vision = {'ok': False}
            if not (isinstance(vision, dict) and (vision.get('success') or vision.get('ok'))):
                payload = result.as_api()
                rec = dict(payload.get('recommended') or {})
                vision_alts = [m for m in (rec.get('vision') or []) if m != tested_model]
                if not vision_alts:
                    from backend.core.provider_presets import candidates_for
                    pool = [m for m in candidates_for(connection.provider, 'vision') if m != tested_model]
                    if result.model_ids:
                        known = set(result.model_ids)
                        vision_alts = [m for m in pool if m in known][:3] or pool[:3]
                    else:
                        vision_alts = pool[:3]
                if vision_alts:
                    rec['vision'] = vision_alts
                payload.update(
                    success=False, ok=False, result='failed',
                    error_type='vision_unsupported', hint_key=VISION_BLOCK_MESSAGE,
                    error_code=vision_error_code(vision),
                    recommended=rec,
                    http_status=safe_http_status(vision_status), config_source=source,
                )
                return payload
        return {**result.as_api(), 'config_source': source}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        from backend.core.upstream_errors import classify_exception
        from backend.core.connection_test_codes import connection_test_error_code
        from backend.core.upstream_errors import network_kind_of, http_error_parts
        from backend.core.connection_test_codes import safe_http_status
        logger.warning(
            "Provider connection test hit unexpected exception: provider=%s exc=%s",
            body.connection.provider,
            type(exc).__name__,
        )
        classified = classify_exception(exc)
        status = http_error_parts(exc)[0]  # e.g. the visual probe's 401/429/503 (VisionRequestError.http_status)
        return {
            'success': False, 'ok': False, 'result': 'transient' if classified.retryable else 'failed',
            'error_type': classified.error_type.value, 'hint_key': classified.hint_key, 'models': [],
            'error_code': connection_test_error_code(classified.error_type.value, http_status=status, network_kind=network_kind_of(exc)),
            'http_status': safe_http_status(status), **({'config_source': source} if source else {}),
        }


class BasicSettings(BaseModel):
    """基础设置"""
    app_name: str = Field(default="AutoClip Desktop", description="应用名称")
    app_version: str = Field(default=__version__, description="应用版本")
    debug_mode: bool = Field(default=False, description="调试模式")
    auto_start: bool = Field(default=True, description="自动启动")


class ServiceSettings(BaseModel):
    """服务设置"""
    host: str = Field(default="127.0.0.1", description="服务主机")
    port: int = Field(default=8000, description="服务端口")
    max_memory_usage: int = Field(default=2048, description="最大内存使用(MB)")
    
    @validator('port')
    def validate_port(cls, v):
        if not 1024 <= v <= 65535:
            raise ValueError('端口号必须在1024-65535之间')
        return v
    
    @validator('max_memory_usage')
    def validate_memory(cls, v):
        if not 512 <= v <= 8192:
            raise ValueError('内存使用限制必须在512-8192MB之间')
        return v


class ApiKeys(BaseModel):
    """API密钥设置"""
    model_config = ConfigDict(hide_input_in_errors=True)
    dashscope: str = Field(default="", description="通义千问API密钥")
    openai: str = Field(default="", description="OpenAI API密钥")
    gemini: str = Field(default="", description="Gemini API密钥")
    siliconflow: str = Field(default="", description="SiliconFlow API密钥（已不再作为独立提供商，仅兼容旧配置）")
    deepseek: str = Field(default="", description="DeepSeek 官方 API密钥")
    kimi: str = Field(default="", description="Kimi / 月之暗面 API密钥")
    glm: str = Field(default="", description="智谱 GLM API密钥")
    grok: str = Field(default="", description="xAI Grok API密钥")
    infistar: str = Field(default="", description="Infistar 无限星河 API密钥")
    api88: str = Field(default="", description="88API API密钥")
    apimart: str = Field(default="", description="APIMart API密钥")
    cometapi: str = Field(default="", description="CometAPI API密钥")
    novita: str = Field(default="", description="Novita AI API密钥")
    poyo: str = Field(default="", description="PoYo AI API密钥")
    seed: str = Field(default="", description="火山方舟 Seed / 豆包 API密钥")
    jimeng_access: str = Field(default="", description="即梦AI访问密钥")
    jimeng_secret: str = Field(default="", description="即梦AI秘密密钥")


class ApiSettings(BaseModel):
    """API设置"""
    api_keys: ApiKeys = Field(default_factory=ApiKeys, description="API密钥")
    api_provider: str = Field(default="dashscope", description="当前 LLM 提供商（dashscope / openai / gemini / deepseek / seed / kimi / glm / grok / infistar / api88 / apimart，或本地预设 ollama / lmstudio）")
    api_base_url: str = Field(default="", description="OpenAI 兼容接口地址；provider=openai 时空为官方地址，本地预设为空时用预设默认地址")
    api_model: str = Field(default="qwen-plus", description="默认模型")
    api_max_tokens: int = Field(default=4096, description="最大Token数")
    api_timeout: int = Field(default=30, description="API超时时间(秒)")
    
    @validator('api_timeout')
    def validate_timeout(cls, v):
        if not 5 <= v <= 300:
            raise ValueError('API超时时间必须在5-300秒之间')
        return v


class ProcessingSettings(BaseModel):
    """处理设置"""
    processing_chunk_size: int = Field(default=5000, description="处理块大小")
    processing_min_score: float = Field(default=0.7, description="最小评分阈值")
    processing_max_clips: int = Field(default=5, description="合集最大切片数")
    processing_max_retries: int = Field(default=3, description="最大重试次数")
    
    @validator('processing_chunk_size')
    def validate_chunk_size(cls, v):
        if not 1000 <= v <= 10000:
            raise ValueError('处理块大小必须在1000-10000之间')
        return v
    
    @validator('processing_min_score')
    def validate_min_score(cls, v):
        if not 0.1 <= v <= 1.0:
            raise ValueError('最小评分阈值必须在0.1-1.0之间')
        return v


class LogSettings(BaseModel):
    """日志设置"""
    log_level: str = Field(default="INFO", description="日志级别")
    log_retention_days: int = Field(default=7, description="日志保留天数")
    
    @validator('log_level')
    def validate_log_level(cls, v):
        if v not in ['DEBUG', 'INFO', 'WARNING', 'ERROR']:
            raise ValueError('日志级别必须是DEBUG、INFO、WARNING或ERROR')
        return v
    
    @validator('log_retention_days')
    def validate_retention_days(cls, v):
        if not 1 <= v <= 30:
            raise ValueError('日志保留天数必须在1-30天之间')
        return v


class PathSettings(BaseModel):
    """路径设置"""
    data_directory: str = Field(description="数据目录")
    cache_directory: str = Field(description="缓存目录")
    temp_directory: str = Field(description="临时目录")


class UpdateDataDirRequest(BaseModel):
    """更新数据目录请求"""
    new_data_directory: str = Field(description="新的数据目录路径")
    migrate: bool = Field(default=True, description="是否迁移旧目录数据")


class DesktopSettings(BaseModel):
    """完整的Desktop设置"""
    basic: BasicSettings = Field(default_factory=BasicSettings)
    service: ServiceSettings = Field(default_factory=ServiceSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    processing: ProcessingSettings = Field(default_factory=ProcessingSettings)
    logs: LogSettings = Field(default_factory=LogSettings)
    paths: Optional[PathSettings] = Field(default=None, description="路径设置")


def check_desktop_mode(relaxed: bool = False):
    """检查是否在Desktop模式
    relaxed=True 时放宽限制，允许内测安装包/开发环境调用（返回告警但不阻断）。

    只有真正依赖桌面壳 / 本机文件系统的端点才需要它（数据目录迁移、备份恢复、导入导出、客户端配置同步）。
    读写 settings.json、测试连接、查询当前提供商这类配置端点在 Docker / 本地脚本模式下同样有效：
    settings.json 落在 `get_data_directory()`，API 进程与 Celery worker 都按 mtime 热重载。
    以前这些端点也被拦成 400，Docker 用户只能改 .env（issue #100）。
    """
    if not is_desktop_mode():
        if relaxed:
            return False
        raise HTTPException(status_code=400, detail="此端点仅在Desktop模式下可用")


def _effective_llm_settings() -> Dict[str, Any]:
    """LLM 管理器实际生效的 provider / model / base_url（settings.json 优先，其次环境变量）。
    取不到时返回空 dict，调用方回退到默认值。"""
    try:
        from backend.core.llm_manager import get_llm_manager
        return get_llm_manager().get_current_provider_info()
    except Exception as e:  # noqa: BLE001
        logger.debug("读取 LLM 管理器状态失败，设置页使用默认值: %s", sanitize_exception_text(type(e).__name__))
        return {}


def _mask_api_key(key: str) -> str:
    raw = (key or "").strip()
    if not raw:
        return ""
    if len(raw) <= 8:
        return "*" * len(raw)
    return f"{raw[:4]}…{raw[-4:]}"


def _is_masked_api_key(value: str, existing: str = "") -> bool:
    """True when incoming value is a masked placeholder rather than a real new secret."""
    v = (value or "").strip()
    if not v:
        return False
    if existing and v == _mask_api_key(existing):
        return True
    if "…" in v or "..." in v or "•" in v or "****" in v:
        return True
    return set(v) <= {"*"}


def _mask_settings_keys(settings: DesktopSettings) -> DesktopSettings:
    """Return a copy of DesktopSettings with every API key field masked (never plaintext)."""
    masked_keys = {
        field_name: _mask_api_key(getattr(settings.api.api_keys, field_name, "") or "")
        for field_name in ApiKeys.model_fields
    }
    return settings.model_copy(
        update={
            "api": settings.api.model_copy(
                update={"api_keys": ApiKeys(**masked_keys)}
            )
        }
    )


def _merge_preserved_api_keys(incoming: DesktopSettings, existing: DesktopSettings) -> DesktopSettings:
    """Preserve real stored secrets when PUT submits masked values back from the client."""
    merged_keys: Dict[str, str] = {}
    for field_name in ApiKeys.model_fields:
        new_val = getattr(incoming.api.api_keys, field_name, "") or ""
        old_val = getattr(existing.api.api_keys, field_name, "") or ""
        if _is_masked_api_key(new_val, old_val):
            merged_keys[field_name] = old_val
        else:
            merged_keys[field_name] = new_val
    return incoming.model_copy(
        update={
            "api": incoming.api.model_copy(
                update={"api_keys": ApiKeys(**merged_keys)}
            )
        }
    )


def _write_settings_atomic(settings_file: Path, data: Dict[str, Any]) -> None:
    """Atomically write settings.json with 0600 permissions."""
    import uuid
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    temp = settings_file.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(temp, settings_file)
    finally:
        temp.unlink(missing_ok=True)


def _raw_disk_sealed_api_keys(settings_file: Path) -> Dict[str, str]:
    """Return on-disk sealed envelopes for settings.json api.api_keys fields."""
    from backend.core.secret_store import is_sealed

    if not settings_file.exists():
        return {}
    try:
        doc = json.loads(settings_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    api = doc.get("api") if isinstance(doc, dict) else None
    keys = api.get("api_keys") if isinstance(api, dict) else None
    if not isinstance(keys, dict):
        return {}
    return {
        k: v for k, v in keys.items()
        if isinstance(k, str) and isinstance(v, str) and is_sealed(v)
    }


def _seal_settings_dict(
    data: Dict[str, Any],
    data_dir: Path,
    *,
    preserved_unreadable: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Return a shallow-copied settings dict with all non-empty api.api_keys sealed."""
    from backend.core.secret_store import seal_secret

    api = data.get("api")
    if not isinstance(api, dict) or not isinstance(api.get("api_keys"), dict):
        return data
    sealed_keys: Dict[str, Any] = {}
    for k, v in api["api_keys"].items():
        if isinstance(v, str) and v:
            sealed_keys[k] = seal_secret(v, data_dir=data_dir)
        elif preserved_unreadable and k in preserved_unreadable:
            sealed_keys[k] = preserved_unreadable[k]
        else:
            sealed_keys[k] = v
    return {**data, "api": {**api, "api_keys": sealed_keys}}


def _load_raw_settings() -> DesktopSettings:
    """Load unmasked DesktopSettings from settings.json or environment/config defaults (strictly read-only)."""
    from backend.core.secret_store import is_sealed, unseal_secret

    config = get_desktop_config()
    settings_file = config.paths.data_dir / "settings.json"
    logger.debug("设置文件存在: %s", settings_file.exists())

    if settings_file.exists():
        try:
            with open(settings_file, 'r', encoding='utf-8') as f:
                saved_settings = json.load(f)
            api_section = saved_settings.get("api") if isinstance(saved_settings, dict) else None
            raw_keys = api_section.get("api_keys") if isinstance(api_section, dict) else None
            if isinstance(raw_keys, dict):
                unsealed_keys: Dict[str, Any] = {
                    k: (unseal_secret(v, data_dir=settings_file.parent) if isinstance(v, str) and is_sealed(v) else v)
                    for k, v in raw_keys.items()
                }
                unsealed_doc = {
                    **saved_settings,
                    "api": {**api_section, "api_keys": unsealed_keys},
                }
            else:
                unsealed_doc = saved_settings
            return DesktopSettings(**unsealed_doc)
        except Exception as e:
            logger.warning("读取设置文件失败，回退到默认配置: %s", sanitize_exception_text(type(e).__name__))

    effective = _effective_llm_settings()
    paths = PathSettings(
        data_directory=str(config.paths.data_dir),
        cache_directory=str(config.paths.cache_dir),
        temp_directory=str(config.paths.temp_dir),
    )
    return DesktopSettings(
        basic=BasicSettings(
            app_name=config.app_name,
            app_version=config.app_version,
            debug_mode=config.debug_mode,
            auto_start=True,
        ),
        service=ServiceSettings(
            host=config.host,
            port=config.port,
            max_memory_usage=config.max_memory_usage,
        ),
        api=ApiSettings(
            api_keys=ApiKeys(
                dashscope=config.dashscope_api_key,
                openai=config.openai_api_key,
                gemini=config.gemini_api_key,
                siliconflow=config.siliconflow_api_key,
                deepseek=os.getenv("API_DEEPSEEK_API_KEY", ""),
                kimi=os.getenv("API_KIMI_API_KEY", ""),
                glm=os.getenv("API_GLM_API_KEY", ""),
                grok=os.getenv("API_GROK_API_KEY", ""),
                infistar=os.getenv("API_INFISTAR_API_KEY", ""),
                api88=os.getenv("API_API88_API_KEY", "") or os.getenv("API88_API_KEY", ""),
                apimart=os.getenv("API_APIMART_API_KEY", "") or os.getenv("APIMART_API_KEY", ""),
                cometapi=os.getenv("API_COMETAPI_API_KEY", ""),
                novita=os.getenv("API_NOVITA_API_KEY", ""),
                poyo="",
                seed=os.getenv("API_SEED_API_KEY", "") or os.getenv("ARK_API_KEY", ""),
                jimeng_access=getattr(config, "jimeng_access_key", "") or "",
                jimeng_secret=getattr(config, "jimeng_secret_key", "") or "",
            ),
            api_provider=effective.get("provider") or "dashscope",
            api_base_url=effective.get("base_url") or "",
            api_model=effective.get("model") or config.default_model,
            api_max_tokens=config.max_tokens,
            api_timeout=config.timeout,
        ),
        processing=ProcessingSettings(
            processing_chunk_size=config.chunk_size,
            processing_min_score=config.min_score_threshold,
            processing_max_clips=config.max_clips_per_collection,
            processing_max_retries=config.max_retries,
        ),
        logs=LogSettings(
            log_level=config.log_level,
            log_retention_days=config.log_retention_days,
        ),
        paths=paths,
    )


@router.get("/", response_model=DesktopSettings)
async def get_settings():
    """获取所有设置（API Key 统一脱敏，永不返回明文密钥）"""
    try:
        return _mask_settings_keys(_load_raw_settings())
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取设置失败: {sanitize_exception_text(e)}")


@router.post("/paths/data-directory", response_model=Dict[str, Any])
def update_data_directory(
    payload: Optional[UpdateDataDirRequest] = Body(default=None),
    new_path: Optional[str] = Query(default=None, description="新的数据目录路径（兼容旧查询参数）"),
    migrate_data: bool = Query(default=True, description="是否迁移旧目录数据（兼容旧查询参数）"),
):
    """更新数据目录（可选迁移数据）。同时兼容 JSON Body 与查询参数调用。"""
    target_path = payload.new_data_directory if payload is not None else new_path
    migrate = payload.migrate if payload is not None else migrate_data
    if not target_path or not target_path.strip():
        raise HTTPException(status_code=422, detail="缺少目标数据目录路径 (new_data_directory / new_path)")

    is_desktop = check_desktop_mode(relaxed=True)
    try:
        config = get_desktop_config()
        result = config.set_data_dir(Path(target_path), migrate_from_old=migrate)
        paths = {
            "data_directory": str(config.paths.data_dir),
            "cache_directory": str(config.paths.cache_dir),
            "temp_directory": str(config.paths.temp_dir),
            "database_url": config.paths.database_url,
        }
        resp = {
            "message": "数据目录更新成功",
            "new_path": str(config.paths.data_dir),
            "result": result,
            "paths": paths,
        }
        if not is_desktop:
            resp["warning"] = "当前非Desktop模式，但已更新路径配置"
        return resp
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新数据目录失败: {str(e)}")

@router.get("/paths/data-directory")
async def get_data_directory_info():
    """获取数据目录信息"""
    check_desktop_mode()
    
    try:
        from backend.core.desktop_config import get_data_dir_info
        
        return get_data_dir_info()
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取数据目录信息失败: {str(e)}")

@router.delete("/")
async def clear_settings(
    config: DesktopConfig = Depends(get_desktop_config)
):
    """清除所有设置"""
    try:
        # 重置配置为默认值
        config.dashscope_api_key = ""
        config.openai_api_key = ""
        config.gemini_api_key = ""
        config.siliconflow_api_key = ""
        config.jimeng_access_key = ""
        config.jimeng_secret_key = ""
        
        # 保存配置
        save_desktop_config(config)
        
        return {"message": "设置已清除", "success": True}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清除设置失败: {str(e)}")

class TestApiRequest(BaseModel):
    provider: str
    api_key: str = ""
    base_url: Optional[str] = None   # 仅 openai：兼容接口地址
    model: Optional[str] = None      # 用哪个模型发测试请求（兼容接口必须是服务端真有的模型名）

@router.post("/test-api")
async def test_api_connection(request: TestApiRequest):
    """测试API连接"""
    try:
        from backend.core.llm_providers import normalize_base_url, OPENAI_OFFICIAL_BASE_URL
        from backend.core.local_presets import resolve_provider
        from backend.core.cloud_presets import resolve_cloud_preset
        # ollama / lmstudio 预设 → openai + 默认地址
        requested_provider = request.provider
        cloud = resolve_cloud_preset(request.provider, request.base_url)
        if cloud:
            resolved_provider, resolved_base_url, _preset = cloud
        else:
            resolved_provider, resolved_base_url, _preset = resolve_provider(request.provider, request.base_url)
        request.provider = resolved_provider
        custom_base_url = normalize_base_url(resolved_base_url) if request.provider == "openai" else ""
        if custom_base_url == OPENAI_OFFICIAL_BASE_URL:
            custom_base_url = ""

        # 官方服务才做 key 格式校验；自建 OpenAI 兼容服务（Ollama / vLLM 等）常常不需要 key
        if not custom_base_url:
            if not request.api_key or len(request.api_key.strip()) < 10:
                return {
                    "success": False,
                    "error": "API Key为空或过短，请检查输入",
                    "provider": request.provider
                }
            if request.provider in ["dashscope", "openai"] and not request.api_key.startswith("sk-"):
                return {
                    "success": False,
                    "error": f"{request.provider} API Key格式可能不正确，通常以'sk-'开头",
                    "provider": request.provider
                }

        model_kwargs = {"model_name": request.model} if request.model else {}
        
        # 根据提供商测试API连接
        if request.provider == "dashscope":
            from backend.core.llm_providers import DashScopeProvider
            # 国际站地址走兼容模式（#45）；空 = 中国站 native SDK
            dashscope_base_url = normalize_base_url(request.base_url) or None
            provider_instance = DashScopeProvider(api_key=request.api_key, base_url=dashscope_base_url, **model_kwargs)
        elif request.provider == "openai":
            from backend.core.llm_providers import OpenAIProvider
            provider_instance = OpenAIProvider(api_key=request.api_key, base_url=custom_base_url or None, **model_kwargs)
        elif request.provider == "gemini":
            from backend.core.llm_providers import GeminiProvider
            provider_instance = GeminiProvider(api_key=request.api_key, **model_kwargs)
        elif request.provider == "siliconflow":
            from backend.core.llm_providers import SiliconFlowProvider
            provider_instance = SiliconFlowProvider(api_key=request.api_key, **model_kwargs)
        else:
            raise HTTPException(status_code=400, detail="不支持的API提供商")
        
        # 测试连接（放到线程池避免阻塞 asyncio 事件循环和 /health 探针）
        from starlette.concurrency import run_in_threadpool
        test_result = await run_in_threadpool(provider_instance.test_connection)
        
        if test_result:
            return {
                "success": True,
                "message": "API连接测试成功",
                "provider": requested_provider
            }
        else:
            # 提供更详细的错误信息
            error_msg = f"API连接测试失败"
            if request.provider == "dashscope":
                error_msg += "。请检查API Key是否正确，DashScope API Key通常以'sk-'开头"
            elif request.provider == "openai" and custom_base_url:
                error_msg += f"。请检查接口地址 {custom_base_url} 是否可达、模型名是否存在，以及该服务是否需要 API Key"
            elif request.provider == "openai":
                error_msg += "。请检查API Key是否正确，OpenAI API Key通常以'sk-'开头"
            elif request.provider == "gemini":
                error_msg += "。请检查API Key是否正确"
            elif request.provider == "siliconflow":
                error_msg += "。请检查API Key是否正确"
            
            return {
                "success": False,
                "error": error_msg,
                "provider": request.provider
            }
            
    except Exception as e:
        logger.error("API连接测试异常: %s", sanitize_exception_text(type(e).__name__))
        return {
            "success": False,
            "error": f"API连接测试失败: {str(e)}",
            "provider": request.provider
        }

@router.put("/", response_model=Dict[str, Any])
async def update_settings(settings: DesktopSettings):
    """更新设置（传入掩码占位值时自动保留已存真实 API Key）"""
    try:
        existing = _load_raw_settings()
        settings = _merge_preserved_api_keys(settings, existing)
        config = get_desktop_config()
        
        # 更新配置
        config.debug_mode = settings.basic.debug_mode
        config.host = settings.service.host
        config.port = settings.service.port
        config.max_memory_usage = settings.service.max_memory_usage
        
        # 更新API设置
        config.dashscope_api_key = settings.api.api_keys.dashscope
        config.openai_api_key = settings.api.api_keys.openai
        config.gemini_api_key = settings.api.api_keys.gemini
        config.siliconflow_api_key = settings.api.api_keys.siliconflow
        config.default_model = settings.api.api_model
        config.max_tokens = settings.api.api_max_tokens
        config.timeout = settings.api.api_timeout
        
        # 更新处理设置
        config.chunk_size = settings.processing.processing_chunk_size
        config.min_score_threshold = settings.processing.processing_min_score
        config.max_clips_per_collection = settings.processing.processing_max_clips
        config.max_retries = settings.processing.processing_max_retries
        
        # 更新日志设置
        config.log_level = settings.logs.log_level
        
        # 保存设置到文件（API Key 加密落盘，权限 0600；若原盘密文因暂时无法解封而读空且本次未填新值，则原样保留原密文）
        settings_file = config.paths.data_dir / "settings.json"
        disk_sealed = _raw_disk_sealed_api_keys(settings_file)
        preserved_unreadable = {
            field_name: envelope
            for field_name, envelope in disk_sealed.items()
            if not (getattr(existing.api.api_keys, field_name, "") or "")
            and not (getattr(settings.api.api_keys, field_name, "") or "")
        }
        _write_settings_atomic(
            settings_file,
            _seal_settings_dict(
                settings.dict(),
                settings_file.parent,
                preserved_unreadable=preserved_unreadable,
            ),
        )

        # 让本进程的 LLM 管理器立刻切到新 provider / base_url / 模型（worker 进程靠 mtime 自动重载）
        try:
            from backend.core.llm_manager import get_llm_manager
            get_llm_manager()._reload_if_settings_changed()
        except Exception as e:  # noqa: BLE001
            logger.warning("刷新 LLM 管理器失败（下次调用时会自动重载）: %s", sanitize_exception_text(type(e).__name__))
        
        # 重要：保存主配置文件，确保API key等关键配置被持久化
        from backend.core.desktop_config import save_desktop_config
        if not save_desktop_config(config):
            raise HTTPException(status_code=500, detail="保存主配置文件失败")
        
        return {"message": "设置更新成功", "settings_file": str(settings_file)}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新设置失败: {str(e)}")


def _saved_provider_api_key(settings: DesktopSettings, provider: str) -> str:
    keys = settings.api.api_keys
    return {
        "dashscope": keys.dashscope,
        "openai": keys.openai,
        "gemini": keys.gemini,
        "siliconflow": keys.siliconflow,
        "deepseek": keys.deepseek,
        "kimi": keys.kimi,
        "glm": keys.glm,
        "grok": keys.grok,
        "infistar": keys.infistar,
        "api88": keys.api88,
        "apimart": keys.apimart,
        "cometapi": keys.cometapi,
        "novita": keys.novita,
        "poyo": keys.poyo,
        "seed": keys.seed,
    }.get((provider or "").strip().lower(), "") or ""


@router.get("/available-models")
async def get_available_models(
    provider: str = "",
    base_url: str = "",
    api_key: str = "",
    refresh: bool = False,
):
    """
    云端提供商的模型下拉。

    没密钥时返回内置常用名单；有密钥（请求参数或已保存的 settings）时
    打服务商 `/models`，把账号此刻能用的型号合并进来。`refresh=1` 跳过缓存。
    """
    try:
        from backend.core.model_catalog import list_available_models

        key = (api_key or "").strip()
        if not key and provider:
            try:
                settings = _load_raw_settings()
                key = _saved_provider_api_key(settings, provider).strip()
            except Exception:  # noqa: BLE001
                key = ""
        result = await list_available_models(
            provider=provider,
            api_key=key,
            base_url=base_url,
            refresh=refresh,
        )
        # 旧调用方只认 {models: {provider: [{name, ...}]}}；新字段并排返回
        legacy = {
            name: [{"name": model, "display_name": model} for model in models]
            for name, models in result.catalog.items()
        }
        payload = result.as_dict()
        payload["models_by_provider"] = legacy
        return payload
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取模型列表失败: {sanitize_exception_text(e)}")


@router.get("/local-presets")
async def get_local_presets():
    """本地模型预设（Ollama / LM Studio）：默认地址、默认模型、提示文案。"""
    from backend.core.local_presets import presets_as_dicts
    return {"presets": presets_as_dicts()}


@router.get("/provider-quality")
def get_provider_quality():
    """Static success and latency tiers. No live provider or PostHog request."""
    from backend.core.provider_quality import public_payload
    return public_payload()


@router.get("/compatible-models")
async def list_compatible_models(base_url: str = "", provider: str = "openai", api_key: str = ""):
    """
    列出一个 OpenAI 兼容服务（Ollama / LM Studio / vLLM…）实际提供的模型（GET {base_url}/models）。
    设置页选本地预设时用它填模型下拉，免得用户手敲 `qwen2.5:7b` 这种名字。
    """
    from backend.core.local_presets import resolve_provider
    from backend.core.llm_providers import normalize_base_url, is_local_url
    _provider, resolved_base_url, _preset = resolve_provider(provider, base_url)
    url = normalize_base_url(resolved_base_url)
    if not url:
        raise HTTPException(status_code=400, detail="缺少 base_url")
    try:
        from starlette.concurrency import run_in_threadpool
        from backend.core.provider_model_fetch import list_account_models
        key = (api_key or "").strip()
        result = await run_in_threadpool(
            list_account_models,
            base_url=url,
            api_key=key,
            provider=provider or "openai",
            auth="none" if is_local_url(url) and not key else "api_key",
        )
        return {
            "reachable": result.ok,
            "base_url": url,
            "models": result.models,
            "error": result.hint_key if not result.ok else None,
            "hint_key": result.hint_key,
            "error_type": result.error_type,
            "message_key": result.message_key,
            "recommended": result.recommended,
            "truncated": result.truncated,
            "base_url_host": result.base_url_host,
        }
    except Exception:  # noqa: BLE001
        from backend.core.upstream_errors import hint_key_for
        return {
            "reachable": False, "base_url": url, "models": [],
            "error": hint_key_for("connection"), "hint_key": hint_key_for("connection"),
            "error_type": "connection",
        }


@router.get("/current-provider")
async def get_current_provider():
    """获取当前提供商信息"""
    try:
        # 以 LLM 管理器的实际状态为准（它读的就是设置页保存的 settings.json），
        # 而不是固定返回 dashscope——那会让设置页每次打开都"跳回"通义千问。
        from backend.core.llm_manager import get_llm_manager
        info = get_llm_manager().get_current_provider_info()
        display_name = info.get("display_name") or info.get("provider") or "阿里通义千问"
        provider_info = {
            "provider": info.get("provider") or "dashscope",
            "model": info.get("model") or "qwen-plus",
            "available": bool(info.get("available")),
            "display_name": display_name,
            "description": f"{display_name} 模型服务",
        }
        if info.get("base_url"):
            provider_info["base_url"] = info["base_url"]
        
        return provider_info
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取当前提供商信息失败: {str(e)}")

"""
设置管理API端点
为Desktop客户端提供设置管理功能
"""

import os
import json
import shutil
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List, Literal
from fastapi import APIRouter, HTTPException, UploadFile, File, Depends, Body, Query
from pydantic import BaseModel, ConfigDict, Field, validator

logger = logging.getLogger(__name__)

from backend import __version__
from backend.core.llm_telemetry import sanitize_exception_text
from backend.core.desktop_config import get_desktop_config, is_desktop_mode, DesktopConfig, save_desktop_config
from backend.services.config_sync_service import config_sync_service
from pathlib import Path

router = APIRouter(prefix="/settings", tags=["settings"])

from backend.services import ai_model_settings as ai_models
from backend.services import output_branding, output_captions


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



class OllamaPullRequest(BaseModel):
    """One-click pull for the T3 recommended local models."""
    model: str = Field(min_length=1, max_length=200)
    base_url: str = Field(default='http://127.0.0.1:11434/v1', max_length=500)


_OLLAMA_EMBED_RE = ('embed', 'bge-', 'rerank', 'nomic-')
_OLLAMA_PREFERRED_PREFIXES = ('qwen3.5', 'qwen3', 'qwen2.5', 'gemma4', 'gemma3', 'deepseek', 'llama3')


def _pick_recommended_ollama_model(models: list[str], *, low_spec: bool = False) -> Optional[str]:
    from backend.core.hardware_profile import ollama_model_fits_low_spec

    chat_models = [m for m in models if not any(tok in m.lower() for tok in _OLLAMA_EMBED_RE)]
    if low_spec:
        chat_models = [m for m in chat_models if ollama_model_fits_low_spec(m)]
    if not chat_models:
        return None
    for prefix in _OLLAMA_PREFERRED_PREFIXES:
        for m in chat_models:
            if m.lower().startswith(prefix):
                return m
    return chat_models[0]


@router.get('/ollama/detect')
def ollama_detect_local(base_url: str = Query(default='http://127.0.0.1:11434/v1', max_length=500)):
    """Fast local-only probe (800ms) for a running Ollama daemon and its installed models."""
    from urllib.parse import urlparse
    import httpx
    from backend.core import hardware_profile
    from backend.core.llm_providers import is_local_url

    hw = hardware_profile.detect()
    raw_base = (base_url or '').strip() or 'http://127.0.0.1:11434/v1'
    if not is_local_url(raw_base):
        raise HTTPException(status_code=400, detail='Ollama detect only allowed for local addresses')
    parsed = urlparse(raw_base if '://' in raw_base else 'http://' + raw_base)
    host = parsed.hostname or '127.0.0.1'
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    root = f"{parsed.scheme or 'http'}://{host}:{port}"
    if raw_base.rstrip('/').endswith('/v1'):
        root = raw_base.rstrip('/')[:-3].rstrip('/') or root
    normalized_v1 = root.rstrip('/') + '/v1'
    try:
        with httpx.Client(timeout=0.8, trust_env=False) as client:
            resp = client.get(root.rstrip('/') + '/api/tags')
            if resp.status_code != 200:
                return {
                    'available': False,
                    'base_url': normalized_v1,
                    'models': [],
                    'recommended_model': None,
                    'low_spec': hw['low_spec'],
                    'ram_tier': hw['ram_tier'],
                }
            data = resp.json() if resp.content else {}
    except Exception:  # noqa: BLE001 - local daemon not running is normal
        return {
            'available': False,
            'base_url': normalized_v1,
            'models': [],
            'recommended_model': None,
            'low_spec': hw['low_spec'],
            'ram_tier': hw['ram_tier'],
        }
    names: list[str] = []
    for item in (data.get('models') if isinstance(data, dict) else []) or []:
        if isinstance(item, dict) and isinstance(item.get('name'), str) and item['name'].strip():
            names.append(item['name'].strip())
    return {
        'available': True,
        'base_url': normalized_v1,
        'models': names,
        'recommended_model': _pick_recommended_ollama_model(names, low_spec=hw['low_spec']),
        'low_spec': hw['low_spec'],
        'ram_tier': hw['ram_tier'],
    }


@router.post('/ollama/pull')
def ollama_pull_model(body: OllamaPullRequest):
    """Proxy Ollama ``POST /api/pull`` as SSE progress events.

    Never returns keys. Body lines are ``data: {json}\\n\\n`` with
    ``status`` / ``completed`` / ``total`` / ``done`` / ``error`` only.
    """
    import json as _json
    from urllib.parse import urlparse
    import httpx
    from fastapi.responses import StreamingResponse
    from backend.core.llm_providers import is_local_url

    model = body.model.strip()
    if not model or any(ch in model for ch in ('\n', '\r', ' ')):
        raise HTTPException(status_code=422, detail='Invalid model name')
    raw_base = (body.base_url or '').strip() or 'http://127.0.0.1:11434/v1'
    try:
        parsed = urlparse(raw_base if '://' in raw_base else 'http://' + raw_base)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail='Invalid base_url') from exc
    if not is_local_url(raw_base):
        raise HTTPException(status_code=400, detail='Ollama pull only allowed for local addresses')
    host = parsed.hostname or '127.0.0.1'
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    # Ollama native API lives on the root, not /v1.
    root = f"{parsed.scheme or 'http'}://{host}:{port}"
    if raw_base.rstrip('/').endswith('/v1'):
        root = raw_base.rstrip('/')[:-3].rstrip('/') or root

    def events():
        url = root.rstrip('/') + '/api/pull'
        try:
            with httpx.stream('POST', url, json={'name': model, 'stream': True},
                              timeout=None, trust_env=False) as response:
                if response.status_code >= 400:
                    yield f"data: {_json.dumps({'error': 'pull_failed', 'status': response.status_code}, ensure_ascii=False)}\n\n"
                    return
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        payload = _json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(payload, dict):
                        continue
                    out = {}
                    if isinstance(payload.get('status'), str):
                        out['status'] = payload['status'][:120]
                    if isinstance(payload.get('completed'), int):
                        out['completed'] = payload['completed']
                    if isinstance(payload.get('total'), int):
                        out['total'] = payload['total']
                    if payload.get('done') is True or payload.get('status') == 'success':
                        out['done'] = True
                    if isinstance(payload.get('error'), str):
                        out['error'] = payload['error'][:200]
                    yield f"data: {_json.dumps(out, ensure_ascii=False)}\n\n"
                    if out.get('done') or out.get('error'):
                        return
        except httpx.HTTPError as exc:
            yield f"data: {_json.dumps({'error': 'unreachable', 'status': str(exc)[:120]}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})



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
                vision_alts = [m for m in (rec.get('vision') or []) if m != effective_model]
                if not vision_alts:
                    from backend.core.provider_presets import candidates_for
                    pool = [m for m in candidates_for(connection.provider, 'vision') if m != effective_model]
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


class PrivacySettings(BaseModel):
    crash_reports: bool = True


@router.get("/privacy")
async def get_privacy():
    """崩溃报告与统计开关（桌面数据目录 privacy.json）。

    ``analytics`` is the backend opt-out. The UI must not rewrite it from an
    implicit local default. ``distinct_id`` is the anonymous id already stored,
    so a launch-frozen SDK id cannot clobber a newer one.
    """
    from backend.core.sentry_setup import crash_reports_enabled
    from backend.services.studio.qa.telemetry import _analytics_allowed, stored_distinct_id
    return {
        "crash_reports": crash_reports_enabled(),
        "analytics": _analytics_allowed(),
        "distinct_id": stored_distinct_id(),
    }


class AnalyticsIdentity(BaseModel):
    distinct_id: str = Field(min_length=8, max_length=200)


@router.put("/analytics-identity")
async def put_analytics_identity(body: AnalyticsIdentity):
    """Remember the UI's anonymous PostHog id. Backend QA events reuse it."""
    from backend.services.studio.qa.telemetry import remember_distinct_id
    if not remember_distinct_id(body.distinct_id):
        raise HTTPException(status_code=422, detail="invalid distinct_id")
    return {"ok": True}


class AnalyticsConsent(BaseModel):
    enabled: bool


@router.put("/analytics-consent")
async def put_analytics_consent(body: AnalyticsConsent):
    """The UI analytics switch. Off: backend Sentry stops attaching user.id in every process
    (before_send rereads privacy.json); this process's scope user is cleared now."""
    from backend.core.sentry_setup import clear_anonymous_user, sync_anonymous_user, write_privacy
    from backend.services.studio.qa.telemetry import set_runtime_analytics_off
    if not body.enabled:
        # stop collection in this process (API + worker threads) and drop the Sentry
        # identity BEFORE touching disk; a failed write leaves it off.
        # (known limit): the runtime flag is in-process only. Standalone worker
        # processes (e.g. a separate Celery/CLI worker) learn the preference solely by
        # re-reading privacy.json, so if the disk write below fails they cannot be reached
        # and keep the last persisted value until the write succeeds (the UI keeps retrying OFF).
        set_runtime_analytics_off(True)
        clear_anonymous_user()
    try:
        write_privacy(analytics=body.enabled)
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=500 if isinstance(exc, OSError) else 400,
                            detail="隐私设置保存失败" if isinstance(exc, OSError) else str(exc)) from exc
    if body.enabled:
        set_runtime_analytics_off(False)
    sync_anonymous_user()
    return {"enabled": body.enabled}


@router.put("/privacy")
async def put_privacy(body: PrivacySettings):
    from backend.core.sentry_setup import write_privacy, crash_reports_enabled, init_sentry
    try:
        write_privacy(crash_reports=body.crash_reports)
        if body.crash_reports:
            init_sentry(os.getenv("AUTOCLIP_MODE", "web"))
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return PrivacySettings(crash_reports=crash_reports_enabled())


@router.get("/desktop-mode")
async def check_desktop_mode_endpoint():
    """检查是否在桌面模式 - 供前端调用"""
    return {
        "is_desktop_mode": is_desktop_mode(),
        "environment": {
            "AUTOCLIP_DESKTOP_MODE": os.getenv("AUTOCLIP_DESKTOP_MODE"),
            "AUTOCLIP_MODE": os.getenv("AUTOCLIP_MODE"),
            "TAURI_PLATFORM": os.getenv("TAURI_PLATFORM"),
        }
    }


def _effective_llm_settings() -> Dict[str, Any]:
    """LLM 管理器实际生效的 provider / model / base_url（settings.json 优先，其次环境变量）。
    取不到时返回空 dict，调用方回退到默认值。"""
    try:
        from backend.core.llm_manager import get_llm_manager
        return get_llm_manager().get_current_provider_info()
    except Exception as e:  # noqa: BLE001
        logger.debug("读取 LLM 管理器状态失败，设置页使用默认值: %s", sanitize_exception_text(type(e).__name__))
        return {}


@router.get("/", response_model=DesktopSettings)
async def get_settings():
    """获取所有设置"""
    try:
        config = get_desktop_config()
        
        # 尝试从保存的设置文件中读取
        settings_file = config.paths.data_dir / "settings.json"
        logger.debug("设置文件存在: %s", settings_file.exists())
        
        if settings_file.exists():
            try:
                with open(settings_file, 'r', encoding='utf-8') as f:
                    saved_settings = json.load(f)
                
                # 验证并返回保存的设置
                settings = DesktopSettings(**saved_settings)
                return settings
            except Exception as e:
                # 如果读取失败，回退到默认配置
                logger.warning("读取设置文件失败，回退到默认配置: %s", sanitize_exception_text(type(e).__name__))

        # 还没保存过 settings.json：Docker / 脚本模式的提供商、模型、base_url 来自环境变量
        # （LLM_PROVIDER / API_MODEL_NAME / OPENAI_BASE_URL），设置页首屏应如实反映，而不是固定显示通义千问
        effective = _effective_llm_settings()
        
        # 构建路径设置
        paths = PathSettings(
            data_directory=str(config.paths.data_dir),
            cache_directory=str(config.paths.cache_dir),
            temp_directory=str(config.paths.temp_dir)
        )
        
        # 构建完整设置
        settings = DesktopSettings(
            basic=BasicSettings(
                app_name=config.app_name,
                app_version=config.app_version,
                debug_mode=config.debug_mode,
                auto_start=True  # 默认值
            ),
            service=ServiceSettings(
                host=config.host,
                port=config.port,
                max_memory_usage=config.max_memory_usage
            ),
            api=ApiSettings(
                api_keys=ApiKeys(
                    dashscope=config.dashscope_api_key,
                    openai=config.openai_api_key,
                    gemini=config.gemini_api_key,
                    siliconflow=config.siliconflow_api_key,
                    deepseek="",
                    kimi="",
                    glm="",
                    grok="",
                    infistar="",
                    api88="",
                    apimart="",
                    cometapi="",
                    novita="",
                    poyo="",
                    seed="",
                    jimeng_access="",  # 默认值
                    jimeng_secret=""   # 默认值
                ),
                api_provider=effective.get("provider") or "dashscope",
                api_base_url=effective.get("base_url") or "",
                api_model=effective.get("model") or config.default_model,
                api_max_tokens=config.max_tokens,
                api_timeout=config.timeout
            ),
            processing=ProcessingSettings(
                processing_chunk_size=config.chunk_size,
                processing_min_score=config.min_score_threshold,
                processing_max_clips=config.max_clips_per_collection,
                processing_max_retries=config.max_retries
            ),
            logs=LogSettings(
                log_level=config.log_level,
                log_retention_days=config.log_retention_days
            ),
            paths=paths
        )
        
        return settings
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取设置失败: {str(e)}")


@router.post("/paths/data-directory")
async def update_data_directory(
    new_path: str,
    migrate_data: bool = True
):
    """更新数据目录"""
    check_desktop_mode()
    
    try:
        from backend.core.desktop_config import set_data_dir
        
        result = set_data_dir(new_path, migrate_data)
        
        if result["success"]:
            return {
                "message": result["message"],
                "new_path": result["new_path"],
                "migrated_files": result.get("migrated_files", []),
                "failed_files": result.get("failed_files", [])
            }
        else:
            raise HTTPException(status_code=400, detail=result["error"])
            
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
        
        # 测试连接
        test_result = provider_instance.test_connection()
        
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
    """更新设置"""
    try:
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
        
        # 保存设置到文件
        settings_file = config.paths.data_dir / "settings.json"
        with open(settings_file, 'w', encoding='utf-8') as f:
            json.dump(settings.dict(), f, indent=2, ensure_ascii=False)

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


@router.post("/reset")
async def reset_settings():
    """重置设置为默认值"""
    try:
        config = get_desktop_config()
        
        # 删除设置文件
        settings_file = config.paths.data_dir / "settings.json"
        if settings_file.exists():
            settings_file.unlink()
        
        # 重新加载默认配置
        config._settings = None
        config._paths = None
        
        return {"message": "设置已重置为默认值"}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"重置设置失败: {str(e)}")


@router.post("/paths/data-directory", response_model=Dict[str, Any])
async def update_data_directory(payload: UpdateDataDirRequest):
    """更新数据目录（可选迁移数据）。供首次运行向导或设置页调用。"""
    is_desktop = check_desktop_mode(relaxed=True)
    try:
        config = get_desktop_config()
        result = config.set_data_dir(Path(payload.new_data_directory), migrate_from_old=payload.migrate)

        # 同步返回新的路径配置
        paths = {
            "data_directory": str(config.paths.data_dir),
            "cache_directory": str(config.paths.cache_dir),
            "temp_directory": str(config.paths.temp_dir),
            "database_url": config.paths.database_url,
        }

        resp = {"message": "数据目录更新成功", "result": result, "paths": paths}
        if not is_desktop:
            resp["warning"] = "当前非Desktop模式，但已更新路径配置"
        return resp
    except Exception as e:
        # 返回更详细的错误，帮助定位权限/路径/占用等问题
        return {
            "message": "更新数据目录失败，但已跳过（内测模式）",
            "error": str(e),
            "hint": "请确认目标目录可写且未被系统限制，必要时选择用户主目录下的路径",
        }


@router.post("/export")
async def export_settings():
    """导出设置"""
    check_desktop_mode()
    
    try:
        config = get_desktop_config()
        settings = await get_settings()
        
        # 创建导出文件
        export_file = config.paths.data_dir / "autoclip-settings-export.json"
        with open(export_file, 'w', encoding='utf-8') as f:
            json.dump(settings.dict(), f, indent=2, ensure_ascii=False)
        
        return {
            "message": "设置导出成功",
            "export_file": str(export_file),
            "download_url": f"/api/v1/settings/download/{export_file.name}"
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出设置失败: {str(e)}")


@router.post("/import")
async def import_settings(file: UploadFile = File(...)):
    """导入设置"""
    check_desktop_mode()
    
    try:
        # 读取上传的文件
        content = await file.read()
        settings_data = json.loads(content.decode('utf-8'))
        
        # 验证设置格式
        settings = DesktopSettings(**settings_data)
        
        # 更新设置
        result = await update_settings(settings)
        
        return {
            "message": "设置导入成功",
            "imported_settings": settings.dict()
        }
        
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="设置文件格式错误")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导入设置失败: {str(e)}")


# 删除重复的test_api_connection函数


@router.get("/validation")
async def validate_settings():
    """验证当前设置"""
    try:
        config = get_desktop_config()
        validation_result = config.validate_config()
        
        return {
            "valid": validation_result["valid"],
            "errors": validation_result.get("errors", []),
            "warnings": validation_result.get("warnings", []),
            "recommendations": []
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"设置验证失败: {str(e)}")


@router.get("/backup")
async def backup_settings():
    """备份设置"""
    check_desktop_mode()
    
    try:
        config = get_desktop_config()
        backup_dir = config.paths.data_dir / "backups"
        backup_dir.mkdir(exist_ok=True)
        
        # 创建备份
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = backup_dir / f"settings_backup_{timestamp}.json"
        
        settings = await get_settings()
        with open(backup_file, 'w', encoding='utf-8') as f:
            json.dump(settings.dict(), f, indent=2, ensure_ascii=False)
        
        return {
            "message": "设置备份成功",
            "backup_file": str(backup_file),
            "backup_time": timestamp
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"备份设置失败: {str(e)}")


@router.get("/backups")
async def list_backups():
    """列出所有备份"""
    check_desktop_mode()
    
    try:
        config = get_desktop_config()
        backup_dir = config.paths.data_dir / "backups"
        
        if not backup_dir.exists():
            return {"backups": []}
        
        backups = []
        for backup_file in backup_dir.glob("settings_backup_*.json"):
            stat = backup_file.stat()
            backups.append({
                "filename": backup_file.name,
                "path": str(backup_file),
                "size": stat.st_size,
                "created_time": stat.st_ctime,
                "modified_time": stat.st_mtime
            })
        
        # 按创建时间排序
        backups.sort(key=lambda x: x["created_time"], reverse=True)
        
        return {"backups": backups}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取备份列表失败: {str(e)}")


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
                settings = await get_settings()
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


@router.post("/restore/{backup_filename}")
async def restore_backup(backup_filename: str):
    """从备份恢复设置"""
    check_desktop_mode()
    
    try:
        config = get_desktop_config()
        backup_file = config.paths.data_dir / "backups" / backup_filename
        
        if not backup_file.exists():
            raise HTTPException(status_code=404, detail="备份文件不存在")
        
        # 读取备份文件
        with open(backup_file, 'r', encoding='utf-8') as f:
            settings_data = json.load(f)
        
        # 验证并恢复设置
        settings = DesktopSettings(**settings_data)
        result = await update_settings(settings)
        
        return {
            "message": "设置恢复成功",
            "restored_from": backup_filename,
            "restored_settings": settings.dict()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"恢复设置失败: {str(e)}")


@router.post("/sync-config")
async def sync_config():
    """手动同步客户端配置到后端"""
    check_desktop_mode()
    
    try:
        if config_sync_service.sync_from_client():
            return {
                "status": "success",
                "message": "配置同步成功"
            }
        else:
            return {
                "status": "error",
                "message": "配置同步失败"
            }
    except Exception as e:
        return {
            "status": "error",
            "message": f"配置同步失败: {str(e)}"
        }


@router.get("/config-status")
async def get_config_status():
    """获取配置同步状态"""
    check_desktop_mode()
    
    try:
        client_time = config_sync_service.get_client_config_timestamp()
        backup_time = config_sync_service.get_backup_config_timestamp()
        sync_needed = config_sync_service.is_sync_needed()
        
        return {
            "client_config_exists": client_time is not None,
            "backup_config_exists": backup_time is not None,
            "client_config_time": client_time,
            "backup_config_time": backup_time,
            "sync_needed": sync_needed,
            "client_config_path": str(config_sync_service.client_config_path),
            "backup_config_path": str(config_sync_service.backup_config_path)
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"获取配置状态失败: {str(e)}"
        }


# ---------------------------------------------------------------------------
# Sign in with ChatGPT (SIWC) desktop subscription OAuth endpoints
# ---------------------------------------------------------------------------

class SubscriptionStartRequest(BaseModel):
    connection_id: str = Field(default="chatgpt_subscription", min_length=1, max_length=100)


class SubscriptionDisconnectRequest(BaseModel):
    connection_id: str = Field(default="chatgpt_subscription", min_length=1, max_length=100)


def _emit_subscription_auth_event(outcome: str, error_code: str = "") -> None:
    """Emit privacy-safe subscription auth telemetry (no email, sub, or token)."""
    try:
        from backend.services.studio.qa.telemetry import emit
        props: dict[str, Any] = {
            "provider": "chatgpt_subscription",
            "outcome": outcome,
        }
        if outcome == "error" and error_code:
            props["error_code"] = error_code[:64]
        emit("subscription_auth_finished", props)
    except Exception:  # noqa: BLE001
        pass


@router.get("/subscriptions/chatgpt/status")
def get_chatgpt_subscription_status(connection_id: str = "chatgpt_subscription"):
    from backend.services import chatgpt_siwc
    return chatgpt_siwc.get_status(connection_id)


@router.post("/subscriptions/chatgpt/start")
def start_chatgpt_subscription_sign_in(body: Optional[SubscriptionStartRequest] = None):
    from backend.services import chatgpt_siwc
    from backend.services.studio.features import flag_enabled, resolve_features
    if not flag_enabled(resolve_features(), "chatgpt_subscription_v1"):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "disabled",
                "message": "ChatGPT subscription sign-in is temporarily unavailable.",
            },
        )
    conn_id = (body.connection_id if body else "chatgpt_subscription").strip() or "chatgpt_subscription"
    try:
        return chatgpt_siwc.begin_sign_in(conn_id)
    except chatgpt_siwc.SIWCError as exc:
        _emit_subscription_auth_event("error", exc.code)
        status = 503 if exc.code in ("keychain_unavailable", "callback_port_unavailable", "discovery_failed") else 400
        raise HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message}) from None


@router.get("/subscriptions/chatgpt/status/{attempt_id}")
def poll_chatgpt_subscription_sign_in(attempt_id: str):
    from backend.services import chatgpt_siwc
    result = chatgpt_siwc.poll_sign_in(attempt_id)
    status = result.get("status")
    if status == "connected":
        _emit_subscription_auth_event("success")
    elif status == "cancelled":
        _emit_subscription_auth_event("cancelled")
    elif status in ("error", "expired"):
        _emit_subscription_auth_event("error", str(result.get("reason") or status))
    return result


@router.post("/subscriptions/chatgpt/cancel/{attempt_id}")
def cancel_chatgpt_subscription_sign_in(attempt_id: str):
    from backend.services import chatgpt_siwc
    _emit_subscription_auth_event("cancelled")
    return chatgpt_siwc.cancel_sign_in(attempt_id)


@router.post("/subscriptions/chatgpt/disconnect")
def disconnect_chatgpt_subscription(body: Optional[SubscriptionDisconnectRequest] = None):
    from backend.services import chatgpt_siwc
    conn_id = (body.connection_id if body else "chatgpt_subscription").strip() or "chatgpt_subscription"
    return chatgpt_siwc.disconnect(conn_id)

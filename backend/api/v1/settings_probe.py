"""Model discovery, model catalog listing, and connectivity probe endpoints for /api/v1/settings."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.core.llm_telemetry import sanitize_exception_text
from backend.services import ai_model_settings as ai_models

from .settings_schemas import (
    ConnectionModelsRequest,
    ConnectionTestRequest,
    DesktopSettings,
    TestApiRequest,
)

logger = logging.getLogger(__name__)


async def discover_connection_models(body: ConnectionModelsRequest):
    from backend.core.model_registry import discover
    try:
        connection = ai_models.resolve_secret(body.connection, ai_models.for_editing())
        return await discover(connection, body.refresh)
    except ValueError as exc:
        from backend.core.log_redaction import redact_text
        raise HTTPException(status_code=422, detail=redact_text(str(exc))) from exc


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


def test_connection_assignment(body: ConnectionTestRequest):
    from backend.services.provider_validation import (
        validate_connection,
        validate_connection_with_probe,
    )
    source = None
    try:
        connection = ai_models.resolve_secret(body.connection, ai_models.for_editing())
        from backend.services.studio.failure_identity import (
            config_source as _config_source,
        )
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
            from backend.core.connection_test_codes import (
                safe_http_status,
                vision_error_code,
            )
            from backend.core.failure_codes import UserFacingError
            from backend.services.provider_validation import VISION_BLOCK_MESSAGE
            from backend.services.studio.failure_identity import connection_identity
            from backend.services.studio.intelligence import VisionRequestError
            from backend.services.studio.vision_settings import (
                VisionSettingsInput,
                test,
                testing_identity,
            )
            tested_model = (getattr(result, 'validated_model', '') or body.model).strip()
            endpoint = ai_models.chat_endpoint(connection, tested_model)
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
        from backend.core.connection_test_codes import (
            connection_test_error_code,
            safe_http_status,
        )
        from backend.core.upstream_errors import (
            classify_exception,
            http_error_parts,
            network_kind_of,
        )
        logger.warning(
            "Provider connection test hit unexpected exception: provider=%s exc=%s",
            body.connection.provider,
            type(exc).__name__,
        )
        classified = classify_exception(exc)
        status = http_error_parts(exc)[0]
        return {
            'success': False, 'ok': False, 'result': 'transient' if classified.retryable else 'failed',
            'error_type': classified.error_type.value, 'hint_key': classified.hint_key, 'models': [],
            'error_code': connection_test_error_code(
                classified.error_type.value,
                http_status=status,
                network_kind=network_kind_of(exc),
            ),
            'http_status': safe_http_status(status), **({'config_source': source} if source else {}),
        }


async def test_api_connection(request: TestApiRequest):
    """测试API连接"""
    try:
        from backend.core.cloud_presets import resolve_cloud_preset
        from backend.core.llm_providers import (
            OPENAI_OFFICIAL_BASE_URL,
            normalize_base_url,
        )
        from backend.core.local_presets import resolve_provider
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
                    "error_type": "invalid_key",
                    "error_code": "empty_key" if not (request.api_key or "").strip() else "invalid_key",
                    "provider": requested_provider,
                }
            if request.provider in ["dashscope", "openai"] and not request.api_key.startswith("sk-"):
                return {
                    "success": False,
                    "error": f"{request.provider} API Key格式可能不正确，通常以'sk-'开头",
                    "error_type": "invalid_key",
                    "error_code": "invalid_key",
                    "provider": requested_provider,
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
                "provider": requested_provider,
            }
        error_msg = "API连接测试失败"
        error_type = "unknown"
        error_code = "unknown"
        if request.provider == "dashscope":
            error_msg += "。请检查API Key是否正确，DashScope API Key通常以'sk-'开头"
            error_type, error_code = "invalid_key", "invalid_key"
        elif request.provider == "openai" and custom_base_url:
            error_msg += f"。请检查接口地址 {custom_base_url} 是否可达、模型名是否存在，以及该服务是否需要 API Key"
            error_type, error_code = "connection", "network"
        elif request.provider == "openai":
            error_msg += "。请检查API Key是否正确，OpenAI API Key通常以'sk-'开头"
            error_type, error_code = "invalid_key", "invalid_key"
        elif request.provider in ("gemini", "siliconflow"):
            error_msg += "。请检查API Key是否正确"
            error_type, error_code = "invalid_key", "invalid_key"
        return {
            "success": False,
            "error": error_msg,
            "error_type": error_type,
            "error_code": error_code,
            "provider": requested_provider,
        }

    except Exception as e:
        logger.error("API连接测试异常: %s", sanitize_exception_text(type(e).__name__))
        err_name = type(e).__name__.lower()
        if "timeout" in err_name:
            err_type, err_code = "timeout", "timeout"
        elif "connect" in err_name or "network" in err_name:
            err_type, err_code = "connection", "network"
        else:
            err_type, err_code = "unknown", "unknown"
        return {
            "success": False,
            "error": f"API连接测试失败: {e!s}",
            "error_type": err_type,
            "error_code": err_code,
            "provider": requested_provider if "requested_provider" in locals() else request.provider,
        }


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
        from backend.api.v1 import settings as settings_module
        from backend.core.model_catalog import list_available_models

        key = (api_key or "").strip()
        if not key and provider:
            try:
                settings = settings_module._load_raw_settings()
                saved_base_url = ""
                if provider.strip().lower() == "openai":
                    saved_base_url = getattr(settings.api, "openai_base_url", "") or ""
                if not saved_base_url:
                    from backend.core.provider_presets import get_provider
                    preset = get_provider(provider)
                    saved_base_url = (preset.base_url if preset else "") or ""
                # Never send a saved provider key to a different hostname when caller supplies a custom base_url.
                cross_host = bool(base_url.strip()) and (
                    ai_models.is_cross_host_url(saved_base_url, base_url)
                    or (not saved_base_url and bool(ai_models.url_hostname(base_url)))
                )
                if not cross_host:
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


async def get_local_presets():
    """本地模型预设（Ollama / LM Studio）：默认地址、默认模型、提示文案。"""
    from backend.core.local_presets import presets_as_dicts
    return {"presets": presets_as_dicts()}


def get_provider_quality():
    """Static success and latency tiers. No live provider or PostHog request."""
    from backend.core.provider_quality import public_payload
    return public_payload()


async def list_compatible_models(base_url: str = "", provider: str = "openai", api_key: str = ""):
    """
    列出一个 OpenAI 兼容服务（Ollama / LM Studio / vLLM…）实际提供的模型（GET {base_url}/models）。
    设置页选本地预设时用它填模型下拉，免得用户手敲 `qwen2.5:7b` 这种名字。
    """
    from backend.core.llm_providers import is_local_url, normalize_base_url
    from backend.core.local_presets import resolve_provider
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


def register_routes(router: APIRouter) -> None:
    router.add_api_route('/ai-models/discover', discover_connection_models, methods=['POST'])
    router.add_api_route('/ai-models/fetch-list', fetch_connection_model_list, methods=['POST'])
    router.add_api_route('/ai-models/test', test_connection_assignment, methods=['POST'])
    router.add_api_route('/test-api', test_api_connection, methods=['POST'])
    router.add_api_route('/available-models', get_available_models, methods=['GET'])
    router.add_api_route('/local-presets', get_local_presets, methods=['GET'])
    router.add_api_route('/provider-quality', get_provider_quality, methods=['GET'])
    router.add_api_route('/compatible-models', list_compatible_models, methods=['GET'])

"""Named connections and independent model assignments, saved as one atomic document.

Legacy settings remain untouched until the user saves this document. Runtime readers
use it when present, otherwise retain their original settings/environment behavior.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator, model_validator

from backend.core.path_utils import get_data_directory
from backend.core.custom_request_options import CustomRequestOptions, request_options
from backend.services.model_settings_source import (
    NOTICE_PRESET_UPDATED,
    NOTICE_PURPOSE_RESET,
    annotate_document,
    current_catalog_version,
    infer_base_url_source,
    infer_model_source,
    known_notices,
    prepare_connections_for_save,
    preset_update_available,
    recommended_model,
    try_connection,
    usable_model,
)

_lock = threading.RLock()
Capability = Literal['auto', 'multimodal', 'text']
Source = Literal['preset', 'user']
ModelType = Literal['language', 'asr', 'tts', 'image', 'music', 'video']
Scenario = Literal['analysis', 'vision', 'transcription', 'cover']


class CustomModelOffer(BaseModel):
    model_config = ConfigDict(extra='ignore')
    id: str = Field(min_length=1, max_length=200)
    display_name: str = Field(default='', max_length=200)
    types: list[ModelType] = Field(default_factory=lambda: ['language'])
    vision: bool = False
    scenarios: list[Scenario] = Field(default_factory=list)
    enabled: bool = True

    @field_validator('id', 'display_name')
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator('types', 'scenarios')
    @classmethod
    def unique_items(cls, value):
        seen: list[str] = []
        for item in value or []:
            if item not in seen:
                seen.append(item)
        return seen

    @model_validator(mode='after')
    def constrain(self):
        if not self.types:
            self.types = ['language']
        types = set(self.types)
        if 'language' not in types:
            self.vision = False
        allowed: list[Scenario] = []
        for scenario in self.scenarios:
            if scenario == 'transcription' and 'asr' not in types:
                continue
            if scenario == 'cover' and 'image' not in types:
                continue
            if scenario == 'analysis' and 'language' not in types:
                continue
            if scenario == 'vision' and ('language' not in types or not self.vision):
                continue
            allowed.append(scenario)
        self.scenarios = allowed
        return self


class FailedModelCheck(BaseModel):
    purpose: Scenario
    model: str = Field(min_length=1, max_length=200)


class Connection(CustomRequestOptions):
    # hide_input_in_errors: str(ValidationError) otherwise keeps the tail of a long api_key.
    model_config = ConfigDict(extra='ignore', hide_input_in_errors=True)
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    provider: str = 'openai'
    catalog_provider_id: str = ''
    base_url: str = ''
    api_key: str | None = Field(default=None, max_length=2000)
    image_api: Literal['auto', 'openai', 'seedream', 'dashscope', 'fal'] = 'auto'
    image_base_url: str = ''
    validation_status: Literal['ok', 'failed', 'unchecked', 'transient'] = 'unchecked'
    validation_error_type: str = ''
    failed_model_checks: list[FailedModelCheck] = Field(default_factory=list, max_length=2000)
    # 1.5.9 3B: ISO timestamp when insufficient_quota last hit; cleared on a successful connection test.
    quota_exhausted_at: str | None = None
    # F2 trial-run card state (F5 import area reads the same fields).
    trial_status: Literal['passed', 'failed', 'unchecked'] = 'unchecked'
    trial_context_ok: bool | None = None
    trial_rate_limited: bool | None = None
    trial_json_ok: bool | None = None
    trial_avg_ms: int | None = None
    trial_estimate_requests: int | None = None
    trial_estimate_minutes: float | None = None
    # None = omitted (legacy file or old client). Inferred after validation.
    base_url_source: Source | None = None
    preset_version: int = Field(default=0, ge=0)
    custom_models: list[CustomModelOffer] = Field(default_factory=list, max_length=200)
    # OhMyGame-style visibility whitelist. None = never edited: the UI enables a small recommended set.
    enabled_model_ids: list[str] | None = Field(default=None, max_length=2000)
    # Runtime vision capability probe result for OAuth subscription connections (None = unchecked).
    supports_vision: bool | None = None

    @field_validator('enabled_model_ids')
    @classmethod
    def clean_enabled(cls, value):
        if value is None:
            return None
        return list(dict.fromkeys(str(item).strip()[:200] for item in value if str(item).strip()))

    @field_validator('provider')
    @classmethod
    def provider_supported(cls, value):
        from backend.core.cloud_presets import CLOUD_PRESETS
        if value not in {'dashscope', 'openai', 'chatgpt_subscription', 'compatible', 'gemini', 'siliconflow', 'ollama', 'lmstudio', *CLOUD_PRESETS}:
            raise ValueError('请选择支持的服务类型；自定义服务请选择 OpenAI 兼容')
        return value

    @model_validator(mode='after')
    def endpoint_catalog_identity(self):
        if self.catalog_provider_id:
            from backend.core.provider_presets import get_provider
            preset = get_provider(self.catalog_provider_id)
            if not preset or preset.base_url or preset.protocol == 'local' or self.provider != 'compatible':
                raise ValueError('请选择需要自定义接口地址的服务商')
        return self

    @field_validator('image_api', mode='before')
    @classmethod
    def known_image_api(cls, value):
        # A settings file written by a newer version may name an image API this one lacks:
        # fall back to auto instead of rejecting every connection (and every task) with it.
        return value if value in ('auto', 'openai', 'seedream', 'dashscope', 'fal') else 'auto'

    @field_validator('api_key')
    @classmethod
    def strip_key(cls, value):
        if value is None:
            return None
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode='after')
    def custom_requires_url(self):
        if self.provider == 'compatible' and not self.base_url:
            raise ValueError('请填写自定义服务的接口地址')
        return self

    @field_validator('base_url', 'image_base_url')
    @classmethod
    def valid_url(cls, value):
        from backend.core.provider_url import cleanup_base_url
        from backend.core.provider_endpoint import is_console_host
        value = cleanup_base_url(value)
        if value:
            parsed = urlparse(value)
            if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError('请填写不含密钥或查询参数的 HTTP(S) 接口地址')
            if is_console_host(parsed.hostname):
                raise ValueError('这是控制台或官网地址，不是模型接口')
        return value

    @model_validator(mode='after')
    def normalize_provider_url(self):
        from backend.core.provider_url import normalize_provider_base_url
        if self.base_url:
            from backend.core.provider_endpoint import normalize_provider_base_url as line_b_normalize
            # Line B wraps provider_url: strip pasted /chat/completions, then
            # apply provider conventions. Cleanup only — never rejects.
            self.base_url = line_b_normalize(self.base_url, self.provider).url
        if self.image_base_url:
            self.image_base_url = normalize_provider_base_url(self.image_base_url, 'image')
        return self

    @field_validator('name', 'id')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('名称不能为空')
        return value.strip()

    @field_validator('validation_error_type')
    @classmethod
    def known_validation_type(cls, value):
        from backend.core.upstream_errors import UPSTREAM_ERROR_TYPES
        text = (value or '').strip()
        if text and text not in UPSTREAM_ERROR_TYPES:
            return ''
        return text

    @model_validator(mode='after')
    def infer_url_source(self):
        # Older clients recorded model-specific failures against the entire account.
        if self.validation_status == 'failed' and self.validation_error_type in ('model_not_found', 'permission_denied'):
            self.validation_status = 'unchecked'
            self.validation_error_type = ''
        if self.base_url_source is None:
            self.base_url_source = infer_base_url_source(self.provider, self.base_url)
        return self


class Assignment(BaseModel):
    model_config = ConfigDict(extra='ignore')
    connection_id: str
    model: str = Field(min_length=1, max_length=200)
    capability: Capability = 'auto'
    # Infer missing legacy sources through the shared P3 migration helper.
    model_source: Source | None = None

    @field_validator('model')
    @classmethod
    def model_not_blank(cls, value):
        if not value.strip():
            raise ValueError('请选择或输入模型 ID')
        return value.strip()

    @model_validator(mode='after')
    def infer_source(self):
        if self.model_source is None:
            self.model_source = infer_model_source(self.model)
        return self


class Transcription(BaseModel):
    provider: Literal['whisper_local', 'sensevoice_local', 'cloud'] = 'whisper_local'
    model: str = Field(default='base', min_length=1, max_length=200)
    connection_id: str | None = None
    model_source: Source = 'user'

    @model_validator(mode='after')
    def valid_selection(self):
        self.model = self.model.strip()
        if not self.model:
            raise ValueError('请选择转写模型')
        if self.provider == 'whisper_local':
            from backend.core.asr_catalog import valid_whisper_model_names

            if self.model not in valid_whisper_model_names():
                raise ValueError('请选择本地 Whisper 模型')
            self.connection_id = None
        elif self.provider == 'sensevoice_local':
            if self.model != 'SenseVoiceSmall':
                raise ValueError('请选择本地 SenseVoiceSmall 模型')
            self.connection_id = None
        elif not self.connection_id:
            raise ValueError('请选择转写供应商')
        return self


class ModelSettings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    _migration_warnings: list[str] = PrivateAttr(default_factory=list)
    revision: int = Field(default=0, ge=0)
    field_revisions: dict[str, int] = Field(default_factory=dict)
    version: Literal[1] = 1
    connections: list[Connection] = Field(default_factory=list, max_length=100)
    seen_notices: list[str] = Field(default_factory=list)
    acked_catalog_version: int = Field(default=0, ge=0)
    analysis: Assignment | None = None
    # None explicitly means reuse the analysis assignment, not an independently changing provider.
    vision: Assignment | None = None
    cover: Assignment | None = None
    transcription: Transcription | None = None
    cover_enabled: bool = False
    prefer_local_cover: bool = False  # Explicit choice, independent of image model availability.
    # Explicit "cover follows analysis". None only while reading a document written before the
    # flag existed: a cover on the analysis connection was the old "follow", anything else is
    # independent. Following covers move with analysis; independent ones never change provider.
    cover_follows_analysis: bool | None = None
    cover_design_mode: Literal["crop_grade_text_only","editorial_edit"] = "crop_grade_text_only"
    allow_send_frame: bool = True
    # 1 = saved by 1.5+, where AI covers are an explicit choice. 1.4 switched them on by itself at
    # first setup, and 1.5 generates one per output in the background (billed), so a file 1.4 wrote
    # reads with AI covers off; the chosen model stays, one click turns them back on.
    cover_choice_version: int = 0
    cover_ocr_model: str = ''
    vision_timeout: int = Field(default=180, ge=10, le=300)
    analysis_mode: Literal['auto', 'subtitle', 'visual'] = 'auto'
    allow_visual_screening: bool = True
    chunk_size: int = Field(default=5000, ge=1000, le=10000)
    min_score_threshold: float = Field(default=.7, ge=.1, le=1)
    max_clips_per_collection: int = Field(default=5, ge=1, le=20)
    llm_max_concurrency: int = Field(default=4, ge=1, le=8)

    @field_validator('seen_notices')
    @classmethod
    def only_known_notices(cls, value):
        return known_notices(value or [])

    @model_validator(mode='wrap')
    @classmethod
    def apply_source_migration(cls, data, handler):
        warnings: list[str] = []
        if isinstance(data, dict):
            data, warnings = annotate_document(data)
            cover = data.get('cover')
            if isinstance(cover, dict) and isinstance(cover.get('model'), str) and not cover['model'].strip():
                data['cover'] = None
        settings = handler(data)
        if warnings:
            settings._migration_warnings = list(dict.fromkeys([*settings._migration_warnings, *warnings]))
        return settings

    @model_validator(mode='after')
    def consistent(self):
        ids = [c.id for c in self.connections]
        if len(ids) != len(set(ids)):
            raise ValueError('服务连接 ID 不能重复')
        for binding in (self.analysis, self.vision, self.cover):
            if binding and binding.connection_id not in ids:
                raise ValueError('模型引用的服务已被移除，请先重新选择模型')
        if self.transcription and self.transcription.provider == 'cloud':
            connection = next((c for c in self.connections if c.id == self.transcription.connection_id), None)
            if not connection:
                raise ValueError('转写模型引用的服务已被移除')
        if self.cover_follows_analysis is None:
            self.cover_follows_analysis = bool(
                self.cover and self.analysis and self.cover.connection_id == self.analysis.connection_id)
        if (self.cover_follows_analysis and self.cover and self.analysis
                and self.cover.connection_id != self.analysis.connection_id):
            raise ValueError('跟随分析的封面必须使用分析服务连接')
        if 'cover_enabled' not in self.model_fields_set and self.cover and not self.prefer_local_cover:
            self.cover_enabled = True
        if not self.cover:
            self.cover_enabled = False
            self.cover_follows_analysis = False
        if self.analysis_mode == 'subtitle':
            self.allow_visual_screening = False
        return self


COVER_CHOICE_VERSION = 1


def path():
    return get_data_directory() / 'ai-model-settings.json'


def _atomic_write_json(target, data) -> None:
    temp = target.with_suffix('.' + uuid.uuid4().hex + '.tmp')
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _raw_disk_sealed_keys(target) -> dict[str, tuple[str, tuple[str, str, str]]]:
    """Read raw sealed api_key envelopes from disk so temporarily unreadable keys are never wiped by non-key saves."""
    from backend.core.secret_store import is_sealed

    if not target.exists():
        return {}
    try:
        doc = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    conns = doc.get('connections') if isinstance(doc, dict) else None
    if not isinstance(conns, list):
        return {}
    out: dict[str, tuple[str, tuple[str, str, str]]] = {}
    for item in conns:
        if not isinstance(item, dict):
            continue
        cid = item.get('id')
        raw_key = item.get('api_key')
        if isinstance(cid, str) and cid and isinstance(raw_key, str) and is_sealed(raw_key):
            scope = (
                str(item.get('provider') or ''),
                str(item.get('base_url') or ''),
                str(item.get('image_base_url') or ''),
            )
            out[cid] = (raw_key, scope)
    return out


def _seal_connections_for_disk(
    doc: dict,
    data_dir,
    *,
    preserved_sealed: dict[str, tuple[str, tuple[str, str, str]]] | None = None,
    incoming_key_omitted: set[str] | None = None,
) -> dict:
    from backend.core.secret_store import seal_secret

    conns = doc.get('connections')
    if not isinstance(conns, list):
        return doc
    sealed_conns = []
    for item in conns:
        if not isinstance(item, dict):
            sealed_conns.append(item)
            continue
        cid = item.get('id')
        api_key = item.get('api_key')
        if isinstance(api_key, str) and api_key:
            sealed_conns.append({**item, 'api_key': seal_secret(api_key, data_dir=data_dir)})
        elif (
            preserved_sealed
            and isinstance(cid, str)
            and cid in preserved_sealed
            and (incoming_key_omitted is None or cid in incoming_key_omitted)
        ):
            raw_envelope, old_scope = preserved_sealed[cid]
            cur_scope = (
                str(item.get('provider') or ''),
                str(item.get('base_url') or ''),
                str(item.get('image_base_url') or ''),
            )
            if cur_scope == old_scope:
                sealed_conns.append({**item, 'api_key': raw_envelope})
            else:
                sealed_conns.append(item)
        else:
            sealed_conns.append(item)
    return {**doc, 'connections': sealed_conns}


def load(*, persist_migration: bool = False) -> ModelSettings | None:
    from backend.core.secret_store import is_sealed, unseal_secret

    with _lock:
        target = path()
        if not target.exists():
            return None
        raw_text = target.read_text(encoding='utf-8')
        try:
            raw = json.loads(raw_text)
        except ValueError:
            raw = {}
        if isinstance(raw, dict) and isinstance(raw.get('connections'), list):
            unsealed_conns = [
                (
                    {**item, 'api_key': unseal_secret(item['api_key'], data_dir=target.parent)}
                    if isinstance(item, dict) and isinstance(item.get('api_key'), str) and is_sealed(item['api_key'])
                    else item
                )
                for item in raw['connections']
            ]
            unsealed_raw = {**raw, 'connections': unsealed_conns}
            settings = ModelSettings.model_validate(unsealed_raw)
        else:
            unsealed_raw = raw
            settings = ModelSettings.model_validate_json(raw_text)
        if persist_migration and isinstance(raw, dict) and 'cover_follows_analysis' not in raw:
            # One-time migration when settings are opened: persist the inferred follow flag so it
            # never flips later. Runtime reads (pipeline readiness) never touch the file.
            from backend.core.secret_store import SecretStoreError
            import logging

            raw['cover_follows_analysis'] = settings.cover_follows_analysis
            try:
                _atomic_write_json(target, _seal_connections_for_disk(raw, target.parent))
            except SecretStoreError:
                logging.getLogger(__name__).warning('Skipping optional cover_follows_analysis migration write: secret store unavailable')
        if settings.cover_choice_version < COVER_CHOICE_VERSION and settings.cover_enabled:
            settings = settings.model_copy(update={'cover_enabled': False})
        if 'prefer_local_cover' not in raw and settings.cover and not settings.cover_enabled:
            # Older documents cannot distinguish a user's Off choice from a preset saved as Off.
            settings = settings.model_copy(update={'prefer_local_cover': True})
        return settings


def for_editing() -> ModelSettings:
    """Offer repair in the UI without silently changing runtime routing or keys."""
    try:
        loaded = load(persist_migration=True)
        if loaded is not None:
            return loaded
        return migrate_legacy()
    except (ValidationError, ValueError, TypeError, OSError):
        settings = ModelSettings()
        settings._migration_warnings = ['settings_configuration_invalid']
        return settings


def endpoint_provider_ready(connection: Connection) -> bool:
    from backend.core.provider_presets import get_provider
    preset = get_provider(connection.catalog_provider_id or connection.provider)
    if not preset or preset.base_url or preset.protocol == 'local':
        return True
    return bool(connection.base_url.strip()) and (
        connection.validation_status in ('ok', 'transient')
        or (connection.validation_status == 'failed' and connection.validation_error_type == 'unknown')
    )


def connection_for(settings: ModelSettings, assignment: Assignment) -> Connection:
    connection = next((c for c in settings.connections if c.id == assignment.connection_id), None)
    if connection is None:
        raise ValueError('模型引用的服务连接已缺失，请到「设置 → 服务商与模型」重新选择并保存，完成修复后再生成。')
    if not endpoint_provider_ready(connection):
        raise ValueError('请填写服务商接口地址并通过连接验证后再生成。')
    return connection


def failed_check(connection: Connection, purpose: Scenario, model: str) -> bool:
    return failure_scope(connection, purpose, model) is not None


def failure_scope(connection: Connection, purpose: Scenario, model: str) -> str | None:
    # Unclassified account probe failures warn in settings without permanently blocking generation,
    # but explicit model-specific failures must still be enforced.
    if connection.validation_status == 'failed' and connection.validation_error_type != 'unknown':
        return 'validation_failed'
    if any(check.purpose == purpose and check.model == model for check in connection.failed_model_checks):
        return 'model_validation_failed'
    return None


def transcription_needs_repair(settings: ModelSettings) -> bool:
    from backend.core.asr_model_catalog import adapter
    choice = settings.transcription
    if not choice or choice.provider != 'cloud':
        return False
    connection = next((c for c in settings.connections if c.id == choice.connection_id), None)
    return not connection or not adapter(connection.provider, choice.model)


def ensure_runtime_bindings(settings: ModelSettings, *, require_vision: bool = False) -> None:
    """A lost explicit assignment is never consent to borrow another provider."""
    if {'analysis_configuration_invalid', 'vision_configuration_invalid'} & set(settings._migration_warnings):
        raise ValueError('分析或视觉模型引用的服务连接已缺失或配置无效，请到「设置 → 服务商与模型」修复并保存后再生成。')
    for purpose, binding in (('analysis', settings.analysis), ('vision', vision_follow_binding(settings))):
        if not binding:
            continue
        connection = connection_for(settings, binding)
        required = purpose == 'analysis' or require_vision or settings.analysis_mode == 'visual'
        if required:
            failure = failure_scope(connection, purpose, binding.model)
            if failure == 'model_validation_failed':
                raise ValueError(f'型号 {binding.model} 未通过校验，请更换型号或重新测试。')
            if failure:
                raise ValueError('当前模型连接未通过校验。请到「设置 → 服务商与模型」检查密钥或接口地址。')


def require_analysis(settings: ModelSettings) -> Assignment:
    ensure_runtime_bindings(settings)
    if settings.analysis is None:
        raise ValueError('分析模型配置需要修复，请到「设置 → 服务商与模型」选择服务连接和模型并保存后再生成。')
    return settings.analysis


def chat_endpoint(connection: Connection, model: str) -> dict:
    if connection.provider == 'chatgpt_subscription':
        from backend.services import chatgpt_siwc
        return {
            'base_url': chatgpt_siwc.get_config().api_base,
            'api_key': '',
            'model': model,
            'auth_mode': 'oauth_siwc',
            'connection_id': connection.id,
        }
    from backend.core.provider_endpoint import (
        locked_chat_url,
        normalize_provider_base_url,
        official_chat_url,
        resolve_dashscope_compatible_base_url,
    )
    if connection.provider == 'dashscope':
        base = resolve_dashscope_compatible_base_url(connection.base_url)
    else:
        locked = locked_chat_url(connection.provider, connection.base_url)
        # The live catalog lock preserves accepted hosts and schemes, regardless of
        # preset_version. All chat-path rewriting goes through the shared helper.
        if locked:
            base = locked
        elif connection.base_url:
            base = normalize_provider_base_url(connection.base_url, connection.provider).url
        else:
            base = official_chat_url(connection.provider)
            if not base:
                raise ValueError('请填写服务商接口地址')
    return {'base_url': base, 'api_key': connection.api_key or '', 'model': model, **request_options(connection)}


def image_endpoint(connection: Connection) -> dict:
    kind = connection.image_api
    if kind == 'auto' and 'fal.run' in (connection.image_base_url or connection.base_url or ''):
        kind = 'fal'  # an OpenAI-compatible connection pointed at fal.run speaks fal's model API
    if kind == 'auto':
        kind = {'dashscope': 'dashscope', 'seed': 'seedream', 'gemini': 'gemini', 'grok': 'grok', 'glm': 'glm'}.get(connection.provider, 'openai')
    base = connection.image_base_url
    if not base:
        if connection.provider == 'dashscope' and kind == 'dashscope':
            base = ('https://dashscope-intl.aliyuncs.com/api/v1' if 'dashscope-intl' in connection.base_url
                    else 'https://dashscope.aliyuncs.com/api/v1')
        elif kind == 'gemini':
            base = connection.base_url.removesuffix('/openai') if connection.base_url else 'https://generativelanguage.googleapis.com/v1beta'
        elif kind == 'fal':
            base = 'https://fal.run'
        else:
            base = chat_endpoint(connection, '')['base_url']
    return {'provider': kind, 'base_url': base, 'api_key': connection.api_key or ''}


def capability(settings: ModelSettings, assignment: Assignment) -> str | None:
    """Resolve an explicit choice or discover capabilities for the selected account.
    Unrecognized models keep an unknown capability until the user declares a purpose.
    """
    from backend.core.model_catalog import is_non_chat_model, known_text_only
    if is_non_chat_model(assignment.model):
        return None
    if known_text_only(assignment.model):
        return 'text'
    connection = connection_for(settings, assignment)
    if connection and connection.provider == 'chatgpt_subscription':
        if assignment.capability != 'auto':
            return assignment.capability
        if connection.supports_vision is True:
            return 'multimodal'
        return 'text'
    if assignment.capability != 'auto':
        return assignment.capability
    from backend.core.model_registry import lookup_capability
    return lookup_capability(connection, assignment.model) if connection else None


def sees_images(settings: ModelSettings, assignment: Assignment | None) -> bool:
    from backend.core.model_catalog import is_non_chat_model
    if not assignment or not assignment.model or is_non_chat_model(assignment.model):
        return False
    return capability(settings, assignment) == 'multimodal'


def vision_follow_binding(settings: ModelSettings) -> Assignment | None:
    """The model visual understanding follows: an explicit vision assignment, else analysis."""
    return settings.vision or settings.analysis


def vision_follow_lacks_capability(settings: ModelSettings) -> bool:
    """True when explicit visual mode needs vision the followed model cannot provide.

    D7 / Kris「自动退字幕」: ``analysis_mode=auto`` with a known text-only model
    must NOT block readiness — the pipeline falls back to subtitles. Only an
    explicit ``visual`` mode raises ``vision_unsupported``. Unresolved ``auto``
    capability likewise stays open in smart mode.
    Save stays allowed; readiness and generation read this same answer.
    """
    if settings.analysis_mode == 'subtitle':
        return False
    binding = vision_follow_binding(settings)
    if not binding or not binding.model:
        return settings.analysis_mode == 'visual'
    known = capability(settings, binding)
    if known == 'multimodal':
        return False
    # text or unresolved: block only when the user demanded visual understanding
    return settings.analysis_mode == 'visual'


def vision_endpoint(settings: ModelSettings) -> dict | None:
    ensure_runtime_bindings(settings, require_vision=True)
    binding = vision_follow_binding(settings)
    if not sees_images(settings, binding):
        return None
    return chat_endpoint(connection_for(settings, binding), binding.model)


def _substitution_notice(settings: ModelSettings, purpose: str) -> dict | None:
    from backend.core.model_recovery import analysis_catalog, substitution_notice
    from backend.services.studio.failure_identity import connection_identity
    binding = settings.analysis if purpose == 'analysis' else vision_follow_binding(settings)
    if not binding or binding.model_source != 'preset':
        return None
    try:
        connection = connection_for(settings, binding)
        endpoint = chat_endpoint(connection, binding.model)
    except ValueError:
        return None  # An incomplete endpoint can still be opened and repaired in Settings.
    provider = analysis_catalog(identity=connection_identity(connection, binding.model),
                                base_url=endpoint['base_url'], named=[connection.provider])
    notice = substitution_notice(purpose, provider, endpoint['base_url'], endpoint['api_key'], binding.model,
                                 **({'extra_headers': connection.http_headers} if connection.http_headers else {}))
    return {**notice, 'connection_id': connection.id} if notice else None


def public(settings: ModelSettings) -> dict:
    value = settings.model_dump(exclude={'field_revisions'})
    notices = [item for item in settings._migration_warnings if item not in settings.seen_notices]
    update_available = preset_update_available(settings)
    value['catalog_version'] = current_catalog_version()
    value['preset_update_available'] = update_available
    if update_available and NOTICE_PRESET_UPDATED not in settings.seen_notices:
        notices.append(NOTICE_PRESET_UPDATED)
    if notices:
        value['migration_warnings'] = list(dict.fromkeys(notices))
    if settings.transcription is None:
        from backend.core.desktop_config import get_desktop_config
        previous = get_desktop_config().speech_recognition.whisper_config.model_name
        try:
            value['transcription'] = Transcription(model=previous, model_source='preset' if previous == 'base' else 'user').model_dump()
        except ValidationError:
            value['transcription'] = Transcription().model_dump()
            value.setdefault('migration_warnings', []).append('transcription_configuration_invalid')
    value['transcription_needs_repair'] = transcription_needs_repair(settings)
    value['saved'] = path().exists() and 'settings_configuration_invalid' not in settings._migration_warnings
    substitutions = [notice for purpose in ('analysis', 'vision') if (notice := _substitution_notice(settings, purpose))]
    if substitutions:
        value['model_substitutions'] = substitutions
    for c in value['connections']:
        c['has_http_headers'] = bool(c.pop('http_headers', None))
        key = c.pop('api_key') or ''
        if c.get('provider') == 'chatgpt_subscription':
            from backend.services import chatgpt_siwc
            status = chatgpt_siwc.get_status(c['id'])
            c['oauth_status'] = status
            c['has_key'] = bool(status.get('connected'))
            c['api_key_masked'] = str(status.get('account_label') or '')
        else:
            c['has_key'] = bool(key)
            c['api_key_masked'] = '••••••••' if key else ''
    try:
        from backend.core.model_router import build_routing_summary
        value['routing_summary'] = build_routing_summary(settings)
    except Exception:  # noqa: BLE001 - summary must never break settings GET
        pass
    try:
        from backend.core.llm_concurrency import credential_identity, effective_limit

        provider = 'other'
        base_url = ''
        model = ''
        credential = ''
        if settings.analysis:
            connection = connection_for(settings, settings.analysis)
            endpoint = chat_endpoint(connection, settings.analysis.model)
            provider = connection.provider
            base_url = endpoint['base_url']
            model = settings.analysis.model
            credential = credential_identity(
                endpoint['api_key'],
                endpoint.get('http_headers'),
            )
        value['llm_max_concurrency_effective'] = effective_limit(
            provider,
            model,
            base_url,
            credential=credential,
            requested=settings.llm_max_concurrency,
        )
    except Exception:  # noqa: BLE001 - display fallback must not break settings GET
        value['llm_max_concurrency_effective'] = settings.llm_max_concurrency
    return value


def url_hostname(raw: str | None) -> str:
    """Extract normalized lowercase hostname from a provider URL; empty string if unparseable."""
    text = (raw or '').strip()
    if not text:
        return ''
    if '://' not in text:
        text = f'https://{text}'
    try:
        from urllib.parse import urlparse
        return (urlparse(text).hostname or '').strip().lower().rstrip('.')
    except Exception:  # noqa: BLE001
        return ''


def is_cross_host_url(old_url: str | None, new_url: str | None) -> bool:
    """True when both URLs have valid hostnames and they point to different hosts."""
    old_host = url_hostname(old_url)
    new_host = url_hostname(new_url)
    return bool(old_host and new_host and old_host != new_host)


def resolve_secret(connection: Connection, previous: ModelSettings | None = None) -> Connection:
    previous = previous if previous is not None else load()
    old = next((c for c in previous.connections if c.id == connection.id), None) if previous else None
    cross_host = bool(
        old and (
            is_cross_host_url(old.base_url, connection.base_url)
            or is_cross_host_url(old.image_base_url, connection.image_base_url)
        )
    )
    changed = bool(
        old and (
            cross_host
            or (old.provider, old.base_url, old.image_base_url) != (connection.provider, connection.base_url, connection.image_base_url)
        )
    )
    incoming_key = None if (connection.api_key is not None and connection.api_key.strip() in {'••••••••', '••••'}) else connection.api_key
    if incoming_key is None and old and old.api_key and changed:
        raise ValueError('服务地址已改变，请重新填写 API Key')
    if connection.http_headers is None and old and old.http_headers and changed:
        raise ValueError('服务地址已改变，请重新填写 HTTP Headers')
    return connection.model_copy(update={
        'api_key': incoming_key if incoming_key is not None else old.api_key if old else '',
        'http_headers': connection.http_headers if connection.http_headers is not None else old.http_headers if old else {},
    })


class SettingsConflict(ValueError):
    pass


_EDITABLE_FIELDS = set(ModelSettings.model_fields) - {
    'revision', 'version', 'field_revisions', 'cover_choice_version', 'acked_catalog_version',
}


def save(settings: ModelSettings, *, edited_fields: set[str] | None = None, system_update: bool = False) -> dict:
    with _lock:
        previous = for_editing()
        incoming = settings.model_dump()
        if edited_fields is not None and not edited_fields <= _EDITABLE_FIELDS:
            raise ValueError('设置字段无效')
        if 'revision' in settings.model_fields_set and settings.revision != previous.revision:
            if (settings.revision > previous.revision or edited_fields is None
                    or any(previous.field_revisions.get(field, 0) > settings.revision for field in edited_fields)):
                raise SettingsConflict('设置已在另一处修改，请重新载入后再保存。')
            incoming = {**previous.model_dump(), **{field: incoming[field] for field in edited_fields}}
        settings = ModelSettings.model_validate(incoming)
        incoming_key_omitted = {
            c.id for c in settings.connections if c.api_key is None
        }
        disk_sealed = _raw_disk_sealed_keys(path())
        prev_by_id = {c.id: c for c in previous.connections}
        resolved_connections = prepare_connections_for_save(
            [resolve_secret(c, previous) for c in settings.connections]
        )
        if not system_update:
            # Clear stale quota_exhausted_at whenever the user explicitly supplies a new API key.
            for conn in resolved_connections:
                if conn.id not in incoming_key_omitted:
                    prev_conn = prev_by_id.get(conn.id)
                    if prev_conn is None or (conn.api_key or '') != (prev_conn.api_key or ''):
                        conn.quota_exhausted_at = None
        resolved = settings.model_copy(update={
            'connections': resolved_connections,
            'cover_choice_version': COVER_CHOICE_VERSION,
            'seen_notices': known_notices([*previous._migration_warnings, *settings.seen_notices, *previous.seen_notices]),
            'acked_catalog_version': max(settings.acked_catalog_version, previous.acked_catalog_version, current_catalog_version()),
        })
        conn_by_id = {c.id: c for c in resolved.connections}
        if resolved.transcription and resolved.transcription.provider == 'cloud' and resolved.transcription.connection_id:
            asr_conn = conn_by_id.get(resolved.transcription.connection_id)
            if asr_conn and asr_conn.provider == 'chatgpt_subscription':
                raise ValueError('ChatGPT 订阅不支持云端语音转写，请使用本地 Whisper / SenseVoice 或选择其他服务商')
        if transcription_needs_repair(resolved) and (resolved.transcription != previous.transcription or not transcription_needs_repair(previous)):
            raise ValueError('该 ASR 模型的字幕时间戳接口尚未适配，请选择其他转写模型')
        if not resolved.analysis and not resolved.connections and not previous.connections:
            raise ValueError('请选择高光分析模型')
        from backend.core.model_catalog import is_image_model
        from backend.services.provider_validation import IMAGE_MODEL_IN_ANALYSIS_HINT
        for binding in (resolved.analysis, resolved.vision):
            if binding and binding.model and is_image_model(binding.model):
                raise ValueError(IMAGE_MODEL_IN_ANALYSIS_HINT)
        if resolved.cover and resolved.cover_enabled:
            cover_conn = conn_by_id.get(resolved.cover.connection_id)
            if cover_conn and cover_conn.provider == 'chatgpt_subscription':
                raise ValueError('ChatGPT 订阅不支持 AI 生图封面，请使用默认本地封面或选择其他支持生图的服务商')
        for c in resolved.connections:
            if c.provider == 'chatgpt_subscription':
                c.api_key = ''
        # Visual-follow without vision: persist (marked red) and block at generation.
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and 'settings_configuration_invalid' in previous._migration_warnings:
            # Only an explicit valid save may replace a damaged document. Keep
            # its exact bytes privately so omitted connections/keys are recoverable.
            backup = target.with_name('ai-model-settings.invalid.' + uuid.uuid4().hex + '.json')
            with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
                stream.write(target.read_bytes())
        resolved.revision = previous.revision + 1
        resolved.field_revisions = dict(previous.field_revisions)
        if not system_update:
            for field in _EDITABLE_FIELDS:
                if getattr(previous, field) != getattr(resolved, field):
                    resolved.field_revisions[field] = resolved.revision
        _atomic_write_json(
            target,
            _seal_connections_for_disk(
                resolved.model_dump(),
                target.parent,
                preserved_sealed=disk_sealed,
                incoming_key_omitted=incoming_key_omitted,
            ),
        )
        try:
            from backend.core.llm_concurrency import set_user_limit

            set_user_limit(
                resolved.llm_max_concurrency,
                revision=resolved.revision,
            )
        except Exception:  # noqa: BLE001 - persistence remains authoritative if gate is unavailable
            pass
        try:
            from backend.core.provider_failover import clear_bad_endpoint_cache
            clear_bad_endpoint_cache()
        except Exception:  # noqa: BLE001
            pass
        return public(resolved)


def _legacy_assignment(connection: Connection, model: str, purpose: str, capability: Capability = 'auto') -> tuple[Assignment | None, str | None]:
    """Keep a filled legacy model as user (Q16). Invalid models reset to the recommended default."""
    if usable_model(model):
        try:
            return Assignment(connection_id=connection.id, model=model, capability=capability, model_source='user'), None
        except ValidationError:
            pass
    recommended = recommended_model(connection.provider, purpose)
    if not recommended:
        return None, 'cover_configuration_invalid' if purpose == 'cover' else f'{purpose}_configuration_invalid'
    try:
        notice = NOTICE_PURPOSE_RESET if model else None
        return Assignment(connection_id=connection.id, model=recommended, capability=capability, model_source='preset'), notice
    except ValidationError:
        return None, 'cover_configuration_invalid' if purpose == 'cover' else f'{purpose}_configuration_invalid'


def migrate_legacy() -> ModelSettings:
    """Read-only migration: preserve keys; unmigratable purposes reset to recommended defaults."""
    from backend.core.llm_manager import get_llm_manager
    from backend.services.studio import vision_settings, analysis_preferences
    from backend.services import cover
    manager = get_llm_manager()
    manager._reload_if_settings_changed()
    s = manager.settings
    provider = s.get('cloud_preset') or s.get('llm_provider_preset') or s.get('llm_provider', 'dashscope')
    endpoint = manager.openai_compatible_endpoint() or {}
    base = endpoint.get('base_url', '')
    if provider == 'gemini':
        base = ''  # native listing API, compatible base derived by chat_endpoint
    connections = []
    migration_warnings = []
    analysis = None
    try:
        connection = Connection(id='legacy-analysis', name=provider, provider=provider,
                                base_url=base, api_key=endpoint.get('api_key', ''))
        analysis, warning = _legacy_assignment(connection, s.get('model_name') or '', 'analysis')
        connections.append(connection)
        if warning:
            migration_warnings.append(warning)
        if analysis is None:
            migration_warnings.append('analysis_configuration_invalid')
    except ValidationError:
        salvaged = try_connection(id='legacy-analysis', name=provider, provider=provider,
                                  base_url='', api_key=endpoint.get('api_key', ''))
        if salvaged:
            analysis, _warning = _legacy_assignment(salvaged, '', 'analysis')
            connections.append(salvaged)
            migration_warnings.append(NOTICE_PURPOSE_RESET if analysis else 'analysis_configuration_invalid')
        else:
            migration_warnings.append('analysis_configuration_invalid')
    v = vision_settings.effective()
    if analysis and v.get('mode') == 'text_model' and v.get('model'):
        # Preserve the already working legacy choice until refreshed metadata is available.
        analysis.capability = 'multimodal'
    vision = None
    if v.get('mode') == 'custom' and v.get('base_url') and v.get('model'):
        try:
            connection = Connection(id='legacy-vision', name='视觉服务', base_url=v['base_url'], api_key=v.get('api_key', ''))
            vision, warning = _legacy_assignment(connection, v.get('model') or '', 'vision', 'multimodal')
            connections.append(connection)
            if warning:
                migration_warnings.append(warning)
        except ValidationError:
            salvaged = try_connection(id='legacy-vision', name='视觉服务', base_url='', api_key=v.get('api_key', ''))
            if salvaged:
                vision, _warning = _legacy_assignment(salvaged, '', 'vision', 'multimodal')
                connections.append(salvaged)
                migration_warnings.append(NOTICE_PURPOSE_RESET if vision else 'vision_configuration_invalid')
            else:
                migration_warnings.append('vision_configuration_invalid')
    cfg = cover.load_config()
    cover_assignment = None
    if cfg.model:
        # Even formerly-following covers become explicit references, so changing
        # the analysis assignment never silently re-routes image generation.
        try:
            if cfg.mode == 'text_model':
                if analysis is None:
                    raise ValueError('invalid legacy analysis')
                cover_assignment, warning = _legacy_assignment(
                    next(c for c in connections if c.id == 'legacy-analysis'), cfg.model, 'cover')
                if warning:
                    migration_warnings.append(warning)
            else:
                kind = {'dashscope': 'dashscope', 'seedream': 'seed',
                        'gemini': 'gemini', 'grok': 'grok', 'glm': 'glm'}.get(cfg.provider, 'openai')
                try:
                    connection = Connection(
                        id='legacy-cover', name='封面服务', provider=kind,
                        api_key=cfg.api_key,
                        image_api='auto' if kind in {'gemini', 'grok', 'glm'} else cfg.provider,
                        base_url=cfg.base_url if kind != 'dashscope' else '',
                        image_base_url=cfg.base_url,
                    )
                    cover_assignment, warning = _legacy_assignment(connection, cfg.model, 'cover')
                    connections.append(connection)
                    if warning:
                        migration_warnings.append(warning)
                except ValidationError:
                    salvaged = try_connection(
                        id='legacy-cover', name='封面服务', provider=kind,
                        api_key=cfg.api_key,
                        image_api='auto' if kind in {'gemini', 'grok', 'glm'} else cfg.provider,
                        base_url='',
                        image_base_url='',
                    )
                    if salvaged is None:
                        raise ValueError('invalid legacy cover')
                    cover_assignment, _warning = _legacy_assignment(salvaged, '', 'cover')
                    connections.append(salvaged)
                    if cover_assignment:
                        migration_warnings.append(NOTICE_PURPOSE_RESET)
                    else:
                        raise ValueError('invalid legacy cover')
        except (ValidationError, ValueError, StopIteration):
            # An optional legacy cover must not block loading or repairing the AI settings.
            # Keep the old file untouched and never send its values in the warning.
            cover_assignment = None
            migration_warnings.append('cover_configuration_invalid')
    # Legacy clients saved a key per provider even when only one was selected.
    # The shared OpenAI URL may belong to the active gateway or local runtime.
    for other in getattr(manager, 'stored_legacy_providers', ()):
        if other == provider or (other == 'openai' and s.get('openai_base_url')):
            continue
        url = (s.get('dashscope_base_url') or '') if other == 'dashscope' else ''
        try:
            account = Connection(id=f'legacy-provider-{other}', name=other, provider=other,
                                 api_key=s[f'{other}_api_key'], base_url=url)
        except ValidationError:
            continue
        if not any(c.provider == other and c.api_key == account.api_key and c.base_url == url for c in connections):
            connections.append(account)
    prefs = analysis_preferences.load()
    settings = ModelSettings(connections=connections, analysis=analysis, vision=vision,
                         cover=cover_assignment, cover_enabled=cfg.enabled and cover_assignment is not None,
                         allow_send_frame=cfg.allow_send_frame, analysis_mode=prefs.analysis_mode,
                         cover_ocr_model=cfg.ocr_model, vision_timeout=v.get('timeout', 180),
                         allow_visual_screening=prefs.allow_visual_screening,
                         chunk_size=s.get('chunk_size', 5000), min_score_threshold=s.get('min_score_threshold', .7),
                         max_clips_per_collection=s.get('max_clips_per_collection', 5),
                         llm_max_concurrency=s.get('llm_max_concurrency', 4))
    settings._migration_warnings = list(dict.fromkeys([*migration_warnings, *settings._migration_warnings]))
    return settings

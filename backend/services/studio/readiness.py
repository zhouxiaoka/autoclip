"""Import-time readiness: saved settings and local runtimes only. No paid calls."""
from __future__ import annotations

from backend.core.failure_codes import UserFacingError
from pathlib import Path

from backend.core.local_presets import LOCAL_PRESETS
from backend.services import ai_model_settings as ai_models


def _check(ok: bool, code: str, repair: str = 'none', **extras) -> dict:
    payload = {'ok': ok, 'code': code, 'repair': repair}
    for key, value in extras.items():
        if value is not None:
            payload[key] = value
    return payload


def _connection_ready(connection) -> bool:
    if connection is None:
        return False
    if connection.provider in LOCAL_PRESETS:
        return True
    if connection.provider == 'compatible' and connection.base_url:
        return True
    if connection.provider == 'chatgpt_subscription':
        from backend.services import chatgpt_siwc
        return bool(chatgpt_siwc.get_status(connection.id).get('connected'))
    return bool(connection.api_key)


def _trial_ok(connection) -> bool | None:
    """F2 saved trial result for the F5 readiness line. None = never run."""
    status = getattr(connection, 'trial_status', 'unchecked') if connection else 'unchecked'
    if status == 'passed':
        return True
    if status == 'failed':
        return False
    return None


def _analysis(settings: ai_models.ModelSettings) -> dict:
    """Distinguish why analysis cannot run.

    ``not_configured`` — nothing saved. ``no_model`` — a usable connection exists
    but no analysis model is chosen. ``invalid_connection`` — a connection is
    present or referenced but cannot serve requests (missing key or endpoint).
    ``validation_failed`` stays separate: the user already saved a model and the
    check failed, so the import zone must not turn into the first-run card.

    F5 adds ``label`` (model id) and ``trial_ok`` (F2 trial_status on the connection).
    """
    if getattr(settings, '_migration_warnings', None):
        return _check(False, 'settings_invalid', 'settings_ai')
    binding = settings.analysis
    connection = next((item for item in settings.connections if binding and item.id == binding.connection_id), None)
    label = (binding.model or '').strip() if binding else ''
    trial = _trial_ok(connection)
    if binding is None:
        if any(_connection_ready(item) for item in settings.connections):
            return _check(False, 'no_model', 'settings_ai', trial_ok=trial)
        if settings.connections:
            return _check(False, 'invalid_connection', 'settings_ai', trial_ok=trial)
        return _check(False, 'not_configured', 'settings_ai')
    if connection is None or not _connection_ready(connection):
        return _check(False, 'invalid_connection', 'settings_ai', label=label or None, trial_ok=trial)
    if not label:
        return _check(False, 'no_model', 'settings_ai', trial_ok=trial)
    from backend.core.model_catalog import is_image_model
    if is_image_model(label):
        return _check(False, 'image_model_in_analysis', 'settings_ai', label=label, trial_ok=trial)
    from backend.services.model_settings_source import is_incompatible_provider_model
    effective_provider = connection.catalog_provider_id or connection.provider
    if is_incompatible_provider_model(effective_provider, label, connection.base_url):
        return _check(False, 'provider_model_mismatch', 'settings_ai', label=label, trial_ok=trial)
    failure = ai_models.failure_scope(connection, 'analysis', label)
    if failure:
        return _check(False, failure, 'settings_ai', label=label, trial_ok=trial)
    return _check(True, 'configured', label=label, trial_ok=trial)


def ensure_analysis_usable() -> None:
    """Block broken saved assignments, failed connection validation, and visual
    capability misses before dispatch or any provider request.

    An absent settings document stays on the first-run readiness path; unreadable
    settings and missing saved connections require repair before generation.
    """
    try:
        settings = ai_models.load()
    except Exception:
        # Validation errors may contain private settings values. Expose only this message.
        raise UserFacingError('已保存的模型配置需要修复，请到「设置 → 服务商与模型」重新选择服务和模型并保存后再生成。', code='llm_not_configured') from None
    if settings is None:
        return
    ai_models.require_analysis(settings)
    check = _analysis(settings)
    if check['code'] == 'image_model_in_analysis':
        from backend.services.provider_validation import IMAGE_MODEL_IN_ANALYSIS_HINT
        raise UserFacingError(IMAGE_MODEL_IN_ANALYSIS_HINT)
    if check['code'] == 'provider_model_mismatch':
        from backend.services.model_settings_source import provider_model_mismatch_message
        binding = settings.analysis
        connection = next((item for item in settings.connections if binding and item.id == binding.connection_id), None)
        effective_provider = (connection.catalog_provider_id or connection.provider) if connection else ''
        msg = provider_model_mismatch_message(
            effective_provider,
            check.get('label') or '',
            connection.base_url if connection else '',
        )
        raise UserFacingError(
            msg or '当前选择的模型与服务商不匹配，请到「设置 → 服务商与模型」重新选择匹配的模型后再生成。',
            code='invalid_input',
        )
    if ai_models.vision_follow_lacks_capability(settings):
        from backend.services.provider_validation import VISION_BLOCK_MESSAGE
        raise UserFacingError(VISION_BLOCK_MESSAGE)
    # 1.5.9 3A: New API billing probe (fail-open). Exhausted blocks before any model call.
    from backend.core.quota_precheck import QuotaExhausted, check_for_analysis_settings
    quota, _extras = check_for_analysis_settings()
    if quota == 'exhausted':
        _mark_quota_exhausted(settings)
        raise QuotaExhausted(quota_precheck='exhausted')


def _sensevoice_ready() -> bool:
    try:
        from backend.services import sensevoice_runtime
        return sensevoice_runtime.status().get('status') == 'ready'
    except Exception:  # noqa: BLE001
        return False


def _whisper_ready_fallback() -> dict | None:
    try:
        from backend.services import whisper_runtime
        from backend.services.whisper_model_manager import get_model_manager
        if whisper_runtime.get_status().get('status') != 'installed':
            return None
        manager = get_model_manager()
        seen: set[str] = set()
        for candidate in ('base', 'small', 'large-v3-turbo', 'tiny', 'medium', 'large-v3', *manager.model_configs.keys()):
            if candidate in seen:
                continue
            seen.add(candidate)
            if candidate in manager.model_configs and manager.get_local_model_path(candidate) is not None:
                return _check(True, 'whisper_installed', label=f'本地 {candidate}', fallback_from='sensevoice_local')
    except Exception:  # noqa: BLE001
        return None
    return None


def _transcription(settings: ai_models.ModelSettings) -> dict:
    if ai_models.transcription_needs_repair(settings):
        return _check(False, 'cloud_not_configured', 'settings_transcription', label=settings.transcription.model)
    choice = settings.transcription or ai_models.Transcription()
    if choice.provider == 'whisper_local':
        from backend.services import whisper_runtime
        model = choice.model or 'base'
        label = f'本地 {model}'
        status = whisper_runtime.get_status().get('status')
        if status == 'installed':
            model_check = {**_whisper_model(model), 'label': label}
            if model_check.get('ok') or model_check.get('code') == 'whisper_model_downloading':
                return model_check
            if _sensevoice_ready():
                return _check(True, 'sensevoice_ready', label='本地 SenseVoice', fallback_from='whisper_local')
            return model_check
        if status == 'installing':
            return _check(False, 'whisper_installing', label=label)
        if _sensevoice_ready():
            return _check(True, 'sensevoice_ready', label='本地 SenseVoice', fallback_from='whisper_local')
        if status == 'error':
            return _check(False, 'whisper_install_failed', 'install_whisper', label=label)
        return _check(False, 'whisper_not_installed', 'install_whisper', label=label)
    if choice.provider == 'sensevoice_local':
        from backend.services import sensevoice_runtime
        label = '本地 SenseVoice'
        sv_status = sensevoice_runtime.status().get('status')
        if sv_status == 'ready':
            return _check(True, 'sensevoice_ready', label=label)
        if sv_status != 'installing':
            whisper_fallback = _whisper_ready_fallback()
            if whisper_fallback is not None:
                return whisper_fallback
        return _check(False, 'sensevoice_not_ready', 'settings_transcription', label=label)
    connection = next((item for item in settings.connections if item.id == choice.connection_id), None)
    label = f'云端 {choice.model}'.strip() if choice.model else '云端转写'
    trial = _trial_ok(connection)
    if choice.model and _connection_ready(connection):
        failure = ai_models.failure_scope(connection, 'transcription', choice.model)
        if failure:
            if _sensevoice_ready():
                return _check(True, 'sensevoice_ready', label='本地 SenseVoice', fallback_from='cloud')
            whisper_fallback = _whisper_ready_fallback()
            if whisper_fallback is not None:
                return {**whisper_fallback, 'fallback_from': 'cloud'}
            return _check(False, failure, 'settings_transcription', label=choice.model, trial_ok=trial)
        return _check(True, 'cloud_configured', label=label, trial_ok=trial)
    return _check(False, 'cloud_not_configured', 'settings_transcription', label=label, trial_ok=trial)


def _whisper_model(name: str) -> dict:
    """The runtime alone cannot transcribe: the selected model must be on disk (RC156 Win QA #5).

    Reads the local cache and in-process download state only; never contacts the Hub.
    """
    from backend.services.whisper_model_manager import canonical_model_name, get_model_manager
    manager = get_model_manager()
    model = canonical_model_name(name)
    if model not in manager.model_configs or manager.get_local_model_path(model) is not None:
        return _check(True, 'whisper_installed')
    state = manager.download_status(model)
    if state == 'downloaded':
        # The download thread verified a complete snapshot under the same cache dir; trust it so
        # readiness flips right after the download instead of waiting on a disk re-scan (W157 IA).
        return _check(True, 'whisper_installed')
    if state == 'downloading':
        return {**_check(False, 'whisper_model_downloading'), 'model': model}
    if state == 'error':
        return {**_check(False, 'whisper_model_failed', 'install_whisper'), 'model': model}
    return {**_check(False, 'whisper_model_missing', 'install_whisper'), 'model': model}


def _visual(settings: ai_models.ModelSettings, mode: str | None = None) -> dict:
    mode = mode or settings.analysis_mode
    binding = ai_models.vision_follow_binding(settings)
    vision_label = (binding.model or '').strip() if binding else ''
    if mode == 'subtitle':
        return _check(True, 'not_required', label='未启用')
    connection = next((item for item in settings.connections if binding and item.id == binding.connection_id), None)
    failure = ai_models.failure_scope(connection, 'vision', vision_label) if connection else None
    if failure:
        if mode == 'auto':
            return _check(True, 'optional', label='未启用')
        return _check(False, failure, 'settings_vision', label=vision_label or None)
    if ai_models.vision_follow_lacks_capability(settings):
        return _check(False, 'vision_unsupported', 'settings_vision', label=vision_label or None)
    if mode != 'visual':
        return _check(True, 'optional', label='未启用')
    if connection and vision_label:
        from backend.services.model_settings_source import is_incompatible_provider_model
        effective_provider = connection.catalog_provider_id or connection.provider
        if is_incompatible_provider_model(effective_provider, vision_label, connection.base_url):
            return _check(False, 'provider_model_mismatch', 'settings_vision', label=vision_label)
    # Same answer as the pipeline (vision_endpoint): capability=auto resolves through
    # provider metadata and supports_vision, not only a literal 'multimodal'.
    try:
        if ai_models.vision_endpoint(settings) is not None:
            return _check(True, 'configured', label=vision_label or None)
    except ValueError:
        return _check(False, 'settings_invalid', 'settings_vision', label=vision_label or None)
    return _check(False, 'not_configured', 'settings_vision', label=vision_label or None)


def _ffmpeg() -> dict:
    try:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path
        path = get_ffmpeg_path()
        if path and Path(path).exists():
            return _check(True, 'available', label='FFmpeg')
    except Exception:
        pass
    return _check(False, 'missing', label='FFmpeg')


def _vision_available(settings: ai_models.ModelSettings) -> bool:
    try:
        return ai_models.vision_endpoint(settings) is not None
    except Exception:  # noqa: BLE001
        return False


def _cloud_asr_candidate(settings: ai_models.ModelSettings) -> dict | None:
    """Return a ready connected provider's supported sync cloud ASR model, if any."""
    try:
        from backend.core import asr_model_catalog, provider_presets
        for conn in settings.connections:
            if conn.validation_status == 'failed':
                continue
            provider_id = conn.catalog_provider_id or conn.provider
            preset = provider_presets.get_provider(provider_id)
            if preset and preset.auth == 'api_key' and not (conn.api_key or '').strip():
                continue
            candidates = list(asr_model_catalog.current_models().get(provider_id) or [])
            if preset and getattr(preset, 'candidates', None):
                for m in preset.candidates.get('asr') or []:
                    if m not in candidates:
                        candidates.insert(0, m)
            for model_id in candidates:
                if asr_model_catalog.adapter(provider_id, model_id):
                    return {
                        'connection_id': conn.id,
                        'provider': provider_id,
                        'provider_name': (preset.short_name if preset else None) or conn.name or provider_id,
                        'model': model_id,
                    }
    except Exception:  # noqa: BLE001
        return None
    return None


def report() -> dict:
    settings = ai_models.for_editing()
    from backend.services.studio import planning
    # One analysis-mode source for every field the preference planning and the gate read
    # (analysis_preferences.load, legacy file included), read once. Unreadable -> the document's own mode.
    mode = planning.preferred_analysis_mode() or settings.analysis_mode
    transcription = _transcription(settings)
    if not transcription.get('ok') and planning.transcription_may_be_skipped(mode):
        # Visual route possible: the desktop does not block; the import gate decides per file (code health).
        transcription = {**transcription, 'skippable': True}
    checks = {
        'analysis': _analysis(settings),
        'transcription': transcription,
        'visual': _visual(settings, mode),
        'ffmpeg': _ffmpeg(),
    }
    return {
        'analysis_mode': mode,
        'ready': all(item['ok'] for name, item in checks.items() if name != 'transcription') and checks['analysis']['ok'],
        'vision_available': _vision_available(settings),
        'cloud_asr_candidate': _cloud_asr_candidate(settings),
        'checks': checks,
    }


def transcription_check() -> dict:
    """Saved transcription settings and local runtimes only. Does not migrate legacy LLM config."""
    try:
        settings = ai_models.load()
    except Exception:  # noqa: BLE001 - a corrupt document must not skip the Whisper gate
        settings = None
    return _transcription(settings or ai_models.ModelSettings())


def needs_transcription(*, srt_available: bool, analysis_mode: str | None = None) -> bool:
    """The subtitle/content pipeline needs ASR when there is no SRT. Visual-only does not.

    `analysis_mode is None` means the caller is the content/API/MCP path, which is never visual-only.
    """
    if srt_available:
        return False
    return analysis_mode != 'visual'


def require_transcription(*, stage: str = 'SUBTITLE', srt_available: bool = False, analysis_mode: str | None = None) -> None:
    """Block before any paid call when the subtitle route still needs a local/cloud ASR."""
    if not needs_transcription(srt_available=srt_available, analysis_mode=analysis_mode):
        return
    check = transcription_check()
    if check.get('ok'):
        return
    from backend.pipeline.failures import transcription_not_ready_failure
    raise transcription_not_ready_failure(check, stage)


LOCAL_TRANSCRIPTION_REQUIRED = '需要先安装本地转写：视频没有字幕，所选的本地 Whisper 还没装好。请到「设置 → 默认模型 → 语音转字幕」一键安装，或改用云端转写后再导入。'
LOCAL_TRANSCRIPTION_INSTALLING = '等待安装完成：本地 Whisper 正在安装，装好后再开始。'
LOCAL_TRANSCRIPTION_DOWNLOADING = '等待下载完成：转写模型正在下载，下完后再开始。'
LOCAL_TRANSCRIPTION_MODEL = '需要先下载转写模型：视频没有字幕，所选的本地 Whisper 模型还没下载。请一键安装（会下载模型），或改用云端转写后再导入。'


# Waiting states keep their own code end to end never reported as whisper_not_installed.
WAITING_CODES = ('whisper_installing', 'whisper_model_downloading')
# #281: a missing / failed model is repaired by the same install prompt (runtime -> model download).
GATE_CODES = ('whisper_not_installed', 'whisper_install_failed', 'whisper_model_missing', 'whisper_model_failed') + WAITING_CODES


class TranscriptionNotReady(ValueError):
    """1.5.7 gate refusal. Callers map exactly this (not any ValueError) to ``invalid_input``.

    ``code`` is the transcription check code (one of ``GATE_CODES``); HTTP callers send ``detail``
    so the desktop maps the prompt from the code, never from the Chinese text."""
    error_code = 'invalid_input'

    def __init__(self, code: str):
        self.code = code
        super().__init__({'whisper_installing': LOCAL_TRANSCRIPTION_INSTALLING,
                          'whisper_model_downloading': LOCAL_TRANSCRIPTION_DOWNLOADING,
                          'whisper_model_missing': LOCAL_TRANSCRIPTION_MODEL,
                          'whisper_model_failed': LOCAL_TRANSCRIPTION_MODEL}.get(code, LOCAL_TRANSCRIPTION_REQUIRED))

    @property
    def detail(self) -> dict:
        return {'code': self.code, 'message': str(self)}


def _gate_settings():
    """Same settings view as the runtime ``transcription_check``: a missing or unreadable document
    falls back to defaults (local Whisper), so the gate cannot pass what the pipeline will refuse."""
    try:
        settings = ai_models.load()
    except Exception:  # noqa: BLE001
        settings = None
    return settings or ai_models.ModelSettings()


def transcription_gate_code() -> str | None:
    """The gate code when ASR is not ready in a way the install prompt handles, else None."""
    code = transcription_check().get('code')
    return code if code in GATE_CODES else None


def _mark_quota_exhausted(settings) -> None:
    """Stamp quota_exhausted_at on the analysis connection (best effort)."""
    try:
        from datetime import datetime, timezone
        binding = settings.analysis
        if binding is None:
            return
        for connection in settings.connections:
            if connection.id == binding.connection_id:
                connection.quota_exhausted_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                ai_models.save(settings, system_update=True)
                return
    except Exception:  # noqa: BLE001
        pass


def mark_analysis_quota_exhausted() -> None:
    """1.5.9 3B/N3: stamp on precheck OR real insufficient_quota (closed loop with connection-test clear)."""
    try:
        settings = ai_models.load()
    except Exception:  # noqa: BLE001
        return
    _mark_quota_exhausted(settings)


MIN_IMPORT_FREE_DISK_BYTES = 512 * 1024 * 1024  # 512 MiB pre-submit safety floor


def ensure_disk_space_usable(
    *,
    min_free_bytes: int = MIN_IMPORT_FREE_DISK_BYTES,
    data_dir: Path | None = None,
) -> None:
    """Pre-submit disk guard: stop critically full data drives before entering screening."""
    import shutil
    from backend.core.path_utils import get_data_directory

    target = Path(data_dir) if data_dir is not None else Path(get_data_directory())
    probe_dir = target
    while not probe_dir.exists() and probe_dir.parent != probe_dir:
        probe_dir = probe_dir.parent
    try:
        free_bytes = int(shutil.disk_usage(probe_dir).free)
    except OSError:
        return  # Fail-open on exotic/unreadable filesystems
    if free_bytes < min_free_bytes:
        free_mb = max(0, free_bytes // (1024 * 1024))
        raise UserFacingError(
            f'当前数据盘可用空间不足（仅剩 {free_mb} MB），无法启动剪辑。'
            '请先清理历史项目缓存，或在「设置 → 通用」中更换数据目录至其他磁盘后重试。',
            code='insufficient_disk_space',
        )


def maybe_mark_quota_from_failure(error=None, *, upstream_error_type: str | None = None) -> None:
    """Stamp when this failure is insufficient_quota (precheck or live provider)."""
    upstream = upstream_error_type
    if upstream is None and error is not None:
        upstream = getattr(error, 'upstream_error_type', None)
        if not upstream and type(error).__name__ == 'QuotaExhausted':
            upstream = 'insufficient_quota'
    if upstream == 'insufficient_quota' or getattr(error, 'code', None) == 'insufficient_quota':
        mark_analysis_quota_exhausted()


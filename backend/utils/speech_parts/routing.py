"""Multi-engine ASR routing and mutual fallback (SenseVoice <-> Cloud ASR <-> Local Whisper)."""
import logging
from pathlib import Path
from typing import Dict, List, Optional

from backend.utils.speech_parts.types_and_audio import (
    LanguageCode,
    SpeechRecognitionConfig,
    SpeechRecognitionError,
    SpeechRecognitionMethod,
)

logger = logging.getLogger("backend.utils.speech_recognizer")


def _sr():
    from backend.utils import speech_recognizer

    return speech_recognizer


def _stash_speech_api_key(config: SpeechRecognitionConfig, api_key: str) -> None:
    """导入任务会把设置里的密钥一并传进来。接住它，避免在进到 Whisper 之前就 TypeError。"""
    method = config.method
    if method == SpeechRecognitionMethod.OPENAI_API:
        config.openai_api_key = api_key
    elif method == SpeechRecognitionMethod.AZURE_SPEECH:
        config.azure_speech_key = api_key
    elif method == SpeechRecognitionMethod.ALIYUN_SPEECH:
        config.aliyun_access_key = api_key
    elif method == SpeechRecognitionMethod.CUSTOM_API:
        config.custom_api_key = api_key


def configured_whisper_model(fallback: str = "base") -> str:
    from backend.services.ai_model_settings import load

    settings = load()
    return (
        settings.transcription.model
        if settings and settings.transcription and settings.transcription.provider == "whisper_local"
        else fallback
    )


def _run_sensevoice_local(
    video_path: Path,
    output_path: Optional[Path],
    language: str,
    timeout: int,
    *,
    reason: str = "selected",
) -> Path:
    from backend.core import llm_usage
    from backend.core.job_budget import pause_clip_job_budget
    from backend.services.cloud_transcription import record_asr_info
    from backend.services.sensevoice_runtime import transcribe

    sr = _sr()
    started = sr.time.monotonic()
    logger.info("Local ASR started: provider=sensevoice_local model=SenseVoiceSmall language=%s reason=%s", language, reason)
    with pause_clip_job_budget():
        result = transcribe(Path(video_path), output_path, language, timeout)
    elapsed = round(sr.time.monotonic() - started, 2)
    record_asr_info(asr_provider="sensevoice_local", asr_model="SenseVoiceSmall", asr_route="local")
    llm_usage.record_asr("sensevoice_local", "SenseVoiceSmall", route="local", seconds=elapsed)
    logger.info("Local ASR completed: provider=sensevoice_local model=SenseVoiceSmall seconds=%.2f reason=%s", elapsed, reason)
    return result


def _local_whisper_ready_model(preferred: Optional[str] = None) -> Optional[str]:
    try:
        from backend.core.asr_catalog import valid_whisper_model_names
        from backend.services import whisper_runtime
        from backend.services.whisper_model_manager import canonical_model_name, get_model_manager

        if whisper_runtime.get_status().get("status") != "installed":
            return None
        manager = get_model_manager()
        valid_models = valid_whisper_model_names()
        candidates: list[str] = []
        if preferred:
            canon = canonical_model_name(preferred)
            if canon in valid_models:
                candidates.append(canon)
        for name in ("base", "small", "large-v3-turbo", "tiny", "medium", "large-v3", *manager.model_configs.keys()):
            if name not in candidates:
                candidates.append(name)
        for name in candidates:
            if name in manager.model_configs and manager.get_local_model_path(name) is not None:
                return name
    except Exception as exc:  # noqa: BLE001
        logger.debug("local whisper ready model probe failed (%s)", type(exc).__name__)
        return None
    return None


def _is_fallback_eligible_speech_error(exc: SpeechRecognitionError) -> bool:
    from backend.pipeline import media_precheck

    msg = str(exc or "")
    if media_precheck.is_no_audio_text(msg):
        return False
    if any(
        token in msg
        for token in (
            "已超过时间上限",
            "转写超时",
            "未识别出任何语音",
            "未识别出可用人声",
            "没有从这段视频",
            "视频音轨过长",
        )
    ):
        return False
    return True


def generate_subtitle_for_video(
    video_path: Path,
    output_path: Optional[Path] = None,
    method: str = "auto",
    language: str = "auto",
    model: Optional[str] = None,
    enable_fallback: Optional[bool] = None,
    enable_timestamps: bool = True,
    enable_punctuation: bool = True,
    enable_speaker_diarization: bool = False,
    timeout: int = 0,
    api_key: Optional[str] = None,
) -> Path:
    """为视频生成字幕文件的统一路由入口（支持 SenseVoice / 云端 ASR / 本地 Whisper 互为回退）。"""
    from backend.pipeline.media_precheck import NO_AUDIO_MESSAGE, has_audio
    from backend.services.ai_model_settings import load as load_model_settings
    from backend.services.cloud_transcription import clear_asr_info, record_asr_info

    sr = _sr()
    if has_audio(video_path) is False:
        raise SpeechRecognitionError(NO_AUDIO_MESSAGE)
    clear_asr_info()
    model_settings = load_model_settings()
    selection = model_settings.transcription if model_settings else None

    caller_forbade_fallback = enable_fallback is False
    tried_sensevoice = False
    if method == "sensevoice_local" or (method == "auto" and selection and selection.provider == "sensevoice_local"):
        tried_sensevoice = True
        try:
            return _run_sensevoice_local(video_path, output_path, language, timeout, reason="selected")
        except (SpeechRecognitionError, RuntimeError) as sv_err:
            from backend.core import project_cancellation
            if isinstance(sv_err, (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, project_cancellation.ServiceRestarted)):
                raise
            eligible = isinstance(sv_err, RuntimeError) or _is_fallback_eligible_speech_error(sv_err)
            fallback_model = (
                _local_whisper_ready_model(model)
                if (method == "auto" and not caller_forbade_fallback and eligible)
                else None
            )
            if not fallback_model:
                raise
            logger.warning("SenseVoice local ASR failed (%s); falling back to installed Whisper model=%s: %s", type(sv_err).__name__, fallback_model, sv_err)
            method = "whisper_local"
            model = fallback_model
            enable_fallback = False

    if method == "auto" and selection and selection.provider == "cloud":
        from backend.services.cloud_transcription import transcribe

        try:
            return transcribe(Path(video_path), output_path, model_settings, language, timeout)
        except Exception as cloud_err:  # noqa: BLE001
            from backend.core import project_cancellation

            if isinstance(cloud_err, (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, project_cancellation.ServiceRestarted)):
                raise
            if caller_forbade_fallback:
                raise
            if isinstance(cloud_err, SpeechRecognitionError) and not _is_fallback_eligible_speech_error(cloud_err):
                raise
            # Mutual ASR fallback: cloud ASR error/timeout -> ready local SenseVoice -> ready local Whisper
            try:
                from backend.services import sensevoice_runtime

                if sensevoice_runtime.status().get("status") == "ready":
                    logger.warning("Cloud ASR failed (%s); falling back to local SenseVoice", type(cloud_err).__name__)
                    return _run_sensevoice_local(video_path, output_path, language, timeout, reason="cloud_asr_fallback")
            except Exception as exc:  # noqa: BLE001
                logger.warning("SenseVoice cloud-ASR fallback failed (%s); falling back to local Whisper", type(exc).__name__)
            fallback_model = _local_whisper_ready_model(model)
            if fallback_model:
                logger.warning("Cloud ASR failed (%s); falling back to local Whisper model=%s", type(cloud_err).__name__, fallback_model)
                method = "whisper_local"
                model = fallback_model
                enable_fallback = False
            else:
                raise

    local_selected = bool(selection and selection.provider == "whisper_local")
    if method == "auto" and local_selected:
        method = "whisper_local"
    if not tried_sensevoice and method in ("auto", "whisper_local"):
        use_sensevoice_fallback = False
        try:
            from backend.services import sensevoice_runtime, whisper_runtime
            from backend.services.whisper_model_manager import canonical_model_name, get_model_manager

            whisper_status = whisper_runtime.get_status().get("status")
            chosen_model = canonical_model_name(model or configured_whisper_model())
            manager = get_model_manager()
            whisper_installing = whisper_status == "installing"
            model_downloading = manager.download_status(chosen_model) == "downloading"
            whisper_ok = whisper_status == "installed"
            model_ok = chosen_model not in manager.model_configs or manager.get_local_model_path(chosen_model) is not None
            if (
                not whisper_installing
                and not model_downloading
                and (not whisper_ok or not model_ok)
                and sensevoice_runtime.status().get("status") == "ready"
            ):
                use_sensevoice_fallback = True
        except Exception as exc:  # noqa: BLE001
            logger.debug("SenseVoice readiness probe failed (%s); using Whisper path", type(exc).__name__)
        if use_sensevoice_fallback:
            return _run_sensevoice_local(video_path, output_path, language, timeout, reason="whisper_unavailable_fallback")

    if enable_fallback is None:
        enable_fallback = not local_selected
    model = model or configured_whisper_model()
    config = SpeechRecognitionConfig(
        method=SpeechRecognitionMethod(method) if method != "auto" else SpeechRecognitionMethod.WHISPER_LOCAL,
        language=LanguageCode(language),
        model=model,
        enable_fallback=enable_fallback,
        enable_timestamps=enable_timestamps,
        enable_punctuation=enable_punctuation,
        enable_speaker_diarization=enable_speaker_diarization,
        timeout=timeout,
    )
    if api_key:
        _stash_speech_api_key(config, api_key)

    recognizer = sr.SpeechRecognizer()

    if method == "auto":
        available_methods = recognizer.get_available_methods()
        priority_methods = [
            SpeechRecognitionMethod.WHISPER_LOCAL,
            SpeechRecognitionMethod.OPENAI_API,
            SpeechRecognitionMethod.AZURE_SPEECH,
            SpeechRecognitionMethod.GOOGLE_SPEECH,
            SpeechRecognitionMethod.ALIYUN_SPEECH,
            SpeechRecognitionMethod.CUSTOM_API,
        ]
        for priority_method in priority_methods:
            if available_methods.get(priority_method, False):
                config.method = priority_method
                break
        else:
            raise SpeechRecognitionError("没有可用的语音识别服务，请安装whisper或配置API密钥")

    from backend.core import llm_usage

    started = sr.time.monotonic()
    logger.info("Local ASR started: provider=%s model=%s language=%s", config.method.value, config.model, language)
    try:
        result = recognizer.generate_subtitle(video_path, output_path, config)
    except SpeechRecognitionError as whisper_err:
        if (
            config.method == SpeechRecognitionMethod.WHISPER_LOCAL
            and not caller_forbade_fallback
            and not tried_sensevoice
            and _is_fallback_eligible_speech_error(whisper_err)
        ):
            sv_ready = False
            try:
                from backend.services import sensevoice_runtime

                sv_ready = sensevoice_runtime.status().get("status") == "ready"
            except Exception as exc:  # noqa: BLE001
                logger.debug("SenseVoice status probe failed (%s)", type(exc).__name__)
                sv_ready = False
            if sv_ready:
                logger.warning("Whisper local ASR failed at runtime; falling back to ready SenseVoice: %s", whisper_err)
                return _run_sensevoice_local(video_path, output_path, language, timeout, reason="whisper_runtime_fallback")
        raise
    elapsed = round(sr.time.monotonic() - started, 2)
    record_asr_info(asr_provider=config.method.value, asr_model=str(config.model or ""), asr_route="local")
    llm_usage.record_asr(config.method.value, str(config.model or ""), route="local", seconds=elapsed)
    logger.info("Local ASR completed: provider=%s model=%s seconds=%.2f", config.method.value, config.model, elapsed)
    return result


def get_available_speech_recognition_methods() -> Dict[str, bool]:
    """获取可用的语音识别方法"""
    recognizer = _sr().SpeechRecognizer()
    available_methods = recognizer.get_available_methods()
    return {method.value: available for method, available in available_methods.items()}


def get_supported_languages() -> List[str]:
    """获取支持的语言列表"""
    return [lang.value for lang in LanguageCode]


def get_whisper_models() -> List[str]:
    """获取可用的Whisper模型列表"""
    return ["tiny", "base", "small", "medium", "large"]

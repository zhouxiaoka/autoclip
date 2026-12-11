"""语音识别工具公开门面 — 按引擎组合 `speech_parts/` 子模块。"""
import logging
import os  # noqa: F401 - monkeypatched by tests
import subprocess  # noqa: F401 - monkeypatched by tests
import time  # noqa: F401 - monkeypatched by clock/progress tests
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from backend.utils.ffmpeg_utils import get_ffmpeg_path  # noqa: F401
from backend.utils.speech_parts import cloud_engines, whisper_engine
from backend.utils.speech_parts.routing import (  # noqa: F401
    _is_fallback_eligible_speech_error,
    _local_whisper_ready_model,
    _run_sensevoice_local,
    _stash_speech_api_key,
    configured_whisper_model,
    generate_subtitle_for_video,
    get_available_speech_recognition_methods,
    get_supported_languages,
    get_whisper_models,
)
from backend.utils.speech_parts.types_and_audio import (  # noqa: F401
    _MAX_FFMPEG_PCM_BYTES,
    _SRT_TIMESTAMP,
    SIMPLIFIED_ZH_INITIAL_PROMPT,
    LanguageCode,
    SpeechRecognitionConfig,
    SpeechRecognitionError,
    SpeechRecognitionMethod,
    _decode_audio_via_ffmpeg,
    _should_decode_with_ffmpeg,
    describe_whisper_failure,
    extract_audio_from_video,
    format_srt_timestamp,
    resolve_local_whisper_backend,
    segments_to_srt,
    srt_body_has_cue_text,
    srt_has_cue_text,
    vad_backend_failed,
)
from backend.utils.speech_parts.whisper_clock import (  # noqa: F401
    _WHISPER_WORKER_SCRIPT,
    WHISPER_DURATION_MULTIPLIER,
    WHISPER_MIN_BUDGET_SEC,
    WHISPER_POLL_SEC,
    WHISPER_TIMEOUT_MESSAGE,
    WHISPER_UNKNOWN_DURATION_BUDGET_SEC,
    WHISPER_WORKER_CRASH_MESSAGE,
    WHISPER_WORKER_STARTUP_TIMEOUT_SEC,
    _await_whisper,
    _close_segments,
    _emit_whisper_progress,
    _emit_worker_event,
    _ensure_whisper_clock,
    _fail_whisper_clock,
    _positive_duration,
    _pulse_whisper_progress,
    _spawn_whisper_worker,
    _stop_whisper_worker,
    _use_whisper_subprocess,
    _WhisperClock,
    _worker_event_hook,
    local_whisper_budget_seconds,
    probe_media_duration,
    whisper_worker_events,
)

logger = logging.getLogger(__name__)


class SpeechRecognizer:
    """语音识别器，支持多种语音识别服务（门面委托至 `speech_parts/`）。"""

    def __init__(self, config: Optional[SpeechRecognitionConfig] = None):
        self.config = config or SpeechRecognitionConfig()
        self.available_methods = self._check_available_methods()

    def _check_available_methods(self) -> Dict[SpeechRecognitionMethod, bool]:
        return {
            SpeechRecognitionMethod.WHISPER_LOCAL: self._check_whisper_availability(),
            SpeechRecognitionMethod.OPENAI_API: self._check_openai_availability(),
            SpeechRecognitionMethod.AZURE_SPEECH: self._check_azure_speech_availability(),
            SpeechRecognitionMethod.GOOGLE_SPEECH: self._check_google_speech_availability(),
            SpeechRecognitionMethod.ALIYUN_SPEECH: self._check_aliyun_speech_availability(),
            SpeechRecognitionMethod.CUSTOM_API: self._check_custom_api_availability(),
        }

    def _check_whisper_availability(self) -> bool:
        try:
            from backend.services import whisper_runtime

            return whisper_runtime.is_installed()
        except Exception:
            logger.warning("本地Whisper未安装或不可用")
            return False

    def _check_openai_availability(self) -> bool:
        api_key = os.getenv("OPENAI_API_KEY")
        return api_key is not None and len(api_key.strip()) > 0

    def _check_azure_speech_availability(self) -> bool:
        return os.getenv("AZURE_SPEECH_KEY") is not None and os.getenv("AZURE_SPEECH_REGION") is not None

    def _check_google_speech_availability(self) -> bool:
        cred_file = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
        if cred_file and Path(cred_file).exists():
            return True
        return os.getenv("GOOGLE_SPEECH_API_KEY") is not None

    def _check_aliyun_speech_availability(self) -> bool:
        try:
            access_key = os.getenv("ALIYUN_API_KEY") or (self.config.aliyun_access_key if hasattr(self, "config") else None)
            return bool(access_key)
        except Exception as exc:
            logger.debug("speech credential check failed (%s)", type(exc).__name__)
            return False

    def _check_custom_api_availability(self) -> bool:
        if self.config.custom_api_url and self.config.custom_api_key:
            try:
                response = requests.get(f"{self.config.custom_api_url}/health", timeout=5)
                return response.status_code == 200
            except Exception as exc:
                logger.debug("whisper server health probe failed (%s)", type(exc).__name__)
                return False
        return False

    def _extract_audio_from_video(self, video_path: Path, output_dir: Path) -> Path:
        return extract_audio_from_video(video_path, output_dir)

    def generate_subtitle(
        self,
        video_path: Path,
        output_path: Optional[Path] = None,
        config: Optional[SpeechRecognitionConfig] = None,
    ) -> Path:
        if not video_path.exists():
            raise SpeechRecognitionError(f"视频文件不存在: {video_path}")
        config = config or self.config
        if output_path is None:
            output_path = video_path.parent / f"{video_path.stem}.{config.output_format}"
        try:
            if config.method == SpeechRecognitionMethod.WHISPER_LOCAL:
                return self._generate_subtitle_whisper_local(video_path, output_path, config)
            if config.method == SpeechRecognitionMethod.OPENAI_API:
                return self._generate_subtitle_openai_api(video_path, output_path, config)
            if config.method == SpeechRecognitionMethod.AZURE_SPEECH:
                return self._generate_subtitle_azure_speech(video_path, output_path, config)
            if config.method == SpeechRecognitionMethod.GOOGLE_SPEECH:
                return self._generate_subtitle_google_speech(video_path, output_path, config)
            if config.method == SpeechRecognitionMethod.ALIYUN_SPEECH:
                return self._generate_subtitle_aliyun_speech(video_path, output_path, config)
            if config.method == SpeechRecognitionMethod.CUSTOM_API:
                return self._generate_subtitle_custom_api(video_path, output_path, config)
            raise SpeechRecognitionError(f"不支持的语音识别方法: {config.method}")
        except SpeechRecognitionError as e:
            if (
                config.enable_fallback
                and config.method != config.fallback_method
                and self.available_methods.get(config.fallback_method, False)
            ):
                logger.warning(f"主方法 {config.method} 失败: {e}")
                logger.info(f"尝试回退到 {config.fallback_method}")
                fallback_config = SpeechRecognitionConfig(
                    method=config.fallback_method,
                    language=config.language,
                    model=config.model,
                    timeout=config.timeout,
                    output_format=config.output_format,
                    enable_timestamps=config.enable_timestamps,
                    enable_punctuation=config.enable_punctuation,
                    enable_speaker_diarization=config.enable_speaker_diarization,
                    enable_fallback=False,
                )
                return self.generate_subtitle(video_path, output_path, fallback_config)
            raise

    @staticmethod
    def _format_srt_timestamp(seconds: float) -> str:
        return format_srt_timestamp(seconds)

    @classmethod
    def _segments_to_srt(cls, segments: List[Dict[str, Any]]) -> str:
        return segments_to_srt(segments)

    def _generate_subtitle_whisper_local(
        self, video_path: Path, output_path: Path, config: SpeechRecognitionConfig
    ) -> Path:
        return whisper_engine.run_whisper_local(
            video_path,
            output_path,
            config,
            segments_to_srt_fn=self._segments_to_srt,
            subprocess_runner=self._run_whisper_local_subprocess,
        )

    def _run_whisper_local_subprocess(
        self, video_path: Path, output_path: Path, config: SpeechRecognitionConfig, stop_errors: tuple
    ) -> Path:
        return whisper_engine.run_whisper_local_subprocess(video_path, output_path, config, stop_errors)

    def _generate_subtitle_openai_api(
        self, video_path: Path, output_path: Path, config: SpeechRecognitionConfig
    ) -> Path:
        return cloud_engines.generate_subtitle_openai_api(self.available_methods, video_path, output_path, config)

    def _generate_subtitle_azure_speech(
        self, video_path: Path, output_path: Path, config: SpeechRecognitionConfig
    ) -> Path:
        return cloud_engines.generate_subtitle_azure_speech(self.available_methods, video_path, output_path, config)

    def _generate_subtitle_google_speech(
        self, video_path: Path, output_path: Path, config: SpeechRecognitionConfig
    ) -> Path:
        return cloud_engines.generate_subtitle_google_speech(self.available_methods, video_path, output_path, config)

    def _generate_subtitle_aliyun_speech(
        self, video_path: Path, output_path: Path, config: SpeechRecognitionConfig
    ) -> Path:
        return cloud_engines.generate_subtitle_aliyun_speech(
            self.available_methods, self._extract_audio_from_video, video_path, output_path, config
        )

    def _generate_subtitle_custom_api(
        self, video_path: Path, output_path: Path, config: SpeechRecognitionConfig
    ) -> Path:
        return cloud_engines.generate_subtitle_custom_api(self._extract_audio_from_video, video_path, output_path, config)

    def get_available_methods(self) -> Dict[SpeechRecognitionMethod, bool]:
        return self.available_methods.copy()

    def get_supported_languages(self) -> List[LanguageCode]:
        return list(LanguageCode)

    def get_whisper_models(self) -> List[str]:
        return ["tiny", "base", "small", "medium", "large"]

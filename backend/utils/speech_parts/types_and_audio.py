"""Shared ASR types, SRT formatting, FFmpeg audio decoding, and Whisper error classification."""
import logging
import os
import re
import subprocess
import traceback
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("backend.utils.speech_recognizer")

SIMPLIFIED_ZH_INITIAL_PROMPT = "以下是普通话简体中文字幕。"

# Bound in-memory 16kHz mono 16-bit PCM fallback (~2.2 hours = 256 MB int16) so
# multi-hour recordings cannot exhaust desktop RAM during PyAV->FFmpeg recovery.
_MAX_FFMPEG_PCM_BYTES = 256 * 1024 * 1024

_SRT_TIMESTAMP = re.compile(
    r"^\d{2}:\d{2}:\d{2}[,.]\d{3}\s+-->\s+\d{2}:\d{2}:\d{2}[,.]\d{3}"
)


def _sr():
    from backend.utils import speech_recognizer

    return speech_recognizer


class SpeechRecognitionMethod(str, Enum):
    """语音识别方法枚举"""

    WHISPER_LOCAL = "whisper_local"
    OPENAI_API = "openai_api"
    AZURE_SPEECH = "azure_speech"
    GOOGLE_SPEECH = "google_speech"
    ALIYUN_SPEECH = "aliyun_speech"
    # 预留其他服务扩展
    CUSTOM_API = "custom_api"


class LanguageCode(str, Enum):
    """支持的语言代码"""

    # 中文
    CHINESE_SIMPLIFIED = "zh"
    CHINESE_TRADITIONAL = "zh-TW"
    # 英文
    ENGLISH = "en"
    ENGLISH_US = "en-US"
    ENGLISH_UK = "en-GB"
    # 日文
    JAPANESE = "ja"
    # 韩文
    KOREAN = "ko"
    # 法文
    FRENCH = "fr"
    # 德文
    GERMAN = "de"
    # 西班牙文
    SPANISH = "es"
    # 俄文
    RUSSIAN = "ru"
    # 阿拉伯文
    ARABIC = "ar"
    # 波斯文
    PERSIAN = "fa"
    # 葡萄牙文
    PORTUGUESE = "pt"
    # 意大利文
    ITALIAN = "it"
    # 自动检测
    AUTO = "auto"


@dataclass
class SpeechRecognitionConfig:
    """语音识别配置"""

    method: SpeechRecognitionMethod = SpeechRecognitionMethod.WHISPER_LOCAL
    language: LanguageCode = LanguageCode.AUTO
    model: str = "base"  # Whisper模型大小
    timeout: int = 0  # 秒。0：本地 Whisper 按音长封顶（local_whisper_budget_seconds）；其它识别路径不额外限制
    output_format: str = "srt"  # 输出格式
    enable_timestamps: bool = True  # 是否启用时间戳
    enable_punctuation: bool = True  # 是否启用标点符号
    enable_speaker_diarization: bool = False  # 是否启用说话人分离
    enable_fallback: bool = True  # 是否启用回退机制
    fallback_method: SpeechRecognitionMethod = SpeechRecognitionMethod.WHISPER_LOCAL  # 回退方法

    # API配置
    openai_api_key: Optional[str] = None
    azure_speech_key: Optional[str] = None
    azure_speech_region: Optional[str] = None
    google_credentials_path: Optional[str] = None
    aliyun_access_key: Optional[str] = None
    aliyun_access_secret: Optional[str] = None
    custom_api_url: Optional[str] = None
    custom_api_key: Optional[str] = None

    def __post_init__(self):
        """验证配置参数"""
        if not isinstance(self.method, SpeechRecognitionMethod):
            try:
                self.method = SpeechRecognitionMethod(self.method)
            except ValueError:
                raise ValueError(f"不支持的语音识别方法: {self.method}")

        if not isinstance(self.language, LanguageCode):
            try:
                self.language = LanguageCode(self.language)
            except ValueError:
                raise ValueError(f"不支持的语言代码: {self.language}")

        # 验证模型（从统一动态 ASR 目录加载，兼容 large / turbo 别名）
        from backend.core.asr_catalog import valid_whisper_model_names

        valid_models = valid_whisper_model_names()
        if self.model not in valid_models:
            raise ValueError(f"不支持的Whisper模型: {self.model}")

        if self.timeout < 0:
            raise ValueError("超时时间不能为负数")

        valid_formats = ["srt", "vtt", "txt", "json"]
        if self.output_format not in valid_formats:
            raise ValueError(f"不支持的输出格式: {self.output_format}")


class SpeechRecognitionError(Exception):
    """语音识别错误"""

    pass


def resolve_local_whisper_backend(device: Optional[str] = None) -> Tuple[str, str]:
    """返回 (device, compute_type)。

    默认 CPU + int8。``device="auto"`` 会在探测到 GPU 时改走 CUDA，再叠加
    ``compute_type="int8"`` 时，faster-whisper 1.2.1 的第一次 ``encode`` /
    ``generate`` 会抛 RuntimeError。桌面安装不依赖本机 CUDA，因此默认不走这条路径。
    """
    if device is None:
        device = os.getenv("AUTOCLIP_WHISPER_DEVICE", "cpu")
    device = (device or "cpu").strip().lower()
    if device == "cuda":
        return "cuda", "float16"
    if device == "mps":
        return "mps", "int8_float16"
    if device == "auto":
        return "auto", "default"
    return "cpu", "int8"


def vad_backend_failed(exc: BaseException) -> bool:
    """Silero VAD / onnxruntime 在转写前失败。encode 路径的 RuntimeError 不算。"""
    if type(exc).__name__ in {"Fail", "InvalidArgument", "NoSuchFile"}:
        return True
    blob = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return "vad.py" in blob or "onnxruntime" in blob


def _should_decode_with_ffmpeg(exc: BaseException, video_path: Path) -> bool:
    """Detect PyAV container/codec/API failures that bundled ffmpeg can decode cleanly."""
    if not video_path.exists() or isinstance(exc, (MemoryError, PermissionError)):
        return False
    if vad_backend_failed(exc):
        return False
    if isinstance(exc, TypeError) and "metadata_errors" in str(exc):
        return True
    module = type(exc).__module__ or ""
    if module == "av" or module.startswith("av."):
        return True
    low = f"{type(exc).__name__} {exc}".lower()
    return any(
        tok in low
        for tok in (
            "invaliddataerror",
            "invalid data found",
            "could not open",
            "averror",
            "moov atom",
            "ebml",
            "end of file",
        )
    )


def _decode_audio_via_ffmpeg(video_path: Path, clock, cause: BaseException):
    """Decode video audio to 16kHz mono float32 PCM using bundled ffmpeg via a temp WAV file."""
    import wave

    from backend.core import project_cancellation
    from backend.core.optional_deps import safe_import_optional

    np = safe_import_optional("numpy", reason="speech_ffmpeg_pcm_decode")
    if np is None:
        raise RuntimeError("numpy unavailable for ffmpeg audio decode") from cause
    from backend.core.desktop_env_guard import (
        ffmpeg_asr_extract_args,
        short_ascii_workdir,
        stage_safe_media_input,
    )

    sr = _sr()
    max_pcm_bytes = sr._MAX_FFMPEG_PCM_BYTES
    left = clock.remaining()
    if left <= 0:
        clock.check()
    with short_ascii_workdir(prefix="wsp") as tmp_dir:
        safe_src = stage_safe_media_input(video_path, tmp_dir)
        wav_path = tmp_dir / "audio.wav"
        max_file_bytes = max_pcm_bytes + 4096
        try:
            decoded = project_cancellation.run(
                ffmpeg_asr_extract_args(
                    safe_src,
                    wav_path,
                    ffmpeg_bin=sr.get_ffmpeg_path(),
                    max_file_bytes=max_file_bytes,
                ),
                capture_output=True,
                timeout=left,
                check=False,
            )
        except subprocess.TimeoutExpired:
            sr._fail_whisper_clock(clock)
        if wav_path.is_file() and wav_path.stat().st_size >= max_pcm_bytes:
            raise SpeechRecognitionError(
                "视频音轨过长，无法使用备用解码器加载。请分段导入，或直接附带 SRT 字幕。"
            ) from cause
        if decoded.returncode or not wav_path.is_file() or wav_path.stat().st_size <= 44:
            raise SpeechRecognitionError(
                "Whisper 无法解码视频音轨。请确认视频有可播放的人声，或导入 SRT 字幕。"
            ) from cause
        try:
            with wave.open(str(wav_path), "rb") as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                nframes = wf.getnframes()
                if channels != 1 or sampwidth != 2:
                    raise SpeechRecognitionError(
                        "Whisper 无法解码视频音轨。请确认视频有可播放的人声，或导入 SRT 字幕。"
                    ) from cause
                if nframes * channels * sampwidth >= max_pcm_bytes:
                    raise SpeechRecognitionError(
                        "视频音轨过长，无法使用备用解码器加载。请分段导入，或直接附带 SRT 字幕。"
                    ) from cause
                raw_pcm = wf.readframes(nframes)
        except (wave.Error, OSError, MemoryError) as wav_err:
            raise SpeechRecognitionError(
                "Whisper 无法解码视频音轨。请确认视频有可播放的人声，或导入 SRT 字幕。"
            ) from wav_err
    if not raw_pcm:
        raise SpeechRecognitionError(
            "Whisper 无法解码视频音轨。请确认视频有可播放的人声，或导入 SRT 字幕。"
        ) from cause
    try:
        return np.frombuffer(raw_pcm, np.int16).astype(np.float32) / 32768.0
    except MemoryError as mem_err:
        raise SpeechRecognitionError(
            "Whisper 转写时内存不足。请分段导入，或改用更小模型后重试。"
        ) from mem_err


def extract_audio_from_video(video_path: Path, output_dir: Path) -> Path:
    """从视频文件中提取 16kHz 单声道 WAV 音频。"""
    sr = _sr()
    try:
        ffmpeg_bin = sr.get_ffmpeg_path()
        result = sr.subprocess.run(
            [ffmpeg_bin, "-version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if result.returncode != 0:
            raise SpeechRecognitionError("ffmpeg不可用，请安装ffmpeg")

        audio_filename = f"{video_path.stem}_audio.wav"
        audio_path = output_dir / audio_filename

        if audio_path.exists():
            logger.info(f"音频文件已存在: {audio_path}")
            return audio_path

        logger.info(f"正在从视频提取音频: {video_path} -> {audio_path}")
        cmd = [
            ffmpeg_bin,
            "-i", str(video_path),
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", "16000",
            "-ac", "1",
            "-y",
            str(audio_path),
        ]
        result = sr.subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=300)
        if result.returncode != 0:
            raise SpeechRecognitionError(f"音频提取失败: {result.stderr}")
        if not audio_path.exists():
            raise SpeechRecognitionError("音频提取失败，输出文件不存在")
        logger.info(f"音频提取成功: {audio_path}")
        return audio_path
    except subprocess.TimeoutExpired:
        raise SpeechRecognitionError("音频提取超时")
    except SpeechRecognitionError:
        raise
    except Exception as e:
        raise SpeechRecognitionError(f"音频提取失败: {e}")


def format_srt_timestamp(seconds: float) -> str:
    if seconds is None or seconds < 0:
        seconds = 0.0
    ms = int(round(seconds * 1000.0))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def segments_to_srt(segments: List[Dict[str, Any]]) -> str:
    lines = []
    for i, seg in enumerate(segments, start=1):
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        start = format_srt_timestamp(seg.get("start", 0.0))
        end = format_srt_timestamp(seg.get("end", 0.0))
        lines.append(f"{i}\n{start} --> {end}\n{text}\n")
    return "\n".join(lines) + "\n"


def srt_body_has_cue_text(raw: str) -> bool:
    """至少有一条字幕正文。序号行和时间轴行不算。"""
    for line in (raw or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.isdigit() or _SRT_TIMESTAMP.match(stripped):
            continue
        return True
    return False


def srt_has_cue_text(path: Path) -> bool:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return srt_body_has_cue_text(raw)


def describe_whisper_failure(exc: BaseException) -> str:
    """给客户端的一句说明，不带本地路径。"""
    low = f"{type(exc).__name__} {exc}".lower()
    if isinstance(exc, ImportError) or "dll load failed" in low or "winerror 126" in low:
        return (
            "Whisper 运行时依赖加载失败。请到「设置 → 默认模型 → 语音转字幕」卸载后重新安装 Whisper，"
            "然后重启 AutoClip；Windows 用户还需检查 Microsoft Visual C++ 运行库。"
        )
    if isinstance(exc, MemoryError) or any(token in low for token in ("out of memory", "bad_alloc", "cannot allocate memory")):
        return "Whisper 转写时内存不足。请到「设置 → 默认模型 → 语音转字幕」改用 tiny 或 base 模型，关闭其他占用内存的程序后重试。"
    if isinstance(exc, PermissionError):
        return "Whisper 无法读写视频、模型或字幕文件。请检查文件访问权限，并确认文件没有被其他程序占用。"
    if any(token in low for token in ("connectionerror", "connecterror", "timeout", "certificate_verify_failed")):
        return "Whisper 模型下载连接失败。请检查网络，并到「设置 → 默认模型 → 语音转字幕」完成所选模型下载后重试。"
    if any(token in low for token in ("model.bin", "tokenizer.json", "config.json", "localentrynotfounderror")):
        return "Whisper 模型文件缺失或不完整。请到「设置 → 默认模型 → 语音转字幕」删除所选模型并重新下载后重试。"
    if any(token in low for token in ("invaliddataerror", "invalid data found", "does not have any audio", "no audio stream")):
        return "Whisper 无法解码视频音轨。请确认视频包含可播放的音频，或重新导入视频并附带 SRT 字幕。"
    if type(exc).__name__ in {"Fail", "InvalidArgument", "NoSuchFile"} or "onnxruntime" in low:
        return (
            "本地语音活动检测没有跑起来，字幕转写已中断。"
            "请确认视频里有人声；若刚安装过 Whisper，到「设置 → 默认模型 → 语音转字幕」重新安装后再试。"
        )
    if any(token in low for token in ("cuda", "cublas", "cudnn")):
        return (
            "本地 Whisper 在显卡上转写失败。"
            "请重试；若仍失败，去掉 AUTOCLIP_WHISPER_DEVICE 让它走 CPU 后再试。"
        )
    if "n_fft" in low or "no speech" in low or ("audio" in low and "empty" in low):
        return "没有从这段视频里识别到可用语音。请确认视频包含清晰人声，或直接导入 SRT 字幕。"
    return (
        "本地 Whisper 生成字幕失败。"
        "请到「设置 → 默认模型 → 语音转字幕」确认模型已下载，并检查视频有可播放的音轨；"
        "若仍失败，请通过反馈附上本次错误和脱敏日志。"
    )

"""
语音识别工具 - 支持多种语音识别服务
支持本地Whisper、OpenAI API、Azure Speech Services等多种语音识别服务
"""
import contextlib
import contextvars
import logging
import re
import subprocess
import json
import os
import asyncio
import threading
import time
import traceback
from typing import Callable, Optional, List, Dict, Any, Union, Tuple
from pathlib import Path
from enum import Enum
import requests
from dataclasses import dataclass
from .ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)


SIMPLIFIED_ZH_INITIAL_PROMPT = "以下是普通话简体中文字幕。"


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
        # 验证方法
        if not isinstance(self.method, SpeechRecognitionMethod):
            try:
                self.method = SpeechRecognitionMethod(self.method)
            except ValueError:
                raise ValueError(f"不支持的语音识别方法: {self.method}")
        
        # 验证语言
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
        
        # 验证超时时间
        if self.timeout < 0:
            raise ValueError("超时时间不能为负数")
        
        # 验证输出格式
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
    ``generate`` 会抛 RuntimeError。CTranslate2 把特征形状错误报成
    ValueError，所以这条 RuntimeError 是执行后端，不是坏的 mel。
    桌面安装不依赖本机 CUDA，因此默认不走这条路径。

    ``AUTOCLIP_WHISPER_DEVICE=cuda`` 用 float16（近期显卡上能跑通的类型）。
    ``auto`` 交给 CTranslate2 自己的 default，不再强制 int8。
    """
    if device is None:
        device = os.getenv("AUTOCLIP_WHISPER_DEVICE", "cpu")
    device = (device or "cpu").strip().lower()
    if device == "cuda":
        return "cuda", "float16"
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
    if isinstance(exc, TypeError) and 'metadata_errors' in str(exc):
        return True
    module = type(exc).__module__ or ''
    if module == 'av' or module.startswith('av.'):
        return True
    low = f"{type(exc).__name__} {exc}".lower()
    return any(
        tok in low
        for tok in (
            'invaliddataerror',
            'invalid data found',
            'could not open',
            'averror',
            'moov atom',
            'ebml',
            'end of file',
        )
    )


# Bound in-memory 16kHz mono 16-bit PCM fallback (~2.2 hours = 256 MB int16) so
# multi-hour recordings cannot exhaust desktop RAM during PyAV->FFmpeg recovery.
_MAX_FFMPEG_PCM_BYTES = 256 * 1024 * 1024


def _decode_audio_via_ffmpeg(video_path: Path, clock, cause: BaseException):
    """Decode video audio to 16kHz mono float32 PCM using bundled ffmpeg via a temp WAV file."""
    import tempfile
    import wave
    import numpy as np
    from backend.core import project_cancellation

    from backend.core.desktop_env_guard import ffmpeg_asr_extract_args, short_ascii_workdir, stage_safe_media_input

    left = clock.remaining()
    if left <= 0:
        clock.check()
    with short_ascii_workdir(prefix='wsp') as tmp_dir:
        safe_src = stage_safe_media_input(video_path, tmp_dir)
        wav_path = tmp_dir / 'audio.wav'
        max_file_bytes = _MAX_FFMPEG_PCM_BYTES + 4096
        try:
            decoded = project_cancellation.run(
                ffmpeg_asr_extract_args(
                    safe_src,
                    wav_path,
                    ffmpeg_bin=get_ffmpeg_path(),
                    max_file_bytes=max_file_bytes,
                ),
                capture_output=True,
                timeout=left,
                check=False,
            )
        except subprocess.TimeoutExpired:
            _fail_whisper_clock(clock)
        if wav_path.is_file() and wav_path.stat().st_size >= _MAX_FFMPEG_PCM_BYTES:
            raise SpeechRecognitionError(
                "视频音轨过长，无法使用备用解码器加载。请分段导入，或直接附带 SRT 字幕。"
            ) from cause
        if decoded.returncode or not wav_path.is_file() or wav_path.stat().st_size <= 44:
            raise SpeechRecognitionError(
                "Whisper 无法解码视频音轨。请确认视频有可播放的人声，或导入 SRT 字幕。"
            ) from cause
        try:
            with wave.open(str(wav_path), 'rb') as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                nframes = wf.getnframes()
                if channels != 1 or sampwidth != 2:
                    raise SpeechRecognitionError(
                        "Whisper 无法解码视频音轨。请确认视频有可播放的人声，或导入 SRT 字幕。"
                    ) from cause
                if nframes * channels * sampwidth >= _MAX_FFMPEG_PCM_BYTES:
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


_SRT_TIMESTAMP = re.compile(
    r"^\d{2}:\d{2}:\d{2}[,.]\d{3}\s+-->\s+\d{2}:\d{2}:\d{2}[,.]\d{3}"
)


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
    # 不把内部异常名（IndexError 之类）放进界面文案；类型和原文只进日志（RC156 #11）。
    return (
        "本地 Whisper 生成字幕失败。"
        "请到「设置 → 默认模型 → 语音转字幕」确认模型已下载，并检查视频有可播放的音轨；"
        "若仍失败，请通过反馈附上本次错误和脱敏日志。"
    )


# Local Whisper wall clock (C2). pause_clip_job_budget freezes the production /
# render provider cap for this CPU work; it does not by itself stop a transcribe
# that never calls an LLM. This deadline does. Model download stays on the
# paused provider clock only — it is a network step with its own error, and it
# is not charged against this transcribe cap.
# 3× audio duration, but at least a few minutes so a very short clip is not cut
# at 3× a few seconds. A positive config.timeout is the caller's cap and is not
# raised to 3× duration.
WHISPER_DURATION_MULTIPLIER = 3
WHISPER_MIN_BUDGET_SEC = 180.0
# ffprobe and faster-whisper both failed to report a length. Finite on purpose.
# transcribe() usually returns a duration before the lazy decode; that length
# replaces this provisional cap (see _WhisperClock.adopt_duration).
WHISPER_UNKNOWN_DURATION_BUDGET_SEC = 30 * 60
# How often the waiter rechecks a decode stuck inside the next segment.
WHISPER_POLL_SEC = 0.25
# Bounded startup deadline for worker process imports + model load before transcription starts.
WHISPER_WORKER_STARTUP_TIMEOUT_SEC = 180.0

WHISPER_TIMEOUT_MESSAGE = (
    "本地语音转写已超过时间上限，已停止。"
    "请缩短视频，或到「设置 → 默认模型 → 语音转字幕」改用更小的模型后重试。"
)

WHISPER_WORKER_CRASH_MESSAGE = (
    "本地 Whisper 转写进程意外退出（可能因内存不足或底层组件异常）。"
    "请到「设置 → 默认模型 → 语音转字幕」改用更小的模型（如 tiny/base）重试，或切换到本地 SenseVoice / 云端转写。"
)

_WHISPER_WORKER_SCRIPT = Path(__file__).resolve().parents[1] / "services" / "whisper_worker.py"
_worker_event_hook: contextvars.ContextVar[Optional[Callable[[dict[str, Any]], None]]] = contextvars.ContextVar(
    "whisper_worker_event_hook", default=None
)


@contextlib.contextmanager
def whisper_worker_events(callback: Callable[[dict[str, Any]], None]):
    """Context hook used by whisper_worker.py to stream structured lifecycle events to parent."""
    token = _worker_event_hook.set(callback)
    try:
        yield
    finally:
        _worker_event_hook.reset(token)


def _emit_worker_event(payload: dict[str, Any]) -> None:
    cb = _worker_event_hook.get()
    if cb is None:
        return
    try:
        cb(payload)
    except Exception as exc:  # noqa: BLE001
        logger.debug("speech progress callback failed (%s)", type(exc).__name__)


def _use_whisper_subprocess() -> bool:
    """Run real faster-whisper in an isolated child process; allow in-process inside the worker or test doubles."""
    import sys
    if os.getenv("AUTOCLIP_WHISPER_IN_PROCESS") == "1":
        return False
    mod = sys.modules.get("faster_whisper")
    if mod is not None and getattr(mod, "__file__", None) is None:
        return False
    return True


def _spawn_whisper_worker(cmd: list[str], *, env: dict[str, str]) -> subprocess.Popen:
    from backend.services import child_guard
    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "env": env,
        **child_guard.popen_kwargs(),
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, **kwargs)
    return child_guard.track(proc, "whisper")


def _stop_whisper_worker(proc: subprocess.Popen, *, kill_tree: bool = True) -> None:
    """Terminate the whisper worker AND any descendant processes (e.g. ffmpeg decode)."""
    import signal
    from backend.services import child_guard
    is_real_popen = isinstance(proc, subprocess.Popen)
    pid = getattr(proc, "pid", None)
    try:
        if not kill_tree and proc.poll() is not None:
            return
        if os.name == "nt":
            if is_real_popen and isinstance(pid, int) and pid > 0:
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(pid)],
                        capture_output=True,
                        timeout=5,
                        check=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.debug("taskkill cleanup failed (%s)", type(exc).__name__)
            if proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=3.0)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("subprocess kill/wait failed (%s)", type(exc).__name__)
            return

        if proc.poll() is None:
            if is_real_popen and isinstance(pid, int) and pid > 0:
                try:
                    os.killpg(pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        proc.terminate()
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("subprocess terminate fallback failed (%s)", type(exc).__name__)
            else:
                try:
                    proc.terminate()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("subprocess terminate failed (%s)", type(exc).__name__)
            try:
                proc.wait(timeout=1.5)
            except Exception as exc:  # noqa: BLE001
                logger.debug("subprocess graceful wait timed out (%s)", type(exc).__name__)

        # Always sweep the worker's process group with SIGKILL even if the leader exited quickly,
        # so descendant ffmpeg processes cannot linger after cancel/timeout.
        if is_real_popen and isinstance(pid, int) and pid > 0:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        if proc.poll() is None:
            child_guard._kill(proc)
            try:
                proc.wait(timeout=3.0)
            except Exception as exc:  # noqa: BLE001
                logger.debug("subprocess kill wait timed out (%s)", type(exc).__name__)
    finally:
        child_guard.untrack(proc)


def _positive_duration(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    # NaN fails `> 0`. Reject inf so a bad probe cannot disable the cap.
    if not (number > 0) or number == float("inf"):
        return None
    return number


def local_whisper_budget_seconds(timeout: float, duration: Optional[float]) -> float:
    """Seconds one local Whisper transcribe may run.

    A positive ``timeout`` is honored as given. ``timeout`` 0 uses
    ``3 × duration``, and at least ``WHISPER_MIN_BUDGET_SEC``. Unknown
    duration uses ``WHISPER_UNKNOWN_DURATION_BUDGET_SEC``.
    """
    if timeout and float(timeout) > 0:
        return float(timeout)
    known = _positive_duration(duration)
    if known is None:
        return float(WHISPER_UNKNOWN_DURATION_BUDGET_SEC)
    return max(float(WHISPER_MIN_BUDGET_SEC), WHISPER_DURATION_MULTIPLIER * known)


def probe_media_duration(video_path) -> Optional[float]:
    """One ffprobe via media_precheck. None when the length cannot be read.

    The probe has its own 30s timeout and is not part of the Whisper clock.
    Callers inside ``pause_clip_job_budget`` still do not spend the provider cap.
    """
    try:
        from backend.pipeline.media_precheck import probe
        found = probe(video_path) or {}
    except Exception:  # noqa: BLE001 - a missing probe must not leave the cap unlimited
        logger.debug("whisper duration probe failed", exc_info=True)
        return None
    return _positive_duration(found.get("duration"))


class _WhisperClock:
    """Deadline for one local Whisper run, shared by the decode thread and the waiter."""

    def __init__(self, seconds: float, *, unknown_provisional: bool = False) -> None:
        self.seconds = float(seconds)
        self.started = time.monotonic()
        self.deadline = self.started + self.seconds
        self.unknown_provisional = unknown_provisional
        self.cancelled = False
        self.announced = False
        self._lock = threading.Lock()

    def remaining(self) -> float:
        if self.cancelled:
            return 0.0
        return self.deadline - time.monotonic()

    def elapsed(self) -> float:
        return max(0.0, time.monotonic() - self.started)

    def check(self) -> None:
        if self.cancelled or time.monotonic() > self.deadline:
            _fail_whisper_clock(self)

    def adopt_duration(self, timeout: float, duration: Optional[float]) -> None:
        """Replace an unknown-length cap, or grow one that is shorter than 3× the real length."""
        if self.cancelled or (timeout and float(timeout) > 0):
            return
        budget = local_whisper_budget_seconds(0, duration)
        if self.unknown_provisional or budget > self.seconds:
            self.seconds = budget
            self.deadline = self.started + budget
            self.unknown_provisional = False


def _fail_whisper_clock(clock: _WhisperClock) -> None:
    with clock._lock:
        first = not clock.announced
        clock.announced = True
        clock.cancelled = True
    if first:
        logger.warning("本地 Whisper 转写超过时间上限（%.0f 秒），已停止", clock.seconds)
    raise SpeechRecognitionError(WHISPER_TIMEOUT_MESSAGE)


def _ensure_whisper_clock(state: dict, video_path, timeout: float) -> _WhisperClock:
    clock = state.get("clock")
    if clock is not None:
        return clock
    probed = probe_media_duration(video_path)
    state["total"] = probed
    explicit = bool(timeout and float(timeout) > 0)
    clock = _WhisperClock(
        local_whisper_budget_seconds(timeout, probed),
        unknown_provisional=probed is None and not explicit,
    )
    state["clock"] = clock
    return clock


def _close_segments(seg_iter) -> None:
    closer = getattr(seg_iter, "close", None)
    if not callable(closer):
        return
    try:
        closer()
    except Exception:  # noqa: BLE001 - closing the decoder must not hide the real error
        logger.debug("whisper segment iterator close failed", exc_info=True)


def _emit_whisper_progress(clock: _WhisperClock, processed, total, *, done: bool = False) -> None:
    """Heartbeat for analysis.percent.

    When the audio length is known, the fraction is processed / length (the
    same segment ``report`` as before). When it is not, move across this
    finite cap so the bar does not sit still for the whole transcribe.
    """
    from backend.utils.transcription_progress import report
    audio = _positive_duration(total)
    if audio is not None:
        report(audio if done else processed, audio)
        return
    span = clock.seconds
    if span > 0:
        report(span if done else min(clock.elapsed(), span), span)


def _pulse_whisper_progress(clock: _WhisperClock, state: dict) -> None:
    """While the next segment is blocked and length is unknown, keep percent moving."""
    if clock.cancelled or not state.get("settled"):
        return
    if _positive_duration(state.get("total")) is not None:
        return
    _emit_whisper_progress(clock, clock.elapsed(), None)


def _await_whisper(clock: _WhisperClock, fn, *, pulse=None):
    """Run ``fn`` until it finishes or ``clock`` runs out.

    The segment loop checks the clock after every segment. This wait is what
    stops a decode stuck inside ``next()`` between segments: the job fails as
    timeout even if that call never returns. The daemon thread may still be
    inside faster-whisper; it will not start another segment once cancelled.
    """
    holder: dict = {}
    lock = threading.Lock()
    ctx = contextvars.copy_context()

    def run() -> None:
        try:
            value = ctx.run(fn)
        except Exception as exc:  # noqa: BLE001 - re-raised on the caller thread
            with lock:
                holder["error"] = exc
        else:
            with lock:
                holder["value"] = value

    thread = threading.Thread(target=run, name="autoclip-whisper", daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            left = clock.remaining()
            if left <= 0:
                break
            thread.join(min(WHISPER_POLL_SEC, left))
            if thread.is_alive() and pulse is not None:
                pulse()
    except BaseException:
        clock.cancelled = True
        raise
    if thread.is_alive():
        clock.cancelled = True
        thread.join(WHISPER_POLL_SEC)
    with lock:
        error = holder.get("error")
        done = "value" in holder
        value = holder.get("value")
    if error is not None:
        raise error
    if done:
        return value
    _fail_whisper_clock(clock)


class SpeechRecognizer:
    """语音识别器，支持多种语音识别服务"""
    
    def __init__(self, config: Optional[SpeechRecognitionConfig] = None):
        self.config = config or SpeechRecognitionConfig()
        self.available_methods = self._check_available_methods()
    
    def _check_available_methods(self) -> Dict[SpeechRecognitionMethod, bool]:
        """检查可用的语音识别方法"""
        methods = {}
        
        # 检查本地Whisper
        methods[SpeechRecognitionMethod.WHISPER_LOCAL] = self._check_whisper_availability()
        
        # 检查OpenAI API
        methods[SpeechRecognitionMethod.OPENAI_API] = self._check_openai_availability()
        
        # 检查Azure Speech Services
        methods[SpeechRecognitionMethod.AZURE_SPEECH] = self._check_azure_speech_availability()
        
        # 检查Google Speech-to-Text
        methods[SpeechRecognitionMethod.GOOGLE_SPEECH] = self._check_google_speech_availability()
        
        # 检查阿里云语音识别
        methods[SpeechRecognitionMethod.ALIYUN_SPEECH] = self._check_aliyun_speech_availability()
        
        # 检查自定义API
        methods[SpeechRecognitionMethod.CUSTOM_API] = self._check_custom_api_availability()
        
        return methods
    
    def _check_whisper_availability(self) -> bool:
        """检查本地 Whisper(mlx) 运行时是否已安装。"""
        try:
            from backend.services import whisper_runtime
            return whisper_runtime.is_installed()
        except Exception:
            logger.warning("本地Whisper未安装或不可用")
            return False
    
    def _check_openai_availability(self) -> bool:
        """检查OpenAI API是否可用"""
        api_key = os.getenv("OPENAI_API_KEY")
        return api_key is not None and len(api_key.strip()) > 0
    
    def _check_azure_speech_availability(self) -> bool:
        """检查Azure Speech Services是否可用"""
        api_key = os.getenv("AZURE_SPEECH_KEY")
        region = os.getenv("AZURE_SPEECH_REGION")
        return api_key is not None and region is not None
    
    def _check_google_speech_availability(self) -> bool:
        """检查Google Speech-to-Text是否可用"""
        # 检查Google Cloud凭证文件
        cred_file = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
        if cred_file and Path(cred_file).exists():
            return True
        
        # 检查API密钥
        api_key = os.getenv("GOOGLE_SPEECH_API_KEY")
        return api_key is not None
    
    def _check_aliyun_speech_availability(self) -> bool:
        """检查阿里云语音识别是否可用"""
        try:
            # 检查配置中的API Key
            # 这里可以检查环境变量或者配置对象中的API Key
            access_key = os.getenv("ALIYUN_API_KEY") or (self.config.aliyun_access_key if hasattr(self, 'config') else None)
            return bool(access_key)
        except Exception as exc:
            logger.debug("speech credential check failed (%s)", type(exc).__name__)
            return False
    
    def _extract_audio_from_video(self, video_path: Path, output_dir: Path) -> Path:
        """
        从视频文件中提取音频
        
        Args:
            video_path: 视频文件路径
            output_dir: 输出目录
            
        Returns:
            提取的音频文件路径
        """
        try:
            # 检查ffmpeg是否可用
            ffmpeg_bin = get_ffmpeg_path()
            result = subprocess.run([ffmpeg_bin, '-version'], 
                                  capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10)
            if result.returncode != 0:
                raise SpeechRecognitionError("ffmpeg不可用，请安装ffmpeg")
            
            # 生成音频文件路径
            audio_filename = f"{video_path.stem}_audio.wav"
            audio_path = output_dir / audio_filename
            
            # 如果音频文件已存在，直接返回
            if audio_path.exists():
                logger.info(f"音频文件已存在: {audio_path}")
                return audio_path
            
            logger.info(f"正在从视频提取音频: {video_path} -> {audio_path}")
            
            # 使用ffmpeg提取音频
            cmd = [
                ffmpeg_bin,
                '-i', str(video_path),
                '-vn',  # 不处理视频流
                '-acodec', 'pcm_s16le',  # 使用PCM 16位编码
                '-ar', '16000',  # 采样率16kHz
                '-ac', '1',  # 单声道
                '-y',  # 覆盖输出文件
                str(audio_path)
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', timeout=300)
            
            if result.returncode != 0:
                raise SpeechRecognitionError(f"音频提取失败: {result.stderr}")
            
            if not audio_path.exists():
                raise SpeechRecognitionError("音频提取失败，输出文件不存在")
            
            logger.info(f"音频提取成功: {audio_path}")
            return audio_path
            
        except subprocess.TimeoutExpired:
            raise SpeechRecognitionError("音频提取超时")
        except Exception as e:
            raise SpeechRecognitionError(f"音频提取失败: {e}")
    
    def generate_subtitle(self, video_path: Path, output_path: Optional[Path] = None, 
                         config: Optional[SpeechRecognitionConfig] = None) -> Path:
        """
        生成字幕文件
        
        Args:
            video_path: 视频文件路径
            output_path: 输出字幕文件路径
            config: 语音识别配置
            
        Returns:
            生成的字幕文件路径
            
        Raises:
            SpeechRecognitionError: 语音识别失败
        """
        if not video_path.exists():
            raise SpeechRecognitionError(f"视频文件不存在: {video_path}")
        
        # 使用传入的配置或默认配置
        config = config or self.config
        
        # 确定输出路径
        if output_path is None:
            output_path = video_path.parent / f"{video_path.stem}.{config.output_format}"
        
        # 根据配置的方法选择识别服务，支持回退机制
        try:
            if config.method == SpeechRecognitionMethod.WHISPER_LOCAL:
                return self._generate_subtitle_whisper_local(video_path, output_path, config)
            elif config.method == SpeechRecognitionMethod.OPENAI_API:
                return self._generate_subtitle_openai_api(video_path, output_path, config)
            elif config.method == SpeechRecognitionMethod.AZURE_SPEECH:
                return self._generate_subtitle_azure_speech(video_path, output_path, config)
            elif config.method == SpeechRecognitionMethod.GOOGLE_SPEECH:
                return self._generate_subtitle_google_speech(video_path, output_path, config)
            elif config.method == SpeechRecognitionMethod.ALIYUN_SPEECH:
                return self._generate_subtitle_aliyun_speech(video_path, output_path, config)
            elif config.method == SpeechRecognitionMethod.CUSTOM_API:
                return self._generate_subtitle_custom_api(video_path, output_path, config)
            else:
                raise SpeechRecognitionError(f"不支持的语音识别方法: {config.method}")
        except SpeechRecognitionError as e:
            # 如果启用了回退机制且当前方法不是回退方法，则尝试回退
            if (config.enable_fallback and 
                config.method != config.fallback_method and 
                self.available_methods.get(config.fallback_method, False)):
                
                logger.warning(f"主方法 {config.method} 失败: {e}")
                logger.info(f"尝试回退到 {config.fallback_method}")
                
                # 创建回退配置
                fallback_config = SpeechRecognitionConfig(
                    method=config.fallback_method,
                    language=config.language,
                    model=config.model,
                    timeout=config.timeout,
                    output_format=config.output_format,
                    enable_timestamps=config.enable_timestamps,
                    enable_punctuation=config.enable_punctuation,
                    enable_speaker_diarization=config.enable_speaker_diarization,
                    enable_fallback=False  # 避免无限回退
                )
                
                return self.generate_subtitle(video_path, output_path, fallback_config)
            else:
                raise
    
    def _check_custom_api_availability(self) -> bool:
        """检查自定义API是否可用"""
        # 检查是否有配置自定义API
        if self.config.custom_api_url and self.config.custom_api_key:
            try:
                # 简单的健康检查
                response = requests.get(f"{self.config.custom_api_url}/health", timeout=5)
                return response.status_code == 200
            except Exception as exc:
                logger.debug("whisper server health probe failed (%s)", type(exc).__name__)
                return False
        return False
    
    @staticmethod
    def _format_srt_timestamp(seconds: float) -> str:
        if seconds is None or seconds < 0:
            seconds = 0.0
        ms = int(round(seconds * 1000.0))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    @classmethod
    def _segments_to_srt(cls, segments: List[Dict[str, Any]]) -> str:
        lines = []
        for i, seg in enumerate(segments, start=1):
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            start = cls._format_srt_timestamp(seg.get("start", 0.0))
            end = cls._format_srt_timestamp(seg.get("end", 0.0))
            lines.append(f"{i}\n{start} --> {end}\n{text}\n")
        return "\n".join(lines) + "\n"

    def _generate_subtitle_whisper_local(self, video_path: Path, output_path: Path,
                                       config: SpeechRecognitionConfig) -> Path:
        """使用本地 faster-whisper 生成字幕（桌面按需安装的运行时）。"""
        from backend.services import whisper_runtime
        from backend.core.job_budget import JobDurationExceeded
        from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
        stop_errors = (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded)

        if not whisper_runtime.is_installed():
            raise SpeechRecognitionError(
                "本地 Whisper 运行时未安装。请到「设置 → 默认模型 → 语音转字幕」安装 Whisper，"
                "并下载一个模型后再试。也可以重新导入时带上 .srt 字幕。"
            )

        if not video_path.exists():
            raise SpeechRecognitionError(f"视频文件不存在: {video_path}")
        if video_path.stat().st_size == 0:
            raise SpeechRecognitionError(f"视频文件为空: {video_path}")
        if output_path.exists() and srt_has_cue_text(output_path):
            logger.info(f"字幕文件已存在，跳过Whisper处理: {output_path}")
            return output_path
        if output_path.exists():
            # 上次只写出空白文件时不能当成已经转写成功，否则重试会一直跳过 Whisper。
            try:
                output_path.unlink()
            except OSError:
                logger.warning("无法删除空白字幕文件，将尝试覆盖: %s", output_path)

        try:
            language = None if config.language == LanguageCode.AUTO else config.language.value.split("-")[0]
            models_dir = str(whisper_runtime.get_models_dir() / "hub")
            device, compute_type = resolve_local_whisper_backend()
            from backend.services.whisper_model_manager import canonical_model_name, get_model_manager
            manager = get_model_manager()
            cached_model = manager.get_local_model_path(config.model)
            if cached_model is None and canonical_model_name(config.model) in manager.model_configs:
                # Never hand a bare model name to faster-whisper: its own download ignores the
                # mirror fallback and shows no status (RC156 Win QA #6). Download via the manager.
                try:
                    # Download is outside the Whisper transcribe clock (C2): a
                    # network hang has its own error. It stays inside this pause
                    # so it still does not spend the provider/clip-job budget.
                    from backend.core.job_budget import pause_clip_job_budget
                    with pause_clip_job_budget():
                        cached_model = manager.ensure_downloaded(config.model)
                except stop_errors:
                    raise
                except Exception as exc:  # noqa: BLE001
                    # 每个下载源的失败原因只进日志；界面文案不带异常名和原文（RC156 #11）。
                    logger.warning("Whisper 模型 %s 下载失败: %s: %s", config.model, type(exc).__name__, exc)
                    raise SpeechRecognitionError(
                        f"Whisper 模型 {config.model} 下载失败。"
                        "请检查网络后到「设置 → 默认模型 → 语音转字幕」重新下载模型，或重新导入时带上 .srt 字幕。"
                    ) from exc
            logger.info(
                "使用 faster-whisper 生成字幕: model=%s lang=%s device=%s compute=%s",
                config.model, language or "auto", device, compute_type,
            )

            if _use_whisper_subprocess():
                return self._run_whisper_local_subprocess(video_path, output_path, config, stop_errors)

            whisper_runtime.ensure_on_path()  # 让 faster_whisper 可导入
            from faster_whisper import WhisperModel  # 延迟导入：运行时安装目录里的包

            def load_model(use_device: str, use_compute: str):
                from backend.core.memory_guard import recommended_whisper_cpu_threads
                return WhisperModel(
                    str(cached_model) if cached_model else config.model,
                    device=use_device,
                    compute_type=use_compute,
                    download_root=models_dir,
                    cpu_threads=recommended_whisper_cpu_threads(),
                    num_workers=1,
                )

            audio_input = str(video_path)
            # One clock for VAD retry and the CPU retry below. Download and
            # model load stay outside it.
            budget_state: dict = {"clock": None, "total": None, "settled": False}

            def transcribe(model, *, vad_filter: bool):
                nonlocal audio_input
                clock = _ensure_whisper_clock(budget_state, video_path, config.timeout)
                _emit_worker_event({"type": "stage", "stage": "transcribing"})

                def collect():
                    nonlocal audio_input
                    clock.check()
                    seg_iter = None
                    try:
                        transcribe_kwargs: Dict[str, Any] = {
                            "language": language,
                            "vad_filter": vad_filter,
                            "word_timestamps": True,
                        }
                        if language == "zh" and config.language != LanguageCode.CHINESE_TRADITIONAL:
                            transcribe_kwargs["initial_prompt"] = SIMPLIFIED_ZH_INITIAL_PROMPT
                        try:
                            seg_iter, info = model.transcribe(audio_input, **transcribe_kwargs)
                        except stop_errors:
                            raise
                        except Exception as exc:  # noqa: BLE001
                            if not isinstance(audio_input, str) or not _should_decode_with_ffmpeg(exc, video_path):
                                raise
                            # Existing installations may contain PyAV 19 or a container/codec that
                            # PyAV fails to open. Decode with bundled ffmpeg into 16kHz PCM instead.
                            logger.warning(
                                "Whisper PyAV 解码失败（%s），改用内置 ffmpeg 提取音轨重试",
                                type(exc).__name__,
                            )
                            audio_input = _decode_audio_via_ffmpeg(video_path, clock, exc)
                            clock.check()
                            seg_iter, info = model.transcribe(audio_input, **transcribe_kwargs)
                        heard = _positive_duration(getattr(info, "duration", None))
                        if heard is not None:
                            budget_state["total"] = heard
                            clock.adopt_duration(config.timeout, heard)
                            _emit_worker_event({"type": "duration", "duration": heard})
                        # Settled before the first next() so a blocked decode still
                        # has a heartbeat when the length never arrived.
                        budget_state["settled"] = True
                        total = budget_state.get("total")
                        collected = []
                        # faster-whisper decodes lazily: each segment is real progress (RC156 #14).
                        for segment in seg_iter:
                            clock.check()
                            collected.append({"start": segment.start, "end": segment.end, "text": segment.text,
                                              "words": [{"text": word.word, "start": word.start, "end": word.end}
                                                        for word in (getattr(segment, "words", None) or [])]})
                            _emit_whisper_progress(clock, segment.end, total)
                        clock.check()
                        _emit_whisper_progress(clock, total, total, done=True)
                        return collected, info
                    finally:
                        _close_segments(seg_iter)

                return _await_whisper(
                    clock, collect, pulse=lambda: _pulse_whisper_progress(clock, budget_state),
                )

            def transcribe_with_vad_fallback(model):
                try:
                    collected, info = transcribe(model, vad_filter=True)
                except stop_errors:
                    raise
                except Exception as exc:  # noqa: BLE001
                    if not vad_backend_failed(exc):
                        raise
                    logger.warning(
                        "语音活动检测失败（%s），改为不过滤静音后再转写",
                        type(exc).__name__,
                    )
                    return transcribe(model, vad_filter=False)
                if any((seg.get("text") or "").strip() for seg in collected):
                    return collected, info
                # Quiet or noisy phone/creator speech can be completely dropped by Silero VAD.
                # Retry once with vad_filter=False before failing as transcription_empty.
                logger.info("开启静音过滤未识别到语音，改为关闭静音过滤重试一次")
                return transcribe(model, vad_filter=False)

            try:
                model = load_model(device, compute_type)
            except stop_errors:
                raise
            except Exception as exc:  # noqa: BLE001
                if device == "cpu":
                    raise
                logger.warning("Whisper 无法在 %s 上加载（%s），改用 CPU", device, type(exc).__name__)
                device = "cpu"
                model = load_model("cpu", "int8")

            try:
                from backend.core.job_budget import pause_clip_job_budget
                with pause_clip_job_budget():
                    segments, _info = transcribe_with_vad_fallback(model)
            except stop_errors:
                raise
            except RuntimeError as exc:
                if device == "cpu":
                    raise
                logger.warning(
                    "Whisper 在 %s 上转写失败（%s），改用 CPU 重试",
                    device, type(exc).__name__,
                )
                from backend.core.job_budget import pause_clip_job_budget
                with pause_clip_job_budget():
                    segments, _info = transcribe_with_vad_fallback(load_model("cpu", "int8"))

            cues = [seg for seg in segments if (seg.get("text") or "").strip()]
            if not cues:
                raise SpeechRecognitionError("Whisper 未识别出任何语音内容")

            body = self._segments_to_srt(cues)
            if not srt_body_has_cue_text(body):
                raise SpeechRecognitionError("Whisper 未识别出任何语音内容")

            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(body, encoding="utf-8")
            from backend.utils.word_timing import write_word_timing, sidecar_path
            try:
                write_word_timing(output_path, cues, getattr(_info, 'language', language))
            except (ValueError, OSError):
                sidecar_path(output_path).unlink(missing_ok=True)
                logger.warning("词级时间不可用，保留普通字幕")
            logger.info(f"本地 faster-whisper 字幕生成成功: {output_path}")
            return output_path

        except (SpeechRecognitionError, *stop_errors):
            raise
        except ModuleNotFoundError as e:
            raise SpeechRecognitionError(
                f"Whisper 运行时缺少依赖（{e}）。请到「设置 → 默认模型 → 语音转字幕」重新安装 Whisper。"
            )
        except Exception as e:  # noqa: BLE001
            # 不带 exc_info：LoggingIntegration 会把带堆栈的 error 记成 Sentry 异常。
            # 这里已经变成给客户端的 SpeechRecognitionError，进程继续跑。
            logger.warning("本地 faster-whisper 生成字幕失败: %s: %s", type(e).__name__, e)
            raise SpeechRecognitionError(describe_whisper_failure(e)) from e

    def _run_whisper_local_subprocess(
        self,
        video_path: Path,
        output_path: Path,
        config: SpeechRecognitionConfig,
        stop_errors: tuple,
    ) -> Path:
        """Execute faster-whisper in an isolated child process with live progress, timeout, and cancellation."""
        import sys
        import tempfile
        from backend.core import project_cancellation
        from backend.core.job_budget import pause_clip_job_budget
        from backend.utils import transcription_progress

        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONFAULTHANDLER": "1",
            "AUTOCLIP_WHISPER_IN_PROCESS": "1",
        }
        with pause_clip_job_budget(), tempfile.TemporaryDirectory(
            prefix="autoclip-whisper-worker-", ignore_cleanup_errors=True
        ) as tmp_dir:
            # Probe inside pause_clip_job_budget() so up-to-30s ffprobe never consumes clip-job budget.
            probed_duration = _positive_duration(probe_media_duration(video_path))
            state_lock = threading.Lock()
            budget_state: dict[str, Any] = {"clock": None, "total": probed_duration, "settled": True}
            error_file = Path(tmp_dir) / "error.json"
            cmd = [
                sys.executable,
                str(_WHISPER_WORKER_SCRIPT),
                "--video", str(video_path),
                "--output", str(output_path),
                "--model", str(config.model),
                "--language", str(config.language.value),
                "--timeout", str(int(config.timeout or 0)),
                "--error-file", str(error_file),
            ]
            proc = _spawn_whisper_worker(cmd, env=env)
            ctx = contextvars.copy_context()

            def _ensure_transcribe_clock() -> _WhisperClock:
                with state_lock:
                    clock = budget_state["clock"]
                    if clock is None:
                        known = budget_state.get("total")
                        explicit = bool(config.timeout and float(config.timeout) > 0)
                        clock = _WhisperClock(
                            local_whisper_budget_seconds(config.timeout, known),
                            unknown_provisional=(not explicit and known is None),
                        )
                        budget_state["clock"] = clock
                    return clock

            def _drain_progress() -> None:
                stream = getattr(proc, "stdout", None)
                if stream is None:
                    return
                try:
                    for raw_line in stream:
                        line = (raw_line or "").strip()
                        if not line or not line.startswith("{"):
                            continue
                        try:
                            msg = json.loads(line)
                        except ValueError:
                            continue
                        kind = msg.get("type")
                        if kind == "stage" and msg.get("stage") == "transcribing":
                            _ensure_transcribe_clock()
                        elif kind == "duration":
                            heard = _positive_duration(msg.get("duration"))
                            if heard is not None:
                                clock = _ensure_transcribe_clock()
                                with state_lock:
                                    budget_state["total"] = heard
                                clock.adopt_duration(config.timeout, heard)
                        elif kind == "progress":
                            processed = msg.get("processed")
                            total = msg.get("total")
                            if isinstance(processed, (int, float)) and isinstance(total, (int, float)):
                                _ensure_transcribe_clock()
                                # Never adopt synthetic heartbeat totals as audio duration;
                                # genuine audio length arrives via the explicit "duration" event.
                                ctx.run(transcription_progress.report, float(processed), float(total))
                except Exception as exc:  # noqa: BLE001
                    logger.debug("whisper progress line parse skipped (%s)", type(exc).__name__)

            reader = threading.Thread(target=_drain_progress, name="whisper-worker-progress", daemon=True)
            reader.start()
            startup_deadline = time.monotonic() + float(WHISPER_WORKER_STARTUP_TIMEOUT_SEC)
            try:
                while proc.poll() is None:
                    project_cancellation.checkpoint()
                    with state_lock:
                        clock = budget_state["clock"]
                    if clock is None:
                        startup_left = startup_deadline - time.monotonic()
                        if startup_left <= 0:
                            _stop_whisper_worker(proc, kill_tree=True)
                            raise SpeechRecognitionError(WHISPER_TIMEOUT_MESSAGE)
                        wait_slice = min(WHISPER_POLL_SEC, max(0.01, startup_left))
                    else:
                        rem = clock.remaining()
                        if rem <= 0:
                            _stop_whisper_worker(proc, kill_tree=True)
                            _fail_whisper_clock(clock)
                        _pulse_whisper_progress(clock, budget_state)
                        wait_slice = min(WHISPER_POLL_SEC, max(0.01, rem))
                    try:
                        proc.wait(timeout=wait_slice)
                    except subprocess.TimeoutExpired:
                        pass
                project_cancellation.checkpoint()
            except stop_errors:
                _stop_whisper_worker(proc, kill_tree=True)
                raise
            finally:
                _stop_whisper_worker(proc, kill_tree=(proc.poll() is None))
                reader.join(timeout=2.0)
                stream = getattr(proc, "stdout", None)
                if stream is not None:
                    try:
                        stream.close()
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("subprocess stream close skipped (%s)", type(exc).__name__)

            rc = proc.poll()
            if rc == 0 and output_path.exists() and srt_has_cue_text(output_path):
                return output_path
            if error_file.is_file():
                try:
                    err_payload = json.loads(error_file.read_text(encoding="utf-8"))
                    message = str(err_payload.get("message") or "").strip()
                    if message:
                        raise SpeechRecognitionError(message)
                except (OSError, ValueError):
                    pass
            logger.warning("本地 Whisper 子进程异常退出: returncode=%s", rc)
            raise SpeechRecognitionError(WHISPER_WORKER_CRASH_MESSAGE)
    
    def _generate_subtitle_openai_api(self, video_path: Path, output_path: Path, 
                                    config: SpeechRecognitionConfig) -> Path:
        """使用OpenAI API生成字幕"""
        if not self.available_methods[SpeechRecognitionMethod.OPENAI_API]:
            raise SpeechRecognitionError("OpenAI API不可用，请设置OPENAI_API_KEY环境变量")
        
        try:
            logger.info(f"开始使用OpenAI API生成字幕: {video_path}")
            
            # 这里需要实现OpenAI API调用
            # 由于需要额外的依赖，这里先抛出异常
            raise SpeechRecognitionError("OpenAI API功能暂未实现，请使用本地Whisper")
            
        except Exception as e:
            error_msg = f"OpenAI API生成字幕时发生错误: {e}"
            logger.error(error_msg)
            raise SpeechRecognitionError(error_msg)
    
    def _generate_subtitle_azure_speech(self, video_path: Path, output_path: Path, 
                                      config: SpeechRecognitionConfig) -> Path:
        """使用Azure Speech Services生成字幕"""
        if not self.available_methods[SpeechRecognitionMethod.AZURE_SPEECH]:
            raise SpeechRecognitionError("Azure Speech Services不可用，请设置AZURE_SPEECH_KEY和AZURE_SPEECH_REGION环境变量")
        
        try:
            logger.info(f"开始使用Azure Speech Services生成字幕: {video_path}")
            
            # 这里需要实现Azure Speech Services调用
            raise SpeechRecognitionError("Azure Speech Services功能暂未实现，请使用本地Whisper")
            
        except Exception as e:
            error_msg = f"Azure Speech Services生成字幕时发生错误: {e}"
            logger.error(error_msg)
            raise SpeechRecognitionError(error_msg)
    
    def _generate_subtitle_google_speech(self, video_path: Path, output_path: Path, 
                                       config: SpeechRecognitionConfig) -> Path:
        """使用Google Speech-to-Text生成字幕"""
        if not self.available_methods[SpeechRecognitionMethod.GOOGLE_SPEECH]:
            raise SpeechRecognitionError("Google Speech-to-Text不可用，请设置GOOGLE_APPLICATION_CREDENTIALS或GOOGLE_SPEECH_API_KEY环境变量")
        
        try:
            logger.info(f"开始使用Google Speech-to-Text生成字幕: {video_path}")
            
            # 这里需要实现Google Speech-to-Text调用
            raise SpeechRecognitionError("Google Speech-to-Text功能暂未实现，请使用本地Whisper")
            
        except Exception as e:
            error_msg = f"Google Speech-to-Text生成字幕时发生错误: {e}"
            logger.error(error_msg)
            raise SpeechRecognitionError(error_msg)
    
    def _generate_subtitle_aliyun_speech(self, video_path: Path, output_path: Path, 
                                       config: SpeechRecognitionConfig) -> Path:
        """使用阿里云语音识别生成字幕"""
        if not self.available_methods[SpeechRecognitionMethod.ALIYUN_SPEECH]:
            raise SpeechRecognitionError("阿里云语音识别不可用，请配置API Key")
        
        try:
            logger.info(f"开始使用阿里云语音识别生成字幕: {video_path}")
            
            # 检查视频文件是否存在
            if not video_path.exists():
                raise SpeechRecognitionError(f"视频文件不存在: {video_path}")
            
            # 提取音频文件
            audio_path = self._extract_audio_from_video(video_path, output_path.parent)
            
            # 使用阿里云语音识别API
            # 注意：这里使用阿里云百炼的语音识别服务，默认使用qwen3-asr-flash模型
            import requests
            import base64
            
            # 读取音频文件并编码
            with open(audio_path, 'rb') as audio_file:
                audio_data = base64.b64encode(audio_file.read()).decode('utf-8')
            
            # 准备请求数据
            request_data = {
                "model": "qwen3-asr-flash",  # 使用最新的ASR模型
                "input": {
                    "audio": f"data:audio/wav;base64,{audio_data}"
                },
                "parameters": {
                    "format": "srt",  # 输出SRT格式
                    "enable_timestamps": config.enable_timestamps,
                    "enable_punctuation": config.enable_punctuation
                }
            }
            
            # 发送请求到阿里云百炼API
            headers = {
                'Authorization': f'Bearer {config.aliyun_access_key}',
                'Content-Type': 'application/json'
            }
            
            response = requests.post(
                'https://dashscope.aliyuncs.com/api/v1/services/aigc/audio/asr',
                headers=headers,
                json=request_data,
                timeout=config.timeout if config.timeout > 0 else 300
            )
            
            if response.status_code == 200:
                result = response.json()
                if result.get('output', {}).get('text'):
                    # 保存字幕文件
                    subtitle_content = result['output']['text']
                    with open(output_path, 'w', encoding='utf-8') as f:
                        f.write(subtitle_content)
                    
                    logger.info(f"阿里云语音识别字幕生成成功: {output_path}")
                    return output_path
                else:
                    raise SpeechRecognitionError("阿里云语音识别返回结果为空")
            else:
                error_detail = response.json().get('message', '未知错误') if response.headers.get('content-type', '').startswith('application/json') else response.text
                raise SpeechRecognitionError(f"阿里云语音识别API调用失败: {response.status_code} - {error_detail}")
            
        except Exception as e:
            error_msg = f"阿里云语音识别生成字幕时发生错误: {e}"
            logger.error(error_msg)
            raise SpeechRecognitionError(error_msg)
    
    def _generate_subtitle_custom_api(self, video_path: Path, output_path: Path, 
                                     config: SpeechRecognitionConfig) -> Path:
        """使用自定义API生成字幕"""
        if not config.custom_api_url or not config.custom_api_key:
            raise SpeechRecognitionError(
                "自定义API配置不完整，请配置 custom_api_url 和 custom_api_key"
            )
        
        try:
            logger.info(f"开始使用自定义API生成字幕: {video_path}")
            
            # 检查视频文件是否存在
            if not video_path.exists():
                raise SpeechRecognitionError(f"视频文件不存在: {video_path}")
            
            # 提取音频文件
            audio_path = self._extract_audio_from_video(video_path, output_path.parent)
            
            # 准备API请求
            headers = {
                'Authorization': f'Bearer {config.custom_api_key}',
                'Content-Type': 'audio/wav'
            }
            
            # 发送音频文件到API
            with open(audio_path, 'rb') as audio_file:
                files = {'audio': audio_file}
                data = {
                    'language': config.language.value if config.language != LanguageCode.AUTO else 'auto',
                    'format': config.output_format
                }
                
                response = requests.post(
                    f"{config.custom_api_url}/transcribe",
                    headers=headers,
                    files=files,
                    data=data,
                    timeout=config.timeout if config.timeout > 0 else 300
                )
            
            if response.status_code == 200:
                # 保存字幕文件
                subtitle_content = response.text
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write(subtitle_content)
                
                logger.info(f"自定义API字幕生成成功: {output_path}")
                return output_path
            else:
                raise SpeechRecognitionError(f"自定义API调用失败: {response.status_code} - {response.text}")
                
        except Exception as e:
            error_msg = f"自定义API生成字幕时发生错误: {e}"
            logger.error(error_msg)
            raise SpeechRecognitionError(error_msg)
    
    def get_available_methods(self) -> Dict[SpeechRecognitionMethod, bool]:
        """获取可用的语音识别方法"""
        return self.available_methods.copy()
    
    def get_supported_languages(self) -> List[LanguageCode]:
        """获取支持的语言列表"""
        return list(LanguageCode)
    
    def get_whisper_models(self) -> List[str]:
        """获取可用的Whisper模型列表"""
        return ["tiny", "base", "small", "medium", "large"]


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


def configured_whisper_model(fallback: str = 'base') -> str:
    from backend.services.ai_model_settings import load
    settings = load()
    return settings.transcription.model if settings and settings.transcription and settings.transcription.provider == 'whisper_local' else fallback


def generate_subtitle_for_video(video_path: Path, output_path: Optional[Path] = None, 
                               method: str = "auto", language: str = "auto", 
                               model: Optional[str] = None, enable_fallback: Optional[bool] = None,
                               enable_timestamps: bool = True,
                               enable_punctuation: bool = True,
                               enable_speaker_diarization: bool = False,
                               timeout: int = 0,
                               api_key: Optional[str] = None) -> Path:
    """
    为视频生成字幕文件的便捷函数
    
    Args:
        video_path: 视频文件路径
        output_path: 输出字幕文件路径
        method: 生成方法 ("auto", "whisper_local", "openai_api", "azure_speech", "google_speech", "aliyun_speech", "custom_api")
        language: 语言代码
        model: Whisper模型大小（仅对whisper_local有效）
        enable_fallback: 是否启用回退机制
        enable_timestamps: 是否保留时间戳（导入任务会传入）
        enable_punctuation: 是否保留标点（导入任务会传入）
        enable_speaker_diarization: 是否做说话人分离（导入任务会传入）
        timeout: 超时秒数。0 表示本地 Whisper 按音长封顶（约 3 倍，过短则至少数分钟）；其它方式不额外限制
        api_key: 云端转写密钥（导入任务会传入）
        
    Returns:
        生成的字幕文件路径
        
    Raises:
        SpeechRecognitionError: 语音识别失败
    """
    # 没有音轨的视频交给 Whisper 会抛 IndexError（RC156 #11），交给云端是白传。先用 ffprobe 确认。
    from backend.pipeline.media_precheck import NO_AUDIO_MESSAGE, has_audio
    if has_audio(video_path) is False:
        raise SpeechRecognitionError(NO_AUDIO_MESSAGE)
    # 创建配置。本地导入会带上设置里的时间戳 / 超时 / 密钥；缺了这些参数会在进 Whisper 之前 TypeError。
    from backend.services.ai_model_settings import load as load_model_settings
    from backend.services.cloud_transcription import clear_asr_info, record_asr_info
    clear_asr_info()
    model_settings = load_model_settings()
    selection = model_settings.transcription if model_settings else None
    def _run_sensevoice_local(reason: str = 'selected') -> Path:
        from backend.core import llm_usage
        from backend.core.job_budget import pause_clip_job_budget
        from backend.services.sensevoice_runtime import transcribe
        started = time.monotonic()
        logger.info('Local ASR started: provider=sensevoice_local model=SenseVoiceSmall language=%s reason=%s', language, reason)
        with pause_clip_job_budget():
            result = transcribe(Path(video_path), output_path, language, timeout)
        elapsed = round(time.monotonic() - started, 2)
        record_asr_info(asr_provider='sensevoice_local', asr_model='SenseVoiceSmall', asr_route='local')
        llm_usage.record_asr('sensevoice_local', 'SenseVoiceSmall', route='local', seconds=elapsed)
        logger.info('Local ASR completed: provider=sensevoice_local model=SenseVoiceSmall seconds=%.2f reason=%s', elapsed, reason)
        return result

    def _local_whisper_ready_model(preferred: Optional[str] = None) -> Optional[str]:
        try:
            from backend.services import whisper_runtime
            from backend.services.whisper_model_manager import canonical_model_name, get_model_manager
            if whisper_runtime.get_status().get('status') != 'installed':
                return None
            from backend.core.asr_catalog import valid_whisper_model_names

            manager = get_model_manager()
            valid_models = valid_whisper_model_names()
            candidates: list[str] = []
            if preferred:
                canon = canonical_model_name(preferred)
                if canon in valid_models:
                    candidates.append(canon)
            for name in ('base', 'small', 'large-v3-turbo', 'tiny', 'medium', 'large-v3', *manager.model_configs.keys()):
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
        msg = str(exc or '')
        if media_precheck.is_no_audio_text(msg):
            return False
        if any(
            token in msg
            for token in (
                '已超过时间上限',
                '转写超时',
                '未识别出任何语音',
                '未识别出可用人声',
                '没有从这段视频',
                '视频音轨过长',
            )
        ):
            return False
        return True

    caller_forbade_fallback = enable_fallback is False
    tried_sensevoice = False
    if method == 'sensevoice_local' or method == 'auto' and selection and selection.provider == 'sensevoice_local':
        tried_sensevoice = True
        try:
            return _run_sensevoice_local('selected')
        except SpeechRecognitionError as sv_err:
            fallback_model = (
                _local_whisper_ready_model(model)
                if (method == 'auto' and not caller_forbade_fallback and _is_fallback_eligible_speech_error(sv_err))
                else None
            )
            if not fallback_model:
                raise
            logger.warning('SenseVoice local ASR failed; falling back to installed Whisper model=%s: %s', fallback_model, sv_err)
            method = 'whisper_local'
            model = fallback_model
            enable_fallback = False
    if method == 'auto' and selection and selection.provider == 'cloud':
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
                if sensevoice_runtime.status().get('status') == 'ready':
                    logger.warning('Cloud ASR failed (%s); falling back to local SenseVoice', type(cloud_err).__name__)
                    return _run_sensevoice_local('cloud_asr_fallback')
            except Exception as exc:  # noqa: BLE001
                logger.warning("SenseVoice cloud-ASR fallback failed (%s); falling back to local Whisper", type(exc).__name__)
            fallback_model = _local_whisper_ready_model(model)
            if fallback_model:
                logger.warning('Cloud ASR failed (%s); falling back to local Whisper model=%s', type(cloud_err).__name__, fallback_model)
                method = 'whisper_local'
                model = fallback_model
                enable_fallback = False
            else:
                raise
    local_selected = bool(selection and selection.provider == 'whisper_local')
    if method == 'auto' and local_selected:
        method = 'whisper_local'
    if not tried_sensevoice and method in ('auto', 'whisper_local'):
        use_sensevoice_fallback = False
        try:
            from backend.services import sensevoice_runtime, whisper_runtime
            from backend.services.whisper_model_manager import canonical_model_name, get_model_manager
            whisper_status = whisper_runtime.get_status().get('status')
            chosen_model = canonical_model_name(model or configured_whisper_model())
            manager = get_model_manager()
            whisper_installing = whisper_status == 'installing'
            model_downloading = manager.download_status(chosen_model) == 'downloading'
            whisper_ok = whisper_status == 'installed'
            model_ok = chosen_model not in manager.model_configs or manager.get_local_model_path(chosen_model) is not None
            if (
                not whisper_installing
                and not model_downloading
                and (not whisper_ok or not model_ok)
                and sensevoice_runtime.status().get('status') == 'ready'
            ):
                use_sensevoice_fallback = True
        except Exception as exc:  # noqa: BLE001 - fall through to normal Whisper path on probe error only
            logger.debug("SenseVoice readiness probe failed (%s); using Whisper path", type(exc).__name__)
        if use_sensevoice_fallback:
            return _run_sensevoice_local('whisper_unavailable_fallback')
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
    
    recognizer = SpeechRecognizer()
    
    if method == "auto":
        # 自动选择最佳方法
        available_methods = recognizer.get_available_methods()
        
        # 按优先级选择方法（Whisper本地优先，因为免费且离线）
        priority_methods = [
            SpeechRecognitionMethod.WHISPER_LOCAL,
            SpeechRecognitionMethod.OPENAI_API,
            SpeechRecognitionMethod.AZURE_SPEECH,
            SpeechRecognitionMethod.GOOGLE_SPEECH,
            SpeechRecognitionMethod.ALIYUN_SPEECH,
            SpeechRecognitionMethod.CUSTOM_API
        ]
        
        for priority_method in priority_methods:
            if available_methods.get(priority_method, False):
                config.method = priority_method
                break
        else:
            raise SpeechRecognitionError("没有可用的语音识别服务，请安装whisper或配置API密钥")
    
    from backend.core import llm_usage
    started = time.monotonic()
    logger.info('Local ASR started: provider=%s model=%s language=%s', config.method.value, config.model, language)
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
                sv_ready = sensevoice_runtime.status().get('status') == 'ready'
            except Exception as exc:  # noqa: BLE001
                logger.debug("SenseVoice status probe failed (%s)", type(exc).__name__)
                sv_ready = False
            if sv_ready:
                logger.warning('Whisper local ASR failed at runtime; falling back to ready SenseVoice: %s', whisper_err)
                return _run_sensevoice_local('whisper_runtime_fallback')
        raise
    elapsed = round(time.monotonic() - started, 2)
    record_asr_info(asr_provider=config.method.value, asr_model=str(config.model or ''), asr_route='local')
    llm_usage.record_asr(config.method.value, str(config.model or ''), route='local', seconds=elapsed)
    logger.info('Local ASR completed: provider=%s model=%s seconds=%.2f', config.method.value, config.model, elapsed)
    return result


def get_available_speech_recognition_methods() -> Dict[str, bool]:
    """
    获取可用的语音识别方法
    
    Returns:
        可用方法字典
    """
    recognizer = SpeechRecognizer()
    available_methods = recognizer.get_available_methods()
    
    return {
        method.value: available 
        for method, available in available_methods.items()
    }


def get_supported_languages() -> List[str]:
    """
    获取支持的语言列表
    
    Returns:
        支持的语言代码列表
    """
    return [lang.value for lang in LanguageCode]


def get_whisper_models() -> List[str]:
    """
    获取可用的Whisper模型列表
    
    Returns:
        Whisper模型列表
    """
    return ["tiny", "base", "small", "medium", "large"]

"""Whisper wall-clock deadline, worker subprocess lifecycle, and progress heartbeat."""
import contextlib
import contextvars
import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from backend.utils.speech_parts.types_and_audio import SpeechRecognitionError

logger = logging.getLogger("backend.utils.speech_recognizer")

# Local Whisper wall clock (C2). 3x audio duration, at least WHISPER_MIN_BUDGET_SEC.
WHISPER_DURATION_MULTIPLIER = 3
WHISPER_MIN_BUDGET_SEC = 180.0
WHISPER_UNKNOWN_DURATION_BUDGET_SEC = 30 * 60
WHISPER_POLL_SEC = 0.25
WHISPER_WORKER_STARTUP_TIMEOUT_SEC = 180.0

WHISPER_TIMEOUT_MESSAGE = (
    "本地语音转写已超过时间上限，已停止。"
    "请缩短视频，或到「设置 → 默认模型 → 语音转字幕」改用更小的模型后重试。"
)

WHISPER_WORKER_CRASH_MESSAGE = (
    "本地 Whisper 转写进程意外退出（可能因内存不足或底层组件异常）。"
    "请到「设置 → 默认模型 → 语音转字幕」改用更小的模型（如 tiny/base）重试，或切换到本地 SenseVoice / 云端转写。"
)

_WHISPER_WORKER_SCRIPT = Path(__file__).resolve().parents[2] / "services" / "whisper_worker.py"
_worker_event_hook: contextvars.ContextVar[Optional[Callable[[dict[str, Any]], None]]] = contextvars.ContextVar(
    "whisper_worker_event_hook", default=None
)


def _sr():
    from backend.utils import speech_recognizer

    return speech_recognizer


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


def _spawn_whisper_worker(
    cmd: list[str],
    *,
    env: dict[str, str],
    stderr_file: Any = None,
) -> subprocess.Popen:
    from backend.services import child_guard

    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": stderr_file if stderr_file is not None else subprocess.DEVNULL,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "env": env,
        **child_guard.popen_kwargs(),
    }
    if os.name == "nt":
        # Run isolated Whisper worker below normal priority on Windows so CTranslate2/OpenMP
        # CPU bursts never starve FastAPI /health and trigger Tauri watchdog_timeout.
        create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        below_normal = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
        kwargs["creationflags"] = create_no_window | below_normal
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
                        stdin=subprocess.DEVNULL,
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
    """One ffprobe via media_precheck. None when the length cannot be read."""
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
        self.started = _sr().time.monotonic()
        self.deadline = self.started + self.seconds
        self.unknown_provisional = unknown_provisional
        self.cancelled = False
        self.announced = False
        self._lock = threading.Lock()

    def remaining(self) -> float:
        if self.cancelled:
            return 0.0
        return self.deadline - _sr().time.monotonic()

    def elapsed(self) -> float:
        return max(0.0, _sr().time.monotonic() - self.started)

    def check(self) -> None:
        if self.cancelled or _sr().time.monotonic() > self.deadline:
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
    probed = _sr().probe_media_duration(video_path)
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
    """Heartbeat for analysis.percent."""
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
    """Run ``fn`` until it finishes or ``clock`` runs out."""
    sr = _sr()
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
            thread.join(min(sr.WHISPER_POLL_SEC, left))
            if thread.is_alive() and pulse is not None:
                pulse()
    except BaseException:
        clock.cancelled = True
        raise
    if thread.is_alive():
        clock.cancelled = True
        thread.join(sr.WHISPER_POLL_SEC)
    with lock:
        error = holder.get("error")
        done = "value" in holder
        value = holder.get("value")
    if error is not None:
        raise error
    if done:
        return value
    _fail_whisper_clock(clock)

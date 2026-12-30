"""Local faster-whisper engine (in-process + isolated worker subprocess)."""
import contextvars
import gc
import inspect
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List

from backend.utils.speech_parts.types_and_audio import (
    SIMPLIFIED_ZH_INITIAL_PROMPT,
    LanguageCode,
    SpeechRecognitionConfig,
    SpeechRecognitionError,
    _should_decode_with_ffmpeg,
    describe_whisper_failure,
    resolve_local_whisper_backend,
    srt_body_has_cue_text,
    srt_has_cue_text,
    vad_backend_failed,
)
from backend.utils.speech_parts.whisper_clock import (
    WHISPER_TIMEOUT_MESSAGE,
    WHISPER_WORKER_CRASH_MESSAGE,
    _await_whisper,
    _close_segments,
    _emit_whisper_progress,
    _emit_worker_event,
    _ensure_whisper_clock,
    _fail_whisper_clock,
    _positive_duration,
    _pulse_whisper_progress,
    _stop_whisper_worker,
    _WhisperClock,
    local_whisper_budget_seconds,
)

logger = logging.getLogger("backend.utils.speech_recognizer")


def _sr():
    from backend.utils import speech_recognizer

    return speech_recognizer


def run_whisper_local_subprocess(
    video_path: Path,
    output_path: Path,
    config: SpeechRecognitionConfig,
    stop_errors: tuple,
) -> Path:
    """Execute faster-whisper in an isolated child process with live progress, timeout, and cancellation."""
    from backend.core import project_cancellation
    from backend.core.job_budget import pause_clip_job_budget
    from backend.core.memory_guard import recommended_whisper_cpu_threads
    from backend.utils import transcription_progress

    sr = _sr()
    cpu_threads = str(max(1, int(recommended_whisper_cpu_threads())))
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONFAULTHANDLER": "1",
        "AUTOCLIP_WHISPER_IN_PROCESS": "1",
        "OMP_NUM_THREADS": cpu_threads,
        "MKL_NUM_THREADS": cpu_threads,
        "OPENBLAS_NUM_THREADS": cpu_threads,
        "CT2_NUM_THREADS": cpu_threads,
    }
    with pause_clip_job_budget(), tempfile.TemporaryDirectory(
        prefix="autoclip-whisper-worker-", ignore_cleanup_errors=True
    ) as tmp_dir, tempfile.TemporaryFile() as stderr_log:
        # Probe inside pause_clip_job_budget() so up-to-30s ffprobe never consumes clip-job budget.
        probed_duration = _positive_duration(sr.probe_media_duration(video_path))
        state_lock = threading.Lock()
        budget_state: dict[str, Any] = {"clock": None, "total": probed_duration, "settled": True, "heartbeats": 0}
        error_file = Path(tmp_dir) / "error.json"
        cmd = [
            sys.executable,
            str(sr._WHISPER_WORKER_SCRIPT),
            "--video", str(video_path),
            "--output", str(output_path),
            "--model", str(config.model),
            "--language", str(config.language.value),
            "--timeout", str(int(config.timeout or 0)),
            "--error-file", str(error_file),
        ]
        try:
            proc = sr._spawn_whisper_worker(cmd, env=env, stderr_file=stderr_log)
        except TypeError:
            # Test doubles may stub `_spawn_whisper_worker(cmd, **kwargs)` without `stderr_file`.
            proc = sr._spawn_whisper_worker(cmd, env=env)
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
                    elif kind == "heartbeat":
                        with state_lock:
                            budget_state["heartbeats"] = int(budget_state.get("heartbeats") or 0) + 1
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
        startup_deadline = sr.time.monotonic() + float(sr.WHISPER_WORKER_STARTUP_TIMEOUT_SEC)
        try:
            while proc.poll() is None:
                project_cancellation.checkpoint()
                with state_lock:
                    clock = budget_state["clock"]
                if clock is None:
                    startup_left = startup_deadline - sr.time.monotonic()
                    if startup_left <= 0:
                        _stop_whisper_worker(proc, kill_tree=True)
                        raise SpeechRecognitionError(WHISPER_TIMEOUT_MESSAGE)
                    wait_slice = min(sr.WHISPER_POLL_SEC, max(0.01, startup_left))
                else:
                    rem = clock.remaining()
                    if rem <= 0:
                        _stop_whisper_worker(proc, kill_tree=True)
                        _fail_whisper_clock(clock)
                    _pulse_whisper_progress(clock, budget_state)
                    wait_slice = min(sr.WHISPER_POLL_SEC, max(0.01, rem))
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
        stderr_tail = ""
        try:
            stderr_log.seek(0, os.SEEK_END)
            stderr_log.seek(max(0, stderr_log.tell() - 2048))
            stderr_tail = stderr_log.read().decode("utf-8", errors="replace").strip()[-300:]
        except OSError:
            pass
        logger.warning("本地 Whisper 子进程异常退出: returncode=%s tail=%s", rc, stderr_tail or "<empty>")
        raise SpeechRecognitionError(WHISPER_WORKER_CRASH_MESSAGE)


def run_whisper_local(
    video_path: Path,
    output_path: Path,
    config: SpeechRecognitionConfig,
    *,
    segments_to_srt_fn: Callable[[List[Dict[str, Any]]], str],
    subprocess_runner: Callable[[Path, Path, SpeechRecognitionConfig, tuple], Path],
) -> Path:
    """使用本地 faster-whisper 生成字幕（桌面按需安装的运行时）。"""
    from backend.core.job_budget import JobDurationExceeded
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    from backend.services import whisper_runtime

    sr = _sr()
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
                from backend.core.job_budget import pause_clip_job_budget

                with pause_clip_job_budget():
                    cached_model = manager.ensure_downloaded(config.model)
            except stop_errors:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("Whisper 模型 %s 下载失败: %s: %s", config.model, type(exc).__name__, exc)
                raise SpeechRecognitionError(
                    f"Whisper 模型 {config.model} 下载失败。"
                    "请检查网络后到「设置 → 默认模型 → 语音转字幕」重新下载模型，或重新导入时带上 .srt 字幕。"
                ) from exc
        logger.info(
            "Whisper backend resolved: model=%s lang=%s device=%s compute=%s",
            config.model, language or "auto", device, compute_type,
        )

        if sr._use_whisper_subprocess():
            return subprocess_runner(video_path, output_path, config, stop_errors)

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

        def warm_up_mps(model) -> None:
            """Trigger one tiny encode; MPS failures often surface only on first encode."""
            import tempfile
            import wave

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                wav_path = tf.name
            try:
                with wave.open(wav_path, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(16000)
                    w.writeframes(b"\x00\x00" * 4000)  # 0.25 s silence
                segments, _ = model.transcribe(
                    wav_path,
                    language=language,
                    vad_filter=False,
                    word_timestamps=False,
                )
                try:
                    for _ in segments:
                        break
                finally:
                    _close_segments(segments)
            finally:
                try:
                    os.unlink(wav_path)
                except OSError:
                    pass

        def load_model_and_warm_up(use_device: str, use_compute: str):
            model = load_model(use_device, use_compute)
            if use_device == "mps":
                try:
                    warm_up_mps(model)
                except Exception:
                    # Drop the MPS model before the caller loads the CPU fallback.
                    del model
                    gc.collect()
                    raise
            return model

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
                        logger.warning(
                            "Whisper PyAV 解码失败（%s），改用内置 ffmpeg 提取音轨重试",
                            type(exc).__name__,
                        )
                        audio_input = sr._decode_audio_via_ffmpeg(video_path, clock, exc)
                        clock.check()
                        seg_iter, info = model.transcribe(audio_input, **transcribe_kwargs)
                    # When language='auto' detects Chinese on the opening audio probe (before
                    # iterating the lazy generator), re-open with Simplified Chinese punctuation
                    # prompt so local Chinese videos avoid mixed Traditional/unpunctuated SRTs.
                    # Non-Chinese videos (en/ja/es/etc.) NEVER receive the Chinese initial_prompt.
                    detected_lang = str(getattr(info, "language", "") or "").strip().lower()
                    detected_prob = getattr(info, "language_probability", None)
                    prob_ok = detected_prob is not None and float(detected_prob) >= 0.65
                    if (
                        language is None
                        and "initial_prompt" not in transcribe_kwargs
                        and (detected_lang == "zh" or detected_lang.startswith("zh-"))
                        and prob_ok
                    ):
                        accepts_prompt = True
                        try:
                            sig = inspect.signature(model.transcribe)
                            params = sig.parameters
                            accepts_prompt = (
                                "initial_prompt" in params
                                or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
                            )
                        except (TypeError, ValueError):
                            accepts_prompt = True
                        if accepts_prompt:
                            _close_segments(seg_iter)
                            clock.check()
                            zh_kwargs = {
                                **transcribe_kwargs,
                                "language": "zh",
                                "initial_prompt": SIMPLIFIED_ZH_INITIAL_PROMPT,
                            }
                            seg_iter, info = model.transcribe(audio_input, **zh_kwargs)
                    heard = _positive_duration(getattr(info, "duration", None))
                    if heard is not None:
                        budget_state["total"] = heard
                        clock.adopt_duration(config.timeout, heard)
                        _emit_worker_event({"type": "duration", "duration": heard})
                    budget_state["settled"] = True
                    total = budget_state.get("total")
                    collected = []
                    for segment in seg_iter:
                        clock.check()
                        collected.append({
                            "start": segment.start,
                            "end": segment.end,
                            "text": segment.text,
                            "words": [
                                {"text": word.word, "start": word.start, "end": word.end}
                                for word in (getattr(segment, "words", None) or [])
                            ],
                        })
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
            logger.info("开启静音过滤未识别到语音，改为关闭静音过滤重试一次")
            return transcribe(model, vad_filter=False)

        load_error: str | None = None
        failed_device = device
        try:
            model = load_model_and_warm_up(device, compute_type)
        except stop_errors:
            raise
        except Exception as exc:  # noqa: BLE001
            if device == "cpu":
                raise
            load_error = type(exc).__name__
            exc.__traceback__ = None
            model = None
            device = "cpu"
        if load_error is not None:
            # Leave the exception handler first: its traceback frames retain
            # the failed MPS model until the exception is cleared.
            gc.collect()
            logger.warning(
                "Whisper 无法在 %s 上加载或预热（%s），改用 CPU",
                failed_device, load_error,
            )
            model = load_model("cpu", "int8")

        transcribe_error: str | None = None
        failed_device = device
        try:
            from backend.core.job_budget import pause_clip_job_budget

            with pause_clip_job_budget():
                segments, _info = transcribe_with_vad_fallback(model)
        except stop_errors:
            raise
        except RuntimeError as exc:
            if device == "cpu":
                raise
            transcribe_error = type(exc).__name__
            exc.__traceback__ = None
            model = None
            device = "cpu"
        if transcribe_error is not None:
            gc.collect()
            logger.warning(
                "Whisper 在 %s 上转写失败（%s），改用 CPU 重试",
                failed_device, transcribe_error,
            )
            from backend.core.job_budget import pause_clip_job_budget

            with pause_clip_job_budget():
                segments, _info = transcribe_with_vad_fallback(load_model("cpu", "int8"))

        cues = [seg for seg in segments if (seg.get("text") or "").strip()]
        if not cues:
            raise SpeechRecognitionError("Whisper 未识别出任何语音内容")

        body = segments_to_srt_fn(cues)
        if not srt_body_has_cue_text(body):
            raise SpeechRecognitionError("Whisper 未识别出任何语音内容")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(body, encoding="utf-8")
        from backend.utils.word_timing import sidecar_path, write_word_timing

        try:
            write_word_timing(output_path, cues, getattr(_info, "language", language))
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
        logger.warning("本地 faster-whisper 生成字幕失败: %s: %s", type(e).__name__, e)
        raise SpeechRecognitionError(describe_whisper_failure(e)) from e

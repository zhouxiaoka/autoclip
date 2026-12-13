"""Red-first regressions for Wave 2 (2-5) isolated faster-whisper subprocess execution."""
from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import whisper_runtime
from backend.utils import speech_recognizer
from backend.utils.speech_recognizer import SpeechRecognitionConfig, SpeechRecognitionError, SpeechRecognizer


def _recognizer() -> SpeechRecognizer:
    rec = SpeechRecognizer.__new__(SpeechRecognizer)
    rec.config = SpeechRecognitionConfig()
    rec.available_methods = {}
    return rec


def _setup_whisper_env(tmp_path: Path, monkeypatch):
    monkeypatch.delenv('AUTOCLIP_WHISPER_IN_PROCESS', raising=False)
    monkeypatch.delitem(sys.modules, 'faster_whisper', raising=False)
    monkeypatch.setattr(whisper_runtime, 'is_installed', lambda: True)
    monkeypatch.setattr(whisper_runtime, 'ensure_on_path', lambda: None)
    monkeypatch.setattr(whisper_runtime, 'get_models_dir', lambda: tmp_path)
    monkeypatch.setattr(speech_recognizer, 'probe_media_duration', lambda _p: 10.0)
    fake_mgr = SimpleNamespace(
        model_configs={'base': object()},
        get_local_model_path=lambda _name: tmp_path / 'base',
    )
    monkeypatch.setattr('backend.services.whisper_model_manager.get_model_manager', lambda: fake_mgr)
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'video')
    out = tmp_path / 'clip.srt'
    return video, out


class _FakePopen:
    def __init__(self, *, stdout_lines: list[str] | None = None, returncode: int = 0, on_start=None, hang: bool = False):
        self.pid = 424242
        self._lines = list(stdout_lines or [])
        self._returncode = returncode
        self._hang = hang
        self._killed = False
        self.stdout = io.StringIO(''.join(self._lines))
        self.stderr = io.StringIO('')
        if callable(on_start):
            on_start()

    def poll(self):
        if self._killed:
            return -9
        if self._hang:
            return None
        return self._returncode

    def wait(self, timeout=None):
        if self._killed:
            return -9
        if self._hang:
            time.sleep(min(0.05, timeout or 0.05))
            raise speech_recognizer.subprocess.TimeoutExpired(['whisper_worker'], timeout or 0.05)
        return self._returncode

    def terminate(self):
        self._killed = True
        self._hang = False

    def kill(self):
        self._killed = True
        self._hang = False


def test_whisper_subprocess_streams_progress_and_returns_srt(tmp_path, monkeypatch):
    """Whisper delegates inference to whisper_worker.py, forwards progress lines, and returns output SRT."""
    video, out = _setup_whisper_env(tmp_path, monkeypatch)
    seen_progress: list[tuple[float, float]] = []
    monkeypatch.setattr('backend.utils.transcription_progress.report', lambda p, t: seen_progress.append((p, t)))

    seen_cmds: list[list[str]] = []

    def fake_spawn(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        out.write_text('1\n00:00:00,000 --> 00:00:02,000\n子进程成功\n', encoding='utf-8')
        return _FakePopen(
            stdout_lines=[
                json.dumps({'type': 'progress', 'processed': 5.0, 'total': 10.0}) + '\n',
                json.dumps({'type': 'progress', 'processed': 10.0, 'total': 10.0}) + '\n',
            ],
            returncode=0,
        )

    monkeypatch.setattr(speech_recognizer, '_spawn_whisper_worker', fake_spawn)

    res = _recognizer()._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig())
    assert res == out
    assert len(seen_cmds) == 1
    assert any('whisper_worker.py' in arg for arg in seen_cmds[0])
    assert (5.0, 10.0) in seen_progress
    assert (10.0, 10.0) in seen_progress


def test_whisper_subprocess_native_crash_raises_clean_speech_error(tmp_path, monkeypatch):
    """If whisper_worker.py dies from SIGSEGV/OOM (-11), main process survives and surfaces SpeechRecognitionError."""
    video, out = _setup_whisper_env(tmp_path, monkeypatch)

    monkeypatch.setattr(
        speech_recognizer,
        '_spawn_whisper_worker',
        lambda cmd, **kwargs: _FakePopen(returncode=-11),
    )

    with pytest.raises(SpeechRecognitionError, match='意外退出'):
        _recognizer()._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig())


def test_whisper_subprocess_preserves_structured_error_message(tmp_path, monkeypatch):
    """Structured error file written by worker preserves exact SpeechRecognitionError classification."""
    video, out = _setup_whisper_env(tmp_path, monkeypatch)

    def fake_spawn(cmd, **kwargs):
        err_path = Path(cmd[cmd.index('--error-file') + 1])
        err_path.write_text(json.dumps({'message': 'Whisper 未识别出任何语音内容'}), encoding='utf-8')
        return _FakePopen(returncode=2)

    monkeypatch.setattr(speech_recognizer, '_spawn_whisper_worker', fake_spawn)

    with pytest.raises(SpeechRecognitionError, match='未识别出任何语音'):
        _recognizer()._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig())


def test_whisper_subprocess_kills_worker_on_timeout_and_cancellation(tmp_path, monkeypatch):
    """Wall-clock timeout and JobStopped both kill the isolated worker process cleanly."""
    from backend.core.project_cancellation import JobStopped

    video, out = _setup_whisper_env(tmp_path, monkeypatch)

    # 1. Timeout kills worker and raises WHISPER_TIMEOUT_MESSAGE.
    proc_timeout = _FakePopen(
        stdout_lines=[json.dumps({'type': 'stage', 'stage': 'transcribing'}) + '\n'],
        hang=True,
    )
    monkeypatch.setattr(speech_recognizer, '_spawn_whisper_worker', lambda cmd, **kwargs: proc_timeout)
    monkeypatch.setattr(speech_recognizer, 'WHISPER_POLL_SEC', 0.02)

    with pytest.raises(SpeechRecognitionError, match='已超过时间上限'):
        _recognizer()._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig(timeout=1))
    assert proc_timeout._killed is True

    # 2. Cancellation kills worker and propagates JobStopped.
    proc_cancel = _FakePopen(hang=True)
    monkeypatch.setattr(speech_recognizer, '_spawn_whisper_worker', lambda cmd, **kwargs: proc_cancel)
    monkeypatch.setattr(
        'backend.core.project_cancellation.checkpoint',
        lambda *_a, **_k: (_ for _ in ()).throw(JobStopped('p1')),
    )
    with pytest.raises(JobStopped):
        _recognizer()._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig(timeout=30))
    assert proc_cancel._killed is True


def test_transcription_progress_reporting_raw_forwards_processed_and_total():
    """Worker raw progress hook receives (processed, total) while UI fractional callback stays intact."""
    from backend.utils import transcription_progress

    raw_seen: list[tuple[float, float]] = []
    frac_seen: list[float] = []
    with transcription_progress.reporting(lambda f: frac_seen.append(f)):
        with transcription_progress.reporting_raw(lambda p, t: raw_seen.append((p, t))):
            transcription_progress.report(25.0, 100.0)
    assert raw_seen == [(25.0, 100.0)]
    assert frac_seen == [0.25]


def test_whisper_runtime_is_installed_probes_in_subprocess_without_importing_parent(tmp_path, monkeypatch):
    """Parent is_installed() must not import faster_whisper into parent sys.modules."""
    import importlib.util

    monkeypatch.delenv('AUTOCLIP_WHISPER_IN_PROCESS', raising=False)
    monkeypatch.delitem(sys.modules, 'faster_whisper', raising=False)
    monkeypatch.setattr(whisper_runtime, 'ensure_on_path', lambda: None)
    monkeypatch.setattr(whisper_runtime, 'get_install_dir', lambda: tmp_path)
    whisper_runtime.invalidate_probe_cache()

    fake_spec = SimpleNamespace(name='faster_whisper', origin=str(tmp_path / 'faster_whisper' / '__init__.py'))
    monkeypatch.setattr(importlib.util, 'find_spec', lambda name: fake_spec if name == 'faster_whisper' else None)

    probe_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        probe_cmds.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(whisper_runtime.subprocess, 'run', fake_run)
    assert whisper_runtime.is_installed() is True
    assert len(probe_cmds) == 1
    assert 'faster_whisper' not in sys.modules
    # Cached on second call
    assert whisper_runtime.is_installed() is True
    assert len(probe_cmds) == 1


def test_whisper_subprocess_model_load_outside_transcription_deadline_and_synthetic_total_not_adopted(
    tmp_path, monkeypatch
):
    """Model load longer than transcription timeout still succeeds; synthetic progress total cannot inflate budget."""
    import queue

    video, out = _setup_whisper_env(tmp_path, monkeypatch)
    monkeypatch.setattr(speech_recognizer, 'probe_media_duration', lambda _p: None)
    monkeypatch.setattr(speech_recognizer, 'WHISPER_POLL_SEC', 0.02)

    # Probe must run inside pause_clip_job_budget().
    import contextlib
    from backend.core import job_budget

    in_pause = [False]
    probe_paused_states: list[bool] = []
    orig_pause = job_budget.pause_clip_job_budget

    @contextlib.contextmanager
    def spy_pause():
        in_pause[0] = True
        try:
            with orig_pause():
                yield
        finally:
            in_pause[0] = False

    monkeypatch.setattr(job_budget, 'pause_clip_job_budget', spy_pause)

    def tracking_probe(_p):
        probe_paused_states.append(in_pause[0])
        return None

    monkeypatch.setattr(speech_recognizer, 'probe_media_duration', tracking_probe)

    adopted: list[float] = []
    orig_adopt = speech_recognizer._WhisperClock.adopt_duration

    def spy_adopt(self, timeout, duration):
        adopted.append(float(duration))
        return orig_adopt(self, timeout, duration)

    monkeypatch.setattr(speech_recognizer._WhisperClock, 'adopt_duration', spy_adopt)

    class _StreamingPopen:
        def __init__(self):
            self.pid = 515151
            self._q: queue.Queue[str | None] = queue.Queue()
            self._done = False
            self.stdout = self._iter_lines()

            def _driver():
                # Simulate slow model load (0.25s) > explicit transcription timeout (0.2s)
                time.sleep(0.25)
                self._q.put(json.dumps({'type': 'stage', 'stage': 'transcribing'}) + '\n')
                # Synthetic heartbeat total (1800) must NOT trigger adopt_duration
                self._q.put(json.dumps({'type': 'progress', 'processed': 1.0, 'total': 1800.0}) + '\n')
                # Real duration event MUST trigger adopt_duration
                self._q.put(json.dumps({'type': 'duration', 'duration': 42.0}) + '\n')
                time.sleep(0.05)
                out.write_text('1\n00:00:00,000 --> 00:00:02,000\n加载不占转写配额\n', encoding='utf-8')
                self._done = True
                self._q.put(None)

            import threading
            threading.Thread(target=_driver, daemon=True).start()

        def _iter_lines(self):
            while True:
                item = self._q.get()
                if item is None:
                    return
                yield item

        def poll(self):
            return 0 if self._done else None

        def wait(self, timeout=None):
            if self._done:
                return 0
            time.sleep(min(0.02, timeout or 0.02))
            if self._done:
                return 0
            raise speech_recognizer.subprocess.TimeoutExpired(['whisper_worker'], timeout or 0.02)

        def terminate(self):
            self._done = True
            self._q.put(None)

        def kill(self):
            self._done = True
            self._q.put(None)

    monkeypatch.setattr(speech_recognizer, '_spawn_whisper_worker', lambda cmd, **kwargs: _StreamingPopen())

    res = _recognizer()._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig(timeout=0.2))
    assert res == out
    assert probe_paused_states == [True]
    assert adopted == [42.0]


def test_whisper_subprocess_caps_openmp_threads_accepts_heartbeat_and_logs_stderr_tail(tmp_path, monkeypatch, caplog):
    """Worker env bounds OMP/MKL/OPENBLAS/CT2 threads, handles heartbeat IPC, and logs stderr tail at WARNING."""
    import logging

    video, out = _setup_whisper_env(tmp_path, monkeypatch)
    seen_env: dict[str, str] = {}

    def fake_spawn(cmd, *, env, stderr_file=None):
        seen_env.update(env)
        if stderr_file is not None:
            stderr_file.write(b"CTranslate2 native abort: 0xC0000005\n")
            stderr_file.flush()
        return _FakePopen(
            stdout_lines=[json.dumps({"type": "heartbeat"}) + "\n"],
            returncode=-11,
        )

    monkeypatch.setattr(speech_recognizer, "_spawn_whisper_worker", fake_spawn)
    with caplog.at_level(logging.WARNING, logger="backend.utils.speech_recognizer"):
        with pytest.raises(SpeechRecognitionError, match="意外退出"):
            _recognizer()._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig())

    for var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "CT2_NUM_THREADS"):
        assert var in seen_env and int(seen_env[var]) >= 1
    assert any("0xC0000005" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)


def test_spawn_whisper_worker_sets_below_normal_priority_on_windows(monkeypatch):
    """On Windows, whisper worker launches with BELOW_NORMAL_PRIORITY_CLASS so /health never starves."""
    from backend.utils.speech_parts import whisper_clock

    captured: dict = {}

    class _DummyProc:
        pid = 1234

    def fake_popen(cmd, **kwargs):
        captured.update(kwargs)
        return _DummyProc()

    monkeypatch.setattr(whisper_clock.os, "name", "nt")
    monkeypatch.setattr(whisper_clock.subprocess, "Popen", fake_popen)
    monkeypatch.setattr("backend.services.child_guard.track", lambda p, _label: p)
    monkeypatch.setattr("backend.services.child_guard.popen_kwargs", lambda: {})

    whisper_clock._spawn_whisper_worker(["python", "whisper_worker.py"], env={"A": "1"})
    flags = captured.get("creationflags", 0)
    assert flags & 0x00004000, f"expected BELOW_NORMAL_PRIORITY_CLASS in {flags:#x}"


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
    proc_timeout = _FakePopen(hang=True)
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

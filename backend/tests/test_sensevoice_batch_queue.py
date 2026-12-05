"""Red-first regressions for #856: batch SenseVoice jobs queue instead of failing when the local ASR lock is busy."""
from __future__ import annotations

import contextlib
import json
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import job_budget, project_cancellation
from backend.services import sensevoice_runtime as runtime
from backend.utils.speech_recognizer import SpeechRecognitionError


def _make_wav(path: Path, duration_ms: int = 1000) -> None:
    frames = int(16000 * duration_ms / 1000)
    with wave.open(str(path), 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b'\x00\x00' * frames)


def _setup_ready_sensevoice(tmp_path: Path, monkeypatch):
    root = tmp_path / 'sensevoice'
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(runtime, 'root', lambda: root)
    monkeypatch.setattr(runtime, 'status', lambda: {'status': 'ready', 'model': runtime.MODEL})
    monkeypatch.setattr(runtime, 'LOCK_POLL_INTERVAL_SECONDS', 0.02, raising=False)

    def fake_run(cmd, **kwargs):
        out_wav = Path(cmd[-1])
        _make_wav(out_wav, duration_ms=1000)
        return SimpleNamespace(returncode=0)

    def fake_worker(action, result, audio=None, language='auto', timeout=None, deny_network=False):
        assert action == 'transcribe'
        raw = [{
            'text': '<|zh|><|NEUTRAL|>你好世界',
            'words': ['你', '好', '世', '界'],
            'timestamp': [[0, 200], [200, 400], [400, 600], [600, 800]],
            'sentence_info': [{'sentence': '你好世界', 'start': 0, 'end': 800}],
        }]
        Path(result).write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')

    monkeypatch.setattr(runtime, '_run_subprocess', fake_run)
    monkeypatch.setattr(runtime, 'worker', fake_worker)
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'video')
    out_srt = tmp_path / 'clip.srt'
    return video, out_srt


def test_concurrent_sensevoice_transcribe_queues_and_succeeds_after_lock_release(tmp_path, monkeypatch):
    video, out_srt = _setup_ready_sensevoice(tmp_path, monkeypatch)
    held = threading.Event()
    release = threading.Event()

    def holder():
        with runtime.operation():
            held.set()
            release.wait(timeout=2.0)

    t = threading.Thread(target=holder, daemon=True)
    t.start()
    assert held.wait(timeout=1.0)

    # Release the lock shortly after transcribe() starts waiting in queue.
    threading.Timer(0.12, release.set).start()
    result = runtime.transcribe(video, out_srt, language='zh')
    t.join(timeout=2.0)
    assert result == out_srt
    assert out_srt.is_file()
    assert '你好世界' in out_srt.read_text(encoding='utf-8')


def test_queued_sensevoice_transcribe_exits_immediately_on_cancellation(tmp_path, monkeypatch):
    video, out_srt = _setup_ready_sensevoice(tmp_path, monkeypatch)
    ticks = [0]

    def fake_checkpoint(*_a, **_k):
        ticks[0] += 1
        if ticks[0] >= 2:
            raise project_cancellation.JobStopped('proj-1')

    monkeypatch.setattr(project_cancellation, 'checkpoint', fake_checkpoint)
    with runtime.operation():
        started = time.monotonic()
        with pytest.raises(project_cancellation.JobStopped):
            runtime.transcribe(video, out_srt, language='zh')
        assert time.monotonic() - started < 1.0


def test_queued_sensevoice_transcribe_pauses_budget_and_propagates_service_restarted(tmp_path, monkeypatch):
    video, out_srt = _setup_ready_sensevoice(tmp_path, monkeypatch)
    in_pause = [False]
    saw_paused_on_checkpoint = []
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

    def restart_on_wait(*_a, **_k):
        saw_paused_on_checkpoint.append(in_pause[0])
        raise project_cancellation.ServiceRestarted()

    monkeypatch.setattr(project_cancellation, 'checkpoint', restart_on_wait)
    with runtime.operation():
        with pytest.raises(project_cancellation.ServiceRestarted):
            runtime.transcribe(video, out_srt, language='zh')
    assert saw_paused_on_checkpoint and all(saw_paused_on_checkpoint)

    # Active worker execution after lock acquisition must NOT remain paused.
    monkeypatch.setattr(project_cancellation, 'checkpoint', lambda *_a, **_k: None)
    worker_paused = []
    orig_worker = runtime.worker

    def spy_worker(*args, **kwargs):
        worker_paused.append(in_pause[0])
        return orig_worker(*args, **kwargs)

    monkeypatch.setattr(runtime, 'worker', spy_worker)
    runtime.transcribe(video, out_srt, language='zh')
    assert worker_paused == [False]


def test_queued_sensevoice_transcribe_respects_bounded_wait_timeout(tmp_path, monkeypatch):
    video, out_srt = _setup_ready_sensevoice(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, 'TRANSCRIBE_LOCK_WAIT_SECONDS', 0.08, raising=False)
    with runtime.operation():
        with pytest.raises(SpeechRecognitionError, match='正在准备或转写'):
            runtime.transcribe(video, out_srt, language='zh')

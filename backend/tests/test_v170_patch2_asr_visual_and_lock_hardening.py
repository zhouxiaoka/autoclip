"""v1.7.0 Patch PR 2 tests: Cloud<->Local ASR mutual fallback, Subtitle->Visual
multimodal fallback, file_lock jittered backoff (PYTHON-FASTAPI-60), and
stdlib-only _fallback_socketpair Sentry filtering (PYTHON-FASTAPI-97).
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import file_lock, sentry_setup
from backend.pipeline.failures import PipelineFailure
from backend.services.studio import jobs, readiness
from backend.utils import speech_recognizer


def test_cloud_asr_failure_falls_back_to_ready_local_sensevoice(tmp_path, monkeypatch):
    video = tmp_path / 'in.mp4'
    video.write_bytes(b'fake')
    out_srt = tmp_path / 'out.srt'

    fake_selection = SimpleNamespace(provider='cloud', model='paraformer-v2', connection_id='c1')
    monkeypatch.setattr('backend.pipeline.media_precheck.has_audio', lambda _p: True)
    monkeypatch.setattr('backend.services.ai_model_settings.load', lambda: SimpleNamespace(transcription=fake_selection))
    monkeypatch.setattr(
        'backend.services.cloud_transcription.transcribe',
        lambda *_a, **_k: (_ for _ in ()).throw(PipelineFailure('SUBTITLE', 'dashscope 503', code='provider_error')),
    )
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready'})

    def fake_sv_transcribe(_video, output=None, *_a, **_k):
        Path(output).write_text('1\n00:00:00,000 --> 00:00:03,000\nLocal SenseVoice rescued\n', encoding='utf-8')
        return Path(output)

    monkeypatch.setattr('backend.services.sensevoice_runtime.transcribe', fake_sv_transcribe)

    result = speech_recognizer.generate_subtitle_for_video(video, output_path=out_srt, method='auto')
    assert result == out_srt
    assert 'Local SenseVoice rescued' in out_srt.read_text(encoding='utf-8')


def test_readiness_cloud_asr_failure_falls_back_to_local_sensevoice(monkeypatch):
    from backend.services import ai_model_settings as ai
    settings = ai.ModelSettings(
        connections=[ai.Connection(id='c1', name='DashScope', provider='dashscope', api_key='sk-test', validation_status='ok')],
        transcription=ai.Transcription(provider='cloud', connection_id='c1', model='paraformer-v2'),
    )
    monkeypatch.setattr(ai, 'transcription_needs_repair', lambda _s: False)
    monkeypatch.setattr(ai, 'failure_scope', lambda *_a, **_k: 'insufficient_quota')
    monkeypatch.setattr(readiness, '_connection_ready', lambda _c: True)
    monkeypatch.setattr(readiness, '_trial_ok', lambda _c: False)
    monkeypatch.setattr(readiness, '_sensevoice_ready', lambda: True)

    chk = readiness._transcription(settings)
    assert chk['ok'] is True
    assert chk['code'] == 'sensevoice_ready'
    assert chk['fallback_from'] == 'cloud'


@pytest.mark.parametrize(
    'err',
    [
        PipelineFailure('SUBTITLE', 'subtitle setup failed', code='subtitle_setup'),
        PipelineFailure('SUBTITLE', 'whisper missing', code='whisper_not_installed'),
        PipelineFailure('SUBTITLE', 'cloud asr 503', code='provider_error'),
        PipelineFailure('SUBTITLE', 'asr timeout', code='timeout'),
    ],
)
def test_subtitle_failures_fallback_to_visual_when_multimodal_ready(tmp_path, monkeypatch, err):
    video = tmp_path / 'vid.mp4'
    video.write_bytes(b'x' * 512)
    plan = {
        'recommended_analysis': 'subtitle',
        'content_type': 'talk',
        'preferences': {'goal': 'content', 'language': 'zh'},
        'analysis_preferences': {'analysis_mode': 'auto'},
        'overrides': {'goal': 'auto'},
    }
    monkeypatch.setattr(jobs.intelligence, '_probe', lambda _v: {'duration': 120.0})
    monkeypatch.setattr(jobs.intelligence, 'source_frame_analysis_allowed', lambda: True)
    monkeypatch.setattr(jobs.intelligence, 'ready', lambda: True)
    assert jobs._can_fallback_subtitle_to_visual(err, plan, video) is True

    # Explicit subtitle-only mode must NOT switch to visual
    sub_only = {**plan, 'analysis_preferences': {'analysis_mode': 'subtitle'}}
    assert jobs._can_fallback_subtitle_to_visual(err, sub_only, video) is False

    # Non-SUBTITLE provider_error must NOT be misclassified as subtitle failure
    llm_err = PipelineFailure('ANALYZE', 'llm 503', code='provider_error')
    assert jobs._can_fallback_subtitle_to_visual(llm_err, plan, video) is False


def test_file_lock_handles_transient_open_error_with_jittered_backoff(tmp_path, monkeypatch):
    lock_file = tmp_path / 'store.lock'
    attempts = {'open': 0}
    real_open = open
    sleeps: list[float] = []

    def flaky_open(path, mode='r', *a, **k):
        if Path(path) == lock_file and attempts['open'] < 2:
            attempts['open'] += 1
            err = OSError('sharing violation')
            err.winerror = 32
            raise err
        return real_open(path, mode, *a, **k)

    monkeypatch.setattr('builtins.open', flaky_open)
    monkeypatch.setattr(file_lock.time, 'sleep', lambda s: sleeps.append(s))

    handle = file_lock.acquire(lock_file, timeout=2.0)
    try:
        assert attempts['open'] == 2
        assert len(sleeps) == 2
        assert all(0 < s <= file_lock._POLL_MAX * 1.3 for s in sleeps)
    finally:
        file_lock.release(handle)


def test_sentry_drops_stdlib_socketpair_noise_but_keeps_backend_connection_errors(monkeypatch):
    monkeypatch.setattr(sentry_setup, 'crash_reports_enabled', lambda: True)

    noise_event = {
        'exception': {
            'values': [{
                'type': 'ConnectionError',
                'stacktrace': {
                    'frames': [
                        {'filename': 'asyncio/windows_events.py', 'module': 'asyncio.windows_events', 'function': '_make_self_pipe'},
                        {'filename': 'socket.py', 'module': 'socket', 'function': '_fallback_socketpair'},
                    ]
                },
            }]
        }
    }
    assert sentry_setup.before_send(noise_event, {}) is None

    app_event = {
        'exception': {
            'values': [{
                'type': 'ConnectionError',
                'stacktrace': {
                    'frames': [
                        {'filename': 'backend/services/studio/jobs.py', 'module': 'backend.services.studio.jobs', 'function': 'download'},
                        {'filename': 'socket.py', 'module': 'socket', 'function': '_fallback_socketpair'},
                    ]
                },
            }]
        }
    }
    assert sentry_setup.before_send(app_event, {}) is not None


def test_subtitle_visual_fallback_key_present_in_all_20_locales():
    locales_dir = Path(__file__).resolve().parents[2] / 'frontend' / 'src' / 'i18n' / 'locales'
    files = sorted(locales_dir.glob('*.json'))
    assert len(files) == 21
    key = jobs.SUBTITLE_VISUAL_FALLBACK_MESSAGE
    for path in files:
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data.get(key) and str(data[key]).strip(), path.name

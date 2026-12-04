"""v1.6.9 Nuke #3 (PR-2): Whisper-not-installed elimination via SenseVoice auto-fallback and retry gate.

Covers:
1. readiness._transcription(): when whisper_local is not installed (or model missing) and
   sensevoice_local is ready on disk, readiness transparently reports sensevoice_ready (ok=True).
2. readiness._transcription(): while whisper is actively installing/downloading, keep waiting state.
3. speech_recognizer.generate_subtitle_for_video(): when whisper_local is selected but not installed
   and sensevoice_local is ready, transparently transcribes with sensevoice_local without error.
4. POST /studio/{id}/retry: when source video exists without input.srt and ASR is missing (neither
   Whisper nor SenseVoice ready), returns structured 422 (`whisper_not_installed`) instead of
   dispatching a doomed background job.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.services import ai_model_settings as ai
from backend.services.ai_model_settings import Assignment, Connection, ModelSettings, Transcription
from backend.services.studio import readiness
from backend.utils import speech_recognizer


def _settings_with_whisper() -> ModelSettings:
    return ModelSettings(
        connections=[Connection(id='ai', name='OpenAI', provider='openai', api_key='sk-test')],
        analysis=Assignment(connection_id='ai', model='gpt-4o', capability='text'),
        transcription=Transcription(provider='whisper_local', model='base'),
        analysis_mode='subtitle',
    )


def test_readiness_auto_falls_back_to_ready_sensevoice_when_whisper_missing(monkeypatch):
    settings = _settings_with_whisper()
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'not_installed'})
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready', 'message': ''})

    check = readiness._transcription(settings)
    assert check['ok'] is True
    assert check['code'] == 'sensevoice_ready'
    assert check.get('fallback_from') == 'whisper_local'


def test_readiness_preserves_waiting_state_while_whisper_installing(monkeypatch):
    settings = _settings_with_whisper()
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'installing'})
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready', 'message': ''})

    check = readiness._transcription(settings)
    assert check['ok'] is False
    assert check['code'] == 'whisper_installing'


def test_speech_recognizer_routes_to_ready_sensevoice_when_whisper_missing(tmp_path, monkeypatch):
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fixture')
    out = tmp_path / 'clip.srt'

    monkeypatch.setattr('backend.pipeline.media_precheck.has_audio', lambda _p: True)
    monkeypatch.setattr('backend.services.ai_model_settings.load', _settings_with_whisper)
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'not_installed'})
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready', 'message': ''})

    called = []

    def fake_sv_transcribe(vpath, opath, lang, timeout):
        called.append((Path(vpath), Path(opath), lang, timeout))
        Path(opath).write_text('1\n00:00:00,000 --> 00:00:02,000\n你好\n', encoding='utf-8')
        return Path(opath)

    monkeypatch.setattr('backend.services.sensevoice_runtime.transcribe', fake_sv_transcribe)

    result = speech_recognizer.generate_subtitle_for_video(video, out, method='auto', language='zh')
    assert result == out
    assert len(called) == 1
    assert out.exists()


def test_sensevoice_fallback_propagates_cancellation_instead_of_falling_through_to_whisper(tmp_path, monkeypatch):
    import pytest
    from backend.core.project_cancellation import JobStopped

    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fixture')
    monkeypatch.setattr('backend.pipeline.media_precheck.has_audio', lambda _p: True)
    monkeypatch.setattr('backend.services.ai_model_settings.load', _settings_with_whisper)
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'not_installed'})
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready', 'message': ''})
    monkeypatch.setattr(
        'backend.services.sensevoice_runtime.transcribe',
        lambda *_a, **_k: (_ for _ in ()).throw(JobStopped('cancelled')),
    )
    with pytest.raises(JobStopped):
        speech_recognizer.generate_subtitle_for_video(video, tmp_path / 'clip.srt', method='auto', language='zh')


def test_retry_endpoint_intercepts_missing_whisper_with_structured_422(tmp_path, monkeypatch):
    from backend.api.v1 import studio as studio_api
    from backend.main import app

    raw_dir = tmp_path / 'p-retry' / 'raw'
    raw_dir.mkdir(parents=True)
    video = raw_dir / 'input.mp4'
    video.write_bytes(b'fixture')

    fake_project = SimpleNamespace(
        id='p-retry',
        processing_config={'smart_import': {'goal': 'content'}},
        project_metadata={},
    )
    monkeypatch.setattr(studio_api, 'project_or_404', lambda _pid, _db: fake_project)
    monkeypatch.setattr(studio_api.jobs, 'source', lambda _pid: video)
    monkeypatch.setattr(studio_api.store, 'recover', lambda _pid: {'output_variants': []})
    monkeypatch.setattr('backend.services.studio.planning.preferred_analysis_mode', lambda: 'subtitle')
    monkeypatch.setattr(readiness, 'transcription_check', lambda: {'ok': False, 'code': 'whisper_not_installed', 'repair': 'install_whisper'})
    dispatched = []
    monkeypatch.setattr(studio_api.jobs, 'inspect_project', lambda *a, **k: dispatched.append(a))

    client = TestClient(app)
    resp = client.post(
        '/api/v1/studio/p-retry/retry',
        json={'scope': 'project', 'idempotency_key': 'retry-test-key-001'},
    )
    assert resp.status_code == 422
    detail = resp.json().get('detail') or {}
    assert detail.get('code') == 'whisper_not_installed'
    assert dispatched == []

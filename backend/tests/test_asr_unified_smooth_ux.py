"""Backend regression tests for ASR unified smooth UX & visual-first skip-ASR escape hatch."""
from __future__ import annotations

from pathlib import Path

from backend.services import ai_model_settings
from backend.services.studio import models, preflight, readiness


def test_import_options_skip_transcription_disables_burned_captions_on_project():
    opts = models.ImportOptions(platforms=['youtube_shorts'], skip_transcription=True)
    assert opts.skip_transcription is True
    created = models.import_project_data('Gameplay Highlight', opts)
    assert created.settings['smart_import']['skip_transcription'] is True
    assert created.settings['output_captions_enabled'] is False

    default_opts = models.ImportOptions(platforms=['youtube_shorts'])
    default_created = models.import_project_data('Podcast Clip', default_opts)
    assert default_created.settings['smart_import']['skip_transcription'] is False
    assert 'output_captions_enabled' not in default_created.settings


def test_preflight_visual_route_never_blocks_on_missing_whisper(tmp_path: Path, monkeypatch):
    video = tmp_path / 'gameplay.mp4'
    video.write_bytes(b'fake-mp4')

    monkeypatch.setattr(
        preflight,
        'probe_material',
        lambda _video: preflight.MaterialProbe(
            state=preflight.ProbeState.READABLE,
            source=_video,
            duration=120.0,
            audio=True,
            width=1920,
            height=1080,
        ),
    )
    monkeypatch.setattr(
        preflight,
        'snapshot_settings',
        lambda: preflight.SettingsSnapshot(
            transcription_provider='whisper_local',
            transcription_code='whisper_not_installed',
            transcription_ok=False,
            analysis_mode='auto',
            vision_configured=True,
        ),
    )

    # Explicit visual route (triggered by skip_transcription=True) must NOT raise TranscriptionNotReady
    result = preflight.check(preflight.ResolvedInputs(video, None, entry='studio', goal='auto', route='visual'))
    assert result.ok is True
    assert result.route == 'visual'
    assert result.transcription_code is None


def test_readiness_report_exposes_vision_available_and_cloud_asr_candidate(monkeypatch):
    conn = ai_model_settings.Connection(
        id='c-openai',
        provider='openai',
        name='OpenAI',
        api_key='sk-test-1234',
        validation_status='ok',
    )
    settings = ai_model_settings.ModelSettings(
        connections=[conn],
        analysis=ai_model_settings.Assignment(connection_id='c-openai', model='gpt-4o', capability='multimodal'),
        transcription=ai_model_settings.Transcription(provider='whisper_local', model='base', model_source='preset'),
    )
    monkeypatch.setattr(ai_model_settings, 'for_editing', lambda: settings)
    monkeypatch.setattr(readiness, '_analysis', lambda _s: {'ok': True, 'code': 'configured', 'repair': 'none'})
    monkeypatch.setattr(readiness, '_transcription', lambda _s: {'ok': False, 'code': 'whisper_not_installed', 'repair': 'install_whisper'})
    monkeypatch.setattr(readiness, '_visual', lambda _s, _m=None: {'ok': True, 'code': 'optional', 'repair': 'none'})
    monkeypatch.setattr(readiness, '_ffmpeg', lambda: {'ok': True, 'code': 'available', 'repair': 'none'})
    monkeypatch.setattr(ai_model_settings, 'vision_endpoint', lambda _s: ('https://api.openai.com/v1', 'sk-test', 'gpt-4o'))

    rep = readiness.report()
    assert rep['vision_available'] is True
    assert rep['cloud_asr_candidate'] is not None
    assert rep['cloud_asr_candidate']['connection_id'] == 'c-openai'
    assert rep['cloud_asr_candidate']['provider'] == 'openai'
    assert rep['cloud_asr_candidate']['model'] == 'gpt-transcribe'

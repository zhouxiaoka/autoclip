"""Red-first regressions for bidirectional local ASR fallback and PyAV->FFmpeg audio decode recovery."""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import whisper_runtime
from backend.services.ai_model_settings import Assignment, Connection, ModelSettings, Transcription
from backend.services.studio import readiness
from backend.utils import speech_recognizer
from backend.utils.speech_recognizer import SpeechRecognitionConfig, SpeechRecognitionError, SpeechRecognizer


def _settings(asr_provider: str, model: str = 'base') -> ModelSettings:
    return ModelSettings(
        connections=[Connection(id='ai', name='OpenAI', provider='openai', api_key='sk-test')],
        analysis=Assignment(connection_id='ai', model='gpt-4o', capability='text'),
        transcription=Transcription(
            provider=asr_provider,
            model='SenseVoiceSmall' if asr_provider == 'sensevoice_local' else model,
        ),
        analysis_mode='subtitle',
    )


def test_readiness_falls_back_to_installed_whisper_when_sensevoice_not_ready(tmp_path, monkeypatch):
    """When sensevoice_local is selected but not ready, and local Whisper + a downloaded model exist, readiness reports ok=True."""
    settings = _settings('sensevoice_local')
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'not_installed', 'message': ''})
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'installed'})
    fake_mgr = SimpleNamespace(
        model_configs={'base': object(), 'small': object()},
        get_local_model_path=lambda name: (tmp_path / 'base') if name == 'base' else None,
    )
    monkeypatch.setattr('backend.services.whisper_model_manager.get_model_manager', lambda: fake_mgr)

    check = readiness._transcription(settings)
    assert check['ok'] is True
    assert check['code'] == 'whisper_installed'
    assert check.get('fallback_from') == 'sensevoice_local'


def test_whisper_runtime_failure_falls_back_to_ready_sensevoice(tmp_path, monkeypatch):
    """When Whisper is installed but fails at runtime (e.g. DLL/VAD/decode error) and SenseVoice is ready, transparently fall back to SenseVoice."""
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fixture')
    out = tmp_path / 'clip.srt'

    monkeypatch.setattr('backend.pipeline.media_precheck.has_audio', lambda _p: True)
    monkeypatch.setattr('backend.services.ai_model_settings.load', lambda: _settings('whisper_local', 'base'))
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'installed'})
    fake_mgr = SimpleNamespace(
        model_configs={'base': object()},
        download_status=lambda _name: 'downloaded',
        get_local_model_path=lambda _name: tmp_path / 'base',
    )
    monkeypatch.setattr('backend.services.whisper_model_manager.get_model_manager', lambda: fake_mgr)
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready', 'message': ''})
    monkeypatch.setattr(
        SpeechRecognizer,
        'generate_subtitle',
        lambda self, *a, **k: (_ for _ in ()).throw(
            SpeechRecognitionError('Whisper 运行时依赖加载失败。请重新安装 Whisper。')
        ),
    )

    sv_calls = []

    def fake_sv_transcribe(vpath, opath, lang, timeout):
        sv_calls.append((Path(vpath), Path(opath), lang, timeout))
        Path(opath).write_text('1\n00:00:00,000 --> 00:00:02,000\n回退成功\n', encoding='utf-8')
        return Path(opath)

    monkeypatch.setattr('backend.services.sensevoice_runtime.transcribe', fake_sv_transcribe)

    result = speech_recognizer.generate_subtitle_for_video(video, out, method='auto', language='zh')
    assert result == out
    assert len(sv_calls) == 1
    assert '回退成功' in out.read_text(encoding='utf-8')


def test_sensevoice_runtime_failure_falls_back_to_installed_whisper(tmp_path, monkeypatch):
    """When sensevoice_local fails at runtime (e.g. unsupported language or worker error) and Whisper is installed, transparently fall back to Whisper."""
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fixture')
    out = tmp_path / 'clip.srt'

    monkeypatch.setattr('backend.pipeline.media_precheck.has_audio', lambda _p: True)
    monkeypatch.setattr('backend.services.ai_model_settings.load', lambda: _settings('sensevoice_local'))
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'installed'})
    fake_mgr = SimpleNamespace(
        model_configs={'base': object()},
        get_local_model_path=lambda name: (tmp_path / 'base') if name == 'base' else None,
    )
    monkeypatch.setattr('backend.services.whisper_model_manager.get_model_manager', lambda: fake_mgr)
    monkeypatch.setattr(
        'backend.services.sensevoice_runtime.transcribe',
        lambda *a, **k: (_ for _ in ()).throw(SpeechRecognitionError('SenseVoice 尚未就绪')),
    )

    whisper_calls = []

    def fake_whisper_generate(self, vpath, opath, config):
        whisper_calls.append((config.method.value, config.model))
        Path(opath).write_text('1\n00:00:00,000 --> 00:00:02,000\nWhisper 兜底\n', encoding='utf-8')
        return Path(opath)

    monkeypatch.setattr(SpeechRecognizer, 'generate_subtitle', fake_whisper_generate)

    result = speech_recognizer.generate_subtitle_for_video(video, out, method='auto', language='zh')
    assert result == out
    assert whisper_calls == [('whisper_local', 'base')]
    assert 'Whisper 兜底' in out.read_text(encoding='utf-8')


def test_whisper_timeout_does_not_double_run_sensevoice_fallback(tmp_path, monkeypatch):
    """A local Whisper wall-clock timeout must NOT start a second 30-minute SenseVoice transcribe."""
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fixture')
    out = tmp_path / 'clip.srt'

    monkeypatch.setattr('backend.pipeline.media_precheck.has_audio', lambda _p: True)
    monkeypatch.setattr('backend.services.ai_model_settings.load', lambda: _settings('whisper_local', 'base'))
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'installed'})
    fake_mgr = SimpleNamespace(
        model_configs={'base': object()},
        download_status=lambda _name: 'downloaded',
        get_local_model_path=lambda _name: tmp_path / 'base',
    )
    monkeypatch.setattr('backend.services.whisper_model_manager.get_model_manager', lambda: fake_mgr)
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready', 'message': ''})
    monkeypatch.setattr(
        SpeechRecognizer,
        'generate_subtitle',
        lambda self, *a, **k: (_ for _ in ()).throw(SpeechRecognitionError(speech_recognizer.WHISPER_TIMEOUT_MESSAGE)),
    )
    monkeypatch.setattr(
        'backend.services.sensevoice_runtime.transcribe',
        lambda *a, **k: pytest.fail('must not fallback to SenseVoice after Whisper timeout'),
    )

    with pytest.raises(SpeechRecognitionError, match='已超过时间上限'):
        speech_recognizer.generate_subtitle_for_video(video, out, method='auto', language='zh')


def test_pyav_invalid_data_error_recovers_via_bundled_ffmpeg(tmp_path, monkeypatch):
    """When PyAV fails with InvalidDataError on a container/codec, Whisper decodes via bundled ffmpeg and succeeds."""
    import sys
    import types

    np = pytest.importorskip('numpy')
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    class InvalidDataError(ValueError):
        pass

    calls = []

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, audio, **kwargs):
            calls.append(audio)
            if isinstance(audio, str):
                raise InvalidDataError('Invalid data found when processing input')
            assert isinstance(audio, np.ndarray)
            assert audio.dtype == np.float32 and 15000 <= len(audio) <= 17000
            return [SimpleNamespace(start=0.0, end=1.0, text='ffmpeg decoded')], SimpleNamespace(language='zh')

    fake_mod = types.ModuleType('faster_whisper')
    fake_mod.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, 'faster_whisper', fake_mod)
    monkeypatch.setattr(whisper_runtime, 'is_installed', lambda: True)
    monkeypatch.setattr(whisper_runtime, 'ensure_on_path', lambda: None)
    monkeypatch.setattr(whisper_runtime, 'get_models_dir', lambda: tmp_path)
    fake_mgr = SimpleNamespace(
        model_configs={'base': object()},
        get_local_model_path=lambda _name: tmp_path / 'base',
    )
    monkeypatch.setattr('backend.services.whisper_model_manager.get_model_manager', lambda: fake_mgr)

    video = tmp_path / '测试素材.wav'
    subprocess.run(
        [get_ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', str(video)],
        check=True,
    )
    out = tmp_path / 'output.srt'
    rec = SpeechRecognizer.__new__(SpeechRecognizer)
    rec.config = SpeechRecognitionConfig()
    rec.available_methods = {}

    rec._generate_subtitle_whisper_local(video, out, SpeechRecognitionConfig())
    assert len(calls) == 2
    assert 'ffmpeg decoded' in out.read_text(encoding='utf-8')


def test_ffmpeg_pcm_fallback_rejects_oversized_wav_without_reading_into_ram(tmp_path, monkeypatch):
    """Oversized WAV exceeds _MAX_FFMPEG_PCM_BYTES and raises SpeechRecognitionError before calling readframes()."""
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    video = tmp_path / 'sample.wav'
    subprocess.run(
        [get_ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', str(video)],
        check=True,
    )
    monkeypatch.setattr(speech_recognizer, '_MAX_FFMPEG_PCM_BYTES', 1024)
    fake_clock = SimpleNamespace(remaining=lambda: 60.0, check=lambda: None)
    with pytest.raises(SpeechRecognitionError, match='音轨过长'):
        speech_recognizer._decode_audio_via_ffmpeg(video, fake_clock, ValueError('bad pyav'))


def test_explicit_enable_fallback_false_blocks_runtime_sensevoice_fallback(tmp_path, monkeypatch):
    """Caller opting out with enable_fallback=False must not invoke SenseVoice on Whisper runtime failure."""
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fixture')
    out = tmp_path / 'clip.srt'

    monkeypatch.setattr('backend.pipeline.media_precheck.has_audio', lambda _p: True)
    monkeypatch.setattr('backend.services.ai_model_settings.load', lambda: _settings('whisper_local', 'base'))
    monkeypatch.setattr('backend.services.whisper_runtime.get_status', lambda: {'status': 'installed'})
    fake_mgr = SimpleNamespace(
        model_configs={'base': object()},
        download_status=lambda _name: 'downloaded',
        get_local_model_path=lambda _name: tmp_path / 'base',
    )
    monkeypatch.setattr('backend.services.whisper_model_manager.get_model_manager', lambda: fake_mgr)
    monkeypatch.setattr('backend.services.sensevoice_runtime.status', lambda: {'status': 'ready', 'message': ''})
    monkeypatch.setattr(
        SpeechRecognizer,
        'generate_subtitle',
        lambda self, *a, **k: (_ for _ in ()).throw(SpeechRecognitionError('Whisper 运行时依赖加载失败')),
    )
    monkeypatch.setattr(
        'backend.services.sensevoice_runtime.transcribe',
        lambda *a, **k: pytest.fail('must not fallback when enable_fallback=False'),
    )
    with pytest.raises(SpeechRecognitionError, match='依赖加载失败'):
        speech_recognizer.generate_subtitle_for_video(video, out, method='auto', language='zh', enable_fallback=False)

"""Regression tests for PR 2: Gemini 404 live-model recovery, BW frame-extract tolerance, CR download FileNotFoundError, and export disk precheck."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

from backend.core import model_recovery
from backend.core.failure_codes import UserFacingError
from backend.core.llm_providers_parts.gemini import GeminiProvider
from backend.pipeline.failures import PipelineFailure
from backend.services import publish_export
from backend.services.studio import intelligence as intel
from backend.utils import download_recovery


def test_gemini_404_legacy_model_recovers_via_live_model_list_and_remembers(monkeypatch):
    """Legacy Gemini 2.0/1.5 404 recovers via model_recovery live /models list without hardcoded tables."""
    model_recovery.clear_remembered_models()
    posted_urls: list[str] = []

    class _FakeResp:
        def __init__(self, status_code: int, payload: bytes):
            self.status_code = status_code
            self.content = payload
            self.text = payload.decode('utf-8', errors='replace')

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            if self.status_code >= 400:
                err = requests.HTTPError(f'{self.status_code} Client Error', response=self)
                raise err

    def _fake_post(url, **_kwargs):
        posted_urls.append(url)
        if 'gemini-2.0-flash' in url:
            return _FakeResp(404, b'{"error":{"code":404,"message":"models/gemini-2.0-flash is not found"}}')
        return _FakeResp(
            200,
            b'{"candidates":[{"content":{"parts":[{"text":"ok"}]},"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":5,"candidatesTokenCount":2}}',
        )

    monkeypatch.setattr(requests, 'post', _fake_post)
    monkeypatch.setattr(
        model_recovery,
        'resolve_available_analysis_model',
        lambda **_kw: 'gemini-3.8-flash',
    )

    provider = GeminiProvider(api_key='AIza-test-key', model_name='gemini-2.0-flash')
    res = provider.call('hello')
    assert res.content == 'ok'
    assert res.model == 'gemini-3.8-flash'
    assert len(posted_urls) == 2
    assert model_recovery.remembered_model(
        'gemini', provider.base_url, 'AIza-test-key', 'gemini-2.0-flash', purpose='analysis',
    ) == 'gemini-3.8-flash'
    model_recovery.clear_remembered_models()


def test_sampling_skips_single_corrupt_frame_instead_of_crashing_task(tmp_path, monkeypatch):
    """PYTHON-FASTAPI-BW: one unreadable keyframe must not abort the entire sampling pass."""
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fake')
    monkeypatch.setattr(intel, '_sampling_bounds', lambda _v: (10.0, 0.5))
    monkeypatch.setattr(intel, 'get_ffmpeg_path', lambda: 'ffmpeg')

    def _fake_run(cmd, **_kw):
        out_path = Path(cmd[-1])
        if out_path.name == '1.jpg':
            raise subprocess.CalledProcessError(1, cmd)
        out_path.write_bytes(b'\xff\xd8\xff\xd9')
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(intel.subprocess, 'run', _fake_run)
    frames_dir = tmp_path / 'frames'
    frames_dir.mkdir()
    content = intel.sample(video, [1.0, 3.0, 5.0, 7.0, 9.0], frames_dir)
    # 5 text markers (1-to-1 with `times`) + 4 image_url parts for the 4 readable frames
    text_parts = [p for p in content if p.get('type') == 'text']
    image_parts = [p for p in content if p.get('type') == 'image_url']
    assert len(text_parts) == 5
    assert len(image_parts) == 4
    assert '1.00' in text_parts[0]['text']
    assert '3.00' in text_parts[1]['text'] and '已跳过' in text_parts[1]['text']
    assert '5.00' in text_parts[2]['text']


def test_sampling_raises_frame_extract_error_when_all_frames_fail(tmp_path, monkeypatch):
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fake')
    monkeypatch.setattr(intel, '_sampling_bounds', lambda _v: (10.0, 0.5))
    monkeypatch.setattr(intel, 'get_ffmpeg_path', lambda: 'ffmpeg')
    monkeypatch.setattr(
        intel.subprocess,
        'run',
        lambda cmd, **_kw: (_ for _ in ()).throw(subprocess.CalledProcessError(1, cmd)),
    )
    with pytest.raises(intel.FrameExtractError):
        intel.sample(video, [1.0, 5.0], tmp_path / 'frames')


def test_download_recovery_handles_file_not_found_cleanly(tmp_path, monkeypatch):
    """PYTHON-FASTAPI-CR: missing cookiefile or yt-dlp FileNotFoundError degrades cleanly instead of raw crash."""
    calls: list[dict] = []

    class _FakeYDL:
        def __init__(self, opts):
            self.opts = dict(opts)

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def download(self, _urls):
            calls.append(dict(self.opts))
            if self.opts.get('cookiesfrombrowser'):
                raise FileNotFoundError('cookie db vanished')
            return 0

    monkeypatch.setattr(download_recovery.yt_dlp, 'YoutubeDL', _FakeYDL)
    res = download_recovery.download_with_recovery(
        'https://www.youtube.com/watch?v=abc123',
        {'cookiesfrombrowser': ('chrome',), 'cookiefile': str(tmp_path / 'nonexistent.txt')},
    )
    assert res == 0
    assert len(calls) == 2
    assert 'cookiesfrombrowser' not in calls[1]
    assert 'cookiefile' not in calls[1]


def test_download_recovery_non_cookie_file_not_found_raises_pipeline_failure(monkeypatch):
    class _BrokenYDL:
        def __init__(self, _opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def download(self, _urls):
            raise FileNotFoundError('missing temp merge part')

    monkeypatch.setattr(download_recovery.yt_dlp, 'YoutubeDL', _BrokenYDL)
    with pytest.raises(PipelineFailure) as exc_info:
        download_recovery.download_with_recovery('https://example.com/video', {})
    assert exc_info.value.code == 'missing_resource'


def test_publish_export_disk_space_precheck_fails_fast(tmp_path, monkeypatch):
    """render/disk: export pre-flight disk check raises clear UserFacingError(code='disk') when space is low."""
    fake_usage = shutil._ntuple_diskusage(total=10**9, used=10**9 - 10 * 1024 * 1024, free=10 * 1024 * 1024)
    with patch('shutil.disk_usage', return_value=fake_usage):
        with pytest.raises(UserFacingError) as exc_info:
            publish_export._check_export_disk_space(tmp_path, duration_sec=60.0)
    assert exc_info.value.code == 'disk'
    assert '磁盘可用空间不足' in str(exc_info.value)


def test_gemini_404_respects_user_locked_model_source(monkeypatch):
    """model_source='user' must not silently substitute a 404 model via live /models or static fallback."""
    from backend.core.llm_degrade import bind_model_substitution

    model_recovery.clear_remembered_models()
    live_called = []

    class _Resp404:
        status_code = 404
        content = b'{"error":{"code":404,"message":"not found"}}'
        text = '{"error":{"code":404,"message":"not found"}}'

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            raise requests.HTTPError('404 Client Error', response=self)

    posted: list[str] = []

    def _fake_post(url, **_kw):
        posted.append(url)
        return _Resp404()

    monkeypatch.setattr(requests, 'post', _fake_post)
    monkeypatch.setattr(
        model_recovery,
        'resolve_available_analysis_model',
        lambda **_kw: (live_called.append(True), 'gemini-3.8-flash')[1],
    )

    # Case A: explicit provider model_source='user'
    provider = GeminiProvider(api_key='AIza-test-key', model_name='gemini-2.0-flash', model_source='user')
    with pytest.raises(RuntimeError):
        provider.call('hello')
    assert len(posted) == 1
    assert not live_called

    # Case B: invocation context binds allow_substitute=False (model_source='user' in route settings)
    posted.clear()
    provider_default = GeminiProvider(api_key='AIza-test-key', model_name='gemini-2.5-flash')
    with bind_model_substitution(False), pytest.raises(RuntimeError):
        provider_default.call('hello')
    assert len(posted) == 1
    assert not live_called


def test_sampling_aborts_after_consecutive_timeouts_and_checks_cancellation(tmp_path, monkeypatch):
    """Avoid 60x30s hang on stuck media; respect cancellation checkpoints immediately."""
    video = tmp_path / 'stuck.mp4'
    video.write_bytes(b'fake')
    monkeypatch.setattr(intel, '_sampling_bounds', lambda _v: (60.0, 0.5))
    monkeypatch.setattr(intel, 'get_ffmpeg_path', lambda: 'ffmpeg')

    calls = 0

    def _timeout_run(cmd, **_kw):
        nonlocal calls
        calls += 1
        raise subprocess.TimeoutExpired(cmd, 30)

    monkeypatch.setattr(intel.subprocess, 'run', _timeout_run)
    with pytest.raises(intel.FrameExtractError, match='超时'):
        intel.sample(video, [float(i) for i in range(20)], tmp_path / 'frames')
    assert calls == 3

    # Cancellation checkpoint aborts before running ffmpeg
    class _Cancelled(RuntimeError):
        pass

    from backend.core import project_cancellation

    monkeypatch.setattr(project_cancellation, 'checkpoint', lambda: (_ for _ in ()).throw(_Cancelled('cancelled')))
    calls_before = calls
    with pytest.raises(_Cancelled):
        intel.sample(video, [1.0, 2.0], tmp_path / 'frames')
    assert calls == calls_before


def test_download_recovery_handles_wrapped_cookie_load_and_download_error_fnf(tmp_path, monkeypatch):
    """yt-dlp wraps missing cookie DB FileNotFoundError inside CookieLoadError -> DownloadError."""
    calls: list[dict] = []

    class _WrappedYDL:
        def __init__(self, opts):
            self.opts = dict(opts)

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def download(self, _urls):
            calls.append(dict(self.opts))
            if self.opts.get('cookiesfrombrowser'):
                try:
                    raise FileNotFoundError('No such file or directory: Cookies')
                except FileNotFoundError as fnf:
                    try:
                        raise download_recovery.CookieLoadError('could not find chrome cookies database in profile') from fnf
                    except download_recovery.CookieLoadError as cle:
                        raise download_recovery.yt_dlp.utils.DownloadError('ERROR: could not find chrome cookies database') from cle
            return 0

    monkeypatch.setattr(download_recovery.yt_dlp, 'YoutubeDL', _WrappedYDL)
    res = download_recovery.download_with_recovery(
        'https://www.youtube.com/watch?v=wrapped123',
        {'cookiesfrombrowser': ('chrome',)},
    )
    assert res == 0
    assert len(calls) == 2
    assert 'cookiesfrombrowser' not in calls[1]


def test_publish_export_cached_hit_skips_disk_space_check(tmp_path, monkeypatch):
    """Cached export must still return early even when free disk space is below the render threshold."""
    project_dir = tmp_path / 'proj1'
    exports_dir = project_dir / 'output' / 'exports'
    exports_dir.mkdir(parents=True)
    cached_mp4 = exports_dir / 'clip1_1080p60_nosub_notitle.mp4'
    cached_mp4.write_bytes(b'fake-mp4-data')

    monkeypatch.setattr(
        publish_export,
        'load_clip_meta',
        lambda _pid, _cid: {'start_time': '00:00:00', 'end_time': '00:00:10', 'title': 'Demo'},
    )
    monkeypatch.setattr(publish_export, 'find_source_video', lambda _pid: tmp_path / 'src.mp4')
    monkeypatch.setattr(
        publish_export,
        '_probe',
        lambda _p: {'duration': 10.0, 'width': 1920, 'height': 1080, 'fps': 60, 'video_codec': 'h264'},
    )
    from backend.core import path_utils

    monkeypatch.setattr(path_utils, 'get_project_directory', lambda _pid: project_dir)

    fake_usage = shutil._ntuple_diskusage(total=10**9, used=10**9 - 1024, free=1024)
    with patch('shutil.disk_usage', return_value=fake_usage):
        res = publish_export.export_clip(
            publish_export.ExportRequest(
                project_id='proj1',
                clip_id='clip1',
                preset='1080p60',
                subtitles=False,
                title_card=False,
                brand_outro=False,
            )
        )
    assert res['ok'] is True
    assert res['cached'] is True
    assert res['path'] == str(cached_mp4)

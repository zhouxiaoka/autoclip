"""Regression tests for PR 2: Gemini 404 live-model recovery, BW frame-extract tolerance, CR download FileNotFoundError, and export disk precheck."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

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
    content = intel.sample(video, [1.0, 5.0, 8.0], frames_dir)
    # 2 of 3 frames succeeded (2 entries per frame: text + image_url)
    assert len(content) == 4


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

"""v1.7.0 Axe 7 tests: yt-dlp multi-client escape ladder, 720p downgrade,
resumable retry defaults, daily-throttled auto hot-update, and atomic rollback.
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path
from types import ModuleType

import pytest
import yt_dlp

from backend.pipeline.failures import PipelineFailure
from backend.services import ytdlp_runtime as yr
from backend.utils import download_recovery as dr


def _install_outcomes(monkeypatch, outcomes):
    calls: list[dict] = []

    class Downloader:
        def __init__(self, options):
            calls.append(dict(options))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            outcome = outcomes[len(calls) - 1]
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        def extract_info(self, url, download=False):
            outcome = outcomes[len(calls) - 1]
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    monkeypatch.setattr(dr.yt_dlp, 'YoutubeDL', Downloader)
    return calls


def test_recovery_options_enforces_resumable_8_retries_and_preserves_overrides():
    opts = dr.recovery_options({'quiet': True})
    assert opts['continuedl'] is True
    assert opts['retries'] == 8
    assert opts['fragment_retries'] == 8

    override = dr.recovery_options({'quiet': True, 'retries': 0, 'fragment_retries': 2, 'continuedl': False})
    assert override['retries'] == 0
    assert override['fragment_retries'] == 2
    assert override['continuedl'] is False


def test_youtube_client_escape_ladder_walks_full_sequence_until_success(monkeypatch):
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {})
    calls = _install_outcomes(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: [youtube] x: GVS PO Token required for SABR'),
            yt_dlp.utils.DownloadError('ERROR: [youtube] x: n challenge solving failed'),
            yt_dlp.utils.DownloadError('ERROR: [youtube] x: Failed to extract any player response'),
            yt_dlp.utils.DownloadError('ERROR: [youtube] x: signature extraction failed'),
            yt_dlp.utils.DownloadError('ERROR: [youtube] x: unable to extract player'),
            0,
        ],
    )
    assert dr.download_with_recovery('https://www.youtube.com/watch?v=x', {'quiet': True}) == 0
    assert len(calls) == 6
    seen_clients = [
        ((c.get('extractor_args') or {}).get('youtube') or {}).get('player_client')
        for c in calls
    ]
    assert seen_clients == [
        None,
        ['tv', 'web_safari'],
        ['tv_embedded'],
        ['ios'],
        ['android'],
        ['web_creator'],
    ]


def test_extract_info_walks_client_escape_ladder(monkeypatch):
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {})
    calls = _install_outcomes(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: [youtube] x: PO token required'),
            yt_dlp.utils.DownloadError('ERROR: [youtube] x: PO token required'),
            {'id': 'x', 'title': 'Recovered on tv_embedded', 'duration': 90},
        ],
    )
    info = dr.extract_info_with_recovery('https://youtu.be/x', {'quiet': True})
    assert info['id'] == 'x'
    assert calls[1]['extractor_args']['youtube']['player_client'] == ['tv', 'web_safari']
    assert calls[2]['extractor_args']['youtube']['player_client'] == ['tv_embedded']


def test_explicit_caller_youtube_client_is_not_overridden_by_ladder(monkeypatch):
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {})
    calls = _install_outcomes(
        monkeypatch,
        [yt_dlp.utils.DownloadError('ERROR: [youtube] x: n challenge failed')],
    )
    with pytest.raises(yt_dlp.utils.DownloadError):
        dr.download_with_recovery(
            'https://www.youtube.com/watch?v=x',
            {'quiet': True, 'extractor_args': {'youtube': {'player_client': ['mweb']}}},
        )
    assert len(calls) == 1
    assert calls[0]['extractor_args']['youtube']['player_client'] == ['mweb']


def test_youtube_720p_downgrade_recovers_after_high_res_403_or_fragment_failure(monkeypatch):
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {})
    calls = _install_outcomes(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: unable to download video data: HTTP Error 403: Forbidden'),
            yt_dlp.utils.DownloadError('ERROR: Did not get any data blocks from HLS fragment'),
            yt_dlp.utils.DownloadError('ERROR: HTTP Error 403: Forbidden on 1080p stream'),
            0,
        ],
    )
    assert dr.download_with_recovery(
        'https://www.youtube.com/watch?v=hd',
        {'quiet': True, 'format': 'bestvideo[height<=1080]+bestaudio/best'},
    ) == 0
    assert len(calls) == 4
    assert 'm3u8' in calls[1]['format']
    assert 'height<=1080' in calls[2]['format']
    assert 'height<=720' in calls[3]['format']


def test_non_youtube_720p_downgrade_recovers_when_1080p_unavailable(monkeypatch):
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {})
    calls = _install_outcomes(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: [BiliBili] BV1x: Requested format is not available'),
            yt_dlp.utils.DownloadError('ERROR: [BiliBili] BV1x: The downloaded file is empty'),
            0,
        ],
    )
    assert dr.download_with_recovery(
        'https://www.bilibili.com/video/BV1x',
        {'quiet': True, 'format': 'bestvideo[height<=1080]+bestaudio/best'},
    ) == 0
    assert len(calls) == 3
    assert calls[1]['format'] == 'best[height<=1080]/best'
    assert calls[2]['format'] == 'best[height<=720]/best'


def test_terminal_403_412_triggers_auto_update_hook_but_404_does_not(monkeypatch):
    triggered: list[str] = []
    monkeypatch.setattr(dr, '_notify_ytdlp_auto_update', lambda reason: triggered.append(reason))

    _install_outcomes(monkeypatch, [yt_dlp.utils.DownloadError('HTTP Error 412: Precondition Failed')])
    with pytest.raises(PipelineFailure) as caught:
        dr.download_with_recovery('https://www.bilibili.com/video/BV1x', {'quiet': True})
    assert caught.value.code == 'source_blocked'
    assert triggered == ['http_412']

    triggered.clear()
    _install_outcomes(monkeypatch, [yt_dlp.utils.DownloadError('HTTP Error 404: Not Found')])
    with pytest.raises(PipelineFailure) as caught2:
        dr.download_with_recovery('https://www.youtube.com/watch?v=missing', {'quiet': True})
    assert caught2.value.code == 'source_not_found'
    assert triggered == []


def _write_fake_ytdlp(root: Path, version: str) -> None:
    pkg = root / 'yt_dlp'
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / '__init__.py').write_text('from . import version\n', encoding='utf-8')
    (pkg / 'version.py').write_text(f"__version__ = '{version}'\n", encoding='utf-8')


def test_daily_throttled_auto_update_and_atomic_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_ENABLE_YTDLP_AUTO_UPDATE_IN_TESTS', '1')
    monkeypatch.delenv('AUTOCLIP_DISABLE_YTDLP_AUTO_UPDATE', raising=False)
    monkeypatch.setattr(yr, '_data_dir', lambda: tmp_path)
    monkeypatch.setitem(sys.modules, 'yt_dlp', ModuleType('yt_dlp'))
    yr._set_state(status='idle', progress=0, message='', log_tail='', error_code='', restart_required=False)

    # Seed existing verified override 2026.08.19
    old_rel = yr._releases_dir() / '2026.08.19-seed'
    _write_fake_ytdlp(old_rel, '2026.08.19')
    yr._write_pointer(old_rel, '2026.08.19')

    update_calls = []

    def fake_stream(cmd, timeout, stall, label=''):
        update_calls.append(label)
        target = Path(cmd[cmd.index('--target') + 1])
        _write_fake_ytdlp(target, '2026.12.06')
        return 0, ['Successfully installed yt-dlp-2026.12.06']

    monkeypatch.setattr(yr, '_stream', fake_stream)

    # 1st failure at t=1000 triggers update synchronously
    r1 = yr.maybe_auto_update_on_failure('http_403', blocking=True, now=1000.0, index_url='https://pypi.org/simple')
    assert r1['triggered'] is True
    assert r1['status'] == 'updated'
    assert yr.installed_override_version() == '2026.12.06'
    assert len(update_calls) == 1

    # 2nd failure 1 hour later is suppressed by 24h cooldown
    r2 = yr.maybe_auto_update_on_failure('http_412', blocking=True, now=1000.0 + 3600.0)
    assert r2['triggered'] is False
    assert r2['reason'] == 'cooldown'
    assert len(update_calls) == 1

    # Atomic rollback restores previous verified 2026.08.19 release
    rb = yr.rollback_to_previous()
    assert rb['success'] is True
    assert rb['rolled_back'] is True
    assert rb['version'] == '2026.08.19'
    assert yr.installed_override_version() == '2026.08.19'

    # 3rd failure 25 hours later passes cooldown and updates again
    r3 = yr.maybe_auto_update_on_failure(
        'extractor_challenge', blocking=True, now=1000.0 + 25 * 3600.0, index_url='https://pypi.org/simple'
    )
    assert r3['triggered'] is True
    assert yr.installed_override_version() == '2026.12.06'
    assert len(update_calls) == 2

    # Kill switch suppresses auto-update even past cooldown
    monkeypatch.setenv('AUTOCLIP_DISABLE_YTDLP_AUTO_UPDATE', '1')
    r4 = yr.maybe_auto_update_on_failure('http_403', blocking=True, now=1000.0 + 60 * 3600.0)
    assert r4['triggered'] is False
    assert r4['reason'] == 'disabled'

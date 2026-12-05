"""Red-first regressions for Wave 2 (2-9) yt-dlp download & info-extract fallback resilience."""
from __future__ import annotations

import urllib.request

import yt_dlp

from backend.utils import download_recovery as module


def _install_download(monkeypatch, outcomes):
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

    monkeypatch.setattr(module.yt_dlp, 'YoutubeDL', Downloader)
    return calls


def test_download_retries_direct_without_stale_system_proxy(monkeypatch):
    """When a stale local system proxy refuses connection, download_with_recovery retries once with proxy=''."""
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {'https': 'http://127.0.0.1:7890'})
    calls = _install_download(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError(
                'ERROR: Unable to download webpage: ProxyError: Unable to connect to proxy (127.0.0.1:7890)'
            ),
            0,
        ],
    )
    assert module.download_with_recovery('https://www.bilibili.com/video/BV1test', {'quiet': True}) == 0
    assert len(calls) == 2
    assert 'proxy' not in calls[0]
    assert calls[1]['proxy'] == ''


def test_extract_info_retries_direct_without_stale_system_proxy(monkeypatch):
    """extract_info_with_recovery also bypasses a dead system proxy once on ProxyError."""
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {'http': 'http://127.0.0.1:7890'})
    calls = _install_download(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: Tunnel connection failed: proxy refused'),
            {'id': 'BV1test', 'title': 'ok', 'duration': 60},
        ],
    )
    info = module.extract_info_with_recovery('https://www.bilibili.com/video/BV1test', {'quiet': True})
    assert info['id'] == 'BV1test'
    assert len(calls) == 2
    assert calls[1]['proxy'] == ''


def test_youtube_sabr_or_player_challenge_retries_with_alternate_player_client(monkeypatch):
    """YouTube SABR / PO-token / n-challenge errors retry once with alternate player_client."""
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {})
    calls = _install_download(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: [youtube] abc: Failed to extract any player response (n challenge failed)'),
            0,
        ],
    )
    assert module.download_with_recovery('https://youtube.com/watch?v=abc', {'quiet': True}) == 0
    assert len(calls) == 2
    yt_args = (calls[1].get('extractor_args') or {}).get('youtube') or {}
    assert yt_args.get('player_client') == ['tv_embedded', 'web_safari']

    # Same for extract_info_with_recovery
    info_calls = _install_download(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: [youtube] abc: GVS PO Token required for SABR'),
            {'id': 'abc', 'title': 'ok', 'duration': 120},
        ],
    )
    info = module.extract_info_with_recovery('https://youtu.be/abc', {'quiet': True})
    assert info['id'] == 'abc'
    assert len(info_calls) == 2
    yt_args2 = (info_calls[1].get('extractor_args') or {}).get('youtube') or {}
    assert yt_args2.get('player_client') == ['tv_embedded', 'web_safari']


def test_non_youtube_format_unavailable_falls_back_to_best(monkeypatch):
    """Non-YouTube sites (e.g. Bilibili) failing with 'Requested format is not available' retry once with best fallback."""
    monkeypatch.setattr(urllib.request, 'getproxies', lambda: {})
    calls = _install_download(
        monkeypatch,
        [
            yt_dlp.utils.DownloadError('ERROR: [BiliBili] BV1x: Requested format is not available. Use --list-formats'),
            0,
        ],
    )
    assert module.download_with_recovery(
        'https://www.bilibili.com/video/BV1x',
        {'format': 'bestvideo[height<=1080]+bestaudio/best[height<=1080]', 'quiet': True},
    ) == 0
    assert len(calls) == 2
    assert calls[1]['format'] == 'best[height<=1080]/best'

"""Platform subtitles: manual preferred, matching-language automatic captions as 2-10 fallback (no network)."""
from pathlib import Path

import pytest

from backend.services.studio import jobs
from backend.utils import download_recovery

SRT = ''.join(f'{i}\n00:00:{i:02d},000 --> 00:00:{i:02d},900\nLine {i}.\n\n' for i in range(1, 31))


def _fake_download(monkeypatch, calls, text=SRT, *, text_by_auto=None):
    def fetch(url, options):
        is_auto = bool(options.get('writeautomaticsub'))
        calls.append((options['subtitleslangs'], is_auto))
        template = Path(options['outtmpl'])
        prefix = template.name.split('.%(ext)s')[0]
        body = text_by_auto[is_auto] if text_by_auto is not None else text
        template.with_name(f"{prefix}.{options['subtitleslangs'][0]}.srt").write_text(body, encoding='utf-8')
    monkeypatch.setattr(download_recovery, 'download_with_recovery', fetch)


def test_uploaded_subtitles_in_the_video_language_preferred_over_auto_captions(monkeypatch, tmp_path):
    calls = []
    _fake_download(monkeypatch, calls)
    info = {'language': 'en', 'subtitles': {'es': [{}], 'en-US': [{}]}, 'automatic_captions': {'en': [{}]}}
    assert jobs._fetch_platform_subtitles('https://youtu.be/x', {'format': 'best'}, info, tmp_path) == 'manual'
    assert calls == [(['en-US'], False)]
    assert (tmp_path / 'input.srt').read_text(encoding='utf-8') == SRT
    assert [p.name for p in tmp_path.iterdir()] == ['input.srt']


def test_automatic_captions_fallback_cleans_rolling_lines_and_tags(monkeypatch, tmp_path):
    rolling_blocks = []
    for i in range(1, 26):
        prev = f'Sentence {i - 1}' if i > 1 else ''
        cur = f'<00:00:{i:02d}.100><c>Sentence</c> {i}'
        body = f'{prev}\n{cur}' if prev else cur
        rolling_blocks.append(f'{i * 2 - 1}\n00:00:{i:02d},000 --> 00:00:{i:02d},900\n{body}\n')
        # Micro transition frame repeating current line
        rolling_blocks.append(f'{i * 2}\n00:00:{i:02d},900 --> 00:00:{i:02d},920\nSentence {i}\n')
    rolling_srt = '\n'.join(rolling_blocks) + '\n'

    calls = []
    _fake_download(monkeypatch, calls, text=rolling_srt)
    info = {'language': 'en', 'subtitles': {}, 'automatic_captions': {'es': [{}], 'en': [{}]}}
    assert jobs._fetch_platform_subtitles('https://youtu.be/x', {'format': 'best'}, info, tmp_path) == 'auto'
    assert calls == [(['en'], True)]
    cleaned = (tmp_path / 'input.srt').read_text(encoding='utf-8')
    assert '<c>' not in cleaned
    assert cleaned.count('-->') == 25
    assert cleaned.count('Sentence 1\n') == 1
    assert cleaned.count('Sentence 25\n') == 1
    assert [p.name for p in tmp_path.iterdir()] == ['input.srt']


def test_manual_stub_falls_back_to_matching_automatic_captions(monkeypatch, tmp_path):
    calls = []
    _fake_download(
        monkeypatch,
        calls,
        text_by_auto={
            False: '1\n00:00:01,000 --> 00:00:02,000\n[Music]\n\n',
            True: SRT,
        },
    )
    info = {'language': 'zh-CN', 'subtitles': {'zh-CN': [{}]}, 'automatic_captions': {'zh-Hans': [{}]}}
    assert jobs._fetch_platform_subtitles('u', {}, info, tmp_path) == 'auto'
    assert calls == [(['zh-CN'], False), (['zh-Hans'], True)]
    assert (tmp_path / 'input.srt').exists()


@pytest.mark.parametrize(('language', 'tracks', 'expected'), [
    ('zh-CN', ['zh-TW', 'zh-Hans'], 'zh-Hans'),
    ('zh-Hant', ['zh-Hans', 'zh-HK'], 'zh-HK'),
])
def test_manual_chinese_subtitles_match_equivalent_script_tags(monkeypatch, tmp_path, language, tracks, expected):
    calls = []
    _fake_download(monkeypatch, calls)
    info = {'language': language, 'subtitles': dict.fromkeys(tracks, [{}])}
    assert jobs._fetch_platform_subtitles('u', {}, info, tmp_path) == 'manual'
    assert calls == [([expected], False)]
    assert (tmp_path / 'input.srt').read_text(encoding='utf-8') == SRT


@pytest.mark.parametrize(('tracks', 'expected'), [
    (['zh-Hant-orig', 'zh-Hans'], 'zh-Hans'),
    (['zh-Hant-orig', 'zh'], 'zh'),
    (['zh-TW'], None),
])
def test_automatic_chinese_subtitles_avoid_the_other_script(monkeypatch, tmp_path, tracks, expected):
    calls = []
    _fake_download(monkeypatch, calls)
    info = {'language': 'zh-CN', 'automatic_captions': dict.fromkeys(tracks, [{}])}
    result = jobs._fetch_platform_subtitles('u', {}, info, tmp_path)
    assert result == ('auto' if expected else False)
    assert calls == ([([expected], True)] if expected else [])
    assert (tmp_path / 'input.srt').exists() == bool(expected)


def test_other_languages_or_unknown_language_keep_speech_recognition(monkeypatch, tmp_path):
    calls = []
    _fake_download(monkeypatch, calls)
    assert not jobs._fetch_platform_subtitles('u', {}, {'language': 'ja', 'subtitles': {'en': [{}]}, 'automatic_captions': {'en': [{}]}}, tmp_path)
    assert not jobs._fetch_platform_subtitles('u', {}, {'subtitles': {'en': [{}]}, 'automatic_captions': {'en': [{}]}}, tmp_path)
    assert not jobs._fetch_platform_subtitles('u', {}, {'language': 'zh', 'automatic_captions': {'danmaku': [{}], 'live_chat': [{}]}}, tmp_path)
    assert calls == []


def test_orig_auto_caption_track_works_when_top_level_language_missing(monkeypatch, tmp_path):
    calls = []
    _fake_download(monkeypatch, calls)
    info = {'subtitles': {}, 'automatic_captions': {'es': [{}], 'en-orig': [{}]}}
    assert jobs._fetch_platform_subtitles('u', {}, info, tmp_path) == 'auto'
    assert calls == [(['en-orig'], True)]


def test_a_stub_subtitle_file_is_ignored(monkeypatch, tmp_path):
    _fake_download(monkeypatch, [], text='1\n00:00:01,000 --> 00:00:02,000\nMusic\n\n')
    assert not jobs._fetch_platform_subtitles('u', {}, {'language': 'en', 'subtitles': {'en': [{}]}}, tmp_path)
    assert not (tmp_path / 'input.srt').exists() and not list(tmp_path.iterdir())


def test_inspect_url_exposes_has_auto_subtitle(monkeypatch):
    def fake_extract(url, options):
        return {
            'title': 'Auto Captioned Video',
            'duration': 180.0,
            'language': 'en',
            'subtitles': {},
            'automatic_captions': {'en': [{'ext': 'vtt'}]},
            'formats': [{'height': 1080, 'vcodec': 'avc1', 'acodec': 'mp4a'}],
        }

    monkeypatch.setattr('backend.utils.download_recovery.extract_info_with_recovery', fake_extract)
    monkeypatch.setattr('backend.utils.ffmpeg_utils.get_ffmpeg_path', lambda: '/bin/ffmpeg')
    monkeypatch.setattr('backend.utils.ffmpeg_utils.ytdlp_js_runtimes', lambda: {})
    meta = jobs.inspect_url('https://www.youtube.com/watch?v=auto1')
    assert meta['has_manual_subtitle'] is False
    assert meta['has_auto_subtitle'] is True

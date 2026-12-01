"""Regression tests for #742: Packaging.title_enabled hides opening/cover title overlays."""
from types import SimpleNamespace

from backend.services.studio import overlay_fill
from backend.services.studio.models import Packaging


def test_packaging_title_enabled_defaults_true_and_accepts_false():
    p_default = Packaging(version=2, template='editorial', audience_language='en', title_lines=['Opening Hook'])
    assert p_default.title_enabled is True
    p_off = Packaging(version=2, template='editorial', audience_language='en', title_lines=['Opening Hook'], title_enabled=False)
    assert p_off.title_enabled is False


def test_overlay_fill_strips_title_and_opening_chrome_when_title_disabled(monkeypatch):
    monkeypatch.setattr(overlay_fill, '_caption_layout', lambda _t: SimpleNamespace(burn_cover_title=True))
    fill = {
        'title': 'Opening Hook',
        'title_lines': ['Opening Hook', 'Second Line'],
        'kicker': 'EP 42',
        'deck': 'Intro deck',
        'hook_trk': 'Hook line',
        'cues': [{'start': 0.0, 'end': 2.0, 'text': 'Hello world'}],
    }
    pkg_on = Packaging(version=2, template='editorial', audience_language='en', title_lines=['Opening Hook'], title_enabled=True)
    pkg_off = Packaging(version=2, template='editorial', audience_language='en', title_lines=['Opening Hook'], title_enabled=False)

    # Templates declaring burn_cover_title=True (e.g. podcast_dark) keep title when title_enabled=True
    on_result = overlay_fill.paint_fill(fill, pkg_on, template='podcast_dark')
    assert on_result['title_lines'] == ['Opening Hook', 'Second Line']

    # When title_enabled=False, title_lines and opening title chrome must be cleared
    off_result = overlay_fill.paint_fill(fill, pkg_off, template='podcast_dark')
    assert off_result['title_lines'] == []
    assert off_result.get('title', '') == ''
    assert off_result.get('kicker', '') == ''
    assert off_result.get('deck', '') == ''
    assert off_result.get('hook_trk', '') == ''
    # Captions stay intact
    assert off_result['cues'] == fill['cues']

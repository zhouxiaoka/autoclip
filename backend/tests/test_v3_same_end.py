"""V3 display clock when rolling SRT cues share a clipped end."""
from backend.services.studio import overlay_fill
from backend.services.studio.templates.spec import CaptionLayoutSpec


def _fill(monkeypatch, version):
    layout = CaptionLayoutSpec(sdk_version=version, font_px=40, inset_px=128, source_limit=40)
    monkeypatch.setattr(overlay_fill, '_caption_layout', lambda _: layout)
    return overlay_fill.build_overlay_fill({
        'cues': [
            {'start': 0, 'end': 2, 'text': '秋天的第一场雨落下来'},
            {'start': 1, 'end': 4, 'text': '路灯慢慢地亮了起来'},
            {'start': 2, 'end': 4, 'text': '行人也撑起了雨伞'},
        ],
    }, 4, canvas_size=(1920, 1080), paint=False)


def test_v3_same_end_pages_reachable_without_retiming_source(monkeypatch):
    legacy = _fill(monkeypatch, 1)
    current = _fill(monkeypatch, 3)
    assert [(s['t0'], s['t1']) for s in legacy['screens']] == [(0, 2), (1, 4), (2, 4)]
    assert current['moments'] == legacy['moments']
    assert current['words'] == legacy['words']
    pages = current['screens']
    assert [s['primary'] for s in pages] == [s['primary'] for s in legacy['screens']]
    assert [(s['t0'], s['t1']) for s in pages] == [(0, 2), (1, 3), (3, 4)]


def test_group_handles_three_equal_ends_without_touching_text_or_gaps():
    from backend.services.studio.overlay_fill_parts.builder import _share_clipped_end

    pages = [
        {'t0': 0, 't1': 1},
        {'t0': 2, 't1': 5, 'primary': 'one', 'secondary': '甲'},
        {'t0': 2, 't1': 5, 'primary': 'two', 'secondary': '乙'},
        {'t0': 3, 't1': 5, 'primary': 'three', 'secondary': '丙'},
        {'t0': 6, 't1': 7},
    ]
    _share_clipped_end(pages, 30)
    assert [(p['t0'], p['t1']) for p in pages] == [(0, 1), (2, 3), (3, 4), (4, 5), (6, 7)]
    assert [(p['primary'], p['secondary']) for p in pages[1:4]] == [('one', '甲'), ('two', '乙'), ('three', '丙')]


def test_do_not_advance_late_start_or_generate_zero_length_page():
    from backend.services.studio.overlay_fill_parts.builder import _share_clipped_end

    pages = [{'t0': 0, 't1': 4}, {'t0': 3.5, 't1': 4}]
    _share_clipped_end(pages, 24)
    assert pages[0]['t1'] == pages[1]['t0'] == 3.5
    short = [{'t0': 0, 't1': 0.0333}, {'t0': 0, 't1': 0.0333}]
    _share_clipped_end(short, 30)
    assert short == [{'t0': 0, 't1': 0.0333}] * 2


def test_extract_exact_frames_pins_shared_end_screen_cuts():
    from backend.services.studio.overlay_fill_parts.builder import _share_clipped_end
    from backend.services.studio.packaging_html import extract_exact_frames

    screens = [
        {'t0': 0.0, 't1': 4.0},
        {'t0': 3.9333, 't1': 4.0},
        {'t0': 3.9333, 't1': 4.0},
    ]
    _share_clipped_end(screens, 30)
    fill = {
        'moments': [{'t0': 0.0, 't1': 4.0}, {'t0': 3.9333, 't1': 4.0}],
        'screens': screens,
    }
    exact = extract_exact_frames(fill, frame_count=180, fps=30)
    assert 118 in exact and 119 in exact and 120 in exact

"""All eligible portrait output variants inherit the selected HTML template."""
import pytest

from backend.services.studio import jobs


def _drafts(scores):
    drafts = []
    for index, (source_id, score) in enumerate(scores):
        start = float(index * 3)
        drafts.append({
            'id': source_id,
            'title': source_id,
            'scenes': [{'id': source_id, 'label': 'S', 'start': start, 'end': start + 2.0}],
            jobs.SCORE_KEY: score,
        })
    return drafts


def _arm(monkeypatch, drafts, *, burned=False, installed=True, portrait_style='auto', speaker=None):
    monkeypatch.delenv('AUTOCLIP_FLAGS', raising=False)
    monkeypatch.setattr(jobs.store, 'read', lambda _pid, **_k: {'generation': {'portrait_style': portrait_style}})
    monkeypatch.setattr(jobs, '_source_has_burned_subtitles', lambda *_a, **_k: burned)
    monkeypatch.setattr(jobs, '_content_drafts', lambda *_a, **_k: drafts)
    monkeypatch.setattr(jobs, '_prefetch_packaging', lambda *_a, **_k: None)
    monkeypatch.setattr(jobs, '_posts_for', lambda *_a, **_k: {})
    monkeypatch.setattr(jobs, '_apply_packaging', lambda _pid, value, *_a, **_k: value)
    from backend.services.studio import framing
    monkeypatch.setattr(framing, 'is_installed', lambda: installed)
    if speaker is not None:
        monkeypatch.setattr(jobs, '_speaker_framing', speaker)


def _derive(template, platforms):
    generation = {'features': {'pkg_templates_v1': True}, 'output_captions': False, 'portrait_style': 'auto'}
    if template:
        generation['html_template'] = template
    drafts, variants, _events, _coverage = jobs._initial_derive(
        'p-rank', {}, 'video.mp4', generation, list(platforms), {'outro_enabled': False}, [],
    )
    by_id = {draft['id']: draft for draft in drafts}
    rows = []
    for variant in variants:
        draft = by_id[variant['draft_id']]
        rows.append((draft['scenes'][0]['id'], draft, variant))
    return rows


def _speaker_crop(value, video, *, window=None, wait_sec=120, scans=None, cues=None):
    del video, window, wait_sec, scans, cues
    scenes = [{**scene, 'crop_x': 0.7, 'crop_track': [{'start': 0.0, 'crop_x': 0.7, 'mode': 'crop'}]} for scene in value['scenes']]
    return scenes, 'speaker'


def _speaker_with_fit(value, video, *, window=None, wait_sec=120, scans=None, cues=None):
    """Simulated detector return. Not a real face scan."""
    del video, window, wait_sec, scans, cues
    track = [
        {'start': 0.0, 'crop_x': 0.7, 'mode': 'crop'},
        {'start': 1.0, 'crop_x': 0.5, 'mode': 'fit'},
    ]
    scenes = [{**scene, 'crop_x': 0.7, 'crop_track': track} for scene in value['scenes']]
    return scenes, 'speaker'


def test_all_ranked_portrait_clips_use_the_selected_template(monkeypatch):
    scores = [('low0', 1), ('low1', 2), ('low2', 3), ('mid', 40), ('s70', 70), ('s60', 60), ('s50', 50), ('top80', 80), ('top90', 90), ('top100', 100)]
    _arm(monkeypatch, _drafts(scores), speaker=_speaker_crop)
    rows = _derive('editorial', ['douyin', 'bilibili'])
    douyin = [(source, draft, variant) for source, draft, variant in rows if variant['strategy_id'] == 'douyin']
    assert len(douyin) == len(scores)
    assert [source for source, _draft, _variant in douyin[:3]] == ['top100', 'top90', 'top80']
    for _source, draft, variant in douyin:
        assert draft['layout'] == 'crop'
        assert draft['scenes'][0]['crop_track'][0]['mode'] == 'crop'
        assert variant['html_template'] == 'editorial'
        assert draft['html_template'] == 'editorial'
        assert 'html_fallback' not in variant
        assert variant['framing'] == 'speaker'
    landscape = [row for row in rows if row[2]['strategy_id'] == 'bilibili']
    assert landscape and all(draft['layout'] == 'fit' and 'html_template' not in variant and 'html_fallback' not in variant for _source, draft, variant in landscape)


def test_missing_detector_keeps_the_full_picture_for_html_and_classic_stays_window(monkeypatch):
    scores = [('a', 3), ('b', 2), ('c', 1), ('d', 0)]
    _arm(monkeypatch, _drafts(scores), installed=False)
    html_rows = [row for row in _derive('editorial', ['douyin', 'tiktok']) if row[2]['strategy_id'] == 'douyin']
    assert html_rows[3][2]['html_template'] == 'editorial'
    assert html_rows[3][2]['framing'] == 'full_frame_pending'
    assert html_rows[3][1]['layout'] == 'blur'
    assert not html_rows[3][1]['scenes'][0].get('crop_track')
    tiktok = _derive('editorial', ['tiktok'])[-1]
    assert tiktok[1]['layout'] == 'blur'
    assert tiktok[2]['framing'] == 'full_frame_pending'
    assert tiktok[2]['html_template'] == 'editorial'
    classic = [row for row in _derive(None, ['douyin'])]
    assert classic[0][1]['layout'] == 'window'
    assert 'html_fallback' not in classic[0][2]
    assert classic[0][2]['framing'] == 'full_frame_pending'


def test_burned_captions_keep_the_interview_window_for_html(monkeypatch):
    scores = [('a', 3), ('b', 2), ('c', 1), ('d', 0)]
    _arm(monkeypatch, _drafts(scores), burned=True, speaker=lambda *_a, **_k: pytest.fail('captions must not detect'))
    rows = [row for row in _derive('editorial', ['douyin'])]
    assert {variant.get('framing') for _source, _draft, variant in rows} == {'full_frame_captions'}
    assert {draft['layout'] for _source, draft, _variant in rows} == {'window'}


def test_simulated_fit_track_survives_on_later_html_clip(monkeypatch):
    scores = [('a', 3), ('b', 2), ('c', 1), ('d', 0)]
    _arm(monkeypatch, _drafts(scores), speaker=_speaker_with_fit)
    _source, draft, variant = _derive('editorial', ['douyin'])[-1]
    assert draft['layout'] == 'crop'
    assert [point['mode'] for point in draft['scenes'][0]['crop_track']] == ['crop', 'fit']
    assert variant['framing'] == 'speaker'


def test_explicit_interview_without_an_html_template_stays_window(monkeypatch):
    _arm(monkeypatch, _drafts([('a', 1)]), portrait_style='interview', speaker=_speaker_crop)
    _source, draft, variant = _derive(None, ['douyin'])[0]
    assert draft['layout'] == 'window'
    assert 'html_fallback' not in variant


def test_unscored_portrait_clips_also_use_the_selected_style(monkeypatch):
    drafts = _drafts([(f'visual{i}', 0) for i in range(5)])
    for draft in drafts:
        draft.pop(jobs.SCORE_KEY)
    _arm(monkeypatch, drafts, installed=False)
    rows = _derive('editorial', ['douyin'])
    assert len(rows) == 5
    assert all(variant.get('html_template') == 'editorial' for _, _, variant in rows)


def test_magazine_picture_filter_preserves_automatic_full_frame_fallback(monkeypatch, tmp_path):
    from pathlib import Path
    from shutil import copytree
    from backend.services.studio import render
    from backend.services.studio.models import Draft
    from backend.services.studio.templates import registry

    monkeypatch.setattr(registry, 'user_templates_root', lambda: tmp_path)
    copytree(Path(__file__).resolve().parents[2] / 'templates-catalog' / 'magazine_issue', tmp_path / 'magazine_issue')
    _arm(monkeypatch, _drafts([('a', 4), ('b', 3), ('c', 2), ('d', 1)]), installed=False)
    rows = _derive('magazine_issue', ['tiktok'])
    draft = Draft.model_validate(rows[-1][1])
    assert draft.layout == 'blur'
    spec = registry.get('magazine_issue')
    full_filter, _ = render._html_picture_filter(draft, draft.scenes[0], 1080, 1920, spec, {}, 0)
    regular_filter, _ = render._html_picture_filter(
        draft.model_copy(update={'preserve_full_frame': False}), draft.scenes[0], 1080, 1920, spec, {}, 0,
    )
    assert 'gblur=' in full_filter and 'gblur=' not in regular_filter

    _arm(monkeypatch, _drafts([('burned', 1)]), burned=True)
    _, value, variant = _derive('magazine_issue', ['douyin'])[0]
    burned = Draft.model_validate(value)
    assert variant['framing'] == 'full_frame_captions'
    assert burned.preserve_full_frame and burned.layout == 'window'
    burned_filter, _ = render._html_picture_filter(burned, burned.scenes[0], 1080, 1920, spec, {}, 0)
    assert 'force_original_aspect_ratio=decrease' in burned_filter

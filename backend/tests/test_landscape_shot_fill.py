"""A horizontal template must see only layout evidence on the edit clock."""
from copy import deepcopy

import pytest

from backend.services.studio import packaging_html as html
from backend.services.studio.models import Scene


def capture(monkeypatch, tmp_path, scenes, size):
    seen = {}
    monkeypatch.setattr(html, 'load_project_transcript', lambda _: None)
    def cache(project, template, fill, **kwargs):
        seen.update(fill)
        return tmp_path / 'test.mkv'
    monkeypatch.setattr(html, 'overlay_cache_path', cache)
    monkeypatch.setattr(html, '_cached_overlay_fits', lambda *_: True)
    html.prepare_overlay('test', 'editorial_landscape', {}, 6,
                         features={'pkg_templates_v1': True}, word_timing=[],
                         scenes=scenes, canvas_size=size, capture=lambda *_: [])
    assert seen['canvas']['width'] == size[0]
    return seen


def sample():
    return {'shot_start': .5, 'shot_end': 4, 'person_count': 'solo',
            'subject_union': dict(left=.1, top=.2, right=.4, bottom=.6),
            'narrative_role': 'speaking', 'active_speaker': 'private',
            'protected_regions': [dict(x=.1, y=.8, w=.5, h=.1, text='private')]}


def test_landscape_cache_input(monkeypatch, tmp_path):
    scenes = [dict(start=23, end=25), Scene(id='b', start=55, end=59, shot_states=[sample()])]
    original = deepcopy(scenes)
    fill = capture(monkeypatch, tmp_path, scenes, (1920, 1080))
    state, = fill['shot_states']
    assert (state['shot_start'], state['shot_end']) == (2.5, 6)
    assert state['subject_union'] == sample()['subject_union']
    assert state['person_count'] == 'solo'
    assert state['protected_regions'][0]['y'] == .8
    assert 'private' not in str(state)
    assert scenes == original


@pytest.mark.parametrize('size', [(1080, 1920), (1080, 1080)])
def test_other_aspects_unchanged(monkeypatch, tmp_path, size):
    assert 'shot_states' not in capture(monkeypatch, tmp_path, [
        dict(start=0, end=5, shot_states=[sample()])], size)


def test_unsafe_geometry_is_not_reused(monkeypatch, tmp_path):
    scenes = [dict(start=0, end=2, framing_adjusted=True, shot_states=[sample()]),
              dict(start=8, end=11, shot_states=[dict(sample(), shot_start='?', shot_end=None),
                   dict(sample(), shot_start=1, subject_union={'left': -1})])]
    fill = capture(monkeypatch, tmp_path, scenes, (1920, 1080))
    row, = fill['shot_states']
    assert (row['shot_start'], row['shot_end']) == (3, 5)
    assert 'subject_union' not in row


def test_duo_and_uncertain_regions(monkeypatch, tmp_path):
    state = dict(sample(), person_count='duo', protected_regions=[{'x': .3}])
    result = capture(monkeypatch, tmp_path, [dict(start=5, end=10, shot_states=[state])], (1920, 1080))
    row, = result['shot_states']
    assert row['person_count'] == 'duo'
    assert row['protection_known'] is False


def test_overlapping_states_fall_back(monkeypatch, tmp_path):
    scene = dict(start=5, end=10, shot_states=[sample(), sample()])
    assert 'shot_states' not in capture(monkeypatch, tmp_path, [scene], (1920, 1080))

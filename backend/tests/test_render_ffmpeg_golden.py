"""pkg_templates_v1 off: encoder argv matches c5a72281 except temporary destination names.

Shot, concat, audio and outro argument lists were recorded from that commit.
``concat_script`` is the listing body, not the ffmpeg argv. It uses
``concat_quote`` and therefore has no surrounding quotes on a plain path.
"""
from pathlib import Path

import pytest

from backend.tests.render_ffmpeg_golden import CASES, canonical, capture, case_name, command_diff

FIXTURES = Path(__file__).parent / 'fixtures' / 'render_ffmpeg_c5a72281'


@pytest.mark.parametrize('aspect,outro', CASES, ids=[case_name(aspect, outro) for aspect, outro in CASES])
def test_flag_off_render_ffmpeg_matches_c5a72281(aspect, outro):
    document, result = capture(aspect, outro)
    size = (1080, 1920) if aspect == 'portrait' else (1920, 1080)
    assert (result['width'], result['height']) == size
    assert result['outro_applied'] is outro
    assert 'template_render' not in result
    if outro:
        # v1.8.6 Round 15b: concat.txt anchors the source video duration to prevent AAC-tail
        # CFR drift at the outro boundary. Assert the directive explicitly, then normalize it
        # before comparing against the historical c5a72281 golden fixture.
        assert '\nduration 1.000000\n' in document['outro_script']
        document = {
            **document,
            'outro_script': document['outro_script'].replace('\nduration 1.000000\n', '\n', 1),
        }
    actual = canonical(document)
    expected = (FIXTURES / f'{case_name(aspect, outro)}.json').read_bytes()
    assert actual == expected, command_diff(expected, actual)

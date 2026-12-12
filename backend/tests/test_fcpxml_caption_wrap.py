"""Basic Title uses point text. Overlong captions clip at both canvas edges in FCP."""
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from backend.services.studio import nle_export
from backend.services.studio.caption_layout import width
from backend.services.studio.models import Draft, Scene


@pytest.mark.parametrize('canvas', [(960, 540), (1920, 1080), (3840, 2160), (1080, 1920)])
def test_fcpxml_wraps_point_text_in_title_coordinates_only(tmp_path, canvas):
    draft = Draft(id='interview', title='Interview', subtitles=True, scenes=[Scene(id='a', start=1, end=10)])
    english = (
        'And the biggest advice I can give to soldiers is to have a goal and to think five, '
        'seven years out, where do you want to be?'
    )
    chinese = '认真想一想，再过五年、七年，你希望自己在哪里？你希望自己正在做什么呢？'
    cues = [(1, 6, english), (6, 9, chinese), (9, 10, '不变\nHello & hi!')]
    w, h = canvas
    ir = nle_export.build_nle_ir('p', draft, tmp_path / 'input.mp4', {'width': w, 'height': h}, cues)
    _, payload = nle_export.package_nle_archive(ir, 'fcpxml')
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        xml = ET.fromstring(archive.read('timeline.fcpxml'))
        srt = archive.read('subtitles.srt').decode()
    titles = xml.findall('.//asset-clip/title')
    assert len(titles) == len(cues)
    for title, (_, _, text) in zip(titles, cues):
        caption = title.findtext('text/text-style')
        assert text in srt
        if text.startswith('不变'):
            assert caption == text
            continue
        assert '\n' in caption
        assert caption.replace('\n', '') == text
        size = float(title.find('text-style-def/text-style').get('fontSize'))
        assert max(map(width, caption.splitlines())) * size <= 1080 * w / h * 0.9

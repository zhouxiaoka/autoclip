from pathlib import Path

import pytest

from backend.services.studio import render
from backend.services.studio.caption_text import without_ending_punctuation
from backend.services.studio.models import Draft
from backend.services.studio.nle_export import build_nle_ir


@pytest.mark.parametrize('text, expected', [
    ('你看，最后一句。？！ ', '你看，最后一句 '),
    ('她说：“先停，等一下。”', '她说：“先停，等一下”'),
    ('增幅10%', '增幅10%'),
    ('……', '……'),
])
def test_terminal_punctuation_only(text, expected):
    assert without_ending_punctuation(text) == expected


def _draft(*, packaged, strip=True):
    return Draft.model_validate({
        'id': 'caption-test', 'title': 'Clip', 'scenes': [{'id': 's1', 'start': 0, 'end': 2}],
        'original_audio': False, 'strip_caption_punctuation': strip,
        **({'packaging': {'version': 2, 'template': 'editorial', 'audience_language': 'zh',
                          'cues': [{'start': 0.25, 'end': 1.25, 'text': '还有，内容。', 'original': 'One, two.'}]}}
           if packaged else {}),
    })


@pytest.mark.parametrize('packaged', [True, False])
def test_render_applies_the_flag_to_a_copy_of_the_captions(monkeypatch, packaged):
    draft = _draft(packaged=packaged)
    monkeypatch.setattr(render, '_probe', lambda _video: {'width': 1920, 'height': 1080, 'duration': 3})
    monkeypatch.setattr(render, '_source_duration_for_render', lambda *_: 3)
    monkeypatch.setattr(render, 'resolve_cjk_font', lambda: None)
    monkeypatch.setattr(render, '_load_srt_entries', lambda _id: [{
        'start_time': '00:00:00,250', 'end_time': '00:00:01,250', 'text': '还有，内容。',
    }])
    monkeypatch.setattr(render, '_encode_draft', lambda *_args, **_kwargs: (_args[2], _args[10]))
    transformed, entries = render.render_draft('test-project', Path('source.mp4'), draft, 'job', lambda _n: None)
    if packaged:
        cue = transformed.packaging.cues[0]
        assert (cue.start, cue.end, cue.text, cue.original) == (0.25, 1.25, '还有，内容', 'One, two')
        assert draft.packaging.cues[0].text == '还有，内容。'
    else:
        assert entries == [{'start_time': '00:00:00,250', 'end_time': '00:00:01,250', 'text': '还有，内容'}]


@pytest.mark.parametrize('packaged', [True, False])
def test_editor_export_switch_controls_subtitle_text_without_retiming(packaged):
    draft = _draft(packaged=packaged)
    entries = [(0.25, 1.25, '还有，内容。')]
    on = build_nle_ir('p', draft, Path('source.mp4'), fallback_cues=entries).cues[0]
    off = build_nle_ir('p', draft.model_copy(update={'strip_caption_punctuation': False}),
                       Path('source.mp4'), fallback_cues=entries).cues[0]
    assert (on.clip_start, on.clip_end) == (off.clip_start, off.clip_end)
    assert (on.text, off.text) == ('还有，内容', '还有，内容。')


def test_render_translates_untouched_persian_target_cue_before_removing_punctuation(monkeypatch):
    from backend.services.studio.models import Packaging

    draft = _draft(packaged=False)
    draft.packaging = Packaging.model_validate({
        'template': 'podcast_en',
        'audience_language': 'fa',
        'source_language': 'en',
        'cues': [{'start': 0.25, 'end': 1.25, 'text': 'Welcome to our interview?', 'original': 'Welcome to our interview?'}],
    })
    monkeypatch.setattr(render, '_probe', lambda _video: {'width': 1920, 'height': 1080, 'duration': 3})
    monkeypatch.setattr(render, '_source_duration_for_render', lambda *_: 3)
    monkeypatch.setattr(render, 'resolve_cjk_font', lambda: None)
    monkeypatch.setattr(render, '_encode_draft', lambda *_args, **_kwargs: _args[2])

    def translate(language, hook, entries, warnings):
        assert language == 'fa'
        assert entries == [{'text': 'Welcome to our interview?'}]
        entries[0]['text'] = 'به مصاحبه ما خوش آمدید؟'

    monkeypatch.setattr(render, '_translate_hook_and_cues', translate)
    prepared = render.render_draft('test-project', Path('source.mp4'), draft, 'job', lambda _: None)

    assert prepared.packaging.cues[0].text == 'به مصاحبه ما خوش آمدید'
    assert draft.packaging.cues[0].text == 'Welcome to our interview?'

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
def test_render_passes_original_caption_text_to_the_paginator(monkeypatch, packaged):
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
        assert (cue.start, cue.end, cue.text, cue.original) == (0.25, 1.25, '还有，内容。', 'One, two.')
        assert draft.packaging.cues[0].text == '还有，内容。'
    else:
        assert entries == [{'start_time': '00:00:00,250', 'end_time': '00:00:01,250', 'text': '还有，内容。'}]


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

    from backend.services.studio.packaging_render import scene_ass
    assert prepared.packaging.cues[0].text == 'به مصاحبه ما خوش آمدید؟'
    ass = scene_ass(prepared.packaging, prepared.scenes, 0, strip_caption_punctuation=True)
    assert 'به مصاحبه ما خوش آمدید' in ass.replace('\\N', ' ') and '؟' not in ass
    assert draft.packaging.cues[0].text == 'Welcome to our interview?'


@pytest.mark.parametrize('separate_mark', [False, True])
def test_overlay_strips_only_terminal_asr_punctuation_and_preserves_word_times(separate_mark):
    from backend.services.studio.overlay_fill import build_fill

    draft = _draft(packaged=True)
    draft.packaging.cues[0].original = 'Can, you escape?'
    tokens = ['Can,', 'you', 'escape', '?'] if separate_mark else ['Can,', 'you', 'escape?']
    timing = [{'words': [{'text': word, 'start': 0.3 + i * 0.2, 'end': 0.49 + i * 0.2}
                         for i, word in enumerate(tokens)]}]
    off = build_fill(draft.packaging, 2, template='editorial', word_timing=timing)
    on = build_fill(draft.packaging, 2, template='editorial', word_timing=timing, strip_caption_punctuation=True)
    before, after = off['moments'][0]['en'], on['moments'][0]['en']
    assert [row['w'] for row in before] == tokens
    assert [row['w'] for row in after] == ['Can,', 'you', 'escape']
    assert [(row['t0'], row['t1']) for row in after] == [(row['t0'], row['t1']) for row in before[:3]]
    assert timing[0]['words'][-1]['text'] == tokens[-1]


def test_sparse_caption_edits_keep_original_cues_at_render_and_nle_export(monkeypatch):
    from backend.services.studio.models import Packaging

    draft = _draft(packaged=False, strip=False).model_copy(update={
        'packaging': Packaging.model_validate({
            'template': 'podcast_en', 'audience_language': 'en', 'source_language': 'en',
            'source_cue_line_limit': 18,
            'cues': [{'start': 0.25, 'end': 0.75, 'text': 'Edited first', 'original': 'First'}],
        }),
    })
    entries = [
        {'start_time': '00:00:00,250', 'end_time': '00:00:00,750', 'text': 'First'},
        {'start_time': '00:00:01,000', 'end_time': '00:00:01,750', 'text': 'Second'},
    ]
    monkeypatch.setattr(render, '_probe', lambda _: {'width': 1920, 'height': 1080, 'duration': 3})
    monkeypatch.setattr(render, '_source_duration_for_render', lambda *_: 3)
    monkeypatch.setattr(render, 'resolve_cjk_font', lambda: None)
    monkeypatch.setattr(render, '_load_srt_entries', lambda _: entries)
    monkeypatch.setattr(render, '_encode_draft', lambda *args, **_: args[2])
    prepared = render.render_draft('p1', Path('source.mp4'), draft, 'job', lambda _: None)
    assert [(c.start, c.end, c.text) for c in prepared.packaging.cues] == [
        (0.25, 0.75, 'Edited first'), (1, 1.75, 'Second'),
    ]
    ir = build_nle_ir('p1', draft, Path('source.mp4'), fallback_cues=[(0.25, 0.75, 'First'), (1, 1.75, 'Second')])
    assert [c.text for c in ir.cues] == ['Edited first', 'Second']
    assert len(draft.packaging.cues) == 1


def test_simultaneous_caption_edits_use_stable_source_page_ids():
    from backend.services.studio.caption_layout import source_captions_with_edits

    rows = [(0, 2, 'Earlier line'), (5, 6, 'Speaker one'), (5, 6, 'Speaker two')]
    source = source_captions_with_edits(rows, 18, [])
    assert [cue.text for cue in source] == ['Earlier line', 'Speaker one', 'Speaker two']
    assert len({cue.source_page_id for cue in source}) == 3
    edit = source[-1].model_copy(update={'text': 'Second speaker edited'})
    reopened = source_captions_with_edits(rows[1:], 18, [edit])
    assert [cue.text for cue in reopened] == ['Speaker one', 'Second speaker edited']
    old_edit = edit.model_copy(update={'source_page_id': None})
    upgraded = source_captions_with_edits(rows[1:], 18, [old_edit])
    assert [cue.text for cue in upgraded] == ['Speaker one', 'Second speaker edited']


def test_matching_chinese_original_is_not_burned_in_twice():
    from backend.services.studio.models import Packaging, Scene
    from backend.services.studio.packaging_render import scene_ass

    package = Packaging(template='interview_zh', audience_language='zh', source_language='zh', cues=[
        {'start': 0, 'end': 2, 'text': '主持人：原片字幕。', 'original': '主持人：原片字幕。', 'speaker': '主持人'},
        {'start': 2, 'end': 4, 'text': '第二句。', 'original': 'A genuinely different original.'},
    ])
    events = [line for line in scene_ass(package, [Scene(id='s', start=0, end=4)], 0).splitlines()
              if line.startswith('Dialogue:')]
    assert sum('原片字幕' in event for event in events) == 1
    assert any(',Original,' in event and 'genuinely different' in event for event in events)


def test_original_srt_pagination_preserves_timecodes_when_stripping_punctuation():
    from backend.services.publish_export import slice_srt, subtitle_line_limit

    entries = [{'start_time': '00:00:00,000', 'end_time': '00:00:30,000', 'text': '甲' * 44 + '。'}]
    limit = subtitle_line_limit(1080, 1920, 'clean')
    off = slice_srt(entries, 0, 30, limit)
    on = slice_srt(entries, 0, 30, limit, strip_caption_punctuation=True)
    assert '00:00:20,000' in off
    assert off.replace('。', '') == on


def test_simultaneous_source_captions_share_one_burn_in_position():
    from backend.services.studio.models import Packaging

    draft = _draft(packaged=False).model_copy(update={
        'packaging': Packaging(template='interview_zh', audience_language='zh', source_language='zh',
                               source_cue_line_limit=12, cues=[
            {'start': 0, 'end': 1, 'text': '第一个说话人', 'original': '第一个说话人', 'source_page_id': 'first'},
            {'start': 0, 'end': 1, 'text': '第二个说话人', 'original': '第二个说话人', 'source_page_id': 'second'},
        ]),
    })
    burned = render._stack_simultaneous_source_captions(draft)
    assert [cue.text for cue in burned.packaging.cues] == ['第一个说话人\n第二个说话人']
    assert len(draft.packaging.cues) == 2

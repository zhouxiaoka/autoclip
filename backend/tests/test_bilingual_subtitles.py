"""Comprehensive unit tests for v1.7.3 Bilingual Subtitles (D#855).

Covers:
1. Zero extra LLM cost: `source_text` preservation during 1:1 cue translation.
2. D#855 bilingual `.srt` import parsing without garbling (EN+ZH, ZH+EN, JA+ZH, AR+EN, wrapped 3-line, monolingual 2-line safety).
3. Crisp 2-line stacked ASS rendering across templates/styles + RTL/font hints from `languages.py`.
4. HTML template overlay fill (`build_fill`) in `single` vs `bilingual` mode.
5. SRT (`slice_srt`) & NLE (`build_nle_ir` / `render_clip_srt`) 2-line bilingual export.
6. Backward-compatible `'single'` default on `Draft`, `ImportOptions`, `Preferences`, `ConfirmPlan`.
"""
from __future__ import annotations

import re

import pytest

from backend.services.publish_export import slice_srt
from backend.services.studio import nle_export, overlay_fill, packaging, packaging_render, render
from backend.services.studio.bilingual_srt import has_bilingual_entries, split_bilingual_srt_lines
from backend.services.studio.models import (
    ConfirmPlan,
    Draft,
    ImportOptions,
    Packaging,
    PackagingCue,
    Preferences,
    Scene,
)
from backend.utils.text_processor import TextProcessor


def test_models_default_to_single_subtitle_mode_and_accept_bilingual():
    scene = Scene(id='s1', start=0.0, end=5.0)
    draft = Draft(id='d1', title='Test', scenes=[scene])
    assert draft.subtitle_mode == 'single'

    bilingual_draft = Draft(id='d2', title='Test', scenes=[scene], subtitle_mode='bilingual')
    assert bilingual_draft.subtitle_mode == 'bilingual'
    assert bilingual_draft.model_dump()['subtitle_mode'] == 'bilingual'

    opts = ImportOptions()
    assert opts.subtitle_mode == 'single'
    assert ImportOptions(subtitle_mode='bilingual').subtitle_mode == 'bilingual'

    prefs = Preferences()
    assert prefs.subtitle_mode == 'single'
    assert Preferences(subtitle_mode='bilingual').subtitle_mode == 'bilingual'

    plan = ConfirmPlan(plan_id='p1', goals=['content'])
    assert plan.subtitle_mode is None
    assert ConfirmPlan(plan_id='p1', goals=['content'], subtitle_mode='bilingual').subtitle_mode == 'bilingual'

    cue = PackagingCue(start=0.0, end=2.0, text='你好世界', source_text='Hello world')
    assert cue.source_text == 'Hello world'
    assert cue.model_dump()['source_text'] == 'Hello world'

    plain_cue = PackagingCue(start=0.0, end=2.0, text='你好世界')
    assert plain_cue.source_text is None
    assert 'source_text' not in plain_cue.model_dump()


def test_zero_extra_llm_cost_preserves_source_text_in_packaging_cue_translation(monkeypatch):
    calls: list[dict] = []

    def fake_text_json(prompt, payload):
        calls.append(payload)
        return {
            'title': '',
            'cues': [
                {'n': 1, 'text': '欢迎来到节目现场。'},
                {'n': 2, 'text': '今天我们聊聊人工智能。'},
            ],
        }

    monkeypatch.setattr(render, 'text_json', fake_text_json)

    draft = Draft(
        id='d-tr',
        title='Interview',
        scenes=[Scene(id='s1', start=0.0, end=6.0)],
        language='zh',
        subtitle_mode='bilingual',
        packaging=Packaging(
            template='interview_zh',
            audience_language='zh',
            source_language='en',
            cues=[
                PackagingCue(start=0.0, end=3.0, text='Welcome to the show.', original='Welcome to the show.'),
                PackagingCue(start=3.0, end=6.0, text='Today we talk about AI.', original='Today we talk about AI.'),
            ],
        ),
    )
    warnings: list[str] = []
    updated = render._translate_unedited_packaging_cues(draft, warnings)

    # Exactly 1 LLM call for 1:1 translation, ZERO extra LLM calls for bilingual source_text.
    assert len(calls) == 1
    assert updated.packaging is not None
    cues = updated.packaging.cues
    assert [c.text for c in cues] == ['欢迎来到节目现场。', '今天我们聊聊人工智能。']
    assert [c.source_text for c in cues] == ['Welcome to the show.', 'Today we talk about AI.']
    assert [c.original for c in cues] == ['Welcome to the show.', 'Today we talk about AI.']


def test_zero_extra_llm_cost_preserves_source_text_in_plain_entry_translation(monkeypatch):
    calls = 0

    def fake_text_json(prompt, payload):
        nonlocal calls
        calls += 1
        return {'title': '中文标题', 'cues': [{'n': 1, 'text': '你好世界'}]}

    monkeypatch.setattr(render, 'text_json', fake_text_json)

    entries = [{'start_time': '00:00:00,000', 'end_time': '00:00:02,000', 'text': 'Hello world'}]
    warnings: list[str] = []
    hook = render._translate_hook_and_cues('zh', 'English Title', entries, warnings)

    assert calls == 1
    assert hook == '中文标题'
    assert entries[0]['text'] == '你好世界'
    assert entries[0]['source_text'] == 'Hello world'


def test_d855_bilingual_srt_parsing_splits_distinct_language_lines_without_garbling(tmp_path):
    srt_path = tmp_path / 'bilingual.srt'
    srt_path.write_text(
        '1\n'
        '00:00:00,000 --> 00:00:03,000\n'
        'Hello everyone, welcome back.\n'
        '大家好，欢迎回来。\n'
        '\n'
        '2\n'
        '00:00:03,000 --> 00:00:06,000\n'
        'We shipped bilingual captions\n'
        'without garbling a single line.\n'
        '我们上线了不乱码的双语字幕。\n'
        '\n'
        '3\n'
        '00:00:06,000 --> 00:00:09,000\n'
        'こんにちは世界\n'
        'Hello world\n',
        encoding='utf-8',
    )

    entries = TextProcessor.parse_srt(srt_path)
    assert len(entries) == 3
    assert has_bilingual_entries(entries) is True

    assert entries[0]['text'] == 'Hello everyone, welcome back.'
    assert entries[0]['source_text'] == '大家好，欢迎回来。'

    assert entries[1]['text'] == 'We shipped bilingual captions without garbling a single line.'
    assert entries[1]['source_text'] == '我们上线了不乱码的双语字幕。'

    assert entries[2]['text'] == 'こんにちは世界'
    assert entries[2]['source_text'] == 'Hello world'

    # draft_lines preserves source_text cleanly without mashing both languages into text
    lines = packaging.draft_lines(entries, [{'start': 0.0, 'end': 9.0}])
    assert [line['text'] for line in lines] == [
        'Hello everyone, welcome back.',
        'We shipped bilingual captions without garbling a single line.',
        'こんにちは世界',
    ]
    assert [line['source_text'] for line in lines] == [
        '大家好，欢迎回来。',
        '我们上线了不乱码的双语字幕。',
        'Hello world',
    ]


def test_monolingual_wrapped_srt_is_not_misclassified_as_bilingual(tmp_path):
    srt_path = tmp_path / 'mono.srt'
    srt_path.write_text(
        '1\n'
        '00:00:00,000 --> 00:00:03,000\n'
        'This is a long English sentence\n'
        'wrapped across two lines.\n',
        encoding='utf-8',
    )
    entries = TextProcessor.parse_srt(srt_path)
    assert len(entries) == 1
    assert 'source_text' not in entries[0]
    assert has_bilingual_entries(entries) is False

    # Japanese kanji-only line + kana continuation line stays monolingual Japanese (never split!)
    ja_primary, ja_secondary = split_bilingual_srt_lines('世界平和\nを願っています')
    assert ja_primary == '世界平和\nを願っています'
    assert ja_secondary is None

    # Arabic + English IS bilingual
    primary, secondary = split_bilingual_srt_lines('مرحبا بكم جميعا\nWelcome everyone')
    assert primary == 'مرحبا بكم جميعا'
    assert secondary == 'Welcome everyone'


def test_ass_bilingual_rendering_stacks_primary_and_secondary_across_templates_and_rtl():
    scenes = [Scene(id='s1', start=0.0, end=4.0)]

    # 1. interview_zh bilingual vs single
    zh_pkg = Packaging(
        template='interview_zh',
        audience_language='zh',
        source_language='en',
        cues=[PackagingCue(start=0.5, end=3.5, text='我们上线了双语字幕。', source_text='We shipped bilingual captions.')],
    )
    bilingual_ass = packaging_render.scene_ass(zh_pkg, scenes, 0, subtitle_mode='bilingual')
    assert 'Style: Secondary,' in bilingual_ass
    assert ',Caption,,0,0,0,,' in bilingual_ass
    assert ',Secondary,,0,0,0,,' in bilingual_ass
    assert 'We shipped bilingual captions.' in bilingual_ass
    # Secondary font size is ~75% of primary (62 * 0.75 = 46)
    assert '\\fs46' in bilingual_ass

    single_ass = packaging_render.scene_ass(zh_pkg, scenes, 0, subtitle_mode='single')
    assert ',Caption,,0,0,0,,' in single_ass
    assert ',Secondary,,0,0,0,,' not in single_ass
    assert ',Original,,0,0,0,,' not in single_ass
    assert 'We shipped bilingual captions.' not in single_ass

    # 2. podcast_en bilingual (pop style)
    en_pkg = Packaging(
        template='podcast_en',
        audience_language='en',
        source_language='zh',
        style='pop',
        cues=[PackagingCue(start=0.5, end=3.5, text='Ship fast and iterate', source_text='快速发布并持续迭代')],
    )
    pod_bilingual = packaging_render.scene_ass(en_pkg, scenes, 0, subtitle_mode='bilingual')
    assert ',Words,,0,0,0,,' in pod_bilingual
    assert ',Secondary,,0,0,0,,' in pod_bilingual
    assert '快速发布并持续迭代' in pod_bilingual

    pod_single = packaging_render.scene_ass(en_pkg, scenes, 0, subtitle_mode='single')
    assert ',Secondary,,0,0,0,,' not in pod_single
    assert '快速发布并持续迭代' not in pod_single

    # 3. RTL language hints from languages.py (Arabic)
    ar_pkg = Packaging(
        template='podcast_en',
        audience_language='ar',
        source_language='en',
        style='boxed',
        cues=[PackagingCue(start=0.5, end=3.5, text='مرحبا بالعالم', source_text='Hello world')],
    )
    ar_ass = packaging_render.scene_ass(ar_pkg, scenes, 0, subtitle_mode='bilingual')
    assert 'Noto Sans Arabic' in ar_ass
    assert '\u200fمرحبا بالعالم' in ar_ass
    assert 'Hello world' in ar_ass


def test_html_overlay_fill_honors_bilingual_and_single_modes():
    pkg = Packaging(
        version=2,
        template='editorial',
        audience_language='zh',
        source_language='en',
        cues=[
            PackagingCue(
                start=0.0,
                end=3.0,
                text='这是一个双语字幕测试。',
                source_text='This is a bilingual subtitle test.',
            ),
        ],
    )
    scenes = [Scene(id='s1', start=0.0, end=3.0)]

    bi_fill = overlay_fill.build_fill(pkg, 3.0, scenes=scenes, template='editorial', subtitle_mode='bilingual')
    assert bi_fill['subtitle_mode'] == 'bilingual'
    assert bi_fill['words']
    assert all(w['original'] == 'This is a bilingual subtitle test.' for w in bi_fill['words'])
    assert any(m['en'] for m in bi_fill['moments'])

    single_fill = overlay_fill.build_fill(pkg, 3.0, scenes=scenes, template='editorial', subtitle_mode='single')
    assert single_fill['subtitle_mode'] == 'single'
    assert all(w['original'] == '' for w in single_fill['words'])
    assert all(m['en'] == [] for m in single_fill['moments'])


def test_srt_and_nle_export_emit_two_line_bilingual_blocks(tmp_path):
    entries = [
        {
            'start_time': '00:00:00,000',
            'end_time': '00:00:03,000',
            'text': '大家好，欢迎回来。',
            'source_text': 'Hello everyone, welcome back.',
        },
    ]
    srt_bi = slice_srt(entries, 0.0, 3.0, subtitle_mode='bilingual')
    assert '大家好，欢迎回来。\nHello everyone, welcome back.' in srt_bi

    srt_single = slice_srt(entries, 0.0, 3.0, subtitle_mode='single')
    assert '大家好，欢迎回来。' in srt_single
    assert 'Hello everyone, welcome back.' not in srt_single

    # NLE export (render_clip_srt)
    video = tmp_path / 'input.mp4'
    video.write_bytes(b'')
    scenes = [Scene(id='s1', start=0.0, end=3.0)]
    pkg = Packaging(
        template='interview_zh',
        audience_language='zh',
        source_language='en',
        cues=[PackagingCue(start=0.0, end=3.0, text='大家好，欢迎回来。', source_text='Hello everyone, welcome back.')],
    )
    probe_info = {'width': 1080, 'height': 1920, 'duration': 3.0, 'fps': 30.0}

    draft_bi = Draft(id='d-bi', title='Bilingual', scenes=scenes, subtitle_mode='bilingual', packaging=pkg)
    ir_bi = nle_export.build_nle_ir('p1', draft_bi, video, probe_info)
    nle_srt_bi = nle_export.render_clip_srt(ir_bi)
    assert re.search(r'大家好，欢迎回来。\nHello everyone, welcome back\.', nle_srt_bi)

    draft_single = Draft(id='d-s', title='Single', scenes=scenes, subtitle_mode='single', packaging=pkg)
    ir_single = nle_export.build_nle_ir('p1', draft_single, video, probe_info)
    nle_srt_single = nle_export.render_clip_srt(ir_single)
    assert '大家好，欢迎回来。' in nle_srt_single
    assert 'Hello everyone, welcome back.' not in nle_srt_single


def test_non_zh_en_bilingual_pairs_russian_and_spanish_end_to_end(tmp_path, monkeypatch):
    """Bilingual subtitles are language-agnostic (target primary + source secondary), never hardcoded to ZH+EN."""
    # 1. EN+RU and EN+ES bilingual SRT parsing without garbling
    srt_path = tmp_path / 'multilang.srt'
    srt_path.write_text(
        '1\n'
        '00:00:00,000 --> 00:00:03,000\n'
        'Привет всем, добро пожаловать!\n'
        'Hello everyone, welcome back!\n'
        '\n'
        '2\n'
        '00:00:03,000 --> 00:00:06,000\n'
        '¡Hola a todos, bienvenidos hoy!\n'
        'Hello everyone, welcome back today!\n',
        encoding='utf-8',
    )
    entries = TextProcessor.parse_srt(srt_path)
    assert has_bilingual_entries(entries) is True
    assert entries[0]['text'] == 'Привет всем, добро пожаловать!'
    assert entries[0]['source_text'] == 'Hello everyone, welcome back!'
    assert entries[1]['text'] == '¡Hola a todos, bienvenidos hoy!'
    assert entries[1]['source_text'] == 'Hello everyone, welcome back today!'

    # 2. English source -> Russian target (ru) 1:1 translation preserves English source_text with 0 extra LLM calls
    calls = 0

    def fake_text_json(_prompt, _payload):
        nonlocal calls
        calls += 1
        return {'title': '', 'cues': [{'n': 1, 'text': 'Добро пожаловать в наше шоу.'}]}

    monkeypatch.setattr(render, 'text_json', fake_text_json)
    ru_draft = Draft(
        id='d-ru',
        title='Russian Bilingual',
        scenes=[Scene(id='s1', start=0.0, end=4.0)],
        language='ru',
        subtitle_mode='bilingual',
        packaging=Packaging(
            template='podcast_en',
            audience_language='ru',
            source_language='en',
            style='boxed',
            cues=[PackagingCue(start=0.0, end=4.0, text='Welcome to our show.', original='Welcome to our show.')],
        ),
    )
    updated = render._translate_unedited_packaging_cues(ru_draft, [])
    assert calls == 1
    assert updated.packaging is not None
    assert updated.packaging.cues[0].text == 'Добро пожаловать в наше шоу.'
    assert updated.packaging.cues[0].source_text == 'Welcome to our show.'

    # 3. ASS + HTML + SRT rendering for EN -> RU bilingual
    ru_ass = packaging_render.scene_ass(updated.packaging, updated.scenes, 0, subtitle_mode='bilingual')
    assert 'Добро пожаловать в наше шоу.' in ru_ass
    assert ',Secondary,,0,0,0,,' in ru_ass
    assert 'Welcome to our show.' in ru_ass

    ru_fill = overlay_fill.build_fill(updated.packaging, 4.0, scenes=updated.scenes, template='editorial', subtitle_mode='bilingual')
    assert ru_fill['subtitle_mode'] == 'bilingual'
    assert ru_fill['audience_language'] == 'ru'
    assert any(w['original'] == 'Welcome to our show.' for w in ru_fill['words'])

    video = tmp_path / 'ru.mp4'
    video.write_bytes(b'')
    ir_ru = nle_export.build_nle_ir('p1', updated, video, {'width': 1080, 'height': 1920, 'duration': 4.0, 'fps': 30.0})
    assert 'Добро пожаловать в наше шоу.\nWelcome to our show.' in nle_export.render_clip_srt(ir_ru)



def _write_srt(path, cues, newline='\n', encoding='utf-8'):
    blocks = [
        f'{index}\n00:00:{index * 2:02d},000 --> 00:00:{index * 2 + 2:02d},000\n{text}\n'
        for index, text in enumerate(cues)
    ]
    path.write_bytes('\n'.join(blocks).replace('\n', newline).encode(encoding))
    return path


def _burned_text(entries):
    """What the default ``single`` mode puts on screen, one string per cue."""
    return [block.split('\n', 2)[2] for block in slice_srt(entries, 0.0, 60.0).strip().split('\n\n')]


_SINGLE_LANGUAGE_CUES = {
    'english': [
        'We tried this recipe last week.', 'I think this is the\nbest way to do it.', 'Heat the pan first.',
        'Then add a little oil\nand wait for a minute.', 'Now the onions.', 'Serve it warm.',
    ],
    'english_one_cue': ['I think this is the\nbest way to do it.'],
    'english_two_speakers': ['- Are you with me?\n- I do.', '- Is that a car?\n- No, a bus.'],
    'french': ['Je crois que nous avons\nun ami de Paris.', "C'est pour vous\net il a dit non.", 'Merci beaucoup.'],
    'spanish': ['No sé qué hacer con el\nvecino que canta una canción.', 'Los niños van\na jugar o a comer.'],
    'german': ['Ich glaube, dass es nicht\num das alte Haus geht.', 'Wir sind heute\nan die See gefahren.'],
    'portuguese': ['Você não sabe quem é\no avô português.', 'Hoje vamos com eles\npor todos os lados.'],
    'italic_tags': ['<i>That is what you said\nso do I.</i>', '<i>We have to go to the</i>\n<i>old house to do it.</i>'],
    'number_line': ['We opened this shop in\n1998.', 'This is the\n- 3, 2, 1 -'],
    'three_lines': ['This is the\nbest way to do it\nif you ask me.', 'That is what\nI do.'],
    'korean_product_name': [
        '안녕하세요.', '오늘 살펴볼 도구는\nGitHub Actions', '설정 파일을 먼저 만들고\n저장소에 올립니다.',
        '그다음 실행 결과를\n화면에서 확인합니다.', '감사합니다.',
    ],
    'chinese_product_name': [
        '大家好。', '今天要介绍的是\nGitHub Actions', '先写好配置文件\n再提交到仓库', '然后在页面上\n查看运行结果', '谢谢观看。',
    ],
    'japanese_product_name': [
        'こんにちは。', '今日紹介するのは\nGitHub Actions', 'まず設定ファイルを書いて\n保存します', '次に画面で\n結果を確認します', 'ありがとう。',
    ],
}


@pytest.mark.parametrize('name', _SINGLE_LANGUAGE_CUES)
@pytest.mark.parametrize(('newline', 'encoding'), [('\n', 'utf-8'), ('\r\n', 'utf-8-sig')])
def test_wrapped_cues_of_a_single_language_srt_keep_every_line(tmp_path, name, newline, encoding):
    cues = _SINGLE_LANGUAGE_CUES[name]

    entries = TextProcessor.parse_srt(_write_srt(tmp_path / 'mono.srt', cues, newline, encoding))

    assert [entry['text'] for entry in entries] == cues
    assert not any('source_text' in entry for entry in entries)
    assert has_bilingual_entries(entries) is False
    assert _burned_text(entries) == [cue.replace('\n', ' ') for cue in cues]


@pytest.mark.parametrize('pairs', [
    [('Where is the station?', '车站在哪里？'), ('It is behind the park.', '就在公园后面。'), ('Thanks.', '谢谢。')],
    [('역은 어디에 있나요?', 'Where is the station?'), ('공원 뒤에 있어요.', 'It is behind the park.')],
    [('駅はどこですか。', 'Where is the station?'), ('公園の後ろです。', 'It is behind the park.')],
    [('This is the house that we bought.', 'Esta es la casa que nosotros compramos ayer, ¿no?'),
     ('But you have not seen the garden.', 'Pero no has visto el jardín con los árboles.')],
    [('This is the house that we bought.', "C'est la maison que nous avons achetée pour les enfants."),
     ('But you have not seen the garden.', 'Mais vous avez vu le jardin avec une amie.')],
    [('Das ist nicht der Garten.', 'This is not the garden.'), ('Wir sind heute mit dir hier.', 'We are with you today.')],
], ids=['en-zh', 'ko-en', 'ja-en', 'en-es', 'en-fr', 'de-en'])
def test_two_language_srt_still_splits_around_single_line_cues(tmp_path, pairs):
    cues = ['♪', *('\n'.join(pair) for pair in pairs), '[Applause]']

    entries = TextProcessor.parse_srt(_write_srt(tmp_path / 'pair.srt', cues))

    assert [(entry['text'], entry.get('source_text')) for entry in entries] == [('♪', None), *pairs, ('[Applause]', None)]
    assert has_bilingual_entries(entries) is True


def test_wrapped_latin_cue_inside_a_two_script_srt_keeps_both_lines(tmp_path):
    cues = ['Where is the station?\n车站在哪里？', 'That is the\nway to do it.', 'It is behind the park.\n就在公园后面。']

    entries = TextProcessor.parse_srt(_write_srt(tmp_path / 'mixed.srt', cues))

    assert [entry.get('source_text') for entry in entries] == ['车站在哪里？', None, '就在公园后面。']
    assert entries[1]['text'] == 'That is the\nway to do it.'


def test_latin_share_counts_two_line_cues_even_when_the_cue_rule_misses_them(tmp_path):
    # Three-line English cues cannot be split, so they must not vote for a second language.
    english = ['We are visiting the town of\nPeña, España.', *['We are here\nwith our friends\ntoday.'] * 3, *['Hello.'] * 12]
    entries = TextProcessor.parse_srt(_write_srt(tmp_path / 'name.srt', english))
    assert [entry['text'] for entry in entries] == english
    assert not any('source_text' in entry for entry in entries)

    # The cue rule recognizes one of these five pairs. The other short lines still count as two languages.
    pairs = ['This is the house that we bought.\nEsta es la casa que compramos, ¿no?',
             'Yes.\nSí.', 'Maybe.\nQuizás.', 'Look!\n¡Mira!', 'Run!\n¡Corre!']
    entries = TextProcessor.parse_srt(_write_srt(tmp_path / 'pairs.srt', pairs))
    assert entries[0]['source_text'] == 'Esta es la casa que compramos, ¿no?'


def test_short_latin_bilingual_cues_split_into_primary_and_secondary(tmp_path):
    from backend.services.studio.bilingual_srt import split_bilingual_srt_cues

    pairs = [
        'This is the house that we bought.\nEsta es la casa que compramos, ¿no?',
        'Yes.\nSí.',
        'Maybe.\nQuizás.',
        'Look!\n¡Mira!',
        'Run!\n¡Corre!',
        'OK.\nOK.',
        'I think we should go\nhome before dark.',
        '- Where is John?\n- He left.',
        'Where is John?\n- He left.',
        'Where is John?\n<i>- He left.</i>',
        'Remember:\npassport, tickets, wallet.',
        'Note;\nkeep it safe.',
        'We are here today.\nWe have our friends.',
    ]
    expected = [
        ('This is the house that we bought.', 'Esta es la casa que compramos, ¿no?'),
        ('Yes.', 'Sí.'),
        ('Maybe.', 'Quizás.'),
        ('Look!', '¡Mira!'),
        ('Run!', '¡Corre!'),
        ('OK.\nOK.', None),
        ('I think we should go\nhome before dark.', None),
        ('- Where is John?\n- He left.', None),
        ('Where is John?\n- He left.', None),
        ('Where is John?\n<i>- He left.</i>', None),
        ('Remember:\npassport, tickets, wallet.', None),
        ('Note;\nkeep it safe.', None),
        ('We are here today.\nWe have our friends.', None),
    ]
    assert split_bilingual_srt_cues(pairs) == expected

    entries = TextProcessor.parse_srt(_write_srt(tmp_path / 'short_latin_pairs.srt', pairs))
    assert [(entry['text'], entry.get('source_text')) for entry in entries] == expected
    assert all('source_text' not in entry for entry in entries[5:])

    # Unpunctuated short pairs still count toward file-level evidence so established splits survive.
    unpunctuated = [
        'This is the house that we bought.\nEsta es la casa que compramos, ¿no?',
        'Yes\nSí',
        'Maybe\nQuizás',
    ]
    unpunct_entries = TextProcessor.parse_srt(_write_srt(tmp_path / 'unpunct_latin_pairs.srt', unpunctuated))
    assert unpunct_entries[0]['text'] == 'This is the house that we bought.'
    assert unpunct_entries[0]['source_text'] == 'Esta es la casa que compramos, ¿no?'
    assert has_bilingual_entries(unpunct_entries) is True


def test_latin_brand_in_bilingual_cue_respects_file_order():
    from backend.services.studio.bilingual_srt import split_bilingual_srt_cues

    pairs = [
        ('Today we review the new application.', '今天我们介绍新软件'),
        ('This is the latest version.', '这是最新版本'),
        ('Welcome to the new project.', '欢迎来到 Project Blueberry'),
    ]
    for rows in (pairs, [(b, a) for a, b in pairs]):
        cues = ['\n'.join(row) for row in rows]
        assert split_bilingual_srt_cues(cues) == rows
        assert split_bilingual_srt_cues(cues[-1:]) == [(cues[-1], None)]
        wrapped = 'This is a single sentence\nwith two long lines.'
        assert split_bilingual_srt_cues(cues + [wrapped])[-1] == (wrapped, None)


def test_cjk_only_inside_font_tag_does_not_split_wrapped_english_cue():
    from backend.services.studio.bilingual_srt import split_bilingual_srt_cues

    cues = [
        '今天我们介绍新软件\nToday we review the new application.',
        '这是最新版本\nThis is the latest version.',
        '<font face="微软雅黑">This is the first half</font>\nand this is the second half.',
    ]
    result = split_bilingual_srt_cues(cues)
    assert result[0] == ('今天我们介绍新软件', 'Today we review the new application.')
    assert result[1] == ('这是最新版本', 'This is the latest version.')
    assert result[2] == (cues[2], None)

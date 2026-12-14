"""Golden layout contract: a caption screen never exceeds two lines (vertical outputs)."""
import unicodedata

import pytest

from backend.services.studio import caption_layout as cl

LONG_ZH = '这些年把同样的能量，带给了无数创始人，而且这种手把手的方式一直延续到今天，影响了整整一代人'
LONG_EN = 'and brought exactly the same energy to a great many YC founders over the years, and that hands-on style shaped a whole generation'
JAPANESE = {
    'hiragana': 'これはとてもおもしろいはなしなのでさいごまでゆっくりきいてくださいとせんせいがいいました',
    'katakana': 'コンピュータープログラミングトレーニングセンターインフォメーションデスクサービス',
    'mixed': '今日は新しい動画編集ソフトの使い方について、最初から最後までゆっくり説明していきたいと思います。',
}


def cells(line):
    """Full-width cells by Unicode East Asian Width, so the check does not lean on the module's own table."""
    return sum(1 if unicodedata.east_asian_width(ch) in 'WF' else 0.55 for ch in line)


@pytest.mark.parametrize('text, limit', [(LONG_ZH, 15), (LONG_EN, 16), ('Paul 以前常说', 15), ('短句', 15)])
def test_every_screen_has_at_most_two_lines_within_the_width(text, limit):
    screens = cl.split_screens(text, limit)
    assert screens and ''.join(s.replace('\\N', '').replace(' ', '') for s in screens) == text.replace(' ', '')
    for screen in screens:
        assert cl.line_count(screen) <= 2
        assert all(cl.width(line) <= limit + 1e-6 for line in screen.split('\\N'))


def test_line_breaks_prefer_punctuation_and_natural_joints():
    lines = cl.lines_for(LONG_ZH, 15)
    assert lines[0].endswith('，') and lines[1].endswith('，')
    assert '延\\N续' not in '\\N'.join(lines) and not any(line.endswith('延') for line in lines)


def test_a_long_original_under_a_short_caption_never_exceeds_two_lines():
    original = ('about my preferences and tastes and the different trade-offs we have and just over the course of '
                'many months building up this understanding of what works for our audience and what does not')
    screens = cl.timed_screens('的工作部分在于持续学习观众的偏好、我的个人审美与取舍，', 0, 6, 15, original, 25.5)
    assert len(screens) >= 2
    for _, _, text, orig in screens:
        assert cl.line_count(text) <= 2 and cl.line_count(orig) <= 2
        assert all(cl.width(line) <= 25.5 + 1e-6 for line in orig.split('\\N'))


def test_html_pages_keep_every_character_inside_two_lines():
    """Editorial/street pages reuse the same joints, and the screens join back to the cue."""
    en = 'and brought exactly the same energy to a great many founders over the years'
    for text, limit in ((LONG_ZH, 15), (en, 16), ('Paul 以前常说，这会周期性发生。', 15)):
        screens = cl.page_screens(text, limit)
        assert ''.join(screen.replace('\n', '') for screen in screens) == text
        assert all(cl.line_count(screen.replace('\n', '\\N')) <= 2 for screen in screens)
        for screen in screens:
            assert all(cl.width(line) <= limit + 1e-6 for line in screen.split('\n'))


def test_display_text_drops_speaker_marks_and_standalone_fillers():
    assert cl.display_text('>> uh, I think the umbrella is fine') == 'I think the umbrella is fine'
    assert cl.display_text('>> umm the point') == 'the point'
    assert cl.display_text('her number') == 'her number'
    assert '>>' not in cl.display_text('>> hello')


def test_arabic_vowel_marks_do_not_add_to_caption_width():
    assert cl.width('مَرْحَبًا') == pytest.approx(cl.width('مرحبا'))
    assert cl.width('\u06e5') > 0  # small waw is a letter, not a combining mark


def test_arabic_caption_punctuation_and_roles():
    assert cl.display_text('مرحبًا ، كيف حالك ؟') == 'مرحبًا، كيف حالك؟'
    assert cl.strip_speaker_prefix('المحاور: أهلاً بكم') == 'أهلاً بكم'


def test_arabic_caption_keeps_closing_punctuation_with_its_clause():
    text = 'مرحبًا بكم، نبدأ الآن؛ هل أنتم مستعدون؟'
    for lines in (cl.lines_for(text, 8), cl.page_lines(text, 8)):
        assert len(lines) > 1
        assert ''.join(lines).replace(' ', '') == text.replace(' ', '')
        assert all(line[:1] not in '،؛؟' for line in lines)
        assert all(cl.width(line) <= 8 + 1e-6 for line in lines)


def test_chinese_lines_do_not_open_on_closing_punctuation():
    text = '先说结论，然后再把原因讲完，最后给出一个做法。'
    lines = cl.lines_for(text, 8)
    assert all(line[:1] not in cl.NO_LINE_START for line in lines)
    pages = cl.page_lines(text, 8)
    assert ''.join(pages) == text
    assert all(line[:1] not in cl.NO_LINE_START for line in pages)


def test_english_lines_do_not_end_on_a_function_word():
    lines = cl.lines_for('and brought exactly the same energy to a great many founders', 16)
    for line in lines[:-1]:
        assert line.split()[-1].lower() not in cl._FUNCTION


def test_screens_share_time_by_width_and_keep_the_original_in_step():
    screens = cl.timed_screens(LONG_ZH, 10.0, 16.0, 15, LONG_EN, 25)
    assert len(screens) >= 2
    assert screens[0][0] == 10.0 and abs(screens[-1][1] - 16.0) < 1e-6
    assert all(a < b for a, b, _, _ in screens)
    assert all(cl.line_count(original) <= 2 for *_, original in screens)
    assert ' '.join(o.replace('\\N', ' ') for *_, o in screens).split() == LONG_EN.split()


@pytest.mark.parametrize('script', list(JAPANESE))
@pytest.mark.parametrize('limit', [13, 15, 24])
def test_japanese_lines_fit_the_width_and_keep_every_character(script, limit):
    """Kana is as wide as kanji; Japanese has no spaces, so none may appear at a break."""
    text = JAPANESE[script]
    lines = cl.lines_for(text, limit)
    assert ''.join(lines) == text
    assert all(cells(line) <= limit + 1e-6 for line in lines)
    pages = cl.page_lines(text, limit)
    assert ''.join(pages) == text
    assert all(cells(line) <= limit + 1e-6 for line in pages)


@pytest.mark.parametrize('script', list(JAPANESE))
def test_japanese_screens_stay_within_two_lines(script):
    screens = cl.timed_screens(JAPANESE[script], 0, 8, 15)
    assert len(screens) >= 2 and screens[0][0] == 0 and abs(screens[-1][1] - 8) < 1e-6
    for _, _, screen, _ in screens:
        assert cl.line_count(screen) <= 2
        assert all(cells(line) <= 15 for line in screen.split('\\N'))


def test_japanese_lines_do_not_open_on_small_kana_or_the_long_vowel_mark():
    text = 'をきれいにとるコツをまとめてしょうかいしますコンピューターのがっこうへいきましょう'
    for limit in range(8, 20):
        for line in cl.lines_for(text, limit) + cl.page_lines(text, limit):
            assert line[0] not in 'ょっー', (limit, line)
            assert cells(line) <= limit


def test_chinese_and_english_lines_keep_their_breaks():
    assert cl.lines_for(LONG_ZH, 15) == [
        '这些年把同样的能量，', '带给了无数创始人，', '而且这种手把手的', '方式一直延续到今天，', '影响了整整一代人']
    assert cl.lines_for(LONG_EN, 16) == [
        'and brought exactly the same', 'energy to a great many YC', 'founders over the years,',
        'and that hands-on style', 'shaped a whole generation']
    assert cl.lines_for('Paul 以前常说，这会周期性发生。', 8) == ['Paul 以前常说，', '这会周期性发生。']
    assert cl.width(LONG_ZH) == 45 and abs(cl.width(LONG_EN) - 129 * 0.55) < 1e-6


NUMBERS = {
    'We made 1,000,000 dollars in 2,500 days': ['1,000,000', '2,500'],
    'The meeting starts at 10:30 and ends at 11:45 tonight': ['10:30', '11:45'],
    'Revenue grew to $3,200,000, up from $1,250,000 last year': ['3,200,000', '1,250,000'],
    '这个项目花了1,000,000元，大概在10:30开始': ['1,000,000', '10:30'],
    '比分是3：1，晚上8：30开始': ['3：1', '8：30'],
}


@pytest.mark.parametrize('text', list(NUMBERS))
@pytest.mark.parametrize('limit', [6, 11, 15, 24])
def test_a_number_is_never_split_or_respaced_at_its_separator(text, limit):
    """A comma or colon between two digits is not a clause end: `1, 000, 000` and `10:` / `30` are wrong."""
    lines = cl.lines_for(text, limit)
    pages = cl.page_lines(text, limit)
    assert ''.join(pages) == text
    for number in NUMBERS[text]:
        assert any(number in line for line in lines), lines
        assert any(number in line for line in pages), pages


@pytest.mark.parametrize('text, limit, expected', [
    ('USD1,000,000', 6, ['USD', '1,000,000']),
    ('ratio16:9:4:3:21:9:32:9:1:1:5:4:3:2', 10, ['ratio16:9:4:3:21:', '9:32:9:1:1:5:4:3:2']),
    ('１２,３４５,６７８', 6, ['１２,', '３４５,', '６７８']),
    ('总共１２,３４５,６７８元', 6, ['总共１２,', '３４５,', '６７８元']),
    ('总共１２：３４', 6, ['总共', '１２：３４']),
    ('一１２：３４', 5, ['一', '１２：３４']),
    ('他说（１２：３４）', 7, ['他说', '（１２：３４）']),
    ('１２：３４.', 5, ['１２：３４', '.']),
])
def test_a_number_in_a_clause_wider_than_the_line_keeps_its_digit_groups(text, limit, expected):
    assert cl.lines_for(text, limit) == expected
    assert cl.page_lines(text, limit) == expected


def test_punctuation_after_a_number_still_ends_the_clause():
    assert cl.lines_for('We made 1,000,000 dollars in 2,500 days', 24) == ['We made 1,000,000 dollars in 2,500 days']
    assert cl.lines_for('in 2020, 300 people came: 12 stayed', 15) == ['in 2020, 300 people came:', '12 stayed']
    assert cl.lines_for('一共1,000，其中300：已完成', 6) == ['一共1,000，', '其中300：', '已完成']


@pytest.mark.parametrize(
    'text',
    [
        '영상 속에서 가장 인상 깊었던 장면을 골라서 짧은 영상으로 만들어 봤습니다',
        '오늘은 AI를 활용해 영상의 중요한 부분을 빠르게 찾아보겠습니다',
    ],
)
def test_korean_syllables_fit_in_caption_screens(text):
    limit = 15
    screens = [page[2] for page in cl.timed_screens(text, 0, 8, limit)]
    assert screens
    assert ' '.join(s.replace('\\N', ' ') for s in screens) == text
    for screen in screens:
        lines = screen.split('\\N')
        assert 1 <= len(lines) <= 2
        assert all(cells(line) <= limit + 1e-6 for line in lines)


@pytest.mark.parametrize('base, tail, limit', [
    ('xxxxxxe\u0301\u0323', 'XYZ', 4),  # Two marks after the final Latin letter that fits.
    ('か\u3099', 'x', 1),  # Both the kana and its combining mark match the CJK break rule.
])
def test_wrapping_keeps_combining_marks_with_their_base(base, tail, limit):
    text = base + tail
    assert cl._cut(text, limit) == len(base)
    assert cl._hard_lines(text, limit) == [base, tail]
    assert cl.page_lines(text, limit) == [base, tail]
    assert cl.lines_for(text, limit) == [base, tail]
    assert cl.split_screens(text, limit) == [base + '\\N' + tail]

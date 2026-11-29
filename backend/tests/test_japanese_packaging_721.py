"""Issue #721: Japanese input on global platforms must stay Japanese instead of being forced to English."""
from backend.services.platform_strategy import platform_strategy
from backend.services.studio import jobs, packaging, packaging_render, post_copy
from backend.services.studio.models import Packaging, Scene


JA_LINES = [
    {'start': 0.0, 'end': 3.0, 'text': 'クラウドの専門資格にはいくつかレベルがあります'},
    {'start': 3.0, 'end': 6.0, 'text': 'まずは基礎試験から順番に受けるのがおすすめです'},
]
JA_DRAFT = {'title': 'クラウド資格のレベルと受験順を解説', 'hook': ''}


def test_japanese_source_language_detected_as_ja():
    assert packaging.source_language([line['text'] for line in JA_LINES]) == 'ja'
    assert packaging.source_language(['最高傑作は何ですか', '今後多分映画を超えるものになる']) == 'ja'


def test_japanese_youtube_shorts_keeps_japanese_captions_and_title():
    sent = []

    def fake_model(_prompt, data):
        sent.append(data)
        return {
            'title_lines': ['クラウド資格の', 'おすすめの受験順'],
            'accent_line': 1,
            'segments': [],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    result = packaging.build_packaging(JA_DRAFT, JA_LINES, platform_strategy('youtube_shorts'), call=fake_model)

    assert result['source_language'] == 'ja'
    assert result['audience_language'] == 'ja'
    assert result['fallback'] is False
    assert sent[0]['audience_language'] == 'ja'
    assert sent[0]['translate'] is False
    assert result['title_lines'] == ['クラウド資格の', 'おすすめの受験順']
    assert [cue['text'] for cue in result['cues']] == [line['text'] for line in JA_LINES]
    assert all(cue['original'] == '' for cue in result['cues'])


def test_japanese_douyin_still_translates_to_chinese():
    sent = []

    def fake_model(_prompt, data):
        sent.append(data)
        return {
            'title_lines': ['云认证等级', '推荐报考顺序'],
            'accent_line': 1,
            'segments': [
                {'from': 0, 'to': 0, 'text': '云专业认证分为几个等级'},
                {'from': 1, 'to': 1, 'text': '建议先从基础考试按顺序考起'},
            ],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    result = packaging.build_packaging(JA_DRAFT, JA_LINES, platform_strategy('douyin'), call=fake_model)

    assert result['source_language'] == 'ja'
    assert result['audience_language'] == 'zh'
    assert sent[0]['translate'] is True
    assert [cue['text'] for cue in result['cues']] == ['云专业认证分为几个等级', '建议先从基础考试按顺序考起']


def test_japanese_with_burned_english_on_tiktok_stays_english():
    sent = []
    result = packaging.build_packaging(
        {'title': 'Kojima on games', 'hook': ''},
        [{'start': 0.0, 'end': 3.0, 'text': 'ゲーム業界に来たという事でございます'}],
        platform_strategy('tiktok'),
        burned=True,
        burned_language='en',
        call=lambda _p, data: sent.append(data) or {'title_lines': ['Why Kojima joined games'], 'accent_line': 0},
    )
    assert result['source_language'] == 'ja'
    assert result['audience_language'] == 'en'
    assert result['cues'] == []
    assert sent[0]['translate'] is False


def test_japanese_post_copy_on_youtube_shorts_stays_japanese():
    sent = []

    def fake_model(_prompt, data):
        sent.append(data)
        return {
            'posts': {
                'youtube_shorts': {
                    'title': 'クラウド専門資格の受験順まとめ',
                    'description': 'まずは基礎試験から順番に受けるのがおすすめです。',
                    'tags': ['クラウド', '資格'],
                }
            }
        }

    posts = post_copy.build_posts(
        'クラウド資格のレベルと受験順を解説',
        [line['text'] for line in JA_LINES],
        ['youtube_shorts'],
        call=fake_model,
    )
    assert sent[0]['rules']['youtube_shorts']['language'] == 'ja'
    assert posts['youtube_shorts']['title'] == 'クラウド専門資格の受験順まとめ'
    assert 'クラウド' in posts['youtube_shorts']['tags']


def test_japanese_podcast_ass_renders_without_space_word_splitting():
    pack = Packaging(
        template='podcast_en',
        audience_language='ja',
        source_language='ja',
        title_lines=['クラウド資格の受験順'],
        cues=[{'start': 0.0, 'end': 3.0, 'text': 'クラウドの専門資格にはいくつかレベルがあります'}],
    )
    ass = packaging_render.scene_ass(pack, [Scene(id='s1', start=0.0, end=3.0)], 0)
    assert 'クラウドの専門資格' in ass
    assert '\\an2\\pos(540,1420)' in ass


def test_audience_title_preserves_japanese_when_packaging_is_japanese():
    value = {
        'title': 'クラウド資格のレベルと受験順を解説',
        'packaging': {
            'audience_language': 'ja',
            'source_language': 'ja',
            'title_lines': ['クラウド資格の', 'おすすめの受験順'],
        },
    }
    updated = jobs._audience_title(value, 'youtube_shorts', {'title': 'クラウド専門資格の受験順まとめ'})
    assert updated['title'] == 'クラウド資格のレベルと受験順を解説'

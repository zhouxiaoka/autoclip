"""Issue #864: Farsi (Persian) `fa` support across ASR LanguageCode, packaging, post copy, render, and titles."""
from backend.services.platform_strategy import platform_strategy
from backend.services.studio import jobs, packaging, packaging_render, post_copy, render
from backend.services.studio.models import Draft, Packaging, Scene
from backend.utils.speech_recognizer import LanguageCode, SpeechRecognitionConfig


FA_LINES = [
    {'start': 0.0, 'end': 3.5, 'text': 'سلام دوستان امروز درباره آینده هوش مصنوعی صحبت می‌کنیم'},
    {'start': 3.5, 'end': 7.0, 'text': 'این گفتگو با حضور مهمان ویژه برگزار می‌شود'},
]
FA_DRAFT = {'title': 'گفتگو درباره آینده هوش مصنوعی', 'hook': ''}


def test_language_code_supports_persian_fa():
    assert LanguageCode.PERSIAN.value == 'fa'
    assert LanguageCode('fa') is LanguageCode.PERSIAN
    cfg = SpeechRecognitionConfig(language='fa')
    assert cfg.language is LanguageCode.PERSIAN


def test_persian_source_language_detected_as_fa_without_misclassifying_arabic():
    assert packaging.source_language([line['text'] for line in FA_LINES]) == 'fa'
    assert packaging.source_language(['سلام، خوش آمدید به برنامه امشب']) == 'fa'
    # Pure Arabic uses ي/ك/ة and must not be mislabeled as Persian.
    assert packaging.source_language(['مرحبا بكم في هذه المقابلة الجديدة حول الذكاء الاصطناعي']) == 'other'


def test_persian_youtube_shorts_and_original_keep_persian_captions_and_title():
    sent = []

    def fake_model(_prompt, data):
        sent.append(data)
        return {
            'title_lines': ['آینده هوش مصنوعی', 'در گفتگوی ویژه'],
            'accent_line': 1,
            'segments': [],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    for strategy_id in ('youtube_shorts', 'tiktok'):
        sent.clear()
        result = packaging.build_packaging(FA_DRAFT, FA_LINES, platform_strategy(strategy_id), call=fake_model)
        assert result['source_language'] == 'fa'
        assert result['audience_language'] == 'fa'
        assert result['fallback'] is False
        assert sent[0]['audience_language'] == 'fa'
        assert sent[0]['translate'] is False
        assert result['title_lines'] == ['آینده هوش مصنوعی', 'در گفتگوی ویژه']
        assert [cue['text'] for cue in result['cues']] == [line['text'] for line in FA_LINES]
        assert all(cue['original'] == '' for cue in result['cues'])

    assert packaging.effective_audience_language(platform_strategy('youtube_long').audience_language, 'fa') == 'fa'


def test_persian_douyin_still_translates_to_chinese():
    sent = []

    def fake_model(_prompt, data):
        sent.append(data)
        return {
            'title_lines': ['人工智能的未来', '特别嘉宾访谈'],
            'accent_line': 1,
            'segments': [
                {'from': 0, 'to': 0, 'text': '大家好，今天我们来聊聊人工智能的未来'},
                {'from': 1, 'to': 1, 'text': '这场对话由特别嘉宾参与'},
            ],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    result = packaging.build_packaging(FA_DRAFT, FA_LINES, platform_strategy('douyin'), call=fake_model)
    assert result['source_language'] == 'fa'
    assert result['audience_language'] == 'zh'
    assert sent[0]['translate'] is True
    assert [cue['text'] for cue in result['cues']] == [
        '大家好，今天我们来聊聊人工智能的未来',
        '这场对话由特别嘉宾参与',
    ]


def test_persian_with_burned_english_on_tiktok_stays_english():
    sent = []
    result = packaging.build_packaging(
        {'title': 'AI Future Interview', 'hook': ''},
        FA_LINES,
        platform_strategy('tiktok'),
        burned=True,
        burned_language='en',
        call=lambda _p, data: sent.append(data) or {'title_lines': ['The Future of AI'], 'accent_line': 0},
    )
    assert result['source_language'] == 'fa'
    assert result['audience_language'] == 'en'
    assert result['cues'] == []
    assert sent[0]['translate'] is False


def test_persian_post_copy_and_audience_title_on_youtube_shorts_stay_persian():
    sent = []

    def fake_model(_prompt, data):
        sent.append(data)
        return {
            'posts': {
                'youtube_shorts': {
                    'title': 'گفتگو درباره آینده هوش مصنوعی',
                    'description': 'خلاصه گفتگوی امروز درباره آینده هوش مصنوعی.',
                    'tags': ['هوش مصنوعی', 'گفتگو'],
                }
            }
        }

    posts = post_copy.build_posts(
        FA_DRAFT['title'],
        [line['text'] for line in FA_LINES],
        ['youtube_shorts'],
        call=fake_model,
    )
    assert sent[0]['rules']['youtube_shorts']['language'] == 'fa'
    assert posts['youtube_shorts']['title'] == 'گفتگو درباره آینده هوش مصنوعی'
    assert 'هوشمصنوعی' in posts['youtube_shorts']['tags']
    assert 'گفتگو' in posts['youtube_shorts']['tags']

    value = {
        'title': FA_DRAFT['title'],
        'packaging': {
            'audience_language': 'fa',
            'source_language': 'fa',
            'title_lines': ['آینده هوش مصنوعی'],
        },
    }
    updated = jobs._audience_title(value, 'youtube_shorts', posts['youtube_shorts'])
    assert updated['title'] == FA_DRAFT['title']


def test_persian_draft_model_ass_render_and_needs_translation():
    draft = Draft(
        id='d_fa',
        title=FA_DRAFT['title'],
        language='fa',
        scenes=[Scene(id='s1', start=0.0, end=7.0)],
    )
    assert draft.language == 'fa'
    pack = Packaging(
        template='podcast_en',
        audience_language='fa',
        source_language='fa',
        title_lines=['آینده هوش مصنوعی'],
        cues=[{'start': 0.0, 'end': 3.5, 'text': FA_LINES[0]['text']}],
    )
    ass = packaging_render.scene_ass(pack, [Scene(id='s1', start=0.0, end=3.5)], 0)
    assert 'سلام دوستان' in ass
    assert 'مصنوعی صحبت' in ass
    assert '\\an2\\pos(540,1420)' in ass
    assert render._needs_translation('fa', FA_DRAFT['title'], FA_LINES) is False
    assert render._needs_translation('fa', 'English title only', FA_LINES) is True

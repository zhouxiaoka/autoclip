"""Issue #815: Explicit user language selection must override platform defaults across packaging, post copy, titles, and caption masking."""
from backend.services.platform_strategy import platform_strategy
from backend.services.studio import jobs, packaging, post_copy, store

ZH_LINES = [
    {'start': 0.0, 'end': 3.0, 'text': '今天聊聊为什么很多团队把剪辑流程做复杂了'},
    {'start': 3.0, 'end': 6.0, 'text': '其实核心只需要把重点片段和字幕对齐就行'},
]
ZH_DRAFT_EXPLICIT = {
    'id': 'd1',
    'title': '为什么很多团队把剪辑流程做复杂了',
    'hook': '',
    'language': 'zh',
    'scenes': [{'id': 's1', 'label': '核心观点', 'start': 0.0, 'end': 6.0}],
}


def test_explicit_zh_overrides_youtube_shorts_in_packaging():
    sent = []

    def fake_model(_prompt, payload):
        sent.append(payload)
        return {
            'title_lines': ['别把剪辑流程', '越做越复杂'],
            'accent_line': 1,
            'segments': [],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    result = packaging.build_packaging(
        ZH_DRAFT_EXPLICIT,
        ZH_LINES,
        platform_strategy('youtube_shorts'),
        call=fake_model,
    )

    assert result['source_language'] == 'zh'
    assert result['audience_language'] == 'zh'
    assert sent[0]['audience_language'] == 'zh'
    assert sent[0]['translate'] is False
    assert result['title_lines'] == ['别把剪辑流程', '越做越复杂']
    assert [cue['text'] for cue in result['cues']] == [line['text'] for line in ZH_LINES]


def test_explicit_zh_rejects_english_title_drift_when_draft_has_chinese_title():
    def drifted_model(_prompt, _payload):
        return {
            'title_lines': ['Simple Editing'],
            'accent_line': 0,
            'segments': [],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    result = packaging.build_packaging(
        {**ZH_DRAFT_EXPLICIT, 'hook': 'English hook text'},
        ZH_LINES,
        platform_strategy('douyin'),
        call=drifted_model,
    )

    assert result['audience_language'] == 'zh'
    assert any(packaging.CJK.search(line) for line in result['title_lines'])
    assert [cue['text'] for cue in result['cues']] == [line['text'] for line in ZH_LINES]


def test_explicit_en_overrides_douyin_in_packaging():
    sent = []

    def fake_model(_prompt, payload):
        sent.append(payload)
        return {
            'title_lines': ['Keep Editing Simple'],
            'accent_line': 0,
            'segments': [
                {'from': 0, 'to': 1, 'text': 'Teams overcomplicate editing when aligning clips and captions is enough.'},
            ],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    draft = {**ZH_DRAFT_EXPLICIT, 'language': 'en'}
    result = packaging.build_packaging(draft, ZH_LINES, platform_strategy('douyin'), call=fake_model)

    assert result['audience_language'] == 'en'
    assert sent[0]['audience_language'] == 'en'
    assert sent[0]['translate'] is True
    assert result['cues'][0]['text'].startswith('Teams overcomplicate')


def test_explicit_zh_preserves_chinese_post_copy_and_audience_title_on_youtube():
    sent = []

    def fake_model(_prompt, payload):
        sent.append(payload)
        return {
            'posts': {
                'youtube_shorts': {
                    'title': '为什么很多团队把剪辑流程做复杂了',
                    'description': '核心只需要把重点片段和字幕对齐。',
                    'tags': ['剪辑流程', '字幕对齐'],
                }
            }
        }

    posts = post_copy.build_posts(
        ZH_DRAFT_EXPLICIT['title'],
        [line['text'] for line in ZH_LINES],
        ['youtube_shorts'],
        requested_language='zh',
        call=fake_model,
    )
    assert sent[0]['rules']['youtube_shorts']['language'] == 'zh'
    assert posts['youtube_shorts']['title'] == '为什么很多团队把剪辑流程做复杂了'

    updated = jobs._audience_title(
        {**ZH_DRAFT_EXPLICIT, 'packaging': None},
        'youtube_long',
        None,
        source_lang='zh',
    )
    assert updated['title'] == ZH_DRAFT_EXPLICIT['title']


def test_explicit_zh_does_not_mask_burned_chinese_captions_on_youtube_shorts(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'get_projects_directory', lambda: tmp_path)
    meta = tmp_path / 'p1' / 'metadata'
    meta.mkdir(parents=True)
    (meta / 'studio.json').write_text(
        '{"generation": {"source_has_burned_subtitles": true, "burned_caption_band": [0.75, 0.92], "burned_caption_language": "zh"}}'
    )
    assert jobs._caption_mask('p1', 'youtube_shorts') == [0.75, 0.92]
    assert jobs._caption_mask('p1', 'youtube_shorts', requested_language='zh') is None


def test_packaging_cache_separates_explicit_language_from_source(monkeypatch):
    seen = []

    def fake_build(draft, lines, strategy, **_kwargs):
        seen.append((draft.get('language'), strategy.audience_language))
        aud = packaging.effective_audience_language(
            strategy.audience_language, 'zh', requested_language=draft.get('language')
        )
        return {
            'template': strategy.template,
            'audience_language': aud,
            'source_language': 'zh',
            'title_lines': ['中文标题'] if aud == 'zh' else ['English Title'],
            'cues': [],
        }

    monkeypatch.setattr(jobs, '_packaging_inputs', lambda _pid, _cache: None)
    monkeypatch.setattr(jobs, '_project_strategy', lambda _pid, sid: platform_strategy(sid))
    monkeypatch.setattr(jobs, '_caption_mask', lambda *_a, **_k: None)
    monkeypatch.setattr(packaging, 'build_packaging', fake_build)

    cache = {'entries': [{'start_time': '00:00:00,000', 'end_time': '00:00:03,000', 'text': ZH_LINES[0]['text']}], 'names': ''}
    d_default = {**ZH_DRAFT_EXPLICIT, 'language': 'source'}
    d_zh = {**ZH_DRAFT_EXPLICIT, 'language': 'zh'}

    out_default = jobs._apply_packaging('p1', d_default, 'youtube_shorts', False, cache)
    out_zh = jobs._apply_packaging('p1', d_zh, 'youtube_shorts', False, cache)

    assert out_default['packaging']['audience_language'] == 'en'
    assert out_zh['packaging']['audience_language'] == 'zh'
    assert len(seen) == 2

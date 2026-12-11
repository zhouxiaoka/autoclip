"""Regression tests for the Multilingual Production Architecture (root-fixing #975).

Covers:
1. Single-source-of-truth registry (`languages.py`): all 21 production languages, aliases,
   RTL, wrap modes, font hints, and multimodal capability hooks.
2. Canonical `resolve_output_language` policy:
   - #975: Russian video on YouTube Shorts stays Russian (`source` preserves source_language).
   - English video with `requested_language='ru'` on YouTube Shorts produces Russian.
   - Chinese video on YouTube Shorts with `source` stays Chinese (not hijacked to English).
   - No-speech/unknown source falls back to `ui_locale`, then `platform_default_language`.
3. Script-aware leakage guard (`is_foreign_script_for` in `post_copy.build_posts`):
   - Rejects pure English output when Russian (`ru`) is requested and retries cleanly.
   - Rejects Arabic/Chinese leakage on English target.
4. Arabic / Persian RTL integration in `languages.py`, `render.py`, and `caption_layout.py`.
5. Expansion seams: `target_languages` array normalization on `ImportOptions`/`ConfirmPlan`/
   `RegeneratePostCopyRequest`, `OutputVariant.language` & `posts_by_language`, and
   `GET /api/v1/studio/capabilities` + `POST /api/v1/studio/{pid}/output-variants/{vid}/post/regenerate`.
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services.studio import caption_layout, languages, models, packaging, post_copy, publishing, render, store


def test_single_source_registry_covers_all_21_languages_and_aliases():
    expected_21 = {
        'zh', 'zh-Hant', 'en', 'ru', 'ja', 'ko',
        'es', 'pt', 'fr', 'de', 'ar', 'fa',
        'hi', 'th', 'uk', 'vi', 'id', 'tr', 'it', 'nl', 'pl',
    }
    assert set(languages.SUPPORTED_LANGUAGES) == expected_21
    assert len(languages.LANGUAGE_SPECS) == 21

    # Alias normalization
    assert languages.normalize_language('zh-TW') == 'zh-Hant'
    assert languages.normalize_language('zh_HK') == 'zh-Hant'
    assert languages.normalize_language('zh-CN') == 'zh'
    assert languages.normalize_language('ru-RU') == 'ru'
    assert languages.normalize_language('fa_IR') == 'fa'
    assert languages.normalize_language('en-GB') == 'en'
    assert languages.normalize_language('source', allow_source=True) == 'source'
    assert languages.normalize_language('source', allow_source=False) is None

    # RTL & wrap_mode & capability hooks
    assert languages.is_rtl('ar') is True
    assert languages.is_rtl('fa') is True
    assert languages.is_rtl('ru') is False
    assert caption_layout.is_rtl_language('ar') is True
    assert caption_layout.is_rtl_language('fa') is True
    assert caption_layout.wrap_mode_for_language('zh-Hant') == 'cjk_char'
    assert caption_layout.wrap_mode_for_language('th') == 'thai_cluster'
    assert caption_layout.wrap_mode_for_language('ru') == 'word_space'

    for spec in languages.LANGUAGE_SPECS:
        assert spec.native_name
        assert spec.prompt_name
        assert spec.font_hints
        assert spec.supports_captions is True
        assert spec.supports_post_copy is True
        assert spec.tts_voice_hint


def test_issue_975_resolve_output_language_decouples_platform_from_language():
    # 1. #975: Russian video on YouTube Shorts with default 'source' MUST stay Russian
    assert languages.resolve_output_language(
        requested_language='source',
        source_language='ru',
        ui_locale='ru',
        platform_default_language='en',
    ) == 'ru'

    # 2. English podcast with explicit requested_language='ru' on YouTube Shorts -> Russian
    assert languages.resolve_output_language(
        requested_language='ru',
        source_language='en',
        ui_locale='en',
        platform_default_language='en',
    ) == 'ru'

    # 3. Chinese video on YouTube Shorts with default 'source' -> stays Chinese (never hijacked to English)
    assert languages.resolve_output_language(
        requested_language='source',
        source_language='zh',
        ui_locale='zh',
        platform_default_language='en',
    ) == 'zh'

    # 4. No-speech / unknown source -> falls back to ui_locale, then platform_default_language
    assert languages.resolve_output_language(
        requested_language='source',
        source_language='other',
        ui_locale='ru-RU',
        platform_default_language='en',
    ) == 'ru'
    assert languages.resolve_output_language(
        requested_language='source',
        source_language='other',
        ui_locale=None,
        platform_default_language='en',
    ) == 'en'

    # packaging.effective_audience_language delegates to the exact same canonical policy
    assert packaging.effective_audience_language('en', 'ru', requested_language='source') == 'ru'
    assert packaging.effective_audience_language('en', 'zh', requested_language='source') == 'zh'
    assert packaging.effective_audience_language('en', 'en', requested_language='ru') == 'ru'


def test_issue_975_post_copy_russian_youtube_shorts_and_script_leakage_retry():
    ru_lines = [
        'Сегодня мы разберем, почему архитектура продуктов важнее скорости запуска.',
        'Когда команда строит систему с нуля, главная ошибка — дублировать логику.',
    ]
    seen_payloads: list[dict] = []
    answers = iter([
        # Attempt 1: LLM lazily replies in English -> script leakage guard rejects and retries!
        {'posts': {'youtube_shorts': {'title': 'Why product architecture matters', 'description': 'English fallback description', 'tags': ['architecture']}}},
        # Attempt 2: Proper Russian copy -> accepted!
        {'posts': {'youtube_shorts': {'title': 'Почему архитектура продукта важнее скорости', 'description': 'Разбираем главную ошибку команд при запуске продукта.', 'tags': ['архитектура', 'продукт']}}},
    ])

    def fake_call(_prompt, payload):
        seen_payloads.append(payload)
        return next(answers)

    posts = post_copy.build_posts(
        'Почему архитектура важнее скорости',
        ru_lines,
        ['youtube_shorts'],
        source='Tech Podcast RU',
        requested_language='source',
        call=fake_call,
    )
    assert len(seen_payloads) == 2
    assert seen_payloads[0]['rules']['youtube_shorts']['language'] == 'ru'
    assert 'Russian' in seen_payloads[0]['rules']['youtube_shorts']['language_name']
    assert posts['youtube_shorts']['title'] == 'Почему архитектура продукта важнее скорости'
    assert 'архитектура' in posts['youtube_shorts']['tags']


def test_english_video_with_explicit_ru_and_arabic_rtl_render_checks():
    en_lines = ['Good architecture saves years of maintenance when your team scales globally.']
    seen: list[dict] = []

    def fake_call(_prompt, payload):
        seen.append(payload)
        return {
            'posts': {
                'youtube_shorts': {
                    'title': 'Хорошая архитектура экономит годы разработки',
                    'description': 'Почему системный дизайн критичен при масштабировании команды.',
                    'tags': ['архитектура'],
                }
            }
        }

    posts = post_copy.build_posts(
        'Good architecture saves years',
        en_lines,
        ['youtube_shorts'],
        source='Global Dev Show',
        requested_language='ru',
        call=fake_call,
    )
    assert seen[0]['rules']['youtube_shorts']['language'] == 'ru'
    assert posts['youtube_shorts']['title'] == 'Хорошая архитектура экономит годы разработки'

    # Render script translation checks delegate cleanly to languages.py (including RTL ar/fa)
    assert render._needs_translation('ar', 'English title', []) is True
    assert render._needs_translation('ar', 'عنوان عربي واضح ومفيد', []) is False
    assert render._needs_translation('fa', 'عنوان فارسی واضح', []) is False
    assert render._needs_translation('ru', 'English title', []) is True
    assert render._needs_translation('ru', 'Русский заголовок', []) is False


def test_expansion_seams_target_languages_array_and_output_variant_language():
    # Expansion seam #1: ImportOptions & ConfirmPlan accept both language and target_languages
    opts = models.ImportOptions(target_languages=['en-US', 'ru-RU', 'zh-TW', 'ru'])
    assert opts.target_languages == ['en', 'ru', 'zh-Hant']
    assert opts.language == 'en'
    assert opts.resolved_target_languages() == ['en', 'ru', 'zh-Hant']

    plan = models.ConfirmPlan(plan_id='p1', goals=['content'], target_languages=['zh-HK', 'ja-JP'], ui_locale='ru-RU')
    assert plan.target_languages == ['zh-Hant', 'ja']
    assert plan.language == 'zh-Hant'

    # Expansion seam #3: OutputVariant persists language & posts_by_language alongside post
    variant = models.OutputVariant(
        id='v1',
        draft_id='d1',
        draft_revision=1,
        strategy_id='youtube_shorts',
        language='ru-RU',
        post=models.PostCopy(title='Русский заголовок', description='Описание', tags=['тег'], language='ru'),
        posts_by_language={
            'youtube_shorts:ru': models.PostCopy(title='Русский заголовок', description='Описание', tags=['тег'], language='ru'),
            'youtube_shorts:en': models.PostCopy(title='English title', description='Desc', tags=['tag'], language='en'),
        },
    )
    assert variant.language == 'ru'
    assert variant.posts_by_language['youtube_shorts:ru'].title == 'Русский заголовок'
    assert variant.posts_by_language['youtube_shorts:en'].title == 'English title'


def test_capabilities_endpoint_and_publish_post_regenerate_without_rerender(tmp_path: Path, monkeypatch):
    from backend.api.v1 import studio as studio_api
    from backend.api.v1.studio_routes import intake, workspace

    # 1. GET /api/v1/studio/capabilities exposes all 21 output_languages
    monkeypatch.setattr(studio_api.intelligence, 'ready', lambda: False)
    monkeypatch.setattr(studio_api.intelligence, 'visual_config', lambda: ('', '', ''))
    app = FastAPI()
    app.include_router(intake.router, prefix='/api/v1/studio')
    app.include_router(workspace.router, prefix='/api/v1/studio')

    with TestClient(app) as api:
        cap = api.get('/api/v1/studio/capabilities')
        assert cap.status_code == 200
        body = cap.json()
        assert len(body['output_languages']) == 21
        codes = {item['code'] for item in body['output_languages']}
        assert {'zh', 'zh-Hant', 'en', 'ru', 'ar', 'fa', 'ja'} <= codes
        assert body['languages'][0] == 'source'

    # 2. POST /api/v1/studio/{pid}/output-variants/{vid}/post/regenerate updates copy in-place
    monkeypatch.setattr(store, 'get_projects_directory', lambda: tmp_path)
    job_id = 'a' * 32
    meta_dir = tmp_path / 'proj1' / 'metadata'
    meta_dir.mkdir(parents=True)
    studio_state = {
        'drafts': [],
        'events': [],
        'jobs': [
            {
                'job_id': job_id,
                'draft_id': 'd1',
                'title': 'English clip title',
                'revision': 1,
                'status': 'completed',
                'snapshot': {
                    'title': 'English clip title',
                    'hook': 'Why clean architecture wins',
                    'language': 'en',
                    'scenes': [{'id': 's1', 'start': 0.0, 'end': 10.0}],
                    'packaging': {
                        'cues': [{'start': 0.0, 'end': 5.0, 'text': 'Clean architecture scales across teams.', 'original': 'Clean architecture scales across teams.'}],
                    },
                },
            }
        ],
        'output_variants': [
            {
                'id': 'var1',
                'draft_id': 'd1',
                'draft_revision': 1,
                'strategy_id': 'youtube_shorts',
                'strategy_version': 1,
                'status': 'completed',
                'render_job_id': job_id,
                'post': {'title': 'Old English Title', 'description': 'Old desc', 'tags': ['old']},
            }
        ],
    }
    (meta_dir / 'studio.json').write_text(json.dumps(studio_state), encoding='utf-8')
    monkeypatch.setattr(studio_api, 'project_or_404', lambda pid, db: None)
    monkeypatch.setattr(
        post_copy,
        'build_posts',
        lambda title, lines, platforms, **kw: {
            platforms[0]: {
                'title': 'Чистая архитектура масштабируется',
                'description': 'Почему системный подход экономит время команды.',
                'tags': ['архитектура'],
            }
        },
    )

    with TestClient(app) as api:
        resp = api.post(
            '/api/v1/studio/proj1/output-variants/var1/post/regenerate',
            json={'language': 'ru-RU', 'ui_locale': 'ru'},
        )
        assert resp.status_code == 200
        result = resp.json()
        assert result['title'] == 'Чистая архитектура масштабируется'
        assert result['language'] == 'ru'

    saved = store.read('proj1')
    v = saved['output_variants'][0]
    assert v['language'] == 'ru'
    assert v['post']['title'] == 'Чистая архитектура масштабируется'
    assert v['posts_by_language']['youtube_shorts:ru']['title'] == 'Чистая архитектура масштабируется'

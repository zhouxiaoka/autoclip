"""Regression tests for:
1. template_matcher_v2 live 348-template Astra V2 match_profile schema alignment
2. narrative_beats structured knowledge expression protocol & build_fill integration
"""
from __future__ import annotations

import time

import pytest
from pydantic import ValidationError

from backend.services.studio.models import Packaging
from backend.services.studio.narrative_beats import (
    NARRATIVE_BEAT_KINDS,
    NARRATIVE_PATTERNS,
    extract_deterministic_narrative_beats,
    resolve_narrative_beats,
    sanitize_narrative_beats,
)
from backend.services.studio.overlay_fill import build_fill
from backend.services.studio.template_matcher_v2 import match_templates_v2, score_template_item
from backend.services.studio.templates.spec import MetaSpec

# Representative fixtures matching live 348-template Astra V2 catalog schema
LIVE_V2_FIXTURES = [
    {
        'id': 'horizon_cinema',
        'installed': False,
        'featured': False,
        'order': 20,
        'collection': 'documentary_cinema',
        'archetype': 'byline_frame',
        'match_profile': {
            'aspects': ['portrait'],
            'framing': 'window',
            'needs_face': False,
            'subject_layer': False,
            'formats': {'documentary': 0.97, 'vlog': 0.85, 'keynote': 0.68},
            'energy': 'calm',
            'tone': 'cinematic',
            'caption_density': 'heavy',
            'language_fit': ['en', 'bilingual'],
            'platforms': ['shorts', 'tiktok', 'douyin', 'xiaohongshu'],
            'ordinary_footage_verified': False,
        },
    },
    {
        'id': 'podcast_dark',
        'installed': True,
        'featured': True,
        'order': 10,
        'collection': 'creator_podcast',
        'archetype': 'split_interview',
        'match_profile': {
            'aspects': ['portrait'],
            'framing': 'window',
            'needs_face': True,
            'subject_layer': False,
            'formats': {'duo_interview': 0.97, 'podcast_duo': 0.85, 'podcast_solo': 0.68, 'talking_head': 0.54},
            'energy': 'moderate',
            'tone': 'intimate',
            'caption_density': 'heavy',
            'language_fit': ['zh', 'en', 'bilingual'],
            'platforms': ['douyin', 'xiaohongshu', 'shorts', 'tiktok'],
            'ordinary_footage_verified': True,
        },
    },
    {
        'id': 'house_guest',
        'installed': False,
        'featured': False,
        'order': 30,
        'collection': 'creator_interview',
        'archetype': 'guest_chapter',
        'match_profile': {
            'aspects': ['portrait'],
            'framing': 'full_face',
            'needs_face': True,
            'subject_layer': False,
            'formats': {'talking_head': 0.97, 'podcast_solo': 0.85, 'vlog': 0.68},
            'energy': 'calm',
            'tone': 'conversational',
            'caption_density': 'heavy',
            'language_fit': ['zh', 'en', 'bilingual'],
            'platforms': ['douyin', 'xiaohongshu', 'shorts'],
            'ordinary_footage_verified': True,
        },
    },
    {
        'id': 'english_only_editorial',
        'installed': False,
        'featured': False,
        'order': 5,
        'collection': 'european_editorial',
        'archetype': 'byline_portrait',
        'match_profile': {
            'aspects': ['portrait'],
            'framing': 'full_face',
            'needs_face': True,
            'subject_layer': False,
            'formats': {'talking_head': 0.99, 'podcast_solo': 0.90},
            'energy': 'calm',
            'tone': 'editorial',
            'caption_density': 'heavy',
            'language_fit': ['en'],
            'platforms': ['shorts', 'tiktok'],
            'ordinary_footage_verified': True,
        },
    },
    {
        'id': 'gaming_hud_punchy',
        'installed': False,
        'featured': False,
        'order': 40,
        'collection': 'creator_gaming',
        'archetype': 'action_frame',
        'match_profile': {
            'aspects': ['portrait'],
            'framing': 'window',
            'needs_face': False,
            'subject_layer': False,
            'formats': {'gaming': 0.98, 'screencast': 0.80},
            'energy': 'punchy',
            'tone': 'kinetic',
            'caption_density': 'medium',
            'language_fit': ['zh', 'en', 'bilingual'],
            'platforms': ['douyin', 'shorts', 'tiktok'],
            'ordinary_footage_verified': True,
        },
    },
]


def test_live_v2_matcher_formats_language_fit_cjk_penalty_and_verified_boost():
    # 1. Chinese talking_head -> house_guest beats english_only_editorial due to -2.5 CJK penalty on ['en']
    ver, top_zh = match_templates_v2(
        {
            'scene': 'speech',
            'content_type': 'talking_head',
            'aspect': 'portrait',
            'pace': 'calm',
            'has_face': True,
            'has_subtitle': True,
            'platforms': ['douyin'],
        },
        catalog_items=LIVE_V2_FIXTURES,
        locale='zh',
        top_k=3,
    )
    assert ver == 'v2'
    assert top_zh[0].id == 'house_guest'
    en_only_score, _ = score_template_item(LIVE_V2_FIXTURES[3], {'content_type': 'talking_head', 'aspect': 'portrait', 'pace': 'calm', 'locale': 'zh'})
    zh_ok_score, _ = score_template_item(LIVE_V2_FIXTURES[2], {'content_type': 'talking_head', 'aspect': 'portrait', 'pace': 'calm', 'locale': 'zh'})
    assert zh_ok_score > en_only_score + 2.0

    # 2. Duo interview -> podcast_dark wins
    ver2, top_duo = match_templates_v2(
        {'scene': 'seated_interview', 'people': 'duo', 'aspect': 'portrait', 'pace': 'moderate', 'has_face': True},
        catalog_items=LIVE_V2_FIXTURES,
        locale='zh',
    )
    assert ver2 == 'v2'
    assert top_duo[0].id == 'podcast_dark'

    # 3. Gaming punchy without face -> gaming_hud_punchy wins
    ver3, top_game = match_templates_v2(
        {'content_type': 'gaming', 'aspect': 'portrait', 'pace': 'fast', 'has_face': False},
        catalog_items=LIVE_V2_FIXTURES,
        locale='zh',
    )
    assert ver3 == 'v2'
    assert top_game[0].id == 'gaming_hud_punchy'

    # 4. ordinary_footage_verified: true (+0.8) outranks otherwise identical unverified template
    unverified = dict(LIVE_V2_FIXTURES[0])
    verified_clone = {
        **LIVE_V2_FIXTURES[0],
        'id': 'horizon_cinema_v2_verified',
        'match_profile': {**LIVE_V2_FIXTURES[0]['match_profile'], 'ordinary_footage_verified': True},
    }
    sig = {'content_type': 'documentary', 'aspect': 'portrait', 'pace': 'calm', 'locale': 'en'}
    s_unver, _ = score_template_item(unverified, sig)
    s_ver, _ = score_template_item(verified_clone, sig)
    assert s_ver == pytest.approx(s_unver + 0.8)


def test_live_v2_matcher_348_templates_latency_budget():
    pool = []
    for idx in range(348):
        base = LIVE_V2_FIXTURES[idx % len(LIVE_V2_FIXTURES)]
        pool.append({**base, 'id': f'astra_live_{idx:03d}', 'order': idx})
    started = time.perf_counter()
    ver, top = match_templates_v2(
        {'content_type': 'talking_head', 'aspect': 'portrait', 'pace': 'calm', 'has_face': True, 'platforms': ['xiaohongshu']},
        catalog_items=pool,
        locale='zh',
        top_k=3,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert ver == 'v2'
    assert len(top) == 3
    assert elapsed_ms < 40.0  # generous CI guard; typical local < 2ms


def test_narrative_beats_sanitization_and_deterministic_extraction():
    assert len(NARRATIVE_PATTERNS) == 10
    assert len(NARRATIVE_BEAT_KINDS) == 15

    # 1. Sanitize upstream LLM payload (strips HTML, caps headline <= 28, clamps duration, re-indexes)
    sanitized = sanitize_narrative_beats(
        {
            'schema_version': 1,
            'pattern': 'myth_reality',
            'beats': [
                {
                    'kind': 'myth',
                    'index': 99,
                    'total': 99,
                    'start_sec': 0.0,
                    'end_sec': 6.0,
                    'label': '<b>MYTH</b>',
                    'headline': '<b>很多人以为</b>模型越大就一定越好用而且永远不会出错这是错觉',
                    'metric': '10M',
                    'detail': '<script>x</script>常见误区解释',
                },
                {
                    'kind': 'reality',
                    'start_sec': 6.0,
                    'end_sec': 99.0,
                    'label': 'REALITY',
                    'headline': '小模型配好工作流更快更稳',
                    'metric': '3x',
                    'detail': '实测提速三倍',
                },
            ],
        },
        duration=12.0,
    )
    assert sanitized is not None
    assert sanitized['schema_version'] == 1
    assert sanitized['pattern'] == 'myth_reality'
    assert len(sanitized['beats']) == 2
    assert sanitized['beats'][0]['index'] == 1 and sanitized['beats'][0]['total'] == 2
    assert sanitized['beats'][0]['label'] == 'MYTH'
    assert '<b>' not in sanitized['beats'][0]['headline']
    assert len(sanitized['beats'][0]['headline']) <= 28
    assert '<script>' not in sanitized['beats'][0]['detail']
    assert sanitized['beats'][1]['end_sec'] == 12.0

    # Reject unsupported schema_version or unknown pattern
    assert sanitize_narrative_beats({'schema_version': 2, 'pattern': 'myth_reality', 'beats': []}) is None
    assert sanitize_narrative_beats({'schema_version': 1, 'pattern': 'bogus_pattern', 'beats': []}) is None

    # 2. Deterministic zero-LLM extraction detects big_number, timeline, qa_turn, and three_takeaways
    big_num = extract_deterministic_narrative_beats(
        title_lines=['为什么 95% 的短视频前 3 秒流失'],
        cues=[
            {'start': 0.0, 'end': 4.0, 'text': '95% 的观众在前 3 秒就划走了'},
            {'start': 4.0, 'end': 9.0, 'text': '核心原因是开场没有抛出核心数字'},
            {'start': 9.0, 'end': 14.0, 'text': '加上 10M 级别的真实案例立刻留人'},
        ],
        duration=14.0,
    )
    assert big_num is not None
    assert big_num['pattern'] == 'big_number'
    assert len(big_num['beats']) == 3
    assert any(b['metric'] for b in big_num['beats'])

    timeline_beats = extract_deterministic_narrative_beats(
        title_lines=['AI 视频工具十年演进'],
        cues=[
            {'start': 0.0, 'end': 5.0, 'text': '2021 年还只能靠手动逐帧剪辑'},
            {'start': 5.0, 'end': 10.0, 'text': '2024 年出现了第一代智能切片'},
            {'start': 10.0, 'end': 15.0, 'text': '2026 年已经能全自动生成结构化视觉卡片'},
        ],
        duration=15.0,
    )
    assert timeline_beats is not None
    assert timeline_beats['pattern'] == 'timeline'
    assert timeline_beats['beats'][0]['label'] == '2021'

    qa_beats = extract_deterministic_narrative_beats(
        title_lines=['为什么复盘比努力更重要？'],
        cues=[
            {'start': 0.0, 'end': 4.0, 'text': '为什么很多人每天很忙却没有成长？'},
            {'start': 4.0, 'end': 10.0, 'text': '因为缺少每周固定 30 分钟的结构化复盘'},
        ],
        duration=10.0,
    )
    assert qa_beats is not None
    assert qa_beats['pattern'] == 'qa_turn'
    assert [b['kind'] for b in qa_beats['beats']] == ['question', 'answer']


def test_build_fill_injects_narrative_beats_without_breaking_existing_templates(monkeypatch):
    # 1. Existing template ('editorial') without upstream narrative_beats -> omitted (zero impact!)
    pkg_plain = Packaging(
        version=2,
        template='editorial',
        audience_language='zh',
        title_lines=['普通口播测试'],
        cues=[{'start': 0.0, 'end': 4.0, 'text': '这是一条普通字幕'}],
    )
    fill_plain = build_fill(pkg_plain, 4.0, template='editorial')
    assert 'narrative_beats' not in fill_plain

    # 2. Upstream narrative_beats on Packaging -> sanitized and passed through in build_fill
    pkg_with_beats = Packaging(
        version=2,
        template='editorial',
        audience_language='zh',
        title_lines=['三个核心结论'],
        cues=[{'start': 0.0, 'end': 6.0, 'text': '第一点保持专注'}],
        narrative_beats={
            'schema_version': 1,
            'pattern': 'three_takeaways',
            'beats': [
                {'kind': 'takeaway', 'start_sec': 0.0, 'end_sec': 6.0, 'label': '01', 'headline': '保持专注'},
            ],
        },
    )
    fill_with = build_fill(pkg_with_beats, 6.0, template='editorial')
    assert fill_with['narrative_beats']['pattern'] == 'three_takeaways'
    assert fill_with['narrative_beats']['beats'][0]['headline'] == '保持专注'

    # 3. Knowledge collection template without upstream beats -> deterministic fallback populates narrative_beats
    resolved = resolve_narrative_beats(
        pkg_plain,
        template_id='knowledge_card_v2',
        title_lines=['为什么 90% 的团队卡在交付？'],
        cues=[
            {'start': 0.0, 'end': 4.0, 'text': '90% 的团队把时间花在了重复沟通上'},
            {'start': 4.0, 'end': 8.0, 'text': '建立清晰契约能节省一半成本'},
        ],
        duration=8.0,
        collection='knowledge',
        archetype='big_number',
    )
    assert resolved is not None
    assert resolved['pattern'] == 'big_number'
    assert len(resolved['beats']) >= 2

    # 4. MetaSpec(extra='forbid') remains strictly intact
    with pytest.raises(ValidationError):
        MetaSpec(unknown_extra_field='boom')

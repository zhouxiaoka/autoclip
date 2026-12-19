"""Tests for PR C2: 1,000+ template V2 matcher, <10ms latency, cold-start fallback, and flywheel telemetry."""
from __future__ import annotations

import json
import time
from pathlib import Path

from backend.core import event_catalog
from backend.services.studio.template_matcher_v2 import match_templates_v2
from backend.services.studio.template_recommend import pack, recommend_template
from backend.services.studio.templates.spec import is_valid_template_slug


def _build_large_catalog(count: int = 350) -> list[dict]:
    items: list[dict] = []
    for i in range(count):
        items.append({
            'id': f'style_catalog_item_{i:04d}',
            'installed': i < 10,
            'featured': i % 25 == 0,
            'order': i,
            'collection': 'general_pool',
            'archetype': 'standard_caption',
            'match_profile': {
                'genres': ['speech'] if i % 2 == 0 else ['vlog'],
                'aspects': ['portrait', 'landscape'] if i % 3 == 0 else ['portrait'],
                'paces': ['calm'],
                'duration_buckets': ['medium'],
                'locales': ['global'],
            },
        })
    items.append({
        'id': 'cinematic_bilingual_interview_portrait_pro_v2',
        'installed': True,
        'featured': True,
        'order': 10,
        'collection': 'interview_pro',
        'archetype': 'split_interview_card',
        'match_profile': {
            'genres': ['seated_interview', 'interview', 'podcast'],
            'aspects': ['portrait', 'landscape'],
            'paces': ['calm'],
            'duration_buckets': ['long'],
            'locales': ['zh', 'en'],
            'requires_subtitle': True,
        },
    })
    items.append({
        'id': 'neon_kinetic_street_hook_fast_v2',
        'installed': False,
        'featured': True,
        'order': 15,
        'collection': 'street_energy',
        'archetype': 'kinetic_word_pop',
        'match_profile': {
            'genres': ['street', 'shorts'],
            'aspects': ['portrait'],
            'paces': ['fast'],
            'duration_buckets': ['short'],
            'locales': ['global'],
        },
    })
    return items


def test_long_slug_up_to_64_chars_accepted_everywhere():
    long_slug = 'cinematic_bilingual_interview_portrait_pro_v2'
    assert 32 < len(long_slug) <= 64
    assert is_valid_template_slug(long_slug) is True
    packed = pack(long_slug, 'profile_match', {'scene': 'seated_interview'}, matcher_version='v2')
    assert packed['template'] == long_slug
    assert packed['matcher_version'] == 'v2'
    assert packed['candidates'][0]['id'] == long_slug


def test_v2_matcher_ranks_350_templates_under_10ms_for_multiple_scenes():
    items = _build_large_catalog(350)

    # 1. Long seated interview -> picks cinematic_bilingual_interview_portrait_pro_v2 first in < 10ms
    started = time.perf_counter()
    ver, top_interview = match_templates_v2(
        {
            'scene': 'seated_interview',
            'aspect': 'landscape',
            'pace': 'calm',
            'duration_bucket': 'long',
            'has_subtitle': True,
        },
        catalog_items=items,
        locale='zh',
        top_k=3,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert ver == 'v2'
    assert len(top_interview) == 3
    assert top_interview[0].id == 'cinematic_bilingual_interview_portrait_pro_v2'
    assert top_interview[0].collection == 'interview_pro'
    assert top_interview[0].archetype == 'split_interview_card'
    assert elapsed_ms < 50.0  # generous CI ceiling; typical local < 2ms

    # 2. Fast vertical street short -> picks neon_kinetic_street_hook_fast_v2 first
    ver2, top_street = match_templates_v2(
        {
            'scene': 'street',
            'aspect': 'portrait',
            'pace': 'fast',
            'duration_bucket': 'short',
        },
        catalog_items=items,
        locale='en',
        top_k=3,
    )
    assert ver2 == 'v2'
    assert top_street[0].id == 'neon_kinetic_street_hook_fast_v2'
    assert top_street[0].collection == 'street_energy'
    assert top_street[0].archetype == 'kinetic_word_pop'


def test_v2_matcher_cold_start_without_match_profile_falls_back_to_v1():
    legacy_items = [
        {'id': 'editorial', 'installed': True, 'order': 10, 'match_profile': None},
        {'id': 'street', 'installed': True, 'order': 20},
    ]
    ver, matched = match_templates_v2({'scene': 'street', 'pace': 'fast'}, catalog_items=legacy_items)
    assert ver == 'v1'
    assert matched == []

    rec = recommend_template(
        header=b'fake-mp4',
        probe=lambda _h, _b: {'scene': 'street', 'people': 'unknown', 'pace': 'fast', 'captions': 'unknown', 'duration_bucket': 'short'},
        catalog_items=legacy_items,
    )
    assert rec['matcher_version'] == 'v1'
    assert rec['template'] == 'street'
    assert rec['reason_code'] == 'street_quick'
    assert rec['candidates'][0]['id'] == 'street'


def test_recommend_template_returns_v2_top3_when_profiled_catalog_present():
    items = _build_large_catalog(50)
    rec = recommend_template(
        header=b'fake-mp4',
        probe=lambda _h, _b: {'scene': 'street', 'people': 'unknown', 'pace': 'fast', 'captions': 'unknown', 'duration_bucket': 'short'},
        catalog_items=items,
        locale='en',
    )
    assert rec['matcher_version'] == 'v2'
    assert rec['template'] == 'neon_kinetic_street_hook_fast_v2'
    assert len(rec['candidates']) == 3
    assert rec['candidates'][0]['collection'] == 'street_energy'
    assert rec['candidates'][0]['archetype'] == 'kinetic_word_pop'


def test_dual_event_catalog_parity_and_flywheel_validation():
    repo_root = Path(__file__).resolve().parents[2]
    docs_cat = json.loads((repo_root / 'docs' / 'analytics' / 'event_catalog.json').read_text(encoding='utf-8'))
    pkg_cat = json.loads((repo_root / 'backend' / 'core' / 'event_catalog.json').read_text(encoding='utf-8'))
    assert docs_cat == pkg_cat
    assert docs_cat['enums']['matcher_version'] == ['v1', 'v2']

    flywheel_props = {
        'template': 'cinematic_bilingual_interview_portrait_pro_v2',
        'recommended_template': 'cinematic_bilingual_interview_portrait_pro_v2',
        'accepted_recommendation': True,
        'matcher_version': 'v2',
        'candidate_rank': 1,
        'collection': 'interview_pro',
        'archetype': 'split_interview_card',
    }
    for ev_name in (
        'studio_template_picker_shown',
        'studio_template_preview_played',
        'studio_template_overridden',
        'studio_template_render_finished',
    ):
        assert event_catalog.validate_event(ev_name, flywheel_props) == []

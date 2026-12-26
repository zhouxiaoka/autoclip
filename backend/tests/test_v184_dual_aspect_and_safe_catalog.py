"""Regression & contract tests for v1.8.4 dual-aspect templates and safe catalog publishing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1.studio_routes import editor_export, templates as templates_route
from backend.services.studio import template_choice, template_recommend
from backend.services.studio.models import Draft, ImportOptions, Scene
from backend.services.studio.templates import catalog


# ---------------------------------------------------------------------------
# 1. Dual-aspect template dispatch contract (landscape_template + html_template)
# ---------------------------------------------------------------------------


def test_import_options_accepts_dual_aspect_templates_and_stays_backwards_compatible():
    legacy = ImportOptions(platforms=['douyin'], html_template='editorial')
    assert legacy.html_template == 'editorial'
    assert legacy.landscape_template is None

    dual = ImportOptions(
        platforms=['douyin', 'bilibili'],
        html_template='editorial',
        landscape_template='editorial_landscape',
    )
    assert dual.html_template == 'editorial'
    assert dual.landscape_template == 'editorial_landscape'


def test_selected_template_for_aspect_zero_conflict_dispatch():
    features = {'pkg_templates_v1': True}

    # Case A: Both portrait & landscape templates provided -> each variant gets its own template
    gen_dual = {
        'features': features,
        'html_template': 'editorial',
        'landscape_template': 'editorial_landscape',
    }
    assert template_choice.selected_template_for_aspect(gen_dual, 'portrait') == 'editorial'
    assert template_choice.selected_template_for_aspect(gen_dual, 'landscape') == 'editorial_landscape'
    assert template_choice.selected_template_for_aspect(gen_dual, 'original') == 'editorial_landscape'

    # Case B: Only portrait html_template provided on mixed platforms -> landscape safely falls back (no aspect_mismatch)
    gen_portrait_only = {
        'features': features,
        'html_template': 'editorial',
    }
    assert template_choice.selected_template_for_aspect(gen_portrait_only, 'portrait') == 'editorial'
    assert template_choice.selected_template_for_aspect(gen_portrait_only, 'landscape') is None
    assert template_choice.selected_template_for_aspect(gen_portrait_only, 'original') is None

    # Case C: Landscape-only template passed in html_template -> portrait safely falls back, landscape uses it
    gen_landscape_in_html = {
        'features': features,
        'html_template': 'editorial_landscape',
    }
    assert template_choice.selected_template_for_aspect(gen_landscape_in_html, 'landscape') == 'editorial_landscape'
    assert template_choice.selected_template_for_aspect(gen_landscape_in_html, 'portrait') is None

    # Case D: Explicit classic for landscape overrides landscape-capable html_template
    gen_classic_land = {
        'features': features,
        'html_template': 'editorial_landscape',
        'landscape_template': 'classic',
    }
    assert template_choice.selected_template_for_aspect(gen_classic_land, 'landscape') is None


def test_manual_draft_template_respects_aspect_and_editor_export_accepts_landscape():
    state = {
        'plan': {'overrides': {}},
        'generation': {
            'html_template': 'editorial',
            'landscape_template': 'editorial_landscape',
        },
    }
    assert template_choice.manual_draft_template(state, aspect='portrait') == 'editorial'
    assert template_choice.manual_draft_template(state, aspect='landscape') == 'editorial_landscape'

    draft = Draft(
        id='draft_land_1',
        title='横屏测试',
        aspect='landscape',
        html_template='editorial_landscape',
        scenes=[Scene(id='s1', start=0.0, end=12.0, label='开场')],
    )
    assert draft.html_template == 'editorial_landscape'
    assert editor_export._variant_template_supports_aspect({'html_template': draft.html_template}, draft.aspect) is True
    assert editor_export._variant_template_supports_aspect({'html_template': 'editorial'}, 'landscape') is False


# ---------------------------------------------------------------------------
# 2. template-recommend(aspect='landscape') & catalog aspects/featured/order
# ---------------------------------------------------------------------------


def _sample_mixed_catalog() -> list[dict]:
    return [
        {
            'id': 'editorial',
            'installed': True,
            'featured': True,
            'order': 10,
            'aspects': ['portrait'],
            'match_profile': {
                'aspects': ['portrait'],
                'formats': {'talking_head': 1.0, 'duo_interview': 1.0},
                'language_fit': ['zh', 'en', 'bilingual'],
                'energy': 'calm',
                'ordinary_footage_verified': True,
            },
        },
        {
            'id': 'editorial_landscape',
            'installed': True,
            'featured': True,
            'order': 15,
            'aspects': ['landscape'],
            'match_profile': {
                'aspects': ['landscape'],
                'formats': {'talking_head': 0.9, 'duo_interview': 0.9},
                'language_fit': ['zh', 'en', 'bilingual'],
                'energy': 'calm',
                'ordinary_footage_verified': True,
            },
        },
        {
            'id': 'studio_luxe_16x9',
            'installed': False,
            'featured': True,
            'order': 12,
            'aspects': ['landscape'],
            'collection': 'landscape_pro',
            'archetype': 'interview_16x9',
            'match_profile': {
                'aspects': ['landscape'],
                'formats': {'duo_interview': 1.0, 'talking_head': 0.95},
                'language_fit': ['zh', 'bilingual'],
                'energy': 'calm',
                'ordinary_footage_verified': True,
            },
        },
    ]


def test_recommend_template_landscape_only_returns_landscape_templates():
    mixed = _sample_mixed_catalog()
    res = template_recommend.recommend_template(
        url='https://www.bilibili.com/video/BV1xx411c7mD',
        locale='zh-CN',
        aspect='landscape',
        catalog_items=mixed,
    )
    assert res['template'] in ('editorial_landscape', 'studio_luxe_16x9')
    cand_ids = [c['id'] for c in res['candidates']]
    assert cand_ids
    assert 'editorial' not in cand_ids
    assert 'street' not in cand_ids

    # Fallback with empty catalog still returns built-in landscape template (never portrait-only editorial)
    fb = template_recommend.recommend_template(
        url='https://www.bilibili.com/video/BV1xx411c7mD',
        locale='zh-CN',
        aspect='landscape',
        catalog_items=[],
    )
    assert fb['template'] == 'editorial_landscape'
    assert all(c['id'] in ('editorial_landscape', 'classic') for c in fb['candidates'])

    # Portrait recommendation never returns landscape-only templates
    res_p = template_recommend.recommend_template(
        url='https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        locale='en-US',
        aspect='portrait',
        catalog_items=mixed,
    )
    assert res_p['template'] == 'editorial'
    assert 'editorial_landscape' not in [c['id'] for c in res_p['candidates']]
    assert 'studio_luxe_16x9' not in [c['id'] for c in res_p['candidates']]


def test_template_recommend_route_accepts_aspect_and_validates():
    app = FastAPI()
    app.include_router(templates_route.router, prefix='/api/v1/studio')
    client = TestClient(app)

    resp = client.post(
        '/api/v1/studio/template-recommend',
        data={'url': 'https://www.bilibili.com/video/BV1xx411c7mD', 'locale': 'zh-CN', 'aspect': 'landscape'},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body['template'] != 'editorial'
    assert body['template'] != 'street'

    bad = client.post(
        '/api/v1/studio/template-recommend',
        data={'url': 'https://www.bilibili.com/video/BV1xx411c7mD', 'aspect': 'ultrawide'},
    )
    assert bad.status_code == 422


def test_catalog_list_template_items_exposes_normalized_aspects_featured_and_order():
    payload = catalog.list_template_items(include_remote=False)
    by_id = {item['id']: item for item in payload['templates']}

    assert by_id['editorial_landscape']['aspects'] == ['landscape']
    assert by_id['classic']['aspects'] == ['portrait', 'landscape', 'square']
    for portrait_id in ('editorial', 'street', 'news', 'cinema'):
        assert by_id[portrait_id]['aspects'] == ['portrait']
    for item in payload['templates']:
        assert isinstance(item['featured'], bool)
        assert isinstance(item['order'], int)
        assert isinstance(item['aspects'], list) and item['aspects']


# ---------------------------------------------------------------------------
# 3. Safe incremental merge in scripts/template_factory.py (protects 270 remote)
# ---------------------------------------------------------------------------


def _load_template_factory():
    repo_root = Path(__file__).resolve().parents[2]
    scripts_dir = str(repo_root / 'scripts')
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import template_factory

    return template_factory


def test_template_factory_incremental_merge_preserves_270_remote_entries(tmp_path: Path):
    tf = _load_template_factory()
    base_url = 'https://github.com/zhouxiaoka/autoclip/releases/download/templates-catalog'
    dummy_sha = 'a' * 64

    existing_templates = [
        {
            'id': f'remote_pack_{idx:03d}',
            'version': '1.0.0',
            'name': {'zh': f'远程模板 {idx}', 'en': f'Remote Pack {idx}'},
            'category': 'editorial',
            'order': 100 + idx,
            'sha256': dummy_sha,
            'download_url': f'{base_url}/remote_pack_{idx:03d}-1.0.0.zip',
            'size_bytes': 12345,
            'aspects': ['portrait'],
        }
        for idx in range(270)
    ]
    # Add 1 existing landscape template that will be updated by local dist-templates
    existing_templates.append(
        {
            'id': 'studio_luxe_16x9',
            'version': '1.0.0',
            'name': {'zh': '影棚轻奢', 'en': 'Studio Luxe'},
            'category': 'editorial',
            'order': 20,
            'sha256': 'b' * 64,
            'download_url': f'{base_url}/studio_luxe_16x9-1.0.0.zip',
            'size_bytes': 20000,
            'aspects': ['landscape'],
        }
    )
    existing_catalog = {
        'schema_version': 1,
        'catalog_revision': 7,
        'updated_at': '2026-12-20T00:00:00+00:00',
        'templates': existing_templates,
        'overrides': {'editorial': {'featured': True}},
        'removed_ids': ['deprecated_old'],
    }
    existing_path = tmp_path / 'existing_catalog.json'
    existing_path.write_text(json.dumps(existing_catalog), encoding='utf-8')

    dist_dir = tmp_path / 'dist-templates'
    dist_dir.mkdir()
    # Local update for studio_luxe_16x9 (v1.1.0) + 1 brand-new landscape template
    (dist_dir / 'studio_luxe_16x9-1.1.0.entry.json').write_text(
        json.dumps({
            'id': 'studio_luxe_16x9',
            'version': '1.1.0',
            'name': {'zh': '影棚轻奢 Pro', 'en': 'Studio Luxe Pro'},
            'category': 'editorial',
            'order': 12,
            'featured': True,
            'aspects': ['landscape'],
            'sha256': 'c' * 64,
            'archive_file': 'studio_luxe_16x9-1.1.0.zip',
            'size_bytes': 22000,
        }),
        encoding='utf-8',
    )
    (dist_dir / 'silicon_briefing_16x9-1.0.0.entry.json').write_text(
        json.dumps({
            'id': 'silicon_briefing_16x9',
            'version': '1.0.0',
            'name': {'zh': '硅谷简报', 'en': 'Silicon Briefing'},
            'category': 'news',
            'order': 14,
            'featured': True,
            'aspects': ['landscape'],
            'sha256': 'd' * 64,
            'archive_file': 'silicon_briefing_16x9-1.0.0.zip',
            'size_bytes': 19000,
        }),
        encoding='utf-8',
    )

    out_path = tmp_path / 'merged_catalog.json'
    rc = tf.main([
        'build-catalog',
        str(dist_dir),
        '--base-url',
        base_url,
        '--merge-existing',
        str(existing_path),
        '--out',
        str(out_path),
    ])
    assert rc == 0

    merged = json.loads(out_path.read_text(encoding='utf-8'))
    assert merged['catalog_revision'] == 8
    assert merged['overrides']['editorial']['featured'] is True
    assert merged['removed_ids'] == ['deprecated_old']
    assert len(merged['templates']) == 272

    by_id = {t['id']: t for t in merged['templates']}
    assert all(f'remote_pack_{idx:03d}' in by_id for idx in range(270))
    assert by_id['remote_pack_000']['sha256'] == dummy_sha
    assert by_id['studio_luxe_16x9']['version'] == '1.1.0'
    assert by_id['studio_luxe_16x9']['aspects'] == ['landscape']
    assert by_id['studio_luxe_16x9']['featured'] is True
    assert by_id['silicon_briefing_16x9']['aspects'] == ['landscape']


def test_template_factory_anti_shrink_guard():
    tf = _load_template_factory()
    base_url = 'https://github.com/zhouxiaoka/autoclip/releases/download/templates-catalog'
    entry = catalog.CatalogEntry(
        id='dup_tpl',
        version='1.0.0',
        name={'zh': '重复', 'en': 'Dup'},
        sha256='e' * 64,
        download_url=f'{base_url}/dup_tpl-1.0.0.zip',
    )
    # Simulate an existing manifest whose template count exceeds merged unique IDs
    existing = catalog.CatalogManifest(
        schema_version=1,
        templates=[entry, entry],
    )
    with pytest.raises(ValueError, match='Refusing to shrink template catalog'):
        tf.merge_catalog_manifests(existing, [], allow_shrink=False)

    allowed = tf.merge_catalog_manifests(existing, [], allow_shrink=True)
    assert len(allowed.templates) == 1


def test_template_factory_merge_existing_missing_file_raises(tmp_path: Path):
    tf = _load_template_factory()
    dist_dir = tmp_path / 'dist'
    dist_dir.mkdir()
    missing = tmp_path / 'does_not_exist.json'
    out_path = tmp_path / 'out.json'
    with pytest.raises(SystemExit, match='Existing catalog not found'):
        tf.main([
            'build-catalog',
            str(dist_dir),
            '--base-url',
            'https://github.com/zhouxiaoka/autoclip/releases/download/templates-catalog',
            '--merge-existing',
            str(missing),
            '--out',
            str(out_path),
        ])


def test_add_confirmed_drafts_preserves_rescreen_landscape_template():
    from backend.services.studio import jobs as studio_jobs

    data = {
        'drafts': [],
        'plan': {'overrides': {'html_template': 'editorial', 'landscape_template': 'editorial_landscape'}},
        'generation': {'html_template': 'editorial', 'landscape_template': 'editorial_landscape'},
        'attempts': [],
    }
    drafts = [
        {'id': 'd_land', 'aspect': 'landscape', 'layout': 'fit', 'html_template': 'editorial_landscape', 'origin': 'content'},
        {'id': 'd_port', 'aspect': 'portrait', 'layout': 'fit', 'origin': 'content'},
    ]
    studio_jobs._add_confirmed_drafts(data, drafts)
    by_id = {d['id']: d for d in data['drafts']}
    assert by_id['d_land']['html_template'] == 'editorial_landscape'
    assert by_id['d_port']['html_template'] == 'editorial'


def test_recommend_template_landscape_respects_hidden_editorial_landscape(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        catalog,
        'list_template_items',
        lambda **kwargs: {'templates': [{'id': 'classic', 'aspects': ['portrait', 'landscape', 'square']}]},
    )
    res = template_recommend.recommend_template(
        url='https://www.bilibili.com/video/BV1xx411c7mD',
        locale='zh-CN',
        aspect='landscape',
        catalog_items=[],
    )
    assert res['template'] == 'classic'

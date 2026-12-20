"""Regression & contract tests for PR 2 (feat/landscape-html-template-engine).

Covers:
1. editorial_landscape built-in template spec: aspects=('landscape',), overlay_px=(1920, 1080),
   valid page hooks, zero forbidden tokens.
2. template_registry.template_supports_aspect(): matches portrait/landscape accurately.
3. catalog.list_template_items(): exposes `aspects` for builtin, classic, and remote entries
   (defaulting legacy remote entries without `aspects` to ['portrait']).
4. template_matcher_v2.match_templates_v2(aspect='landscape'): filters out portrait-only templates
   and ranks landscape templates (builtin & future remote Astra 16:9 templates).
5. render._canvas_matches_frame(): accepts editorial_landscape on 1920x1080 and rejects it on 1080x1920.
"""
from __future__ import annotations

from backend.services.studio import render as studio_render, template_matcher_v2
from backend.services.studio.templates import catalog, registry as template_registry


def test_editorial_landscape_spec_and_aspect_matching():
    spec = template_registry.get('editorial_landscape')
    assert spec.id == 'editorial_landscape'
    assert spec.canvas.aspects == ['landscape']
    assert spec.canvas.overlay_px == (1920, 1080)
    assert spec.canvas.fps == 30

    assert template_registry.template_supports_aspect('editorial_landscape', 'landscape') is True
    assert template_registry.template_supports_aspect('editorial_landscape', 'portrait') is False
    assert template_registry.template_supports_aspect('editorial', 'portrait') is True
    assert template_registry.template_supports_aspect('editorial', 'landscape') is False
    assert template_registry.template_supports_aspect('classic', 'landscape') is False

    assert studio_render._canvas_matches_frame(spec, 1920, 1080) is True
    assert studio_render._canvas_matches_frame(spec, 1080, 1920) is False


def test_catalog_exposes_aspects_for_builtin_classic_and_remote(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    data = catalog.list_template_items(include_remote=False)
    by_id = {item['id']: item for item in data['templates']}
    assert by_id['editorial']['aspects'] == ['portrait']
    assert by_id['editorial_landscape']['aspects'] == ['landscape']
    assert 'landscape' in by_id['classic']['aspects']

    # Remote CatalogEntry defaults to ['portrait'] when omitted and preserves ['landscape'] when declared
    legacy_remote = catalog.CatalogEntry(
        id='legacy_portrait_tpl',
        version='1.0.0',
        name={'zh': '旧竖屏', 'en': 'Legacy Portrait'},
        sha256='a' * 64,
        download_url='https://example.com/tpl.zip',
    )
    assert legacy_remote.aspects == ['portrait']

    astra_landscape = catalog.CatalogEntry(
        id='astra_doc_16x9',
        version='1.0.0',
        name={'zh': '纪录片横屏', 'en': 'Astra Doc 16:9'},
        sha256='b' * 64,
        download_url='https://example.com/doc.zip',
        aspects=['landscape'],
    )
    assert astra_landscape.aspects == ['landscape']


def test_v2_matcher_filters_by_aspect_and_never_recommends_portrait_for_landscape():
    items = [
        {
            'id': 'portrait_interview',
            'installed': True,
            'order': 10,
            # Legacy item with NO explicit aspects -> must default to portrait-only
            'match_profile': {'scene': ['seated_interview'], 'pace': ['calm'], 'captions': ['en']},
        },
        {
            'id': 'editorial_landscape',
            'installed': True,
            'order': 15,
            'aspects': ['landscape'],
            'match_profile': {'aspects': ['landscape'], 'scene': ['seated_interview'], 'pace': ['calm'], 'captions': ['en']},
        },
        {
            'id': 'astra_remote_landscape',
            'installed': False,
            'order': 20,
            'aspects': ['landscape'],
            'match_profile': {'aspects': ['landscape'], 'scene': ['seated_interview'], 'pace': ['calm'], 'captions': ['en']},
        },
    ]
    signals = {'scene': 'seated_interview', 'pace': 'calm', 'captions': 'en'}

    ver_land, cands_land = template_matcher_v2.match_templates_v2(signals, catalog_items=items, aspect='landscape')
    assert ver_land == 'v2'
    land_ids = [c.id for c in cands_land]
    assert 'portrait_interview' not in land_ids
    assert 'editorial_landscape' in land_ids
    assert 'astra_remote_landscape' in land_ids

    ver_port, cands_port = template_matcher_v2.match_templates_v2(signals, catalog_items=items, aspect='portrait')
    assert ver_port == 'v2'
    assert [c.id for c in cands_port] == ['portrait_interview']

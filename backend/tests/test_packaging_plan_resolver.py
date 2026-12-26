"""Regression tests for PR C1: PackagingPlanResolver & template metadata contracts."""
from __future__ import annotations

import itertools
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services.studio.packaging_plan import PackagingPlan, PackagingPlanResolver
from backend.services.studio.templates import catalog, registry


def test_packaging_plan_exhaustive_invariants():
    """No combination of template, Labs flags, or aspect may double-burn captions or stack motion engines."""
    templates = [None, 'classic', 'editorial', 'depth_billboard']
    overlays = [False, True]
    aspects = ['portrait', 'landscape', 'original']
    subtitles = [False, True]
    motion_v3s = [False, True]
    automotions = [False, True]
    degradeds = [False, True]
    policies = [None, 'self_contained', 'allow_motion_v3', 'allow_automotion']

    for tpl, ov, aspect, subs, mv3, am, deg, pol in itertools.product(
        templates, overlays, aspects, subtitles, motion_v3s, automotions, degradeds, policies
    ):
        plan = PackagingPlanResolver.resolve(
            html_template=tpl,
            overlay_active=ov,
            aspect=aspect,
            subtitles_enabled=subs,
            motion_v3_enabled=mv3,
            automotion_enabled=am,
            degraded_plain_render=deg,
            template_motion_policy=pol,
        )
        # Invariant 1: never double-burn captions
        assert not (plan.burn_classic_subtitles and plan.burn_automotion_captions)
        # Invariant 2: never run two motion channels (no triple re-encode)
        assert not (plan.allow_motion_v3 and plan.allow_automotion)
        # Invariant 3: HTML template caption ownership suppresses both classic and AutoMotion burns
        if plan.caption_owner == 'html_template':
            assert plan.burn_classic_subtitles is False
            assert plan.burn_automotion_captions is False
        # Invariant 4: needs_reencode matches motion_channel != 'none'
        assert plan.needs_reencode == (plan.motion_channel != 'none')
        # Invariant 5: round-trip serialization preserves exact plan
        assert PackagingPlan.from_dict(plan.to_dict()) == plan


def test_html_template_with_automotion_and_motion_v3_never_double_burns():
    # Default HTML template (self_contained) suppresses both motion_v3 and AutoMotion
    plan = PackagingPlanResolver.resolve(
        html_template='editorial',
        overlay_active=True,
        aspect='portrait',
        subtitles_enabled=True,
        motion_v3_enabled=True,
        automotion_enabled=True,
    )
    assert plan.caption_owner == 'html_template'
    assert plan.motion_channel == 'none'
    assert plan.needs_reencode is False
    assert plan.allow_motion_v3 is False
    assert plan.allow_automotion is False
    assert plan.burn_classic_subtitles is False
    assert plan.burn_automotion_captions is False

    # Opt-in allow_automotion lets AutoMotion add B-roll/motion WITHOUT double-burning captions
    opt_in = PackagingPlanResolver.resolve(
        html_template='editorial',
        overlay_active=True,
        aspect='portrait',
        subtitles_enabled=True,
        motion_v3_enabled=True,
        automotion_enabled=True,
        template_motion_policy='allow_automotion',
    )
    assert opt_in.caption_owner == 'html_template'
    assert opt_in.motion_channel == 'automotion'
    assert opt_in.needs_reencode is True
    assert opt_in.allow_automotion is True
    assert opt_in.allow_motion_v3 is False
    assert opt_in.burn_automotion_captions is False
    assert opt_in.burn_classic_subtitles is False


def test_classic_with_automotion_and_motion_v3_arbitration():
    # Classic + AutoMotion -> AutoMotion owns captions and motion; classic burn & motion_v3 suppressed
    am_plan = PackagingPlanResolver.resolve(
        html_template='classic',
        overlay_active=False,
        aspect='portrait',
        subtitles_enabled=True,
        motion_v3_enabled=True,
        automotion_enabled=True,
    )
    assert am_plan.caption_owner == 'automotion'
    assert am_plan.motion_channel == 'automotion'
    assert am_plan.needs_reencode is True
    assert am_plan.allow_automotion is True
    assert am_plan.allow_motion_v3 is False
    assert am_plan.burn_classic_subtitles is False
    assert am_plan.burn_automotion_captions is True

    # Classic + AutoMotion with subtitles disabled -> no caption burn anywhere
    am_no_sub = PackagingPlanResolver.resolve(
        html_template=None,
        overlay_active=False,
        aspect='landscape',
        subtitles_enabled=False,
        motion_v3_enabled=False,
        automotion_enabled=True,
    )
    assert am_no_sub.caption_owner == 'automotion'
    assert am_no_sub.burn_automotion_captions is False
    assert am_no_sub.burn_classic_subtitles is False

    # Classic + Motion Spec v3 (AutoMotion off) on portrait -> classic burn + motion_v3
    mv3_plan = PackagingPlanResolver.resolve(
        html_template='classic',
        overlay_active=False,
        aspect='portrait',
        subtitles_enabled=True,
        motion_v3_enabled=True,
        automotion_enabled=False,
    )
    assert mv3_plan.caption_owner == 'classic_burn'
    assert mv3_plan.motion_channel == 'motion_v3'
    assert mv3_plan.allow_motion_v3 is True
    assert mv3_plan.allow_automotion is False
    assert mv3_plan.burn_classic_subtitles is True


def test_render_export_post_packaging_respects_resolver_for_html_vs_classic(tmp_path, monkeypatch):
    """End-to-end boundary test on render_export._render post-packaging hook."""
    from backend.services import labs_settings
    from backend.services.studio import jobs as studio_jobs
    from backend.services.studio.automotion import studio_bridge
    from backend.services.studio.jobs_parts import render_export

    project_dir = tmp_path / 'proj-1'
    out_dir = project_dir / 'output' / 'studio'
    out_dir.mkdir(parents=True)
    src_video = project_dir / 'input.mp4'
    src_video.write_bytes(b'fake-mp4')

    store_data = {
        'generation': {'features': {}},
        'jobs': [
            {'job_id': 'job-html', 'status': 'queued'},
            {'job_id': 'job-classic', 'status': 'queued'},
        ],
    }

    def fake_change(_pid, mutate):
        mutate(store_data)

    monkeypatch.setattr(labs_settings, 'is_automotion_enabled', lambda: True)
    monkeypatch.setattr(studio_jobs.store, 'directory', lambda _pid: project_dir)
    monkeypatch.setattr(studio_jobs.store, 'read', lambda _pid: store_data)
    monkeypatch.setattr(studio_jobs.store, 'change', fake_change)
    monkeypatch.setattr(studio_jobs, 'source', lambda _pid: src_video)
    monkeypatch.setattr(studio_jobs, 'monotonic', lambda: 100.0)
    monkeypatch.setattr(render_export.project_cancellation, 'checkpoint', lambda *_a, **_kw: None)

    am_calls: list[dict] = []

    def fake_apply_automotion(mp4_path, srt_path, **kwargs):
        am_calls.append({'mp4': mp4_path, 'srt': srt_path, **kwargs})
        return mp4_path, {'automotion_enabled': True, 'automotion_fallback': False}

    monkeypatch.setattr(studio_bridge, 'apply_automotion_post_packaging', fake_apply_automotion)

    draft = SimpleNamespace(
        title='Test Clip',
        aspect='portrait',
        subtitles=True,
        language='zh',
        scenes=[],
        packaging=None,
    )

    # Case 1: Active HTML template ('editorial') -> AutoMotion MUST NOT run (no double-burn!)
    html_mp4 = out_dir / 'job-html.mp4'
    html_mp4.write_bytes(b'rendered-html')
    monkeypatch.setattr(
        studio_jobs,
        'render_draft',
        lambda *_a, **_kw: {
            'title': 'Test Clip',
            'duration': 15.0,
            'width': 1080,
            'height': 1920,
            'warnings': [],
            'outro_applied': False,
            'packaging_plan': PackagingPlanResolver.resolve(
                html_template='editorial',
                overlay_active=True,
                aspect='portrait',
                subtitles_enabled=True,
                automotion_enabled=True,
            ).to_dict(),
        },
    )

    render_export._render('proj-1', draft, 'job-html', html_template='editorial', brand_outro=False)
    assert am_calls == [], 'AutoMotion must not double-run on self-contained HTML template'
    html_job = next(j for j in store_data['jobs'] if j['job_id'] == 'job-html')
    assert html_job['status'] == 'completed'
    assert html_job['result']['packaging_plan']['caption_owner'] == 'html_template'
    assert html_job['result']['packaging_plan']['motion_channel'] == 'none'

    # Case 2: Classic render -> AutoMotion MUST run with burn_captions=True
    classic_mp4 = out_dir / 'job-classic.mp4'
    classic_mp4.write_bytes(b'rendered-classic')
    monkeypatch.setattr(
        studio_jobs,
        'render_draft',
        lambda *_a, **_kw: {
            'title': 'Test Clip',
            'duration': 15.0,
            'width': 1080,
            'height': 1920,
            'warnings': [],
            'outro_applied': False,
            'packaging_plan': PackagingPlanResolver.resolve(
                html_template=None,
                overlay_active=False,
                aspect='portrait',
                subtitles_enabled=True,
                automotion_enabled=True,
            ).to_dict(),
        },
    )
    render_export._render('proj-1', draft, 'job-classic', html_template=None, brand_outro=False)
    assert len(am_calls) == 1
    assert am_calls[0]['mp4'] == classic_mp4
    assert am_calls[0]['burn_captions'] is True
    classic_job = next(j for j in store_data['jobs'] if j['job_id'] == 'job-classic')
    assert classic_job['status'] == 'completed'
    assert classic_job['result']['packaging_plan']['caption_owner'] == 'automotion'
    assert classic_job['result']['packaging_plan']['motion_channel'] == 'automotion'


def test_render_export_prefers_polished_source_subtitle_over_resolved(tmp_path, monkeypatch):
    """Curated bilingual/polished/translated captions must outrank the generic resolver result."""
    from backend.services import labs_settings
    from backend.services.studio import jobs as studio_jobs, source_resolver
    from backend.services.studio.automotion import studio_bridge
    from backend.services.studio.jobs_parts import render_export
    from backend.services.studio.models import Draft, Scene

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path / 'data'))
    project_dir = tmp_path / 'proj-priority'
    out_dir = project_dir / 'output' / 'studio'
    out_dir.mkdir(parents=True)
    src_video = project_dir / 'input.mp4'
    src_video.write_bytes(b'fake-mp4')
    raw_srt = project_dir / 'raw' / 'input.srt'
    raw_srt.parent.mkdir()
    raw_srt.write_text('1\n00:00:00,000 --> 00:00:05,000\nraw\n', encoding='utf-8')
    polished = project_dir / 'polished.srt'
    polished.write_text('1\n00:00:00,000 --> 00:00:05,000\npolished\n', encoding='utf-8')
    store_data = {'generation': {'features': {}}, 'jobs': [{'job_id': 'job-priority', 'status': 'queued'}]}

    def fake_change(_pid, mutate):
        mutate(store_data)

    monkeypatch.setattr(labs_settings, 'is_automotion_enabled', lambda: True)
    monkeypatch.setattr(studio_jobs.store, 'directory', lambda _pid: project_dir)
    monkeypatch.setattr(studio_jobs.store, 'read', lambda _pid: store_data)
    monkeypatch.setattr(studio_jobs.store, 'change', fake_change)
    monkeypatch.setattr(studio_jobs, 'source', lambda _pid: src_video)
    monkeypatch.setattr(studio_jobs, 'monotonic', lambda: 100.0)
    monkeypatch.setattr(studio_jobs, '_design_covers', lambda *a: None)
    monkeypatch.setattr(studio_jobs, '_sync_variant_status', lambda *a: None)
    monkeypatch.setattr(render_export.project_cancellation, 'checkpoint', lambda *_a, **_kw: None)
    monkeypatch.setattr(source_resolver, 'resolve_subtitle', lambda *a, **k: raw_srt)

    seen = []
    def fake_apply_automotion(mp4_path, srt_path, **kwargs):
        seen.append(srt_path)
        return mp4_path, {'automotion_enabled': True, 'automotion_fallback': False}

    monkeypatch.setattr(studio_bridge, 'apply_automotion_post_packaging', fake_apply_automotion)
    (out_dir / 'job-priority.mp4').write_bytes(b'rendered')
    draft = Draft(id='d1', title='t', scenes=[Scene(id='s1', start=0, end=5)], language='zh')
    monkeypatch.setattr(
        studio_jobs,
        'render_draft',
        lambda *_a, **_kw: {
            'title': 't', 'duration': 5.0, 'width': 1080, 'height': 1920,
            'warnings': [], 'outro_applied': False,
            'packaging_plan': PackagingPlanResolver.resolve(
                html_template=None, overlay_active=False, aspect='portrait',
                subtitles_enabled=True, automotion_enabled=True,
            ).to_dict(),
        },
    )
    render_export._render('proj-priority', draft, 'job-priority', brand_outro=False)
    assert len(seen) == 1 and seen[0].is_file()
    assert 'polished' in seen[0].read_text(encoding='utf-8')


def test_builtin_templates_keep_backwards_compat_and_catalog_forwards_match_profile(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path / 'data'))

    # 1. All built-in templates load cleanly with default motion_policy='self_contained'
    loaded_list = registry.list_loaded()
    assert len(loaded_list) >= 4
    for loaded in loaded_list:
        assert loaded.spec.motion_policy == 'self_contained'

    # 2. CatalogEntry parses both legacy JSON (no match_profile) and enriched JSON (with collection/archetype/match_profile)
    sha = 'a' * 64
    legacy_raw = {
        'id': 'legacy_tpl',
        'version': '1.0.0',
        'name': {'zh': '旧模板', 'en': 'Legacy'},
        'sha256': sha,
        'download_url': 'https://github.com/zhouxiaoka/autoclip/releases/download/templates-catalog/legacy_tpl-1.0.0.zip',
    }
    enriched_raw = {
        'id': 'ai_director_tpl',
        'version': '1.0.0',
        'name': {'zh': '知识图谱', 'en': 'Knowledge Graph'},
        'sha256': sha,
        'download_url': 'https://github.com/zhouxiaoka/autoclip/releases/download/templates-catalog-p2/ai_director_tpl-1.0.0.zip',
        'collection': 'knowledge_pro',
        'archetype': 'explainer_card',
        'match_profile': {
            'genres': ['explainer', 'podcast'],
            'density': 'high',
            'prefers_face': True,
        },
    }

    legacy_entry = catalog.CatalogEntry.model_validate(legacy_raw)
    assert legacy_entry.collection is None
    assert legacy_entry.archetype is None
    assert legacy_entry.match_profile is None

    enriched_entry = catalog.CatalogEntry.model_validate(enriched_raw)
    assert enriched_entry.collection == 'knowledge_pro'
    assert enriched_entry.archetype == 'explainer_card'
    assert enriched_entry.match_profile == {
        'genres': ['explainer', 'podcast'],
        'density': 'high',
        'prefers_face': True,
    }

    # 3. list_template_items() forwards collection, archetype, and match_profile to frontend
    manifest = catalog.CatalogManifest(schema_version=1, templates=[legacy_entry, enriched_entry])
    catalog._write_cached_catalog(manifest, etag='"v-c1"')

    listed = catalog.list_template_items(include_remote=True)
    by_id = {item['id']: item for item in listed['templates']}

    assert by_id['legacy_tpl']['collection'] is None
    assert by_id['legacy_tpl']['archetype'] is None
    assert by_id['legacy_tpl']['match_profile'] is None

    assert by_id['ai_director_tpl']['collection'] == 'knowledge_pro'
    assert by_id['ai_director_tpl']['archetype'] == 'explainer_card'
    assert by_id['ai_director_tpl']['match_profile'] == {
        'genres': ['explainer', 'podcast'],
        'density': 'high',
        'prefers_face': True,
    }
    assert 'collection' in by_id['classic']
    assert 'archetype' in by_id['classic']
    assert 'match_profile' in by_id['classic']

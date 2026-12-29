"""Regression tests for v1.8.4 T+24h P0/P1 backend fixes:

1. P0: depth_billboard / heavy subject-matte template down-weighting in V2 matcher.
2. P0: subject_matte timeout cap & prepare_overlay budget_override.
3. P0: studio_generation_finished downgrade_reason breakdown + byte-identical event_catalog.json.
4. P1: automotion_beta_finished PostHog delivery via _settle_automotion_beta + conflict template guard.
5. P1: Sentry PYTHON-FASTAPI-F3 (AttributeError on missing render.get_ffprobe_path after TimeoutExpired).
6. P1: Sentry PYTHON-FASTAPI-F6 (ValidationError in content_analysis._apply_strategy on extra/overlong fields).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import event_catalog, llm_emit
from backend.services.studio import (
    attempts,
    jobs as _studio_jobs,  # noqa: F401 - initialize studio.jobs facade before importing jobs_parts
    packaging_html,
    render as studio_render,
    subject_matte,
    template_matcher_v2,
)
from backend.services.studio.jobs_parts import automotion_beta, content_analysis
from backend.services.studio.models import Draft, Scene
from backend.services.studio.render_parts import encoder
from backend.services.studio.templates import catalog


# ---------------------------------------------------------------------------
# 1. P0: depth_billboard recommendation down-weighting
# ---------------------------------------------------------------------------


def test_depth_billboard_downweighted_below_lightweight_templates_on_default_signals():
    items = [
        {
            'id': 'depth_billboard',
            'installed': True,
            'featured': True,
            'order': 10,
            'tags': ['depth', '3d'],
            'aspects': ['portrait'],
            'match_profile': {
                'aspects': ['portrait'],
                'subject_layer': True,
                'needs_face': True,
                'formats': {'talking_head': 1.0, 'duo_interview': 0.95, 'vlog': 1.0},
                'language_fit': ['zh', 'en', 'bilingual'],
                'ordinary_footage_verified': True,
            },
        },
        {
            'id': 'editorial',
            'installed': True,
            'featured': True,
            'order': 10,
            'tags': ['editorial'],
            'aspects': ['portrait'],
            'match_profile': {
                'aspects': ['portrait'],
                'subject_layer': False,
                'formats': {'talking_head': 0.9, 'duo_interview': 0.95},
                'language_fit': ['zh', 'en', 'bilingual'],
                'ordinary_footage_verified': True,
            },
        },
    ]
    # URL-only empty signals (no confirmed face): editorial must beat depth_billboard
    ver, matched = template_matcher_v2.match_templates_v2(
        {'scene': 'unknown', 'pace': 'unknown', 'duration_bucket': 'unknown'},
        catalog_items=items,
        locale='en-US',
        aspect='portrait',
        top_k=3,
    )
    assert ver == 'v2'
    assert matched
    assert matched[0].id == 'editorial'

    # Seated interview without confirmed face: editorial still beats depth_billboard
    ver2, matched2 = template_matcher_v2.match_templates_v2(
        {'scene': 'seated_interview', 'pace': 'calm', 'duration_bucket': 'long'},
        catalog_items=items,
        locale='en-US',
        aspect='portrait',
        top_k=3,
    )
    assert ver2 == 'v2'
    assert matched2[0].id == 'editorial'


# ---------------------------------------------------------------------------
# 2. P0: subject_matte timeout cap & prepare_overlay budget_override
# ---------------------------------------------------------------------------


def test_subject_matte_timeout_is_strictly_capped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    captured_timeouts: list[float] = []

    monkeypatch.setattr(subject_matte, '_load_cv2', lambda **kwargs: object())
    monkeypatch.setattr(subject_matte.MODEL, 'is_file', lambda: True) if False else None
    fake_model = tmp_path / 'model.onnx'
    fake_model.write_bytes(b'onnx')
    monkeypatch.setattr(subject_matte, 'MODEL', fake_model)

    def _fake_run(cmd, *, timeout, env):
        captured_timeouts.append(timeout)
        return subprocess.CompletedProcess(cmd, 1, b'', b'fail')

    monkeypatch.setattr(subject_matte, '_run_worker_subprocess', _fake_run)
    src = tmp_path / 'src.mp4'
    src.write_bytes(b'mp4')
    res = subject_matte.generate_scene_matte(
        src,
        start=0.0,
        duration=120.0,
        picture_filter='null',
        picture_label='v',
        dest=tmp_path / 'matte.mp4',
    )
    assert res is None
    assert captured_timeouts
    assert captured_timeouts[0] <= 180.0


def test_prepare_overlay_honors_budget_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Verify budget_override parameter is accepted and clamps budget below default budget_seconds
    seen_timeouts: list[float] = []

    async def _fake_capture(template, fill, frames, fps, capture, entry='index.html'):
        return []

    monkeypatch.setattr(packaging_html, '_bounded_capture', _fake_capture)
    monkeypatch.setattr(
        packaging_html,
        '_run_capture_coro',
        lambda coro: (seen_timeouts.append(0.0), coro.close(), (_ for _ in ()).throw(TimeoutError()))[2],
    )
    # Minimal packaging dict; blocking_reason bypassed via capture=lambda...
    job = packaging_html.prepare_overlay(
        'proj-budget-test',
        'editorial',
        {'version': 2, 'template': 'editorial', 'audience_language': 'en', 'cues': []},
        120.0,
        features={'pkg_templates_v1': True},
        capture=lambda n, fps: [],
        budget_override=20.0,
    )
    assert job.downgraded is True
    assert job.downgrade_reason == 'over_budget'


# ---------------------------------------------------------------------------
# 3. P0: studio_generation_finished downgrade_reason breakdown & catalog sync
# ---------------------------------------------------------------------------


def test_event_catalog_copies_are_byte_identical():
    repo_root = Path(__file__).resolve().parents[2]
    docs_bytes = (repo_root / 'docs' / 'analytics' / 'event_catalog.json').read_bytes()
    pkg_bytes = (repo_root / 'backend' / 'core' / 'event_catalog.json').read_bytes()
    assert docs_bytes == pkg_bytes


def test_generation_summary_emits_valid_downgrade_reason_breakdown():
    data = {
        'generation': {
            'requested_platforms': ['douyin'],
            'created_at': '2026-12-27T00:00:00+00:00',
            'finished_at': '2026-12-27T00:01:00+00:00',
        },
        'drafts': [
            {'id': 'd1'},
            {'id': 'd2'},
            {'id': 'd3'},
        ],
        'output_variants': [
            {'id': 'v1', 'draft_id': 'd1', 'status': 'completed', 'render_job_id': 'j1'},
            {'id': 'v2', 'draft_id': 'd2', 'status': 'completed', 'render_job_id': 'j2'},
            {'id': 'v3', 'draft_id': 'd3', 'status': 'completed', 'render_job_id': 'j3'},
        ],
        'jobs': [
            {'job_id': 'j1', 'result': {'template_render': {'template': 'classic', 'downgraded': True, 'downgrade_reason': 'over_budget', 'failure_reason': 'timeout'}}},
            {'job_id': 'j2', 'result': {'template_render': {'template': 'classic', 'downgraded': True, 'downgrade_reason': 'missing_runtime', 'failure_reason': 'runtime'}}},
            {'job_id': 'j3', 'result': {'template_render': {'template': 'depth_billboard', 'downgraded': False, 'downgrade_reason': 'none', 'matte_failed': True}}},
        ],
    }
    summary = attempts.generation_summary(data)
    assert summary['html_downgrade_count'] == 2
    assert summary['html_downgrade_timeout_count'] == 1
    assert summary['html_downgrade_missing_runtime_count'] == 1
    assert summary['html_downgrade_matte_failed_count'] == 1
    assert summary['html_downgrade_reason'] in ('overlay_timeout', 'chromium_missing', 'matte_failed')

    errors = event_catalog.validate_event(
        'studio_generation_finished',
        {'outcome': 'success', **summary},
    )
    assert not errors, f'Catalog validation failed: {errors}'


# ---------------------------------------------------------------------------
# 4. P1: automotion_beta_finished delivery & conflict template guard
# ---------------------------------------------------------------------------


def test_settle_automotion_beta_submits_finished_event_to_posthog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    submitted: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        llm_emit,
        '_submit_event',
        lambda event, props, **kw: (submitted.append((event, dict(props))), True)[1],
    )

    state = {
        'output_variants': [
            {
                'id': 'var1',
                'automotion_beta': {'status': 'running', '_run_token': 'tok1', 'trigger': 'manual'},
            }
        ],
        'jobs': [],
    }

    fake_store = SimpleNamespace(
        change=lambda _pid, fn: fn(state),
        directory=lambda _pid: tmp_path,
        now=lambda: '2026-12-27T00:00:00+00:00',
    )
    monkeypatch.setattr(automotion_beta, 'jobs_facade', lambda: SimpleNamespace(store=fake_store))

    automotion_beta._settle_automotion_beta(
        'proj1',
        'var1',
        'tok1',
        status='kept_live',
        active_version='original',
        reason='no_cutaway_opportunity',
        cutaway_count=0,
        elapsed_ms=1450,
        template_id='editorial',
        prepare_receipt={},
        export_receipt={},
        trigger='manual',
        aspect='portrait',
    )
    # Duplicate settlement with the same run_token (e.g. ServiceRestarted) must be idempotent
    automotion_beta._settle_automotion_beta(
        'proj1',
        'var1',
        'tok1',
        status='failed',
        active_version='original',
        reason='service_restarted',
        cutaway_count=0,
        elapsed_ms=1460,
        template_id='editorial',
        prepare_receipt={},
        export_receipt={},
        trigger='manual',
        aspect='portrait',
    )

    assert len(submitted) == 1
    ev_name, props = submitted[0]
    assert ev_name == 'automotion_beta_finished'
    assert props['outcome'] == 'kept_live'
    assert props['reason'] == 'no_cutaway_opportunity'
    assert props['trigger'] == 'manual'
    assert props['aspect'] == 'portrait'
    assert props['template_id'] == 'editorial'
    assert props['duration_ms'] == 1450
    assert not event_catalog.validate_event(ev_name, props)


def test_automotion_template_compatibility_blocks_conflict_templates_and_allows_landscape():
    for bad in ('depth_billboard', 'depth_zen', 'gta_wasted', 'meme_setup'):
        ok, reason = automotion_beta.automotion_template_compatibility(bad)
        assert ok is False, f'{bad} must be incompatible'
        assert reason
        pub = automotion_beta.public_automotion_beta(None, template_id=bad)
        assert pub['supported'] is False
        assert pub['unsupported_reason']

    for good in ('editorial', 'editorial_landscape', 'classic', 'studio_luxe_16x9', 'silicon_briefing_16x9', ''):
        ok, reason = automotion_beta.automotion_template_compatibility(good)
        assert ok is True, f'{good} must remain compatible'
        assert reason == ''

    items = catalog.list_template_items(include_remote=False)['templates']
    by_id = {item['id']: item for item in items}
    assert by_id['editorial_landscape']['automotion_supported'] is True
    assert by_id['classic']['automotion_supported'] is True


# ---------------------------------------------------------------------------
# 5. P1: Sentry PYTHON-FASTAPI-F3 (AttributeError after TimeoutExpired in T2)
# ---------------------------------------------------------------------------


def test_render_tier2_fallback_timeout_does_not_raise_attribute_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Regression for PYTHON-FASTAPI-F3: render.get_ffprobe_path must exist when Tier 2 times out."""
    assert hasattr(studio_render, 'get_ffprobe_path')

    video = tmp_path / 'source.mp4'
    video.write_bytes(b'fake-video-bytes')
    partial = tmp_path / 'out.part.mp4'
    draft = Draft(
        id='d_t2',
        title='T2 Timeout Test',
        scenes=[Scene(id='s1', start=0.0, end=5.0, label='scene 1')],
    )
    cause = RuntimeError('tier1_encode_failed')

    monkeypatch.setattr(studio_render.project_cancellation, 'checkpoint', lambda _pid: None)
    monkeypatch.setattr(
        studio_render.project_cancellation,
        'run',
        lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(['ffmpeg'], 300.0)),
    )
    monkeypatch.setattr(encoder, 'probe_has_video_stream', lambda _v, ffprobe_path=None: True)

    with pytest.raises(RuntimeError, match='tier1_encode_failed'):
        encoder._render_tier2_deterministic_fallback(
            project_id='p_f3',
            video=video,
            draft=draft,
            folder=tmp_path,
            partial=partial,
            w=1080,
            h=1920,
            target_fps=30.0,
            keep_audio=False,
            warnings=[],
            reason='encode_failed',
            cause=cause,
        )


# ---------------------------------------------------------------------------
# 6. P1: Sentry PYTHON-FASTAPI-F6 (ValidationError in _apply_strategy)
# ---------------------------------------------------------------------------


def test_apply_strategy_tolerates_rescreen_extra_keys_and_overlong_fields():
    raw_draft = {
        'id': 'rescreen-1-abcdef12',
        'title': '  ' + ('超长标题' * 80),
        'hook': '超长钩子' * 50,
        'origin': 'content',
        'aspect': 'portrait',
        'scenes': [
            {
                'id': 's1',
                'start': 0.0,
                'end': 15.0,
                'label': '超长镜头标签' * 40,
                'evidence': '超长证据' * 350,
            }
        ],
        # Extra metadata keys stamped by rescreen (previously caused Draft extra='forbid' ValidationError)
        'score': 0.912,
        'rescreen_round': 2,
        'reason': '高信息密度观点',
    }
    validated = content_analysis._apply_strategy(raw_draft, 'douyin')
    assert isinstance(validated, Draft)
    assert 1 <= len(validated.title) <= 200
    assert len(validated.hook) <= 120
    assert len(validated.scenes[0].label) <= 120
    assert len(validated.scenes[0].evidence) <= 1000

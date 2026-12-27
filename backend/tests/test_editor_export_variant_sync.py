"""Editor re-exports must promote their completed render onto the linked output variant.

Without updating `output_variants` on completion, returning to StudioResults or clicking
Publish after editing a clip keeps playing/downloading the stale pre-edit `render_job_id`
(or its stale AutoMotion enhanced copy), and Publish fails with a mismatched variant job.
"""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api.v1 import studio as studio_api
from backend.core.database import get_db
from backend.services.studio import jobs, store
from backend.services.studio.models import Draft, Packaging, Scene


@pytest.fixture
def studio_env(tmp_path, monkeypatch):
    project_dir = tmp_path / 'projects' / 'p1'
    (project_dir / 'raw').mkdir(parents=True, exist_ok=True)
    (project_dir / 'raw' / 'input.mp4').write_bytes(b'fake-video-bytes')
    monkeypatch.setattr(store, 'directory', lambda pid: tmp_path / 'projects' / pid)
    monkeypatch.setattr(studio_api, 'project_or_404', lambda pid, db: SimpleNamespace(id=pid, processing_config={}))
    monkeypatch.setattr(studio_api, 'validate_draft', lambda pid, draft: None)
    monkeypatch.setattr(jobs, 'sync_project_completion', lambda pid: None)
    app = FastAPI()
    app.include_router(studio_api.router, prefix='/studio')
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(close=lambda: None)
    return TestClient(app), project_dir


def _edited_draft(revision: int = 2, *, html_template: str | None = 'editorial', title: str = 'Edited Title') -> Draft:
    return Draft(
        id='d1',
        title=title,
        revision=revision,
        aspect='portrait',
        layout='crop',
        html_template=html_template,
        scenes=[Scene(id='s1', start=0, end=1)],
        subtitles=True,
        packaging=Packaging(
            template='interview_zh',
            audience_language='zh',
            title_lines=[title],
            captions_enabled=True,
            cues=[{'start': 0.1, 'end': 0.9, 'text': '已修改的字幕'}],
        ),
    )


def _initial_variant(
    *,
    variant_id: str = 'v1',
    render_job_id: str = 'job-old',
    draft_revision: int = 1,
    html_template: str | None = 'editorial',
    automotion_beta: dict | None = None,
) -> dict:
    variant = {
        'id': variant_id,
        'draft_id': 'd1',
        'draft_revision': draft_revision,
        'strategy_id': 'douyin',
        'strategy_version': 1,
        'branding': {'outro_enabled': True},
        'status': 'completed',
        'render_job_id': render_job_id,
    }
    if html_template is not None:
        variant['html_template'] = html_template
    if automotion_beta is not None:
        variant['automotion_beta'] = automotion_beta
    return variant


def test_completed_editor_reexport_promotes_output_variant_and_clears_stale_automotion(studio_env, monkeypatch):
    client, root = studio_env
    submitted = []
    monkeypatch.setattr(jobs, 'render_executor', SimpleNamespace(submit=lambda *a, **kw: submitted.append((a, kw))))
    auto_scheduled = []
    monkeypatch.setattr(jobs, 'automotion_auto_executor', SimpleNamespace(submit=lambda *a, **kw: auto_scheduled.append((a, kw))))

    old_job = {
        'job_id': 'job-old',
        'draft_id': 'd1',
        'revision': 1,
        'title': 'Original Title',
        'status': 'completed',
        'created_at': '2026-12-26T00:00:00Z',
    }
    stale_automotion = {
        'status': 'enhanced',
        'stage': '',
        'trigger': 'auto',
        'active_version': 'enhanced',
        'enhanced_job_id': 'am-old-job',
        'reason': 'ok',
        'cutaway_count': 2,
        'elapsed_ms': 1200,
        'template_id': 'editorial',
    }
    variant = _initial_variant(html_template='editorial', automotion_beta=stale_automotion)
    draft = _edited_draft(revision=2, html_template='street')
    store.write('p1', {
        'drafts': [draft.model_dump()],
        'jobs': [old_job],
        'output_variants': [variant],
        'generation': {'status': 'completed', 'auto_start': True},
    })

    # While queued, the previous completed variant output stays untouched.
    resp = client.post('/studio/p1/drafts/d1/export', json={'revision': 2, 'variant_id': 'v1'})
    assert resp.status_code == 200, resp.text
    new_job_id = resp.json()['job_id']
    assert new_job_id != 'job-old'
    assert 'editor_variant_id' not in resp.json()
    assert 'editor_variant_ids' not in resp.json()

    mid_variant = store.read('p1')['output_variants'][0]
    assert mid_variant['render_job_id'] == 'job-old'
    assert mid_variant['draft_revision'] == 1

    # Simulate render finishing on disk and settling via _sync_variant_status.
    out_mp4 = root / 'output' / 'studio' / f'{new_job_id}.mp4'
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    out_mp4.write_bytes(b'x' * 2048)

    def mark_done(data):
        job = next(j for j in data['jobs'] if j['job_id'] == new_job_id)
        job.update(status='completed', percent=100, result={'duration': 1.0, 'width': 1080, 'height': 1920})

    store.change('p1', mark_done)
    jobs._sync_variant_status('p1', new_job_id, 'completed')

    updated = store.read('p1')['output_variants'][0]
    assert updated['render_job_id'] == new_job_id
    assert updated['draft_revision'] == 2
    assert updated['status'] == 'completed'
    assert updated['html_template'] == 'street'
    assert 'automotion_beta' not in updated
    # Editor re-exports must not re-trigger initial progressive AutoMotion scheduling.
    assert auto_scheduled == []


def test_failed_or_cancelled_editor_reexport_preserves_previous_completed_variant(studio_env, monkeypatch):
    client, _root = studio_env
    monkeypatch.setattr(jobs, 'render_executor', SimpleNamespace(submit=lambda *a, **kw: None))
    stale_automotion = {
        'status': 'enhanced',
        'active_version': 'enhanced',
        'enhanced_job_id': 'am-old-job',
    }
    variant = _initial_variant(automotion_beta=stale_automotion)
    draft = _edited_draft(revision=2)
    store.write('p1', {
        'drafts': [draft.model_dump()],
        'jobs': [{'job_id': 'job-old', 'draft_id': 'd1', 'revision': 1, 'status': 'completed'}],
        'output_variants': [variant],
    })

    resp = client.post('/studio/p1/drafts/d1/export', json={'revision': 2, 'variant_id': 'v1'})
    assert resp.status_code == 200
    failed_job_id = resp.json()['job_id']

    def mark_failed(data):
        next(j for j in data['jobs'] if j['job_id'] == failed_job_id).update(status='failed', error='render failed')

    store.change('p1', mark_failed)
    jobs._sync_variant_status('p1', failed_job_id, 'failed', 'render failed')

    preserved = store.read('p1')['output_variants'][0]
    assert preserved['render_job_id'] == 'job-old'
    assert preserved['draft_revision'] == 1
    assert preserved['status'] == 'completed'
    assert preserved['automotion_beta']['enhanced_job_id'] == 'am-old-job'


def test_clean_source_export_never_overwrites_packaged_output_variant(studio_env, monkeypatch):
    client, _root = studio_env
    monkeypatch.setattr(jobs, 'render_executor', SimpleNamespace(submit=lambda *a, **kw: None))
    variant = _initial_variant()
    draft = _edited_draft(revision=2)
    store.write('p1', {
        'drafts': [draft.model_dump()],
        'jobs': [{'job_id': 'job-old', 'draft_id': 'd1', 'revision': 1, 'status': 'completed'}],
        'output_variants': [variant],
    })

    resp = client.post('/studio/p1/drafts/d1/export', json={'revision': 2, 'variant_id': 'v1', 'clean_source': True})
    assert resp.status_code == 200
    clean_job_id = resp.json()['job_id']

    def mark_done(data):
        next(j for j in data['jobs'] if j['job_id'] == clean_job_id).update(status='completed', percent=100)

    store.change('p1', mark_done)
    jobs._sync_variant_status('p1', clean_job_id, 'completed')

    preserved = store.read('p1')['output_variants'][0]
    assert preserved['render_job_id'] == 'job-old'
    assert preserved['draft_revision'] == 1


def test_older_revision_completion_never_rolls_back_newer_output_variant(studio_env, monkeypatch):
    _client, _root = studio_env
    monkeypatch.setattr(jobs, 'automotion_auto_executor', SimpleNamespace(submit=lambda *a, **kw: None))
    variant = _initial_variant(render_job_id='job-v3', draft_revision=3, html_template='street')
    store.write('p1', {
        'drafts': [_edited_draft(revision=3, html_template='street').model_dump()],
        'jobs': [
            {
                'job_id': 'job-v2-slow',
                'draft_id': 'd1',
                'revision': 2,
                'status': 'completed',
                'html_template': 'editorial',
                'editor_variant_ids': ['v1'],
            },
            {
                'job_id': 'job-v3',
                'draft_id': 'd1',
                'revision': 3,
                'status': 'completed',
                'html_template': 'street',
            },
        ],
        'output_variants': [variant],
    })

    jobs._sync_variant_status('p1', 'job-v2-slow', 'completed')

    kept = store.read('p1')['output_variants'][0]
    assert kept['render_job_id'] == 'job-v3'
    assert kept['draft_revision'] == 3
    assert kept['html_template'] == 'street'


def test_switching_to_classic_in_editor_clears_variant_html_template_on_completion(studio_env, monkeypatch):
    client, _root = studio_env
    monkeypatch.setattr(jobs, 'render_executor', SimpleNamespace(submit=lambda *a, **kw: None))
    variant = _initial_variant(html_template='editorial')
    draft = _edited_draft(revision=2, html_template='classic')
    store.write('p1', {
        'drafts': [draft.model_dump()],
        'jobs': [{'job_id': 'job-old', 'draft_id': 'd1', 'revision': 1, 'status': 'completed'}],
        'output_variants': [variant],
    })

    resp = client.post('/studio/p1/drafts/d1/export', json={'revision': 2, 'variant_id': 'v1'})
    assert resp.status_code == 200
    classic_job_id = resp.json()['job_id']

    def mark_done(data):
        next(j for j in data['jobs'] if j['job_id'] == classic_job_id).update(status='completed', percent=100)

    store.change('p1', mark_done)
    jobs._sync_variant_status('p1', classic_job_id, 'completed')

    updated = store.read('p1')['output_variants'][0]
    assert updated['render_job_id'] == classic_job_id
    assert updated['draft_revision'] == 2
    assert 'html_template' not in updated

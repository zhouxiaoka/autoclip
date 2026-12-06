"""v1.7.0 Patch PR 1 tests: durable production checkpoint resume & local job_budget rescue."""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.core import job_budget
from backend.services.studio import jobs, production_checkpoint, restart_recovery, store


def _seed_running_project(tmp_path: Path, project_id: str, *, with_srt: bool = False) -> Path:
    root = store.directory(project_id)
    (root / 'raw').mkdir(parents=True, exist_ok=True)
    (root / 'metadata').mkdir(parents=True, exist_ok=True)
    video = root / 'raw' / 'input.mp4'
    video.write_bytes(b'x' * 512)
    if with_srt:
        (root / 'raw' / 'input.srt').write_text(
            '1\n00:00:01,000 --> 00:00:18,000\nFirst highlight sentence with key insight.\n\n'
            '2\n00:00:20,000 --> 00:00:42,000\nSecond highlight sentence explaining conclusion.\n',
            encoding='utf-8',
        )
    store.write(project_id, {
        'drafts': [],
        'events': [],
        'jobs': [],
        'output_variants': [],
        'generation': {'status': 'production', 'auto_start': True, 'requested_platforms': ['douyin']},
        'analysis': {'status': 'running', 'phase': 'production', 'run_id': 'run-1', 'instance': store.INSTANCE},
    })
    return video


def test_local_llm_budget_widened_to_60m_and_scales_above_30m(monkeypatch):
    monkeypatch.delenv('AUTOCLIP_CLIP_JOB_BUDGET_SEC', raising=False)
    monkeypatch.delenv('AUTOCLIP_LOCAL_CLIP_JOB_BUDGET_SEC', raising=False)
    assert job_budget.LOCAL_CLIP_JOB_BUDGET_SEC == 60 * 60
    assert job_budget.LOCAL_MAX_HARD_BUDGET_SEC == 180 * 60
    assert job_budget.clip_job_budget_seconds(local=True, source_duration_sec=1200) == 60 * 60
    scaled_45m = job_budget.clip_job_budget_seconds(local=True, source_duration_sec=2700)
    assert 60 * 60 < scaled_45m <= 180 * 60
    # Cloud default and scaling remain untouched
    assert job_budget.clip_job_budget_seconds(local=False, source_duration_sec=1800) == 20 * 60


def test_production_checkpoint_roundtrip_and_skips_content_drafts_on_resume(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    pid = 'proj-ckpt-1'
    video = _seed_running_project(tmp_path, pid)
    plan = {'content_type': 'talk', 'recommended_analysis': 'subtitle', 'preferences': {'goal': 'content', 'language': 'zh'}}
    drafts_in = [{'id': 'base-1', 'title': 'LLM Pick 1', 'scenes': [{'id': 's1', 'start': 1.0, 'end': 25.0}]}]

    assert production_checkpoint.save_production_checkpoint(pid, video, plan, base_drafts=drafts_in, events=[{'id': 'e1'}]) is True
    loaded = production_checkpoint.load_production_checkpoint(pid, video, plan)
    assert loaded is not None
    assert loaded[0][0]['id'] == 'base-1'
    assert loaded[1] == [{'id': 'e1'}]

    # Nonexistent source paths must never save or reuse unverified basename-only checkpoints
    missing_video = tmp_path / 'does_not_exist.mp4'
    assert production_checkpoint.save_production_checkpoint('proj-missing-src', missing_video, plan, base_drafts=drafts_in) is False
    assert production_checkpoint.load_production_checkpoint('proj-missing-src', missing_video, plan) is None

    # Plan mismatch invalidates reuse
    other_plan = {**plan, 'preferences': {'goal': 'promo', 'language': 'zh'}}
    assert production_checkpoint.load_production_checkpoint(pid, video, other_plan) is None

    # _initial_derive reuses checkpoint without invoking _content_drafts
    monkeypatch.setattr(jobs, '_content_drafts', lambda *a, **k: pytest.fail('must reuse checkpoint instead of re-calling LLM'))
    monkeypatch.setattr(jobs, '_source_has_burned_subtitles', lambda *a, **k: False)
    monkeypatch.setattr(jobs, '_apply_framing', lambda _pid, val, *a, **k: (val, None))
    monkeypatch.setattr(jobs, '_prefetch_packaging', lambda *a, **k: None)
    monkeypatch.setattr(jobs, '_posts_for', lambda *a, **k: {})
    monkeypatch.setattr(jobs, '_apply_packaging', lambda _pid, val, *a, **k: val)

    derived, variants, events, _cov = jobs._initial_derive(
        pid, plan, video, {'requested_platforms': ['douyin']}, ['douyin'], {'outro_enabled': False}, []
    )
    assert len(derived) == 1 and len(variants) == 1
    assert derived[0]['title'] == 'LLM Pick 1'
    assert events == [{'id': 'e1'}]


def test_job_budget_exceeded_salvages_checkpoint_drafts_and_dispatches_render(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    pid = 'proj-budget-ckpt'
    video = _seed_running_project(tmp_path, pid)
    plan = {'content_type': 'talk', 'recommended_analysis': 'subtitle', 'preferences': {'goal': 'content'}}
    production_checkpoint.save_production_checkpoint(
        pid, video, plan,
        base_drafts=[{'id': 'b1', 'title': 'Saved Before Timeout', 'scenes': [{'id': 's1', 'start': 2.0, 'end': 22.0}]}],
    )

    dispatched: list[str] = []
    monkeypatch.setattr(jobs, 'source', lambda _pid: video)
    monkeypatch.setattr(jobs, '_initial_derive', lambda *a, **k: (_ for _ in ()).throw(job_budget.JobDurationExceeded()))
    monkeypatch.setattr(jobs, '_dispatch_pending_variants', lambda p: dispatched.append(p))
    monkeypatch.setattr(jobs, 'capture_studio_exception', lambda *a, **k: pytest.fail('rescued job_budget must not fail'))
    monkeypatch.setattr(jobs, 'mark_project', lambda *a, **k: None)

    jobs._auto_generate(pid, plan)

    after = store.read(pid)
    assert dispatched == [pid]
    assert after['generation']['status'] == 'rendering'
    assert after['generation']['budget_rescued'] is True
    assert after['generation']['budget_rescue_source'] == 'checkpoint'
    assert len(after['output_variants']) == 1
    assert after['drafts'][0]['title'] == 'Saved Before Timeout'


def test_job_budget_exceeded_without_checkpoint_falls_back_to_local_srt_slicer(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    pid = 'proj-budget-srt'
    video = _seed_running_project(tmp_path, pid, with_srt=True)
    plan = {'content_type': 'talk', 'recommended_analysis': 'subtitle', 'preferences': {'goal': 'content'}}

    dispatched: list[str] = []
    monkeypatch.setattr(jobs, 'source', lambda _pid: video)
    monkeypatch.setattr(jobs, '_initial_derive', lambda *a, **k: (_ for _ in ()).throw(job_budget.JobDurationExceeded()))
    monkeypatch.setattr(jobs, '_dispatch_pending_variants', lambda p: dispatched.append(p))
    monkeypatch.setattr(jobs, 'mark_project', lambda *a, **k: None)

    jobs._auto_generate(pid, plan)

    after = store.read(pid)
    assert dispatched == [pid]
    assert after['generation']['status'] == 'rendering'
    assert after['generation']['budget_rescued'] is True
    assert after['generation']['budget_rescue_source'] == 'local_fallback'
    assert len(after['drafts']) >= 1
    assert after['drafts'][0]['origin'] == 'local-budget-rescue'


def test_auto_resume_also_covers_subtitle_and_analyze_interrupted_phases(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from backend.models.base import Base
    from backend.models.project import Project, ProjectStatus
    from backend.services.studio import preflight, readiness, shutdown_marker

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr('backend.core.database.SessionLocal', factory)

    pid = 'proj-sub-restart'
    root = store.directory(pid)
    (root / 'raw').mkdir(parents=True, exist_ok=True)
    (root / 'raw' / 'input.mp4').write_bytes(b'video-data')
    (root / 'metadata').mkdir(parents=True, exist_ok=True)
    store.write(pid, {
        'generation': {'status': 'production', 'auto_start': True, 'requested_platforms': ['douyin'], 'attempt_id': 't-sub1'},
        'analysis': {'status': 'running', 'phase': 'subtitle', 'run_id': 'run-sub', 'instance': 'dead' * 8},
        'attempts': [{'attempt_id': 't-sub1', 'flow_id': 'flow-sub', 'sequence': 1, 'kind': 'generation', 'trigger': 'initial', 'state': 'open', 'run_id': 'run-sub', 'causes': []}],
        'attempt_sequence': 1,
        'drafts': [], 'jobs': [], 'output_variants': [],
    })
    with factory() as db:
        db.add(Project(
            id=pid, name=pid, status=ProjectStatus.PROCESSING,
            processing_config={'smart_import': {'auto_start': True, 'platforms': ['douyin'], 'goal': 'content'}},
            project_metadata={},
        ))
        db.commit()

    recovered = restart_recovery.reconcile_interrupted_projects(factory)
    assert recovered == [pid]

    dispatched = []
    monkeypatch.setattr(readiness, 'ensure_analysis_usable', lambda: None)
    monkeypatch.setattr(preflight, 'check', lambda *_a, **_k: None)
    monkeypatch.setattr(jobs, 'inspect_project', lambda p, _prefs, url=None, browser=None, *, retry=None, **_k: dispatched.append((p, retry)) or 'r2')

    resumed = restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=factory)
    assert resumed == [pid]
    assert dispatched[0][1]['fresh'] is False
    engine.dispose()

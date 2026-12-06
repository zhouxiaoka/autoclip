"""Red-first regressions for bounded automatic resume after unexpected backend restart (Wave 1 1-1)."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.models.base import Base
from backend.models.project import Project, ProjectStatus
from backend.services.studio import attempts, store
from backend.services.studio.restart_recovery import reconcile_interrupted_projects

OLD = 'dead' * 8


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr('backend.core.database.SessionLocal', factory)
    yield factory
    engine.dispose()


def _seed_project(sessions, data, *, project_id='p1', auto=True, create_video=True):
    root = store.directory(project_id)
    (root / 'metadata').mkdir(parents=True, exist_ok=True)
    (root / 'metadata' / 'studio.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    if create_video:
        (root / 'raw').mkdir(parents=True, exist_ok=True)
        (root / 'raw' / 'input.mp4').write_bytes(b'fake-video-bytes')
    with sessions() as db:
        db.add(
            Project(
                id=project_id,
                name=project_id,
                status=ProjectStatus.PROCESSING,
                processing_config={'smart_import': {'auto_start': auto, 'platforms': ['douyin'], 'goal': 'content'}},
                project_metadata={},
            )
        )
        db.commit()


def _disk(project_id='p1'):
    return json.loads((store.directory(project_id) / 'metadata' / 'studio.json').read_text(encoding='utf-8'))


def _render_interrupted_state(*, instance=OLD, flow_id='flow-render-1'):
    return {
        'generation': {
            'status': 'rendering',
            'auto_start': True,
            'requested_platforms': ['douyin'],
            'attempt_id': 't-attemptrender001',
        },
        'analysis': {'status': 'running', 'phase': 'rendering', 'run_id': 'run-r1', 'instance': instance},
        'attempts': [
            {
                'attempt_id': 't-attemptrender001',
                'flow_id': flow_id,
                'sequence': 1,
                'kind': 'generation',
                'trigger': 'initial',
                'state': 'open',
                'run_id': 'run-r1',
                'causes': [],
            }
        ],
        'attempt_sequence': 1,
        'drafts': [{'id': 'd1', 'title': 't1'}, {'id': 'd2', 'title': 't2'}],
        'jobs': [
            {'job_id': 'j1', 'status': 'completed', 'instance': instance},
            {'job_id': 'j2', 'status': 'running', 'instance': instance},
        ],
        'output_variants': [
            {'id': 'v1', 'draft_id': 'd1', 'render_job_id': 'j1', 'status': 'completed', 'produced_by_attempt': 't-attemptrender001'},
            {'id': 'v2', 'draft_id': 'd2', 'render_job_id': 'j2', 'status': 'running', 'produced_by_attempt': 't-attemptrender001'},
        ],
    }


def _production_interrupted_state(*, instance=OLD, flow_id='flow-prod-1'):
    return {
        'generation': {
            'status': 'production',
            'auto_start': True,
            'requested_platforms': ['douyin'],
            'attempt_id': 't-attemptprod0001',
        },
        'analysis': {'status': 'running', 'phase': 'production', 'run_id': 'run-p1', 'instance': instance},
        'attempts': [
            {
                'attempt_id': 't-attemptprod0001',
                'flow_id': flow_id,
                'sequence': 1,
                'kind': 'generation',
                'trigger': 'initial',
                'state': 'open',
                'run_id': 'run-p1',
                'causes': [],
            }
        ],
        'attempt_sequence': 1,
        'drafts': [],
        'jobs': [],
        'output_variants': [],
    }


def test_auto_resume_resumes_interrupted_render_once_and_stops_crash_loop(sessions, monkeypatch):
    """Crash during rendering auto-resumes unfinished variants once (zero LLM), and never loops a second time."""
    from backend.services.studio import jobs, restart_recovery, shutdown_marker

    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()
    _seed_project(sessions, _render_interrupted_state())

    recovered = reconcile_interrupted_projects(sessions)
    assert recovered == ['p1']
    assert _disk()['generation']['error_code'] == 'service_restarted'
    assert _disk()['generation']['restart_reason'] == 'crash'

    render_calls = []

    def fake_retry_failed(project_id, retry=None):
        render_calls.append((project_id, retry))
        return 'run-resumed-1', []

    monkeypatch.setattr(jobs, 'retry_failed_variants', fake_retry_failed)
    monkeypatch.setattr('backend.services.studio.project_completion.sync_project_completion', lambda _pid: None)

    resumed = restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=sessions)
    assert resumed == ['p1']
    assert len(render_calls) == 1
    assert render_calls[0][1]['scope'] == 'failed_variants'
    assert render_calls[0][1]['parent_attempt_id'] == 't-attemptrender001'
    assert _disk()['auto_resume']['count'] == 1

    # Second crash on the same flow must NOT auto-resume again (strict crash-loop breaker).
    resumed_again = restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=sessions)
    assert resumed_again == []
    assert len(render_calls) == 1


def test_auto_resume_skips_explicit_user_quit(sessions, monkeypatch):
    """If the user intentionally quit the app (restart_reason == 'user_quit'), do NOT auto-resume."""
    from backend.services.studio import jobs, restart_recovery, shutdown_marker

    instance = 'ef' * 16
    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()
    assert shutdown_marker.mark('user_quit', instance)
    _seed_project(sessions, _render_interrupted_state(instance=instance))

    recovered = reconcile_interrupted_projects(sessions)
    assert recovered == ['p1']
    assert _disk()['generation']['restart_reason'] == 'user_quit'

    monkeypatch.setattr(jobs, 'retry_failed_variants', lambda *a, **k: pytest.fail('must not auto-resume user_quit'))
    monkeypatch.setattr(jobs, 'inspect_project', lambda *a, **k: pytest.fail('must not auto-resume user_quit'))

    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=sessions) == []


def test_durable_queue_project_is_not_double_dispatched_by_general_auto_resume(sessions, monkeypatch):
    from backend.services.studio import (
        jobs,
        preflight,
        readiness,
        restart_recovery,
        shutdown_marker,
    )

    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()
    _seed_project(sessions, _production_interrupted_state())
    with sessions() as db:
        project = db.get(Project, 'p1')
        project.processing_config = {
            **project.processing_config,
            'batch_import_queue': {'item_id': 'queue-item', 'batch_id': 'batch-one'},
        }
        db.commit()

    recovered = reconcile_interrupted_projects(sessions)
    assert recovered == ['p1']
    monkeypatch.setattr(readiness, 'ensure_analysis_usable', lambda: None)
    monkeypatch.setattr(preflight, 'check', lambda _inputs: None)
    monkeypatch.setattr(jobs, 'inspect_project', lambda *a, **k: pytest.fail('durable queue owns this dispatch'))
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=sessions) == []


def test_auto_resume_production_reuses_checkpoints_and_respects_readiness(sessions, monkeypatch):
    """Crash during production with local video & ready environment auto-requeues with fresh=False."""
    from backend.services.studio import (
        jobs,
        preflight,
        readiness,
        restart_recovery,
        shutdown_marker,
    )

    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()
    _seed_project(sessions, _production_interrupted_state())

    recovered = reconcile_interrupted_projects(sessions)
    assert recovered == ['p1']

    # 1. If readiness fails (e.g. broken API key), skip without burning auto_resume count.
    monkeypatch.setattr(readiness, 'ensure_analysis_usable', lambda: (_ for _ in ()).throw(RuntimeError('not ready')))
    assert restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=sessions) == []
    assert 'auto_resume' not in _disk()

    # 2. When readiness and preflight succeed, dispatch inspect_project with fresh=False.
    monkeypatch.setattr(readiness, 'ensure_analysis_usable', lambda: None)
    monkeypatch.setattr(preflight, 'check', lambda *_a, **_k: None)
    dispatched = []

    def fake_inspect(project_id, prefs, url=None, browser=None, *, retry=None, **_k):
        dispatched.append((project_id, url, retry))
        return 'run-auto-2'

    monkeypatch.setattr(jobs, 'inspect_project', fake_inspect)

    resumed = restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=sessions)
    assert resumed == ['p1']
    assert len(dispatched) == 1
    assert dispatched[0][1] is None
    assert dispatched[0][2]['fresh'] is False
    assert dispatched[0][2]['scope'] == 'project'
    assert _disk()['auto_resume']['count'] == 1


def test_auto_resume_caps_concurrent_projects_and_skips_missing_source(sessions, monkeypatch):
    """Caps resumed projects per startup at max_projects and skips URL-only projects missing local source."""
    from backend.services.studio import jobs, restart_recovery, shutdown_marker

    shutdown_marker._consumed.clear()
    shutdown_marker._restart_cached.clear()
    _seed_project(sessions, _render_interrupted_state(flow_id='f1'), project_id='p1', create_video=False)
    s2 = _render_interrupted_state(flow_id='f2')
    s2['generation']['started_at'] = '2026-12-05T01:00:00+00:00'
    s3 = _render_interrupted_state(flow_id='f3')
    s3['generation']['started_at'] = '2026-12-05T03:00:00+00:00'
    s4 = _render_interrupted_state(flow_id='f4')
    s4['generation']['started_at'] = '2026-12-05T02:00:00+00:00'
    _seed_project(sessions, s2, project_id='p2', create_video=True)
    _seed_project(sessions, s3, project_id='p3', create_video=True)
    _seed_project(sessions, s4, project_id='p4', create_video=True)

    recovered = reconcile_interrupted_projects(sessions)
    assert set(recovered) == {'p1', 'p2', 'p3', 'p4'}

    called = []
    monkeypatch.setattr(jobs, 'retry_failed_variants', lambda pid, retry=None: called.append(pid) or ('r', []))
    monkeypatch.setattr('backend.services.studio.project_completion.sync_project_completion', lambda _pid: None)

    resumed = restart_recovery.auto_resume_interrupted_projects(recovered, session_factory=sessions, max_projects=2)
    assert resumed == ['p3', 'p4']
    assert 'p1' not in resumed
    assert called == ['p3', 'p4']
    assert attempts.RETRYABLE_PARENT == ('failed', 'partial')

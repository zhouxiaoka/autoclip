"""Tests for zero-key 15s demo trial clip renderer (POST /api/v1/studio/trial-clip)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.v1.studio import router as studio_router
from backend.core.database import Base, get_db
from backend.core.failure_codes import UserFacingError
from backend.models.project import Project
from backend.services.studio import intelligence, jobs, store, trial_clip
from backend.services.studio.templates import catalog, registry


@pytest.fixture()
def db_session():
    engine = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session):
    app = FastAPI()
    app.include_router(studio_router, prefix='/api/v1/studio')

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_trial_clip_endpoint_skips_llm_and_dispatches_real_render(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(trial_clip, 'get_data_directory', lambda: tmp_path)
    monkeypatch.setattr(trial_clip, 'get_project_directory', lambda pid: tmp_path / 'projects' / pid)
    monkeypatch.setattr(trial_clip, 'check_heavy_job_disk_space', lambda _paths: None)
    monkeypatch.setattr(store, 'directory', lambda pid: tmp_path / 'projects' / pid)

    # Guarantee zero LLM calls ($0.00 cost)
    def _forbid_llm(*_a, **_kw):
        raise AssertionError('trial-clip must NEVER invoke any LLM API')

    monkeypatch.setattr(intelligence, 'text_json', _forbid_llm)
    monkeypatch.setattr(intelligence, 'vision_call', _forbid_llm)

    def _fake_trim(_src: Path, dst: Path):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b'x' * 4096)

    monkeypatch.setattr(trial_clip, '_trim_example_video', _fake_trim)

    dispatched: list[dict] = []

    def _fake_export(pid, draft, **kwargs):
        dispatched.append({'project_id': pid, 'draft': draft, 'kwargs': kwargs})
        return {'job_id': 'trial-job-001', 'status': 'queued', 'percent': 0}

    monkeypatch.setattr(jobs, 'export', _fake_export)

    res = client.post(
        '/api/v1/studio/trial-clip',
        json={'template_id': 'editorial', 'platform': 'xiaohongshu', 'language': 'zh', 'aspect': 'portrait'},
    )
    assert res.status_code == 200
    body = res.json()
    assert body['job_id'] == 'trial-job-001'
    assert body['template_id'] == 'editorial'
    assert body['fallback_used'] is False
    assert body['duration_sec'] == pytest.approx(15.67, abs=0.01)

    # Verify DB project marks trial_clip & skip_provider_telemetry
    proj = db_session.query(Project).filter(Project.id == body['project_id']).first()
    assert proj is not None
    assert proj.processing_config['trial_clip'] is True
    assert proj.processing_config['skip_provider_telemetry'] is True

    # Verify trimmed video + bilingual SRT written locally
    raw_dir = tmp_path / 'projects' / body['project_id'] / 'raw'
    assert (raw_dir / 'input.mp4').is_file()
    assert 'Best 12 months yet.' in (raw_dir / 'input.srt').read_text(encoding='utf-8')
    assert '史上最好的 12 个月' in (raw_dir / 'bilingual.srt').read_text(encoding='utf-8')

    # Verify real Studio render dispatch received valid v2 packaging draft
    assert len(dispatched) == 1
    draft = dispatched[0]['draft']
    assert draft.packaging is not None
    assert draft.packaging.version == 2
    assert len(draft.packaging.cues) == 7
    assert dispatched[0]['kwargs']['html_template'] == 'editorial'


def test_trial_clip_falls_back_to_editorial_when_remote_template_unavailable(monkeypatch):
    monkeypatch.setattr(registry, 'is_html_template', lambda slug: slug == 'editorial')
    monkeypatch.setattr(catalog, 'get_remote_entry', lambda _slug: None)
    monkeypatch.setattr(catalog, 'sync_catalog', lambda **_kw: (_ for _ in ()).throw(catalog.TemplateCatalogError('offline')))

    resolved, requested, fallback_used = trial_clip.resolve_trial_template('nonexistent_remote_style')
    assert resolved == 'editorial'
    assert requested == 'nonexistent_remote_style'
    assert fallback_used is True


def test_trial_clip_blocks_when_disk_space_below_2gb(client, tmp_path, monkeypatch):
    monkeypatch.setattr(trial_clip, 'get_data_directory', lambda: tmp_path)

    def _low_disk(_paths):
        raise UserFacingError('磁盘可用空间不足 2 GB，请清理磁盘后重试', code='disk')

    monkeypatch.setattr(trial_clip, 'check_heavy_job_disk_space', _low_disk)
    res = client.post('/api/v1/studio/trial-clip', json={'template_id': 'editorial'})
    assert res.status_code == 507
    assert res.json()['detail']['error_code'] == 'disk'


def test_dual_event_catalogs_are_identical_and_contain_trial_clip_events():
    repo_root = Path(__file__).resolve().parents[2]
    docs_cat = repo_root / 'docs' / 'analytics' / 'event_catalog.json'
    backend_cat = repo_root / 'backend' / 'core' / 'event_catalog.json'
    assert docs_cat.read_text(encoding='utf-8') == backend_cat.read_text(encoding='utf-8')
    data = json.loads(docs_cat.read_text(encoding='utf-8'))
    for ev in (
        'studio_trial_clip_started',
        'studio_trial_clip_completed',
        'studio_trial_clip_setup_clicked',
    ):
        assert ev in data['events']

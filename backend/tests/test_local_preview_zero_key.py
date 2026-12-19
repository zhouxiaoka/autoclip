"""Tests for Scheme A zero-key <=30s own-video local style preview (POST /api/v1/studio/local-preview)."""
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
from backend.services.studio import intelligence, jobs, local_preview, store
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


def test_local_preview_landscape_auto_preserves_original_and_aligns_provided_srt(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(local_preview, 'get_data_directory', lambda: tmp_path)
    monkeypatch.setattr(local_preview, 'get_project_directory', lambda pid: tmp_path / 'projects' / pid)
    monkeypatch.setattr(local_preview, 'check_heavy_job_disk_space', lambda _paths: None)
    monkeypatch.setattr(store, 'directory', lambda pid: tmp_path / 'projects' / pid)

    # Guarantee zero LLM calls ($0.00)
    def _forbid_llm(*_a, **_kw):
        raise AssertionError('local-preview must NEVER invoke any LLM API')

    monkeypatch.setattr(intelligence, 'text_json', _forbid_llm)
    monkeypatch.setattr(intelligence, 'vision_call', _forbid_llm)

    # Simulate 16:9 120s landscape video -> must clamp to 30s and keep aspect='original' (never slice faces)
    monkeypatch.setattr(local_preview, 'probe_video_info', lambda _p: (1920, 1080, 120.0))

    def _fake_trim(_src: Path, dst: Path, _dur: float):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b'v' * 4096)

    monkeypatch.setattr(local_preview, '_trim_video', _fake_trim)

    dispatched: list[dict] = []

    def _fake_export(pid, draft, **kwargs):
        dispatched.append({'project_id': pid, 'draft': draft, 'kwargs': kwargs})
        return {'job_id': 'preview-job-001', 'status': 'queued', 'percent': 0}

    monkeypatch.setattr(jobs, 'export', _fake_export)

    sample_srt = (
        '1\n00:00:01,000 --> 00:00:04,000\n第一句真实字幕\n\n'
        '2\n00:00:28,000 --> 00:00:35,000\n跨过 30 秒边界的字幕\n\n'
        '3\n00:00:45,000 --> 00:00:49,000\n超出 30 秒应被裁掉\n'
    )

    res = client.post(
        '/api/v1/studio/local-preview',
        files={
            'file': ('My_Interview_Clip_2026.mp4', b'fake-mp4-data' * 200, 'video/mp4'),
            'subtitle_file': ('subs.srt', sample_srt.encode('utf-8'), 'application/x-subrip'),
        },
        data={
            'template_id': 'editorial',
            'platform': 'xiaohongshu',
            'aspect': 'auto',
            'language': 'zh',
            'max_duration_sec': '99',  # must clamp to 30
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body['job_id'] == 'preview-job-001'
    assert body['duration_sec'] == pytest.approx(30.0, abs=0.01)
    assert body['aspect'] == 'original'
    assert body['subtitle_mode'] == 'provided'
    assert body['title'] == 'My Interview Clip 2026'

    proj = db_session.query(Project).filter(Project.id == body['project_id']).first()
    assert proj is not None
    assert proj.processing_config['local_preview'] is True
    assert proj.processing_config['skip_provider_telemetry'] is True

    assert len(dispatched) == 1
    draft = dispatched[0]['draft']
    assert draft.aspect == 'original'
    assert draft.layout == 'fit'
    assert draft.subtitles is True
    assert draft.packaging is not None
    assert len(draft.packaging.cues) == 2
    assert draft.packaging.cues[1].end == pytest.approx(30.0, abs=0.01)


def test_local_preview_without_srt_or_local_asr_skips_subtitles_cleanly(client, tmp_path, monkeypatch):
    monkeypatch.setattr(local_preview, 'get_data_directory', lambda: tmp_path)
    monkeypatch.setattr(local_preview, 'get_project_directory', lambda pid: tmp_path / 'projects' / pid)
    monkeypatch.setattr(local_preview, 'check_heavy_job_disk_space', lambda _paths: None)
    monkeypatch.setattr(store, 'directory', lambda pid: tmp_path / 'projects' / pid)
    monkeypatch.setattr(local_preview, 'probe_video_info', lambda _p: (1080, 1920, 18.5))
    monkeypatch.setattr(local_preview, '_local_asr_ready', lambda: False)
    monkeypatch.setattr(local_preview, '_trim_video', lambda _s, dst, _d: (dst.parent.mkdir(parents=True, exist_ok=True), dst.write_bytes(b'x' * 2048)))

    dispatched: list[dict] = []
    monkeypatch.setattr(jobs, 'export', lambda pid, draft, **kw: (dispatched.append({'draft': draft}), {'job_id': 'j2', 'status': 'queued'})[1])

    res = client.post(
        '/api/v1/studio/local-preview',
        files={'file': ('vertical_vlog.mov', b'fake-mov' * 200, 'video/quicktime')},
        data={'template_id': 'editorial', 'aspect': 'auto'},
    )
    assert res.status_code == 200
    body = res.json()
    assert body['aspect'] == 'portrait'
    assert body['duration_sec'] == pytest.approx(18.5, abs=0.01)
    assert body['subtitle_mode'] == 'none'
    assert dispatched[0]['draft'].subtitles is False
    assert dispatched[0]['draft'].packaging.captions_enabled is False
    assert dispatched[0]['draft'].packaging.cues == []


def test_local_preview_blocks_on_low_disk_space(client, tmp_path, monkeypatch):
    monkeypatch.setattr(local_preview, 'get_data_directory', lambda: tmp_path)
    monkeypatch.setattr(
        local_preview,
        'check_heavy_job_disk_space',
        lambda _paths: (_ for _ in ()).throw(UserFacingError('磁盘空间不足 2 GB', code='disk')),
    )
    res = client.post(
        '/api/v1/studio/local-preview',
        files={'file': ('clip.mp4', b'fake' * 100, 'video/mp4')},
    )
    assert res.status_code == 507
    assert res.json()['detail']['error_code'] == 'disk'


def test_local_preview_offline_remote_template_falls_back_to_editorial(monkeypatch):
    monkeypatch.setattr(registry, 'is_html_template', lambda slug: slug == 'editorial')
    monkeypatch.setattr(catalog, 'get_remote_entry', lambda _slug: None)
    monkeypatch.setattr(catalog, 'sync_catalog', lambda **_kw: (_ for _ in ()).throw(catalog.TemplateCatalogError('offline')))

    resolved, requested, fallback = local_preview.resolve_preview_template('offline_remote_style')
    assert resolved == 'editorial'
    assert requested == 'offline_remote_style'
    assert fallback is True


def test_dual_event_catalogs_are_identical_and_contain_local_preview_events():
    repo_root = Path(__file__).resolve().parents[2]
    docs_cat = repo_root / 'docs' / 'analytics' / 'event_catalog.json'
    backend_cat = repo_root / 'backend' / 'core' / 'event_catalog.json'
    assert docs_cat.read_text(encoding='utf-8') == backend_cat.read_text(encoding='utf-8')
    data = json.loads(docs_cat.read_text(encoding='utf-8'))
    for ev in (
        'studio_local_preview_started',
        'studio_local_preview_completed',
        'studio_local_preview_setup_clicked',
    ):
        assert ev in data['events']

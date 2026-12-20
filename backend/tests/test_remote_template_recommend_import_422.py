"""TDD regressions for v1.8.0-rc1 NO-GO blocker: remote template recommendation causing HTTP 422 on /studio/import.

Covers all 4 scenarios:
1. Remote catalog template (`depth_zen`, uninstalled) recommended -> /studio/import with
   html_template=depth_zen & recommended_template=depth_zen auto-installs and returns 200.
2. User manually switches to html_template=editorial while recommended_template=depth_zen
   (uninstalled remote) -> returns 200 and preserves recommended_template='depth_zen'.
3. Offline / download error during on-demand install of remote `depth_zen` -> degrades
   gracefully to html_template='editorial' and returns 200 (never 422), keeping
   recommended_template='depth_zen'.
4. Bogus / forged html_template='not_a_real_style_999' (neither installed nor in catalog)
   -> still rejected with HTTP 422.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import studio as studio_api
from backend.services.studio import models
from backend.services.studio.templates import catalog, registry as template_registry


@pytest.fixture
def import_client(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    captured: dict = {}

    from backend.core.database import get_db
    from backend.services.studio import readiness
    monkeypatch.setattr(readiness, 'ensure_analysis_usable', lambda: None)
    monkeypatch.setattr(readiness, 'ensure_disk_space_usable', lambda: None)
    from backend.core import desktop_env_guard
    monkeypatch.setattr(desktop_env_guard, 'check_heavy_job_disk_space', lambda *_a, **_kw: None)

    class _FakeDB:
        def get(self, *_a, **_kw):
            return None

        def commit(self):
            return None

        def close(self):
            return None

    class _FakeProjectService:
        def __init__(self, _db):
            pass

        def create_project(self, data, project_id=None):
            captured['project_data'] = data
            return SimpleNamespace(id=project_id or 'proj-remote-tpl', video_path=None)

    def fake_inspect_project(pid, prefs, *_a, **_kw):
        captured['pid'] = pid
        captured['prefs'] = prefs
        return 'run-1'

    monkeypatch.setattr(studio_api, 'ProjectService', _FakeProjectService)
    monkeypatch.setattr(studio_api.jobs, 'inspect_project', fake_inspect_project)
    monkeypatch.setattr(studio_api.store, 'get_projects_directory', lambda: tmp_path / 'projects')

    app = FastAPI()
    app.dependency_overrides[get_db] = lambda: _FakeDB()
    app.include_router(studio_api.router, prefix='/api/v1/studio')
    return TestClient(app), captured


def _post_import(client: TestClient, *, html_template: str | None, recommended_template: str | None):
    data: dict[str, str] = {
        'goal': 'auto',
        'language': 'zh',
        'auto_start': 'true',
        'name': 'demo.mp4',
    }
    if html_template is not None:
        data['html_template'] = html_template
    if recommended_template is not None:
        data['recommended_template'] = recommended_template
    return client.post(
        '/api/v1/studio/import',
        data=data,
        files={'video': ('demo.mp4', b'fake-video-bytes', 'video/mp4')},
    )


def test_scenario1_uninstalled_remote_template_auto_installs_and_returns_200(import_client, monkeypatch):
    client, captured = import_client
    installed_slugs: set[str] = set()
    orig_is_valid = template_registry.is_valid_style

    monkeypatch.setattr(
        template_registry,
        'is_valid_style',
        lambda slug, **kw: (slug in installed_slugs) or orig_is_valid(slug, **kw),
    )
    monkeypatch.setattr(
        catalog,
        'get_remote_entry',
        lambda slug, **_kw: SimpleNamespace(id=slug) if slug == 'depth_zen' else None,
    )

    install_calls: list[str] = []

    def fake_install(slug, **_kw):
        install_calls.append(slug)
        installed_slugs.add(slug)
        return SimpleNamespace(id=slug)

    monkeypatch.setattr(catalog, 'install_remote_template', fake_install)

    resp = _post_import(client, html_template='depth_zen', recommended_template='depth_zen')
    assert resp.status_code == 200, resp.text
    assert install_calls == ['depth_zen']
    assert captured['prefs'].html_template == 'depth_zen'
    assert captured['prefs'].recommended_template == 'depth_zen'


def test_scenario2_editorial_with_uninstalled_remote_recommended_template_returns_200(import_client, monkeypatch):
    client, captured = import_client
    monkeypatch.setattr(catalog, 'get_remote_entry', lambda slug, **_kw: SimpleNamespace(id=slug) if slug == 'depth_zen' else None)

    resp = _post_import(client, html_template='editorial', recommended_template='depth_zen')
    assert resp.status_code == 200, resp.text
    assert captured['prefs'].html_template == 'editorial'
    assert captured['prefs'].recommended_template == 'depth_zen'


def test_scenario3_offline_remote_install_failure_gracefully_falls_back_to_editorial(import_client, monkeypatch):
    client, captured = import_client
    monkeypatch.setattr(
        catalog,
        'get_remote_entry',
        lambda slug, **_kw: SimpleNamespace(id=slug) if slug == 'depth_zen' else None,
    )
    monkeypatch.setattr(
        catalog,
        'install_remote_template',
        lambda slug, **_kw: (_ for _ in ()).throw(catalog.TemplateCatalogError('network offline')),
    )

    resp = _post_import(client, html_template='depth_zen', recommended_template='depth_zen')
    assert resp.status_code == 200, resp.text
    assert captured['prefs'].html_template == 'editorial'
    assert captured['prefs'].recommended_template == 'depth_zen'


def test_scenario4_forged_nonexistent_html_template_still_returns_422(import_client, monkeypatch):
    client, _captured = import_client
    monkeypatch.setattr(catalog, 'get_remote_entry', lambda _slug, **_kw: None)

    resp = _post_import(client, html_template='not_a_real_style_999', recommended_template=None)
    assert resp.status_code == 422, resp.text


def test_models_import_options_and_draft_accept_valid_remote_slugs_and_reject_invalid_slugs(monkeypatch):
    monkeypatch.setattr(
        catalog,
        'get_remote_entry',
        lambda slug, **_kw: SimpleNamespace(id=slug) if slug == 'depth_zen' else None,
    )
    # recommended_template accepts any valid slug (even if not installed locally)
    opts = models.ImportOptions(html_template='editorial', recommended_template='depth_zen')
    assert opts.recommended_template == 'depth_zen'

    # html_template accepts known remote catalog slug, rejects unknown/forged slug
    opts_remote = models.ImportOptions(html_template='depth_zen', recommended_template='depth_zen')
    assert opts_remote.html_template == 'depth_zen'
    with pytest.raises(Exception):
        models.ImportOptions(html_template='not_a_real_style_999')

    # Invalid slug format in recommended_template is still rejected
    with pytest.raises(Exception):
        models.ImportOptions(html_template='editorial', recommended_template='../bad slug!')

    # Draft accepts known remote catalog slug
    draft = models.Draft(
        id='d1',
        title='test',
        scenes=[models.Scene(id='s1', start=0.0, end=3.0)],
        html_template='depth_zen',
    )
    assert draft.html_template == 'depth_zen'

"""Production web serves its built UI and API on the same origin."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def frontend(tmp_path, monkeypatch):
    from backend import app_factory

    directory = tmp_path / 'dist'
    directory.mkdir()
    (directory / 'index.html').write_text('<html>AutoClip<script src="./assets/app.js"></script></html>')
    (directory / 'assets').mkdir()
    (directory / 'assets' / 'app.js').write_text('console.log("AutoClip")')
    (tmp_path / 'private.txt').write_text('must not be served')
    monkeypatch.setattr(app_factory, 'WEB_DIST_DIR', directory, raising=False)
    return app_factory, directory


def test_web_serves_built_frontend_and_api_on_same_origin(frontend):
    factory, _ = frontend
    with TestClient(factory.create_app('web')) as client:
        response = client.get('/')
        assert response.status_code == 200
        assert 'text/html' in response.headers['content-type']
        assert './assets/app.js' in response.text
        asset = client.get('/assets/app.js')
        assert asset.status_code == 200
        assert 'console.log' in asset.text
        assert client.get('/api/v1/health/').status_code == 200
        assert client.get('/health').json()['mode'] == 'web'
        assert client.get('/api/v1/not-a-route').status_code == 404
        assert client.get('/assets/missing.js').status_code == 404
        assert client.get('/%2e%2e/private.txt').status_code == 404


def test_api_can_start_without_a_frontend_build(frontend):
    factory, directory = frontend
    (directory / 'index.html').unlink()
    with TestClient(factory.create_app('web')) as client:
        assert client.get('/').status_code == 404
        assert client.get('/health').status_code == 200


def test_desktop_does_not_serve_web_build(frontend):
    factory, _ = frontend
    client = TestClient(factory.create_app('desktop'), base_url='http://localhost')
    assert client.get('/').status_code == 404

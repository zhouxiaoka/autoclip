"""Regression tests for v1.8.5 Batch 2:

1. studio_generation_finished.brand_outro_enabled honors output_branding.load_settings().enabled.
2. ChatGPT OAuth (SIWC) loopback-only binding + chatgpt_oauth_started/finished telemetry + byte-identical catalogs.
3. conftest.py default non-loopback network guard (blocks external sockets, allows 127.0.0.1).
"""

from __future__ import annotations

import errno
import os
import socket
import threading
from pathlib import Path

import pytest

from backend.core import event_catalog, llm_emit
from backend.services import chatgpt_siwc, output_branding
from backend.services.studio import attempts, jobs as studio_jobs, store as studio_store
from backend.services.studio.models import ImportOptions


# ---------------------------------------------------------------------------
# 1. brand_outro_enabled reads effective output_branding.load_settings().enabled
# ---------------------------------------------------------------------------


def test_brand_outro_enabled_reflects_disabled_global_setting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    output_branding.save_settings(output_branding.BrandingSettings(enabled=False))
    assert output_branding.load_settings().enabled is False

    pid = 'proj_outro_off'
    proj_dir = tmp_path / 'projects' / pid
    (proj_dir / 'raw').mkdir(parents=True)
    monkeypatch.setattr(studio_store, 'directory', lambda _p: proj_dir)
    monkeypatch.setattr(studio_jobs.executor, 'submit', lambda *_a, **_kw: None)

    # Default ImportOptions has branding.outro_enabled=True, simulating legacy Form(True)
    studio_jobs.inspect_project(pid, ImportOptions(platforms=['douyin']), None, None)
    state = studio_store.read(pid)
    assert state['generation']['branding']['outro_enabled'] is False

    summary = attempts.generation_summary(state)
    assert summary['brand_outro_enabled'] is False


def test_brand_outro_enabled_true_when_global_setting_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    output_branding.save_settings(output_branding.BrandingSettings(enabled=True))
    pid = 'proj_outro_on'
    proj_dir = tmp_path / 'projects' / pid
    (proj_dir / 'raw').mkdir(parents=True)
    monkeypatch.setattr(studio_store, 'directory', lambda _p: proj_dir)
    monkeypatch.setattr(studio_jobs.executor, 'submit', lambda *_a, **_kw: None)

    studio_jobs.inspect_project(pid, ImportOptions(platforms=['douyin']), None, None)
    state = studio_store.read(pid)
    assert state['generation']['branding']['outro_enabled'] is True
    assert attempts.generation_summary(state)['brand_outro_enabled'] is True


# ---------------------------------------------------------------------------
# 2. ChatGPT OAuth (SIWC) telemetry & loopback binding
# ---------------------------------------------------------------------------


def test_event_catalog_copies_byte_identical_and_include_chatgpt_oauth():
    repo_root = Path(__file__).resolve().parents[2]
    docs_bytes = (repo_root / 'docs' / 'analytics' / 'event_catalog.json').read_bytes()
    pkg_bytes = (repo_root / 'backend' / 'core' / 'event_catalog.json').read_bytes()
    assert docs_bytes == pkg_bytes
    assert not event_catalog.validate_event('chatgpt_oauth_started', {'surface': 'settings'})
    assert not event_catalog.validate_event(
        'chatgpt_oauth_finished',
        {'outcome': 'error', 'error_code': 'keychain_unavailable', 'duration_ms': 42, 'callback_received': False},
    )


def test_chatgpt_oauth_emits_started_and_finished_on_keychain_unavailable(monkeypatch: pytest.MonkeyPatch):
    chatgpt_siwc.clear_caches_for_tests()
    emitted: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        llm_emit,
        '_submit_event',
        lambda event, props, **kw: (emitted.append((event, dict(props))), True)[1],
    )
    monkeypatch.setattr(chatgpt_siwc, 'keychain_available', lambda: False)

    with pytest.raises(chatgpt_siwc.SIWCError) as caught:
        chatgpt_siwc.begin_sign_in()
    assert caught.value.code == 'keychain_unavailable'

    names = [e[0] for e in emitted]
    assert names == ['chatgpt_oauth_started', 'chatgpt_oauth_finished']
    assert emitted[1][1]['outcome'] == 'error'
    assert emitted[1][1]['error_code'] == 'keychain_unavailable'


def test_chatgpt_oauth_loopback_binds_127_and_cancel_emits_finished_once(monkeypatch: pytest.MonkeyPatch):
    chatgpt_siwc.clear_caches_for_tests()
    emitted: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        llm_emit,
        '_submit_event',
        lambda event, props, **kw: (emitted.append((event, dict(props))), True)[1],
    )
    monkeypatch.setattr(chatgpt_siwc, 'keychain_available', lambda: True)
    monkeypatch.setattr(chatgpt_siwc, '_read_record', lambda _cid: None)
    monkeypatch.setattr(
        chatgpt_siwc,
        'discover',
        lambda _cfg: {
            'authorization_endpoint': 'https://auth.openai.com/oauth/authorize',
            'token_endpoint': 'https://auth.openai.com/oauth/token',
            'jwks_uri': 'https://auth.openai.com/.well-known/jwks.json',
        },
    )

    started = chatgpt_siwc.begin_sign_in()
    assert '127.0.0.1' in started['auth_url']
    assert '0.0.0.0' not in started['auth_url']

    chatgpt_siwc.cancel_sign_in(started['attempt_id'])
    # Repeated cancel must not double-emit
    chatgpt_siwc.cancel_sign_in(started['attempt_id'])

    names = [e[0] for e in emitted]
    assert names == ['chatgpt_oauth_started', 'chatgpt_oauth_finished']
    assert emitted[1][1]['outcome'] == 'cancelled'
    assert emitted[1][1]['error_code'] == 'cancelled'


# ---------------------------------------------------------------------------
# 3. conftest.py non-loopback network guard
# ---------------------------------------------------------------------------


def test_conftest_blocks_non_loopback_sockets_and_allows_loopback():
    if os.getenv('AUTOCLIP_LIVE_NETWORK_TESTS', '').strip() == '1':
        pytest.skip('AUTOCLIP_LIVE_NETWORK_TESTS=1 explicitly opts out of network guard')
    # Ambient proxy env vars are stripped by default
    for var in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy'):
        assert var not in os.environ

    # External non-loopback IP is blocked immediately with ENETUNREACH
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        with pytest.raises(OSError) as caught:
            s.connect(('93.184.216.34', 443))
        assert caught.value.errno == errno.ENETUNREACH

    # Local loopback 127.0.0.1 server still works normally
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(('127.0.0.1', 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def _accept_once():
        try:
            conn, _ = srv.accept()
            conn.close()
        finally:
            srv.close()

    t = threading.Thread(target=_accept_once, daemon=True)
    t.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as cli:
            cli.connect(('127.0.0.1', port))
    finally:
        t.join(timeout=2.0)

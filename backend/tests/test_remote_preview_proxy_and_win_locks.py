"""Regression tests for v1.8.1 P0 remote template preview proxy + P1 Windows lock retries & Sentry filter."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app_factory import create_app
from backend.core import sentry_setup, shared_config
from backend.services.studio import store
from backend.services.studio.store_parts import ledger
from backend.services.studio.templates import catalog

VALID_MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64
VALID_WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 64
VALID_WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32


def _seed_remote_catalog(user_root: Path, template_id: str = "neon_pop", version: str = "1.2.0") -> None:
    base = "https://github.com/zhouxiaoka/autoclip/releases/download/templates-catalog"
    manifest = catalog.CatalogManifest(
        schema_version=1,
        updated_at="2026-12-21T12:00:00Z",
        templates=[
            catalog.CatalogEntry(
                id=template_id,
                version=version,
                name={"zh": "霓虹弹幕", "en": "Neon Pop"},
                sha256="a" * 64,
                download_url=f"{base}/{template_id}-{version}.zip",
                poster_url=f"{base}/{template_id}-{version}.poster.webp",
                preview_mp4_url=f"{base}/{template_id}-{version}.preview.mp4",
                preview_webm_url=f"{base}/{template_id}-{version}.preview.webm",
            )
        ],
    )
    catalog.clear_catalog_memory_cache()
    catalog._write_cached_catalog(manifest, user_root=user_root)


# ---------------------------------------------------------------------------
# P0: Remote template preview proxy, magic validation, LRU, Range 206, Auth
# ---------------------------------------------------------------------------

def test_list_template_items_returns_same_origin_proxy_urls_for_remote_templates(tmp_path):
    user_root = tmp_path / "templates"
    _seed_remote_catalog(user_root, "neon_pop")
    payload = catalog.list_template_items(include_remote=True, user_root=user_root)
    remote_item = next(item for item in payload["templates"] if item["id"] == "neon_pop")
    assert remote_item["installed"] is False
    assert remote_item["preview_mp4_url"] == "/api/v1/studio/templates/neon_pop/assets/preview.mp4"
    assert remote_item["preview_webm_url"] == "/api/v1/studio/templates/neon_pop/assets/preview.webm"
    assert remote_item["poster_url"] == "/api/v1/studio/templates/neon_pop/assets/poster.webp"


def test_remote_preview_proxy_rejects_ssrf_and_invalid_names(tmp_path):
    user_root = tmp_path / "templates"
    _seed_remote_catalog(user_root, "neon_pop")
    called = []

    def fake_fetch(url, **_kw):
        called.append(url)
        return 200, VALID_MP4, {}

    assert catalog.resolve_or_fetch_preview_asset("../etc", "preview.mp4", user_root=user_root, fetcher=fake_fetch) is None
    assert catalog.resolve_or_fetch_preview_asset("neon_pop", "template.yaml", user_root=user_root, fetcher=fake_fetch) is None
    assert catalog.resolve_or_fetch_preview_asset("not_in_catalog", "preview.mp4", user_root=user_root, fetcher=fake_fetch) is None
    assert called == []


def test_remote_preview_proxy_rejects_html_error_page_and_falls_back_to_mirror(tmp_path):
    user_root = tmp_path / "templates"
    _seed_remote_catalog(user_root, "neon_pop")
    seen: list[str] = []

    def fake_fetch(url, **_kw):
        seen.append(url)
        if "github.com" in url:
            # Simulate GitHub returning an HTML error page with 200
            return 200, b"<!DOCTYPE html><html><body>Rate limit</body></html>", {}
        return 200, VALID_MP4, {}

    cached = catalog.resolve_or_fetch_preview_asset("neon_pop", "preview.mp4", user_root=user_root, fetcher=fake_fetch)
    assert cached is not None and cached.is_file()
    assert cached.read_bytes() == VALID_MP4
    assert len(seen) >= 2 and "github.com" in seen[0]

    # Second call hits local cache without any network call
    cached_again = catalog.resolve_or_fetch_preview_asset("neon_pop", "preview.mp4", user_root=user_root, fetcher=fake_fetch)
    assert cached_again == cached
    assert len(seen) == 2


def test_remote_preview_proxy_never_caches_invalid_magic_bytes(tmp_path):
    user_root = tmp_path / "templates"
    _seed_remote_catalog(user_root, "neon_pop")

    def html_only(_url, **_kw):
        return 200, b"<html>Not an mp4</html>", {}

    assert catalog.resolve_or_fetch_preview_asset("neon_pop", "preview.mp4", user_root=user_root, fetcher=html_only) is None
    cache_dir = catalog.preview_cache_root(user_root=user_root)
    assert list(cache_dir.glob("neon_pop*")) == []


def test_remote_preview_cache_lru_evicts_oldest_entries(tmp_path):
    user_root = tmp_path / "templates"
    _seed_remote_catalog(user_root, "neon_pop")
    cache_dir = catalog.preview_cache_root(user_root=user_root)
    cache_dir.mkdir(parents=True, exist_ok=True)

    old_file = cache_dir / "older-1.0.0.preview.mp4"
    old_file.write_bytes(VALID_MP4 + b"\x00" * 200)
    older_time = time.time() - 3600
    os.utime(old_file, (older_time, older_time))

    new_file = catalog.resolve_or_fetch_preview_asset(
        "neon_pop",
        "preview.mp4",
        user_root=user_root,
        fetcher=lambda _u, **_kw: (200, VALID_MP4, {}),
        max_cache_bytes=len(VALID_MP4) + 50,
    )
    assert new_file is not None and new_file.is_file()
    assert not old_file.exists()


def test_remote_preview_http_route_supports_range_206_and_api_token_compat(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_API_TOKEN", "secret-token-123")
    user_root = tmp_path / "templates"
    _seed_remote_catalog(user_root, "neon_pop")

    monkeypatch.setattr(
        catalog,
        "_http_get",
        lambda _url, **_kw: (200, VALID_MP4, {}),
    )
    app = create_app(mode="web")

    # 1. Loopback Desktop <video src> without custom token header succeeds with 200 + video/mp4
    loopback_client = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    resp = loopback_client.get("/api/v1/studio/templates/neon_pop/assets/preview.mp4")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("video/mp4")
    assert resp.headers.get("accept-ranges") == "bytes"
    assert resp.content == VALID_MP4

    # 2. Byte-range request returns 206 Partial Content
    r206 = loopback_client.get(
        "/api/v1/studio/templates/neon_pop/assets/preview.mp4",
        headers={"Range": "bytes=0-15"},
    )
    assert r206.status_code == 206
    assert r206.content == VALID_MP4[:16]

    # 3. Other /api/* endpoints STILL enforce AUTOCLIP_API_TOKEN even on loopback!
    settings_resp = loopback_client.get("/api/v1/settings/")
    assert settings_resp.status_code == 401

    # 4. Non-loopback client WITHOUT token is STILL rejected (401), WITH ?token= succeeds (200)
    monkeypatch.setenv("AUTOCLIP_ALLOWED_HOSTS", "192.168.1.50")
    lan_client = TestClient(app, base_url="http://192.168.1.50:8000", client=("192.168.1.50", 50000))
    assert lan_client.get("/api/v1/studio/templates/neon_pop/assets/preview.mp4").status_code == 401
    ok_lan = lan_client.get("/api/v1/studio/templates/neon_pop/assets/preview.mp4?token=secret-token-123")
    assert ok_lan.status_code == 200
    assert ok_lan.content == VALID_MP4


# ---------------------------------------------------------------------------
# P1: Windows WinError 5/32 transient lock retries (ledger.py + shared_config.py)
# ---------------------------------------------------------------------------

def _win_lock_error(winerror: int = 32) -> PermissionError:
    err = PermissionError(13, "Sharing violation")
    err.winerror = winerror
    return err


def test_ledger_fsync_and_replace_retry_transient_windows_locks(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "sleep", lambda _s: None)
    target = tmp_path / "state.json"
    tmp_file = tmp_path / "state.tmp"
    tmp_file.write_text('{"ok": true}', encoding="utf-8")

    # Simulate 2 WinError 32 failures on os.open during _fsync_file, then succeed
    real_open = os.open
    open_calls = {"n": 0}

    def flaky_open(path, flags, *args, **kwargs):
        open_calls["n"] += 1
        if open_calls["n"] <= 2:
            raise _win_lock_error(32)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(store.os, "open", flaky_open)
    ledger._fsync_file(tmp_file)
    assert open_calls["n"] == 3

    # Simulate 2 WinError 5 failures on os.replace during _replace_state, then succeed
    real_replace = os.replace
    rep_calls = {"n": 0}

    def flaky_replace(src, dst):
        rep_calls["n"] += 1
        if rep_calls["n"] <= 2:
            raise _win_lock_error(5)
        return real_replace(src, dst)

    monkeypatch.setattr(store.os, "replace", flaky_replace)
    ledger._replace_state(tmp_file, target)
    assert rep_calls["n"] == 3
    assert target.read_text(encoding="utf-8") == '{"ok": true}'


def test_shared_config_replace_retries_transient_windows_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(shared_config.time, "sleep", lambda _s: None)
    src = tmp_path / "settings.tmp"
    dst = tmp_path / "settings.json"
    src.write_text('{"model": "qwen"}', encoding="utf-8")

    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(a, b):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise _win_lock_error(32)
        return real_replace(a, b)

    monkeypatch.setattr(shared_config.os, "replace", flaky_replace)
    shared_config._replace_with_win_retry(src, dst)
    assert calls["n"] == 3
    assert dst.read_text(encoding="utf-8") == '{"model": "qwen"}'


# ---------------------------------------------------------------------------
# P1: Sentry noise filter includes source_unreadable
# ---------------------------------------------------------------------------

def test_sentry_posthog_only_includes_source_unreadable():
    assert "source_unreadable" in sentry_setup.POSTHOG_ONLY_STUDIO_ERROR_CODES

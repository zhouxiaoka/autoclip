"""Regression tests for desktop vs non-desktop publish API key precedence.

When running in AutoClip Desktop (`AUTOCLIP_DESKTOP_MODE=true`), an API key explicitly saved
by the user into `zernio.json` or `upload_post.json` must take precedence over any stale
`ZERNIO_API_KEY` / `LATE_API_KEY` / `UPLOAD_POST_API_KEY` environment variable, while
non-desktop CLI/Docker/Web runs keep env-first precedence.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.api.v1 import publish as publish_api
from backend.services import upload_post_publisher as up
from backend.services import zernio_publisher as zernio


@pytest.fixture
def isolated_publish_data(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(zernio, "config_path", lambda: tmp_path / "zernio.json")
    monkeypatch.setattr(up, "config_path", lambda: tmp_path / "upload_post.json")
    for var in (
        "AUTOCLIP_DESKTOP_MODE",
        "ZERNIO_API_KEY",
        "LATE_API_KEY",
        "ZERNIO_API_BASE",
        "LATE_API_BASE",
        "UPLOAD_POST_API_KEY",
        "UPLOAD_POST_USER",
        "UPLOAD_POST_API_BASE",
    ):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


@pytest.mark.parametrize("desktop_val", ["1", "true", "YES"])
def test_desktop_mode_zernio_file_key_overrides_stale_env(isolated_publish_data, monkeypatch, desktop_val):
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", desktop_val)
    monkeypatch.setenv("ZERNIO_API_KEY", "sk_old_env_key_1234")
    monkeypatch.setenv("LATE_API_KEY", "sk_old_late_key_5678")

    # Before saving to file, desktop mode still falls back to env cleanly.
    cfg_before = zernio.load_config()
    assert cfg_before.api_key == "sk_old_env_key_1234"
    assert cfg_before.source == "env"

    # After user saves a new key via desktop UI, file_key wins over stale env vars.
    cfg_after = zernio.save_config("sk_new_desktop_key_9999")
    assert cfg_after.api_key == "sk_new_desktop_key_9999"
    assert cfg_after.source == "file"

    # Clearing zernio.json falls back to env again.
    zernio.clear_config()
    cfg_cleared = zernio.load_config()
    assert cfg_cleared.api_key == "sk_old_env_key_1234"
    assert cfg_cleared.source == "env"


def test_non_desktop_mode_zernio_env_still_overrides_file(isolated_publish_data, monkeypatch):
    monkeypatch.setenv("ZERNIO_API_KEY", "sk_env_wins_1111")
    zernio.save_config("sk_file_key_2222")

    cfg = zernio.load_config()
    assert cfg.api_key == "sk_env_wins_1111"
    assert cfg.source == "env"


def test_desktop_mode_upload_post_file_overrides_stale_env(isolated_publish_data, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "true")
    monkeypatch.setenv("UPLOAD_POST_API_KEY", "up_old_env_key_1234")
    monkeypatch.setenv("UPLOAD_POST_USER", "old_env_user")

    cfg_before = up.load_config()
    assert cfg_before.api_key == "up_old_env_key_1234"
    assert cfg_before.user == "old_env_user"
    assert cfg_before.source == "env"

    cfg_after = up.save_config(api_key="up_new_desktop_key_9999", user="new_desktop_user")
    assert cfg_after.api_key == "up_new_desktop_key_9999"
    assert cfg_after.user == "new_desktop_user"
    assert cfg_after.source == "file"


def test_non_desktop_mode_upload_post_env_still_overrides_file(isolated_publish_data, monkeypatch):
    monkeypatch.setenv("UPLOAD_POST_API_KEY", "up_env_wins_1111")
    monkeypatch.setenv("UPLOAD_POST_USER", "env_user")
    up.save_config(api_key="up_file_key_2222", user="file_user")

    cfg = up.load_config()
    assert cfg.api_key == "up_env_wins_1111"
    assert cfg.user == "env_user"
    assert cfg.source == "env"


def test_put_zernio_and_upload_post_config_api_use_new_key_in_desktop_mode(isolated_publish_data, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "true")
    monkeypatch.setenv("ZERNIO_API_KEY", "sk_stale_env_0000")
    monkeypatch.setenv("UPLOAD_POST_API_KEY", "up_stale_env_0000")

    seen_zernio_keys: list[str] = []
    seen_up_keys: list[str] = []

    def _fake_zernio_verify(cfg: zernio.ZernioConfig):
        seen_zernio_keys.append(cfg.api_key)
        return {"accounts": [{"platform": "youtube", "active": True, "needs_reconnect": False}], "connected_platforms": ["youtube"], "reconnect_platforms": []}

    def _fake_zernio_list():
        cfg = zernio.load_config()
        seen_zernio_keys.append(cfg.api_key)
        return [{"platform": "youtube", "active": True, "needs_reconnect": False}]

    def _fake_up_verify(cfg: up.UploadPostConfig):
        seen_up_keys.append(cfg.api_key)
        return {"ok": True, "email": "user@example.com", "plan": "pro"}

    monkeypatch.setattr(zernio, "verify_api_key", _fake_zernio_verify)
    monkeypatch.setattr(zernio, "list_accounts", _fake_zernio_list)
    monkeypatch.setattr(up, "verify_api_key", _fake_up_verify)

    z_res = asyncio.run(publish_api.put_zernio_config(publish_api.ZernioConfigBody(api_key="sk_fresh_key_7777")))
    assert z_res["ok"] is True
    assert z_res["source"] == "file"
    assert z_res["note"] is None
    assert z_res["api_key_masked"] == zernio.mask_key("sk_fresh_key_7777")

    acc_res = asyncio.run(publish_api.get_zernio_accounts())
    assert acc_res["connected_platforms"] == ["youtube"]
    assert seen_zernio_keys == ["sk_fresh_key_7777", "sk_fresh_key_7777"]

    u_res = asyncio.run(
        publish_api.put_upload_post_config(
            publish_api.UploadPostConfigBody(api_key="up_fresh_key_8888", user="fresh_profile")
        )
    )
    assert u_res["ok"] is True
    assert u_res["source"] == "file"
    assert u_res["note"] is None
    assert u_res["api_key_masked"] == up.mask_key("up_fresh_key_8888")
    assert u_res["user"] == "fresh_profile"
    assert seen_up_keys == ["up_fresh_key_8888"]

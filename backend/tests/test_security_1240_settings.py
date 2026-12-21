"""Security regression tests for GitHub #1240 (CVSS 9.1): settings key masking, token/loopback auth, and Docker bind."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import settings as settings_api
from backend.core import settings_auth

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_fake_config(tmp_path: Path, **key_overrides):
    data_dir = tmp_path / "data"
    cache_dir = tmp_path / "cache"
    temp_dir = tmp_path / "temp"
    for d in (data_dir, cache_dir, temp_dir):
        d.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(
        app_name="AutoClip Desktop",
        app_version="1.7.7",
        debug_mode=False,
        host="127.0.0.1",
        port=8000,
        max_memory_usage=2048,
        dashscope_api_key=key_overrides.get("dashscope", ""),
        openai_api_key=key_overrides.get("openai", ""),
        gemini_api_key=key_overrides.get("gemini", ""),
        siliconflow_api_key=key_overrides.get("siliconflow", ""),
        jimeng_access_key="",
        jimeng_secret_key="",
        default_model="qwen-plus",
        max_tokens=4096,
        timeout=30,
        chunk_size=5000,
        min_score_threshold=0.7,
        max_clips_per_collection=5,
        max_retries=3,
        log_level="INFO",
        log_retention_days=7,
        paths=SimpleNamespace(data_dir=data_dir, cache_dir=cache_dir, temp_dir=temp_dir),
    )


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(settings_api.router, prefix="/api/v1")
    return TestClient(app)


def test_get_settings_never_returns_plaintext_keys_from_file_or_env(tmp_path, monkeypatch):
    """#1240: GET /api/v1/settings/ must mask keys whether sourced from settings.json or env/config."""
    monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
    env_secret = "sk-env-openai-secret-9876543210"
    ds_secret = "sk-ds-secret-1234567890abcdef"
    gm_secret = "AIzaSySecretGeminiKey99887766"

    cfg = _make_fake_config(tmp_path, openai=env_secret, dashscope=ds_secret, gemini=gm_secret)
    monkeypatch.setattr(settings_api, "get_desktop_config", lambda: cfg)
    monkeypatch.setattr(settings_api, "_effective_llm_settings", lambda: {"provider": "openai", "model": "gpt-5"})

    client = _client()
    # 1. From env / config defaults (no settings.json yet)
    res_env = client.get("/api/v1/settings/")
    assert res_env.status_code == 200
    body_env = res_env.text
    for secret in (env_secret, ds_secret, gm_secret):
        assert secret not in body_env
    keys = res_env.json()["api"]["api_keys"]
    assert keys["openai"] == "••••••••"
    assert keys["dashscope"] == "••••••••"
    assert keys["gemini"] == "••••••••"
    assert "sk-e" not in keys["openai"] and "3210" not in keys["openai"]

    # 2. From saved settings.json on disk
    saved = settings_api._load_raw_settings().model_dump()
    saved["api"]["api_keys"]["deepseek"] = "sk-deepseek-saved-secret-abcdef12"
    (cfg.paths.data_dir / "settings.json").write_text(json.dumps(saved), encoding="utf-8")

    res_file = client.get("/api/v1/settings/")
    assert res_file.status_code == 200
    assert "sk-deepseek-saved-secret-abcdef12" not in res_file.text
    assert res_file.json()["api"]["api_keys"]["deepseek"] == "••••••••"


def test_put_settings_preserves_existing_keys_on_masked_roundtrip_and_updates_on_new_plaintext(tmp_path, monkeypatch):
    """#1240: PUT with masked values must preserve real keys; new plaintext updates; empty string clears."""
    monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
    orig_openai = "sk-orig-openai-key-1122334455"
    orig_dashscope = "sk-orig-dashscope-key-aabbccdd"
    orig_gemini = "AIzaSyOrigGeminiKey55667788"

    cfg = _make_fake_config(tmp_path, openai=orig_openai, dashscope=orig_dashscope, gemini=orig_gemini)
    monkeypatch.setattr(settings_api, "get_desktop_config", lambda: cfg)
    monkeypatch.setattr(settings_api, "_effective_llm_settings", lambda: {})
    monkeypatch.setattr("backend.core.desktop_config.save_desktop_config", lambda _c: True)

    client = _client()
    # Round-trip masked payload from GET, changing only log_level, rotating dashscope, clearing gemini
    payload = client.get("/api/v1/settings/").json()
    assert payload["api"]["api_keys"]["openai"] == "••••••••"
    payload["logs"]["log_level"] = "WARNING"
    payload["api"]["api_keys"]["dashscope"] = "sk-new-dashscope-key-99887766"
    payload["api"]["api_keys"]["gemini"] = ""

    put_res = client.put("/api/v1/settings/", json=payload)
    assert put_res.status_code == 200

    from backend.core.secret_store import is_sealed, unseal_secret

    saved_disk = json.loads((cfg.paths.data_dir / "settings.json").read_text(encoding="utf-8"))
    assert is_sealed(saved_disk["api"]["api_keys"]["openai"])
    assert unseal_secret(saved_disk["api"]["api_keys"]["openai"], data_dir=cfg.paths.data_dir) == orig_openai
    assert is_sealed(saved_disk["api"]["api_keys"]["dashscope"])
    assert unseal_secret(saved_disk["api"]["api_keys"]["dashscope"], data_dir=cfg.paths.data_dir) == "sk-new-dashscope-key-99887766"
    assert saved_disk["api"]["api_keys"]["gemini"] == ""
    assert saved_disk["logs"]["log_level"] == "WARNING"
    assert cfg.openai_api_key == orig_openai
    assert cfg.dashscope_api_key == "sk-new-dashscope-key-99887766"
    assert cfg.gemini_api_key == ""


def test_non_loopback_rejected_without_token_and_allowed_with_valid_token(tmp_path, monkeypatch):
    """#1240: non-loopback requests return 403 without token; AUTOCLIP_API_TOKEN enforces 401/200."""
    cfg = _make_fake_config(tmp_path, openai="sk-secret-key-1234567890")
    monkeypatch.setattr(settings_api, "get_desktop_config", lambda: cfg)
    monkeypatch.setattr(settings_api, "_effective_llm_settings", lambda: {})

    client = _client()

    # 1. No token set: forwarded remote IP -> 403
    monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
    r_remote = client.get("/api/v1/settings/", headers={"X-Forwarded-For": "203.0.113.42"})
    assert r_remote.status_code == 403
    r_real_ip = client.get("/api/v1/settings/", headers={"X-Real-IP": "198.51.100.7"})
    assert r_real_ip.status_code == 403

    # Direct non-loopback peer IP in dependency -> 403
    fake_req = SimpleNamespace(headers={}, client=SimpleNamespace(host="192.168.1.50"))
    with pytest.raises(Exception) as exc_info:
        settings_auth.require_settings_access(fake_req)  # type: ignore[arg-type]
    assert getattr(exc_info.value, "status_code", None) == 403

    # Direct loopback peer IP (desktop Tauri 127.0.0.1 / ::1) -> allowed
    for loop_host in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        loop_req = SimpleNamespace(headers={}, client=SimpleNamespace(host=loop_host))
        settings_auth.require_settings_access(loop_req)  # type: ignore[arg-type]

    # 2. Token configured: missing or wrong token -> 401; Bearer or X-AutoClip-Token -> 200
    monkeypatch.setenv("AUTOCLIP_API_TOKEN", "super-secret-token-xyz")
    assert client.get("/api/v1/settings/").status_code == 401
    assert client.get("/api/v1/settings/", headers={"Authorization": "Bearer wrong-token"}).status_code == 401
    assert client.get(
        "/api/v1/settings/",
        headers={"Authorization": "Bearer super-secret-token-xyz", "X-Forwarded-For": "203.0.113.42"},
    ).status_code == 200
    assert client.get(
        "/api/v1/settings/",
        headers={"X-AutoClip-Token": "super-secret-token-xyz", "X-Forwarded-For": "203.0.113.42"},
    ).status_code == 200


def test_startup_warns_when_non_loopback_without_token(monkeypatch, caplog):
    monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
    with caplog.at_level(logging.WARNING, logger="backend.core.settings_auth"):
        assert settings_auth.warn_if_non_loopback_without_token("0.0.0.0") is True
        assert any("AUTOCLIP_API_TOKEN" in rec.message for rec in caplog.records)
        assert settings_auth.warn_if_non_loopback_without_token("127.0.0.1") is False

    monkeypatch.setenv("AUTOCLIP_API_TOKEN", "configured-token")
    assert settings_auth.warn_if_non_loopback_without_token("0.0.0.0") is False


def test_docker_compose_defaults_to_loopback_bind():
    """#1240: docker-compose.yml must default ports to 127.0.0.1 and forward AUTOCLIP_API_TOKEN."""
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${AUTOCLIP_BIND_HOST:-127.0.0.1}:8000:8000" in compose
    assert "${AUTOCLIP_BIND_HOST:-127.0.0.1}:3000:8000" in compose
    assert "AUTOCLIP_API_TOKEN=${AUTOCLIP_API_TOKEN:-}" in compose

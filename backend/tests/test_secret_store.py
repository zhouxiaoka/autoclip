"""Unit and integration tests for OS-level encrypted secret storage (DPAPI / Keychain / 0600 file)."""
from __future__ import annotations

import json
import os
import stat
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core import secret_store


@pytest.fixture(autouse=True)
def _reset_secret_store_cache(monkeypatch, tmp_path):
    secret_store.clear_cache()
    monkeypatch.setenv("AUTOCLIP_SECRET_STORE_MODE", "file")
    monkeypatch.setattr("backend.core.secret_store.get_data_directory", lambda: tmp_path)
    yield
    secret_store.clear_cache()


def test_file_mode_round_trip_idempotent_and_0600_permissions(tmp_path):
    plaintext = "sk-live-secret-token-1234567890"
    sealed = secret_store.seal_secret(plaintext, data_dir=tmp_path)
    assert sealed.startswith(secret_store.FILE_AES_PREFIX)
    assert plaintext not in sealed
    assert secret_store.is_sealed(sealed) is True

    # Idempotent: sealing an already-sealed envelope does not double-encrypt
    assert secret_store.seal_secret(sealed, data_dir=tmp_path) == sealed
    assert secret_store.seal_secret("", data_dir=tmp_path) == ""
    assert secret_store.unseal_secret("", data_dir=tmp_path) == ""

    # Round-trip recovery
    assert secret_store.unseal_secret(sealed, data_dir=tmp_path) == plaintext

    # Keyfile permissions are restricted to 0600 on POSIX
    keyfile = tmp_path / secret_store.KEYFILE_NAME
    assert keyfile.exists()
    if os.name != "nt":
        assert stat.S_IMODE(keyfile.stat().st_mode) == 0o600


def test_dpapi_mode_mock_round_trip_and_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_SECRET_STORE_MODE", "dpapi")
    monkeypatch.setattr(secret_store, "_dpapi_protect", lambda b: b"DPAPI:" + b[::-1])
    monkeypatch.setattr(
        secret_store,
        "_dpapi_unprotect",
        lambda b: b[6:][::-1] if b.startswith(b"DPAPI:") else (_ for _ in ()).throw(OSError("bad dpapi")),
    )

    secret = "sk-windows-dpapi-secret-987654"
    sealed = secret_store.seal_secret(secret, data_dir=tmp_path)
    assert sealed.startswith(secret_store.DPAPI_PREFIX)
    assert secret not in sealed
    assert secret_store.unseal_secret(sealed, data_dir=tmp_path) == secret

    # If DPAPI fails at runtime, seal_secret falls back gracefully to 0600 file store
    monkeypatch.setattr(secret_store, "_dpapi_protect", lambda b: (_ for _ in ()).throw(OSError("dpapi error")))
    fallback = secret_store.seal_secret(secret, data_dir=tmp_path)
    assert fallback.startswith(secret_store.FILE_AES_PREFIX)
    assert secret_store.unseal_secret(fallback, data_dir=tmp_path) == secret


def test_keychain_mode_mock_round_trip_and_locked_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_SECRET_STORE_MODE", "keychain")
    vault: dict[str, bytes] = {}
    writes = {"count": 0}

    def fake_read():
        return vault.get("master")

    def fake_write(key: bytes):
        writes["count"] += 1
        vault["master"] = key

    monkeypatch.setattr(secret_store, "_keychain_read_master_key", fake_read)
    monkeypatch.setattr(secret_store, "_keychain_write_master_key", fake_write)

    s1 = secret_store.seal_secret("sk-mac-one-111111111", data_dir=tmp_path)
    s2 = secret_store.seal_secret("sk-mac-two-222222222", data_dir=tmp_path)
    assert s1.startswith(secret_store.KEYCHAIN_AES_PREFIX)
    assert s2.startswith(secret_store.KEYCHAIN_AES_PREFIX)
    # Single master wrapping key written once across multiple secrets
    assert writes["count"] == 1
    assert secret_store.unseal_secret(s1, data_dir=tmp_path) == "sk-mac-one-111111111"
    assert secret_store.unseal_secret(s2, data_dir=tmp_path) == "sk-mac-two-222222222"

    # Locked keychain falls back gracefully to 0600 file store
    secret_store.clear_cache()
    monkeypatch.setattr(secret_store, "_keychain_read_master_key", lambda: None)
    monkeypatch.setattr(secret_store, "_keychain_write_master_key", lambda k: (_ for _ in ()).throw(OSError("locked")))
    fallback = secret_store.seal_secret("sk-mac-fallback-333", data_dir=tmp_path)
    assert fallback.startswith(secret_store.FILE_AES_PREFIX)
    assert secret_store.unseal_secret(fallback, data_dir=tmp_path) == "sk-mac-fallback-333"


def test_corrupted_ciphertext_and_legacy_plaintext_tolerance(tmp_path):
    # Legacy plaintext passes through untouched
    assert secret_store.unseal_secret("sk-legacy-plaintext-key", data_dir=tmp_path) == "sk-legacy-plaintext-key"

    # Corrupted / tampered / unknown envelopes never raise and return ""
    assert secret_store.unseal_secret("enc:v1:file:not-valid-base64!!!", data_dir=tmp_path) == ""
    assert secret_store.unseal_secret("enc:v1:file:AAAA", data_dir=tmp_path) == ""
    assert secret_store.unseal_secret("enc:v1:unknown:AAAA", data_dir=tmp_path) == ""

    sealed = secret_store.seal_secret("sk-tamper-check-1234", data_dir=tmp_path)
    tampered = sealed[:-4] + ("AAAA" if not sealed.endswith("AAAA") else "BBBB")
    assert secret_store.unseal_secret(tampered, data_dir=tmp_path) == ""

    # Missing keyfile returns "" safely
    (tmp_path / secret_store.KEYFILE_NAME).unlink()
    secret_store.clear_cache()
    assert secret_store.unseal_secret(sealed, data_dir=tmp_path) == ""


def test_settings_json_transparent_migration_masking_and_llm_loader(monkeypatch, tmp_path):
    from backend.api.v1 import settings as settings_api
    from backend.core.llm_manager_parts.settings_loader import load_settings

    fake_cfg = SimpleNamespace(
        paths=SimpleNamespace(
            data_dir=tmp_path,
            cache_dir=tmp_path / "cache",
            temp_dir=tmp_path / "temp",
            database_url="",
        ),
        app_name="AutoClip",
        app_version="1.7.8",
        debug_mode=False,
        host="127.0.0.1",
        port=8000,
        max_memory_usage=2048,
        dashscope_api_key="",
        openai_api_key="",
        gemini_api_key="",
        siliconflow_api_key="",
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
    )
    monkeypatch.setattr(settings_api, "get_desktop_config", lambda: fake_cfg)
    monkeypatch.setattr("backend.core.desktop_config.save_desktop_config", lambda cfg: True)
    monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)

    legacy_dashscope = "sk-dashscope-legacy-999988887777"
    legacy_openai = "sk-openai-legacy-111122223333"
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "api": {
                    "api_keys": {
                        "dashscope": legacy_dashscope,
                        "openai": legacy_openai,
                    },
                    "api_provider": "dashscope",
                    "api_model": "qwen-plus",
                }
            }
        ),
        encoding="utf-8",
    )

    app = FastAPI()
    app.include_router(settings_api.router, prefix="/api/v1")
    client = TestClient(app)

    # 1. GET is strictly read-only (never rewrites settings.json) and returns masked keys
    original_bytes = settings_file.read_bytes()
    resp = client.get("/api/v1/settings/")
    assert resp.status_code == 200
    assert settings_file.read_bytes() == original_bytes
    body = resp.json()
    assert legacy_dashscope not in json.dumps(body)
    assert legacy_openai not in json.dumps(body)
    assert body["api"]["api_keys"]["dashscope"] == "••••••••"
    assert "sk-d" not in body["api"]["api_keys"]["dashscope"]

    # 2. Startup migration seals legacy plaintext settings.json on disk (and is idempotent)
    migrated = secret_store.migrate_plaintext_secrets_on_startup(tmp_path)
    assert migrated == {"settings_migrated": True, "ai_models_migrated": False}
    assert secret_store.migrate_plaintext_secrets_on_startup(tmp_path) == {
        "settings_migrated": False,
        "ai_models_migrated": False,
    }

    disk_text = settings_file.read_text(encoding="utf-8")
    assert legacy_dashscope not in disk_text
    assert legacy_openai not in disk_text
    disk_json = json.loads(disk_text)
    assert disk_json["api"]["api_keys"]["dashscope"].startswith(secret_store.FILE_AES_PREFIX)
    assert disk_json["api"]["api_keys"]["openai"].startswith(secret_store.FILE_AES_PREFIX)

    # 3. PUT round-trip with masked dashscope + updated openai preserves real dashscope & seals new openai
    new_openai = "sk-openai-rotated-555566667777"
    body["api"]["api_keys"]["openai"] = new_openai
    put_resp = client.put("/api/v1/settings/", json=body)
    assert put_resp.status_code == 200

    disk_text_after = settings_file.read_text(encoding="utf-8")
    assert legacy_dashscope not in disk_text_after
    assert new_openai not in disk_text_after

    raw_after = settings_api._load_raw_settings()
    assert raw_after.api.api_keys.dashscope == legacy_dashscope
    assert raw_after.api.api_keys.openai == new_openai

    # 4. LLMManager settings_loader transparently unseals keys from encrypted settings.json
    monkeypatch.setattr("backend.services.ai_model_settings.get_data_directory", lambda: tmp_path)
    fake_mgr = SimpleNamespace(
        settings_file=settings_file,
        stored_legacy_providers=(),
        _ENV_KEY_FALLBACKS={},
        _apply_env_fallbacks=lambda d: None,
        _apply_local_preset=lambda d: None,
        _apply_cloud_preset=lambda d: None,
        _current_settings_stat=lambda: (None, None),
    )
    loaded = load_settings(fake_mgr)
    assert loaded["dashscope_api_key"] == legacy_dashscope
    assert loaded["openai_api_key"] == new_openai


def test_ai_model_settings_readonly_load_startup_migration_and_save_sealing(monkeypatch, tmp_path):
    from backend.services import ai_model_settings as ai

    monkeypatch.setattr(ai, "get_data_directory", lambda: tmp_path)
    legacy_key = "sk-aimodels-legacy-abcdef123456"
    target = tmp_path / "ai-model-settings.json"
    target.write_text(
        json.dumps(
            {
                "version": 1,
                "connections": [
                    {
                        "id": "conn-1",
                        "name": "DeepSeek",
                        "provider": "deepseek",
                        "base_url": "https://api.deepseek.com/v1",
                        "api_key": legacy_key,
                    }
                ],
                "analysis": {"connection_id": "conn-1", "model": "deepseek-chat", "model_source": "preset"},
            }
        ),
        encoding="utf-8",
    )

    # 1. load() is strictly read-only: returns plaintext in memory and NEVER alters file bytes on disk
    original_bytes = target.read_bytes()
    loaded = ai.load()
    assert loaded is not None
    assert loaded.connections[0].api_key == legacy_key
    assert target.read_bytes() == original_bytes

    # 2. Startup migration seals ai-model-settings.json on disk (and is idempotent)
    migrated = secret_store.migrate_plaintext_secrets_on_startup(tmp_path)
    assert migrated == {"settings_migrated": False, "ai_models_migrated": True}
    assert secret_store.migrate_plaintext_secrets_on_startup(tmp_path) == {
        "settings_migrated": False,
        "ai_models_migrated": False,
    }
    disk_text = target.read_text(encoding="utf-8")
    assert legacy_key not in disk_text
    assert json.loads(disk_text)["connections"][0]["api_key"].startswith(secret_store.FILE_AES_PREFIX)

    # 3. load() transparently unseals after migration
    loaded_after = ai.load()
    assert loaded_after is not None
    assert loaded_after.connections[0].api_key == legacy_key

    # 4. save() with rotated key seals on disk and masks in public() response
    rotated_key = "sk-aimodels-rotated-xyz987654321"
    updated = loaded_after.model_copy(
        update={
            "connections": [loaded_after.connections[0].model_copy(update={"api_key": rotated_key})],
        }
    )
    pub = ai.save(updated)
    assert pub["connections"][0]["has_key"] is True
    assert pub["connections"][0]["api_key_masked"] == "••••••••"
    assert rotated_key not in target.read_text(encoding="utf-8")

    reloaded = ai.load()
    assert reloaded is not None
    assert reloaded.connections[0].api_key == rotated_key


def test_seal_secret_raises_secret_store_error_instead_of_plaintext_fallback(monkeypatch, tmp_path):
    """CWE-311: non-plain mode must never silently return plaintext when 0600 file sealing fails."""
    monkeypatch.setenv("AUTOCLIP_SECRET_STORE_MODE", "file")
    monkeypatch.setattr(
        secret_store,
        "_get_or_create_file_master_key",
        lambda data_dir=None: (_ for _ in ()).throw(PermissionError("read-only data dir")),
    )
    with pytest.raises(secret_store.SecretStoreError):
        secret_store.seal_secret("sk-must-never-leak-plaintext", data_dir=tmp_path)


def test_unreadable_sealed_envelope_preserved_across_non_key_saves(monkeypatch, tmp_path):
    """Temporarily locked Keychain envelopes must not be wiped to '' when saving unrelated fields."""
    from backend.api.v1 import settings as settings_api
    from backend.services import ai_model_settings as ai

    monkeypatch.setattr(ai, "get_data_directory", lambda: tmp_path)
    monkeypatch.setattr(secret_store, "_keychain_read_master_key", lambda: None)

    locked_envelope = "enc:v1:kc-aes:dGVtcG9yYXJpbHktbG9ja2VkLWtleWNoYWluLWVudmVsb3Bl"

    # 1. ai-model-settings.json: update llm_max_concurrency while Keychain is locked (api_key omitted)
    ai_target = tmp_path / "ai-model-settings.json"
    ai_target.write_text(
        json.dumps(
            {
                "version": 1,
                "llm_max_concurrency": 4,
                "connections": [
                    {
                        "id": "conn-locked",
                        "name": "DeepSeek",
                        "provider": "deepseek",
                        "base_url": "https://api.deepseek.com/v1",
                        "api_key": locked_envelope,
                    }
                ],
                "analysis": {"connection_id": "conn-locked", "model": "deepseek-chat", "model_source": "preset"},
            }
        ),
        encoding="utf-8",
    )

    loaded = ai.load()
    assert loaded is not None
    assert loaded.connections[0].api_key == ""  # temporarily unreadable while keychain locked

    # Client sends back connection with api_key=None (did not edit key) and changes concurrency
    updated = loaded.model_copy(
        update={
            "llm_max_concurrency": 6,
            "connections": [loaded.connections[0].model_copy(update={"api_key": None})],
        }
    )
    ai.save(updated)
    saved_ai_doc = json.loads(ai_target.read_text(encoding="utf-8"))
    assert saved_ai_doc["llm_max_concurrency"] == 6
    assert saved_ai_doc["connections"][0]["api_key"] == locked_envelope

    # 2. settings.json: PUT changing log_level while Keychain is locked preserves original envelope
    fake_cfg = SimpleNamespace(
        paths=SimpleNamespace(
            data_dir=tmp_path,
            cache_dir=tmp_path / "cache",
            temp_dir=tmp_path / "temp",
            database_url="",
        ),
        app_name="AutoClip",
        app_version="1.7.8",
        debug_mode=False,
        host="127.0.0.1",
        port=8000,
        max_memory_usage=2048,
        dashscope_api_key="",
        openai_api_key="",
        gemini_api_key="",
        siliconflow_api_key="",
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
    )
    monkeypatch.setattr(settings_api, "get_desktop_config", lambda: fake_cfg)
    monkeypatch.setattr("backend.core.desktop_config.save_desktop_config", lambda cfg: True)
    monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)

    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "api": {
                    "api_keys": {"openai": locked_envelope},
                    "api_provider": "openai",
                    "api_model": "gpt-4o",
                },
                "logs": {"log_level": "INFO", "log_retention_days": 7},
            }
        ),
        encoding="utf-8",
    )

    app = FastAPI()
    app.include_router(settings_api.router, prefix="/api/v1")
    client = TestClient(app)

    payload = client.get("/api/v1/settings/").json()
    assert payload["api"]["api_keys"]["openai"] == ""
    payload["logs"]["log_level"] = "WARNING"
    put_resp = client.put("/api/v1/settings/", json=payload)
    assert put_resp.status_code == 200

    saved_settings_doc = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved_settings_doc["logs"]["log_level"] == "WARNING"
    assert saved_settings_doc["api"]["api_keys"]["openai"] == locked_envelope

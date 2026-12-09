"""Unit tests for the Unified Dynamic ASR Catalog, Ed25519 signature verification,
offline fail-closed fallback, catalog merge, hardware recommendation, and large-v3-turbo rollout.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core import asr_catalog, asr_model_catalog
from backend.services import ai_model_settings, whisper_model_manager as wmm, whisper_runtime
from backend.utils.speech_recognizer import SpeechRecognitionConfig


def _keypair() -> tuple[Ed25519PrivateKey, str]:
    private = Ed25519PrivateKey.generate()
    pub_bytes = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private, base64.b64encode(pub_bytes).decode("ascii")


def _sign(private: Ed25519PrivateKey, payload: dict) -> dict:
    sig = private.sign(asr_catalog.canonical_bytes(payload))
    return {"payload": payload, "signature": base64.b64encode(sig).decode("ascii")}


def _sample_remote_payload(
    *,
    now: datetime,
    sequence: int = 2,
    min_app: str = "1.7.0",
    max_app: str = "2.9.9",
    extra_local: list[dict] | None = None,
    extra_cloud: dict | None = None,
) -> dict:
    return {
        "schema": asr_catalog.SCHEMA,
        "sequence": sequence,
        "issued_at": (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "min_app": min_app,
        "max_app": max_app,
        "local_models": extra_local
        if extra_local is not None
        else [
            {
                "engine": "faster-whisper",
                "model_id": "distil-large-v3",
                "repo_id": "Systran/faster-distil-whisper-large-v3",
                "mirrors": {
                    "huggingface": "Systran/faster-distil-whisper-large-v3",
                    "hf-mirror": "Systran/faster-distil-whisper-large-v3",
                    "modelscope": "Systran/faster-distil-whisper-large-v3",
                },
                "size": "~1.5 GB",
                "size_bytes": 1550000000,
                "min_ram_gb": 8,
                "languages": ["en"],
                "supports_word_timestamps": True,
                "tier": "turbo",
                "accuracy": "高",
                "speed": "快",
                "description": "English distilled large-v3",
            }
        ],
        "cloud_providers": extra_cloud
        if extra_cloud is not None
        else {
            "mistral": {
                "models": ["voxtral-mini-transcribe-3"],
                "sync_models": ["voxtral-mini-transcribe-3"],
                "adapter": "openai",
                "adapters": {"voxtral-mini-transcribe-3": "openai"},
                "supports_word_timestamps": True,
            }
        },
    }


def test_bundled_catalog_contains_structured_large_v3_turbo_and_cloud_providers():
    bundled = asr_catalog.load_bundled_catalog()
    assert bundled["schema"] == asr_catalog.SCHEMA
    by_id = {m["model_id"]: m for m in bundled["local_models"] if m["engine"] == "faster-whisper"}
    assert {"tiny", "base", "small", "medium", "large-v3-turbo", "large-v3"} <= set(by_id)

    turbo = by_id["large-v3-turbo"]
    assert turbo["repo_id"] == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert turbo["mirrors"]["huggingface"] == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert turbo["mirrors"]["hf-mirror"] == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert turbo["mirrors"]["modelscope"] == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert turbo["supports_word_timestamps"] is True
    assert turbo["min_ram_gb"] == 8.0
    assert turbo["tier"] == "turbo"
    assert "multilingual" in turbo["languages"]

    assert "whisper-1" in bundled["cloud_providers"]["openai"]["models"]
    assert "qwen-audio-3.1-asr-flash" in bundled["cloud_providers"]["dashscope"]["sync_models"]


def test_ed25519_signature_verification_and_rejection_rules():
    private, public_key = _keypair()
    _, other_public_key = _keypair()
    now = datetime(2026, 12, 9, 6, 0, 0, tzinfo=timezone.utc)

    payload = _sample_remote_payload(now=now, sequence=2)
    signed = _sign(private, payload)

    ok = asr_catalog.verify_signed_document(signed, public_key=public_key, app_version="1.7.1", now=now)
    assert ok.ok is True
    assert ok.payload is not None

    # Wrong public key -> rejected
    wrong_key = asr_catalog.verify_signed_document(signed, public_key=other_public_key, app_version="1.7.1", now=now)
    assert wrong_key.ok is False
    assert wrong_key.reason == "invalid_signature"

    # Tampered payload -> rejected
    tampered = json.loads(json.dumps(signed))
    tampered["payload"]["sequence"] = 99
    assert asr_catalog.verify_signed_document(tampered, public_key=public_key, app_version="1.7.1", now=now).reason == "invalid_signature"

    # Expired document -> rejected
    expired_payload = _sample_remote_payload(now=now - timedelta(days=60), sequence=3)
    expired_doc = _sign(private, expired_payload)
    assert asr_catalog.verify_signed_document(expired_doc, public_key=public_key, app_version="1.7.1", now=now).reason == "expired"

    # App version below min_app -> rejected
    future_min = _sign(private, _sample_remote_payload(now=now, sequence=4, min_app="2.0.0"))
    assert asr_catalog.verify_signed_document(future_min, public_key=public_key, app_version="1.7.1", now=now).reason == "app_below_min"

    # Path-traversal repo_id -> rejected even if signed
    evil_local = _sample_remote_payload(
        now=now,
        sequence=5,
        extra_local=[
            {
                "engine": "faster-whisper",
                "model_id": "evil-model",
                "repo_id": "../etc/passwd",
                "size_bytes": 1000,
                "min_ram_gb": 2,
                "languages": ["en"],
                "supports_word_timestamps": True,
            }
        ],
    )
    assert asr_catalog.verify_signed_document(_sign(private, evil_local), public_key=public_key, app_version="1.7.1", now=now).reason == "invalid_local_model_entry"


def test_remote_refresh_merge_atomic_cache_and_offline_fail_closed(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("AUTOCLIP_ASR_CATALOG_DISABLE_REMOTE", raising=False)
    private, public_key = _keypair()
    now = datetime(2026, 12, 9, 6, 0, 0, tzinfo=timezone.utc)
    signed_bytes = json.dumps(_sign(private, _sample_remote_payload(now=now, sequence=3))).encode("utf-8")

    cfg = asr_catalog.AsrCatalogConfig(
        enabled=True,
        url="https://example.invalid/asr-catalog.json",
        fallback_urls=("https://fallback.invalid/asr-catalog.json",),
        public_key=public_key,
        min_sequence=1,
    )

    # 1. Offline / network error -> 100% fail-closed to bundled defaults
    def _offline_get(url: str, timeout: float, max_bytes: int) -> bytes:
        raise ConnectionError("offline")

    offline_client = asr_catalog.AsrCatalogClient(
        cfg, data_dir=tmp_path / "offline", app_version="1.7.1", http_get=_offline_get, now=lambda: now
    )
    res = offline_client.refresh_now()
    assert res.ok is False
    active = offline_client.active_catalog()
    assert active["source"] == "bundled"
    assert any(m["model_id"] == "large-v3-turbo" for m in active["local_models"])

    # 2. Primary fails, fallback returns valid signed catalog -> merged & cached atomically
    seen_urls: list[str] = []

    def _fallback_ok_get(url: str, timeout: float, max_bytes: int) -> bytes:
        seen_urls.append(url)
        if "fallback" not in url:
            raise TimeoutError("primary timed out")
        return signed_bytes

    cache_dir = tmp_path / "cached"
    client = asr_catalog.AsrCatalogClient(
        cfg, data_dir=cache_dir, app_version="1.7.1", http_get=_fallback_ok_get, now=lambda: now
    )
    ok = client.refresh_now()
    assert ok.ok is True
    assert len(seen_urls) == 2
    assert client.state_path.is_file()

    # Bind as active global client and verify dynamic propagation to WhisperModelManager,
    # SpeechRecognitionConfig, ai_model_settings, and asr_model_catalog!
    monkeypatch.setattr(asr_catalog, "_client", client)
    active_merged = asr_catalog.get_active_catalog()
    assert active_merged["source"] == "remote"
    assert active_merged["sequence"] == 3
    local_ids = {m["model_id"] for m in active_merged["local_models"]}
    assert {"base", "large-v3-turbo", "distil-large-v3"} <= local_ids
    assert "distil-large-v3" in wmm.WhisperModelManager().model_configs
    assert SpeechRecognitionConfig(model="distil-large-v3").model == "distil-large-v3"
    assert ai_model_settings.Transcription(provider="whisper_local", model="distil-large-v3").model == "distil-large-v3"
    assert asr_model_catalog.adapter("mistral", "voxtral-mini-transcribe-3") == "openai"

    # 3. Corrupt primary cache recovers cleanly from .bak after a second update
    signed_seq4 = json.dumps(_sign(private, _sample_remote_payload(now=now, sequence=4))).encode("utf-8")
    client_v4 = asr_catalog.AsrCatalogClient(
        cfg, data_dir=cache_dir, app_version="1.7.1", http_get=lambda *a: signed_seq4, now=lambda: now
    )
    assert client_v4.refresh_now().ok is True
    assert client_v4.backup_path.is_file()
    client_v4.state_path.write_text("{corrupt", encoding="utf-8")

    reloaded = asr_catalog.AsrCatalogClient(
        cfg, data_dir=cache_dir, app_version="1.7.1", http_get=_offline_get, now=lambda: now
    )
    assert reloaded.active_catalog()["source"] == "remote"
    assert reloaded.active_catalog()["sequence"] == 3


def test_hardware_recommendation_advisory_and_never_overwrites_saved_selection(tmp_path: Path, monkeypatch):
    models = asr_catalog.get_local_whisper_models()

    mac_16gb = asr_catalog.HardwareProfile("Darwin", "arm64", 16.0, True)
    win_32gb = asr_catalog.HardwareProfile("Windows", "amd64", 32.0, False)
    laptop_8gb = asr_catalog.HardwareProfile("Windows", "amd64", 8.0, False)
    low_ram_4gb = asr_catalog.HardwareProfile("Windows", "amd64", 4.0, False)
    unknown_ram = asr_catalog.HardwareProfile("Linux", "x86_64", None, False)

    assert asr_catalog.recommend_local_whisper_model(mac_16gb, models) == "large-v3-turbo"
    assert asr_catalog.recommend_local_whisper_model(win_32gb, models) == "large-v3-turbo"
    assert asr_catalog.recommend_local_whisper_model(laptop_8gb, models) == "small"
    assert asr_catalog.recommend_local_whisper_model(low_ram_4gb, models) == "base"
    assert asr_catalog.recommend_local_whisper_model(unknown_ram, models) == "base"

    # Existing saved user selection must stay untouched regardless of recommendation
    saved = ai_model_settings.Transcription(provider="whisper_local", model="tiny", model_source="user")
    assert saved.model == "tiny"


def test_large_v3_turbo_canonical_readiness_and_api_endpoints(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path / "whisper-models")
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: True)
    monkeypatch.setattr(
        asr_catalog,
        "detect_hardware_profile",
        lambda: asr_catalog.HardwareProfile("Darwin", "arm64", 16.0, True),
    )

    assert wmm.canonical_model_name("turbo") == "large-v3-turbo"
    assert wmm.canonical_model_name("large-v3-turbo") == "large-v3-turbo"
    assert SpeechRecognitionConfig(model="large-v3-turbo").model == "large-v3-turbo"
    assert ai_model_settings.Transcription(provider="whisper_local", model="large-v3-turbo").model == "large-v3-turbo"

    # Populate a complete local snapshot for large-v3-turbo
    snap = (
        tmp_path
        / "whisper-models"
        / "hub"
        / "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo"
        / "snapshots"
        / "complete"
    )
    snap.mkdir(parents=True)
    for fname in ("model.bin", "config.json", "tokenizer.json", "vocabulary.json"):
        (snap / fname).write_bytes(b"ok")

    mgr = wmm.WhisperModelManager()
    assert mgr.get_local_model_path("large-v3-turbo") == snap
    assert mgr.get_local_model_path("turbo") == snap
    info = mgr.get_model_info("large-v3-turbo")
    assert info is not None
    assert info.status == wmm.ModelStatus.DOWNLOADED
    assert info.recommended is True
    assert info.supports_word_timestamps is True
    assert info.engine == "faster-whisper"

    # Verify HTTP API endpoints (/whisper-models and /asr-catalog)
    monkeypatch.setattr(wmm, "_model_manager", mgr)
    from backend.api.v1.speech_recognition import router

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    with TestClient(app) as api:
        models_resp = api.get("/api/v1/whisper-models")
        assert models_resp.status_code == 200
        rows = {row["name"]: row for row in models_resp.json()}
        assert "large-v3-turbo" in rows
        assert rows["large-v3-turbo"]["status"] == "downloaded"
        assert rows["large-v3-turbo"]["recommended"] is True
        assert rows["large-v3-turbo"]["supportsWordTimestamps"] is True
        assert rows["large-v3-turbo"]["engine"] == "faster-whisper"

        cat_resp = api.get("/api/v1/asr-catalog")
        assert cat_resp.status_code == 200
        body = cat_resp.json()
        assert body["source"] == "bundled"
        assert body["recommended_whisper_model"] == "large-v3-turbo"
        assert any(m["model_id"] == "large-v3-turbo" for m in body["local_models"])

"""Tests for Labs settings API, silent fail-safe AutoMotion post-packaging, and telemetry contracts."""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core import event_catalog
from backend.services import labs_settings
from backend.services.studio import attempts
from backend.services.studio.automotion import studio_bridge


def test_labs_settings_defaults_and_api_roundtrip(tmp_path, monkeypatch):
    from backend.api.v1.settings import router

    monkeypatch.setattr(labs_settings, "settings_path", lambda: tmp_path / "labs-settings.json")
    monkeypatch.delenv("AUTOCLIP_LABS_UI", raising=False)

    default = labs_settings.load_settings()
    assert default.automotion_enabled is False
    assert default.style_clone_enabled is False

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    with TestClient(app) as api:
        resp = api.get("/api/v1/settings/labs")
        assert resp.status_code == 200
        assert resp.json() == {
            "automotion_enabled": False,
            "style_clone_enabled": False,
            "labs_ui_forced": False,
        }

        put_resp = api.put(
            "/api/v1/settings/labs",
            json={"automotion_enabled": True, "style_clone_enabled": False},
        )
        assert put_resp.status_code == 200
        assert put_resp.json() == {"automotion_enabled": True, "style_clone_enabled": False}

        get_again = api.get("/api/v1/settings/labs")
        assert get_again.status_code == 200
        assert get_again.json() == {
            "automotion_enabled": True,
            "style_clone_enabled": False,
            "labs_ui_forced": False,
        }

        # StrictBool rejects non-bool strings; extra='forbid' rejects unknown keys
        assert api.put("/api/v1/settings/labs", json={"automotion_enabled": "true"}).status_code == 422
        assert (
            api.put(
                "/api/v1/settings/labs",
                json={"automotion_enabled": True, "unknown_flag": True},
            ).status_code
            == 422
        )

    assert labs_settings.load_settings().automotion_enabled is True
    assert labs_settings.load_settings().style_clone_enabled is False


def test_labs_settings_unreadable_file_defaults_off(tmp_path, monkeypatch, caplog):
    path = tmp_path / "labs-settings.json"
    monkeypatch.setattr(labs_settings, "settings_path", lambda: path)
    labs_settings._unreadable_logged = False
    path.write_text("{corrupt", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="backend.services.labs_settings"):
        loaded = labs_settings.load_settings()
    assert loaded.automotion_enabled is False
    assert loaded.style_clone_enabled is False
    assert any("labs-settings.json is unreadable" in r.message for r in caplog.records)


def test_is_automotion_enabled_env_and_file_precedence(tmp_path, monkeypatch):
    monkeypatch.setattr(labs_settings, "settings_path", lambda: tmp_path / "labs-settings.json")
    monkeypatch.delenv("AUTOCLIP_AUTOMOTION", raising=False)

    # 1. Default off
    assert labs_settings.is_automotion_enabled() is False

    # 2. Enabled via labs-settings.json
    labs_settings.save_settings(labs_settings.LabsSettings(automotion_enabled=True))
    assert labs_settings.is_automotion_enabled() is True

    # 3. Force-off via env overrides labs-settings.json=True
    for val in ("0", "false", "no", "off", " FALSE "):
        monkeypatch.setenv("AUTOCLIP_AUTOMOTION", val)
        assert labs_settings.is_automotion_enabled() is False

    # 4. Force-on via env overrides labs-settings.json=False
    labs_settings.save_settings(labs_settings.LabsSettings(automotion_enabled=False))
    for val in ("1", "true", "yes", "on", " TRUE "):
        monkeypatch.setenv("AUTOCLIP_AUTOMOTION", val)
        assert labs_settings.is_automotion_enabled() is True

    # 5. Unrecognized env falls back to settings file
    monkeypatch.setenv("AUTOCLIP_AUTOMOTION", "")
    assert labs_settings.is_automotion_enabled() is False


def test_labs_ui_forced_env_override(tmp_path, monkeypatch):
    from backend.api.v1.settings import router

    monkeypatch.setattr(labs_settings, "settings_path", lambda: tmp_path / "labs-settings.json")
    monkeypatch.delenv("AUTOCLIP_LABS_UI", raising=False)
    assert labs_settings.is_labs_ui_forced() is False

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    with TestClient(app) as api:
        assert api.get("/api/v1/settings/labs").json()["labs_ui_forced"] is False

        for val in ("1", "true", "yes", "on", " TRUE "):
            monkeypatch.setenv("AUTOCLIP_LABS_UI", val)
            assert labs_settings.is_labs_ui_forced() is True
            assert api.get("/api/v1/settings/labs").json()["labs_ui_forced"] is True

        for val in ("0", "false", "no", "off", ""):
            monkeypatch.setenv("AUTOCLIP_LABS_UI", val)
            assert labs_settings.is_labs_ui_forced() is False
            assert api.get("/api/v1/settings/labs").json()["labs_ui_forced"] is False


def test_apply_automotion_post_packaging_disabled_is_zero_op(tmp_path, monkeypatch):
    monkeypatch.setattr(labs_settings, "is_automotion_enabled", lambda: False)
    video_path = tmp_path / "clean.mp4"
    original_bytes = b"\x00\x00\x00\x18ftypmp42clean-template-bytes"
    video_path.write_bytes(original_bytes)

    called = False

    class _ExplodingEngine:
        def __init__(self, *args, **kwargs):
            nonlocal called
            called = True
            raise AssertionError("AutoMotionV8Engine must not be instantiated when disabled")

    monkeypatch.setattr(studio_bridge, "AutoMotionV8Engine", _ExplodingEngine)

    out_path, meta = studio_bridge.apply_automotion_post_packaging(video_path, None, work_dir=tmp_path / "work")
    assert out_path == video_path
    assert meta == {"automotion_enabled": False, "automotion_fallback": False}
    assert called is False
    assert video_path.read_bytes() == original_bytes


def test_apply_automotion_post_packaging_success_replaces_atomically(tmp_path, monkeypatch):
    monkeypatch.setattr(labs_settings, "is_automotion_enabled", lambda: True)
    video_path = tmp_path / "clean.mp4"
    original_bytes = b"\x00\x00\x00\x18ftypmp42clean-template-bytes"
    enhanced_bytes = b"\x00\x00\x00\x18ftypmp42automotion-enhanced-bytes"
    video_path.write_bytes(original_bytes)

    class _SuccessEngine:
        def run_clip(self, *, output_mp4_path, **kwargs):
            out = tmp_path / "work" / output_mp4_path.name if not output_mp4_path.is_absolute() else output_mp4_path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(enhanced_bytes)
            return SimpleNamespace(
                output_mp4_path=str(out),
                approved_artifacts=[SimpleNamespace(cue_id="cue_1")],
            )

    monkeypatch.setattr(studio_bridge, "AutoMotionV8Engine", _SuccessEngine)

    out_path, meta = studio_bridge.apply_automotion_post_packaging(
        video_path,
        None,
        title="Test Clip",
        language="zh",
        work_dir=tmp_path / "work",
    )
    assert out_path == video_path
    assert meta == {"automotion_enabled": True, "automotion_fallback": False}
    assert video_path.read_bytes() == enhanced_bytes


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: RuntimeError("playwright chromium missing"),
        lambda: TimeoutError("automotion render timed out"),
    ],
)
def test_apply_automotion_post_packaging_exception_fallback(tmp_path, monkeypatch, exc_factory):
    monkeypatch.setattr(labs_settings, "is_automotion_enabled", lambda: True)
    video_path = tmp_path / "clean.mp4"
    original_bytes = b"\x00\x00\x00\x18ftypmp42clean-template-bytes"
    video_path.write_bytes(original_bytes)

    class _FailingEngine:
        def run_clip(self, **kwargs):
            raise exc_factory()

    monkeypatch.setattr(studio_bridge, "AutoMotionV8Engine", _FailingEngine)

    out_path, meta = studio_bridge.apply_automotion_post_packaging(
        video_path,
        None,
        work_dir=tmp_path / "work",
    )
    assert out_path == video_path
    assert meta == {"automotion_enabled": True, "automotion_fallback": True}
    assert video_path.read_bytes() == original_bytes


def test_apply_automotion_post_packaging_zero_approved_cues_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(labs_settings, "is_automotion_enabled", lambda: True)
    video_path = tmp_path / "clean.mp4"
    original_bytes = b"\x00\x00\x00\x18ftypmp42clean-template-bytes"
    video_path.write_bytes(original_bytes)

    class _EmptyCuesEngine:
        def run_clip(self, *, output_mp4_path, **kwargs):
            output_mp4_path.parent.mkdir(parents=True, exist_ok=True)
            output_mp4_path.write_bytes(b"should-not-replace")
            return SimpleNamespace(output_mp4_path=str(output_mp4_path), approved_artifacts=[])

    monkeypatch.setattr(studio_bridge, "AutoMotionV8Engine", _EmptyCuesEngine)

    out_path, meta = studio_bridge.apply_automotion_post_packaging(
        video_path,
        None,
        work_dir=tmp_path / "work",
    )
    assert out_path == video_path
    assert meta == {"automotion_enabled": True, "automotion_fallback": True}
    assert video_path.read_bytes() == original_bytes


@pytest.mark.parametrize(
    ("kind", "expected_event"),
    [
        ("generation", "studio_generation_finished"),
        ("production", "studio_production_finished"),
    ],
)
def test_automotion_telemetry_properties_validate_against_event_catalog(kind, expected_event):
    assert "automotion_enabled" in attempts.SUMMARY_KEYS
    assert "automotion_fallback" in attempts.SUMMARY_KEYS

    receipt = {
        "attempt_id": "t-1234567890abcdef1234567890abcdef",
        "flow_id": "t-fedcba0987654321fedcba0987654321",
        "sequence": 1,
        "kind": kind,
        "state": "completed",
        "summary": {
            "automotion_enabled": True,
            "automotion_fallback": False,
        },
    }
    event_payload = attempts._terminal_event(receipt)
    assert event_payload["event"] == expected_event
    assert event_payload["properties"]["automotion_enabled"] is True
    assert event_payload["properties"]["automotion_fallback"] is False

    errors = event_catalog.validate_event(event_payload["event"], event_payload["properties"])
    assert errors == []

    # Also validate fallback=True
    receipt_fb = {
        **receipt,
        "summary": {
            "automotion_enabled": True,
            "automotion_fallback": True,
        },
    }
    event_fb = attempts._terminal_event(receipt_fb)
    assert event_fb["properties"]["automotion_enabled"] is True
    assert event_fb["properties"]["automotion_fallback"] is True
    assert event_catalog.validate_event(event_fb["event"], event_fb["properties"]) == []

"""Regression tests for Study #03 setup conversion 3 blockers (v1.8.2)."""

from __future__ import annotations

import asyncio

import pytest

from backend.api.v1.settings_probe import test_api_connection as run_test_api_connection
from backend.api.v1.settings_schemas import TestApiRequest
from backend.core.connection_test_codes import CONNECTION_TEST_ERROR_CODES
from backend.services import ai_model_settings as ai_models
from backend.services.studio import readiness


def test_quota_exhausted_system_update_does_not_cause_409_on_user_key_save(tmp_path, monkeypatch):
    """Background quota_exhausted_at stamp must not bump field_revisions['connections'] into a 409 loop."""
    monkeypatch.setattr(ai_models, "path", lambda: tmp_path / "ai-model-settings.json")

    initial = ai_models.ModelSettings(
        connections=[
            ai_models.Connection(
                id="conn-gemini",
                provider="gemini",
                name="Gemini",
                api_key="AIzaSyOldKey1234567890",
            )
        ],
        analysis=ai_models.Assignment(
            connection_id="conn-gemini",
            model="gemini-2.5-flash",
            capability="multimodal",
            model_source="preset",
        ),
    )
    saved_v1 = ai_models.save(initial)
    rev_v1 = saved_v1["revision"]

    # Background quota exhaustion stamp bumps revision, but uses system_update=True
    readiness.mark_analysis_quota_exhausted()
    after_stamp = ai_models.for_editing()
    assert after_stamp.revision == rev_v1 + 1
    assert after_stamp.connections[0].quota_exhausted_at is not None

    # User who still holds rev_v1 pastes a fresh API key and saves -> must NOT raise SettingsConflict (409)
    user_update = ai_models.ModelSettings.model_validate({
        **saved_v1,
        "revision": rev_v1,
        "connections": [
            {
                **saved_v1["connections"][0],
                "api_key": "AIzaSyBrandNewKey987654321",
            }
        ],
    })
    saved_v2 = ai_models.save(user_update, edited_fields={"connections"})
    assert saved_v2["revision"] == rev_v1 + 2

    final_doc = ai_models.for_editing()
    assert final_doc.connections[0].api_key == "AIzaSyBrandNewKey987654321"
    assert final_doc.connections[0].quota_exhausted_at is None


def test_lmstudio_probe_failure_preserves_provider_and_emits_error_code(monkeypatch):
    """Failed lmstudio test_api_connection must preserve provider='lmstudio' and return closed-set error_code."""
    from backend.core import llm_providers

    class _FailProvider:
        def __init__(self, **_kwargs):
            pass

        def test_connection(self):
            return False

    monkeypatch.setattr(llm_providers, "OpenAIProvider", _FailProvider)
    res = asyncio.run(
        run_test_api_connection(
            TestApiRequest(provider="lmstudio", api_key="", model="my-local-gguf")
        )
    )
    assert res["success"] is False
    assert res["provider"] == "lmstudio"
    assert res["error_code"] in CONNECTION_TEST_ERROR_CODES
    assert res["error_type"]

    class _TimeoutProvider:
        def __init__(self, **_kwargs):
            pass

        def test_connection(self):
            raise TimeoutError("local server not responding")

    monkeypatch.setattr(llm_providers, "OpenAIProvider", _TimeoutProvider)
    res_to = asyncio.run(
        run_test_api_connection(
            TestApiRequest(provider="lmstudio", api_key="", model="my-local-gguf")
        )
    )
    assert res_to["success"] is False
    assert res_to["provider"] == "lmstudio"
    assert res_to["error_code"] == "timeout"
    assert res_to["error_type"] == "timeout"

"""Regression suite for Axe 2: 2-second real structured JSON + vision probe and 1-click autofix."""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services import ai_model_settings as ai
from backend.services import provider_validation as pv


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(ai, "migrate_legacy", lambda: ai.ModelSettings())


class _FakeResponse:
    def __init__(self, status: int, payload, headers=None, text=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {"content-type": "application/json"}
        self.text = text if text is not None else (payload if isinstance(payload, str) else json.dumps(payload))

    def json(self):
        return json.loads(self._payload) if isinstance(self._payload, str) else self._payload


class _FakeClient:
    def __init__(self, handler):
        self.handler = handler

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, headers=None):
        return self.handler("GET", url, headers, None)

    def post(self, url, json=None, headers=None):
        return self.handler("POST", url, headers, json)


def test_quick_probe_blocks_non_json_reply_and_recommends_backup_model(monkeypatch):
    """A model replying plain prose instead of JSON is caught in ~2s with json_incompatible + backup suggestion."""
    posted = []

    def handler(method, url, headers, body):
        if method == "GET":
            return _FakeResponse(200, {"data": [{"id": "broken-prose-model"}, {"id": "qwen3.8-flash"}, {"id": "gemini-3.8-flash"}]})
        posted.append(body)
        return _FakeResponse(200, {"choices": [{"message": {"content": "Sure! I am happy to help you today."}}]})

    monkeypatch.setattr("httpx.Client", lambda *a, **kw: _FakeClient(handler))
    conn = ai.Connection(id="apimart", name="APIMart", provider="apimart", api_key="sk-test")
    result = pv.validate_connection(conn, "broken-prose-model")

    assert result.ok is False
    assert result.error_code == "json_incompatible"
    assert result.hint_key == pv.JSON_INCOMPATIBLE_HINT
    assert "broken-prose-model" not in (result.recommended.get("analysis") or [])
    assert result.recommended.get("analysis")
    assert "JSON" in posted[0]["messages"][0]["content"]


def test_quick_probe_auto_heals_preset_default_when_first_model_fails_json_or_400(monkeypatch):
    """When a preset default returns non-JSON or HTTP 400, validate_connection auto-heals to a passing live candidate."""
    probed: list[str] = []

    def handler(method, url, headers, body):
        if method == "GET":
            return _FakeResponse(200, {"data": [{"id": "deepseek-v4-flash"}, {"id": "qwen3.8-flash"}, {"id": "gemini-3.8-flash"}]})
        model = body["model"]
        probed.append(model)
        if model == "deepseek-v4-flash":
            return _FakeResponse(200, {"choices": [{"message": {"content": "Error: model temporarily broken"}}]})
        return _FakeResponse(200, {"choices": [{"message": {"content": '{"ok": true}'}}]})

    monkeypatch.setattr("httpx.Client", lambda *a, **kw: _FakeClient(handler))
    conn = ai.Connection(id="apimart", name="APIMart", provider="apimart", api_key="sk-test")
    result = pv.validate_connection(conn, "deepseek-v4-flash")

    assert result.ok is True
    assert result.validated_model in ("qwen3.8-flash", "gemini-3.8-flash")
    assert probed[0] == "deepseek-v4-flash"
    assert result.validated_model in probed


def test_vision_probe_failure_populates_recommended_vision_alternatives(monkeypatch):
    from backend.api.v1 import settings as settings_api
    from backend.services.studio import vision_settings

    def fake_validate(connection, model, **kwargs):
        return pv.ValidationResult(
            ok=True,
            result="ok",
            normalized_base_url="https://api.cometapi.com/v1",
            base_url_host="api.cometapi.com",
            model_ids=["gpt-4o-mini", "gemini-2.5-flash"],
            recommended={"analysis": ["deepseek-chat"], "vision": ["gpt-4o-mini", "gemini-2.5-flash"]},
        )

    monkeypatch.setattr(pv, "validate_connection_with_probe", fake_validate)
    monkeypatch.setattr(vision_settings, "test", lambda *_a, **_kw: {"ok": False})

    app = FastAPI()
    app.include_router(settings_api.router)
    with TestClient(app) as client:
        resp = client.post(
            "/settings/ai-models/test",
            json={
                "connection": {
                    "id": "comet",
                    "name": "CometAPI",
                    "provider": "cometapi",
                    "base_url": "https://api.cometapi.com/v1",
                    "api_key": "sk-test",
                },
                "model": "gpt-4o-mini",
                "vision": True,
                "purpose": "analysis",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error_code"] == "vision_unsupported"
    assert body["recommended"]["vision"] == ["gemini-2.5-flash"]


def test_quick_probe_retries_truncated_json_with_reasoning_budget(monkeypatch):
    """A model truncated by finish_reason=length on PROBE_MAX_TOKENS gets retried with PROBE_REASONING_MAX_TOKENS."""
    seen_tokens: list[int] = []

    def handler(method, url, headers, body):
        if method == "GET":
            return _FakeResponse(200, {"data": [{"id": "verbose-json-model"}]})
        tok = int(body.get("max_tokens") or body.get("max_completion_tokens") or 0)
        seen_tokens.append(tok)
        if tok < pv.PROBE_REASONING_MAX_TOKENS:
            return _FakeResponse(200, {
                "choices": [{
                    "message": {"content": "```json\n{\"ok\":"},
                    "finish_reason": "length",
                }],
            })
        return _FakeResponse(200, {
            "choices": [{
                "message": {"content": "```json\n{\"ok\": true}\n```"},
                "finish_reason": "stop",
            }],
        })

    monkeypatch.setattr("httpx.Client", lambda *a, **kw: _FakeClient(handler))
    conn = ai.Connection(id="custom", name="Custom", provider="compatible", base_url="https://relay.example/v1", api_key="sk-test")
    result = pv.validate_connection(conn, "verbose-json-model")

    assert result.ok is True
    assert seen_tokens == [pv.PROBE_MAX_TOKENS, pv.PROBE_REASONING_MAX_TOKENS]

"""Regression suite for Axe 1A: same-provider multi-candidate auto-failover."""
from __future__ import annotations

import io
import json
import urllib.error
from types import SimpleNamespace

import pytest

from backend.core import job_budget, llm_degrade as degrade
from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.llm_manager import LLMManager
from backend.services.studio import intelligence


def _http_err(status: int, message: str, code: str | None = None, extra: dict | None = None):
    err = RuntimeError(message)
    err.status_code = status
    err.body = extra if extra is not None else (
        {"error": {"code": code, "message": message}} if code else {"error": {"message": message}}
    )
    return err


def _urllib_http_err(status: int, payload: dict | str) -> urllib.error.HTTPError:
    raw = json.dumps(payload).encode("utf-8") if isinstance(payload, dict) else payload.encode("utf-8")
    return urllib.error.HTTPError(
        url="https://api.cometapi.com/v1/chat/completions",
        code=status,
        msg="error",
        hdrs={},
        fp=io.BytesIO(raw),
    )


def _fake_manager(fn, *, source: str = "preset", provider: str = "apimart", model: str = "deepseek-v4-flash"):
    manager = LLMManager.__new__(LLMManager)
    manager.settings = {
        "model_source": source,
        "model_name": model,
        "connection_provider": provider,
        "llm_provider": "openai",
    }
    manager.current_provider = SimpleNamespace(model_name=model)
    manager._reload_if_settings_changed = lambda: None
    manager.get_current_provider_info = lambda: {"available": True, "provider": provider, "model": model}
    manager.call = fn
    return manager


@pytest.mark.parametrize(
    "error",
    [
        _http_err(400, "bad model request"),
        _http_err(429, "too many requests"),
        _http_err(502, "bad gateway"),
        _http_err(503, "service unavailable", extra={"error": {"code": 503, "status": "UNAVAILABLE"}}),
        _http_err(504, "gateway timeout"),
        TimeoutError("read timed out"),
        ModelResponseInvalid("not valid json"),
    ],
)
def test_text_json_auto_failover_on_model_and_gateway_errors(monkeypatch, error):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    seen: list[str] = []

    def fake_call(_prompt, _data=None, *, model=None, **_kw):
        chosen = str(model or "deepseek-v4-flash")
        seen.append(chosen)
        if chosen == "deepseek-v4-flash":
            if isinstance(error, ModelResponseInvalid):
                return "not-json-at-all"
            raise error
        return '{"ok": true, "clips": [1]}'

    manager = _fake_manager(fake_call, source="preset", provider="apimart", model="deepseek-v4-flash")
    from backend.utils import llm_client

    client = llm_client.LLMClient.__new__(llm_client.LLMClient)
    client.llm_manager = manager
    monkeypatch.setattr(llm_client, "LLMClient", lambda: client)

    result = intelligence.text_json("pick clips", {"rows": "0|00:00|hello"})
    assert result == {"ok": True, "clips": [1]}
    assert seen == ["deepseek-v4-flash", "qwen3.8-flash"]
    assert manager.settings["model_name"] == "deepseek-v4-flash"


@pytest.mark.parametrize(
    "error",
    [
        _http_err(401, "invalid api key", "invalid_api_key"),
        _http_err(402, "insufficient balance", "insufficient_balance"),
        _http_err(429, "quota exceeded", "insufficient_quota"),
        _http_err(403, "permission denied", "permission_denied"),
        _http_err(400, "maximum context length exceeded"),
        _http_err(400, "data_inspection_failed"),
        _http_err(500, "internal server error"),
    ],
)
def test_non_degradable_errors_never_switch_models(monkeypatch, error):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    seen: list[str] = []

    def fake_call(_prompt, _data=None, *, model=None, **_kw):
        seen.append(str(model or "deepseek-v4-flash"))
        raise error

    manager = _fake_manager(fake_call, source="preset", provider="apimart", model="deepseek-v4-flash")
    with pytest.raises(Exception):
        manager.call_with_retry("p")
    assert set(seen) == {"deepseek-v4-flash"}


def test_job_sticky_failover_prefers_healthy_candidate_across_chunks(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    seen: list[str] = []

    def fake_call(_prompt, _data=None, *, model=None, **_kw):
        chosen = str(model or "deepseek-v4-flash")
        seen.append(chosen)
        if chosen == "deepseek-v4-flash":
            raise _http_err(400, "model rejected payload")
        return '{"ok": true}'

    manager = _fake_manager(fake_call, source="preset", provider="apimart", model="deepseek-v4-flash")

    with job_budget.bound_clip_job(seconds=120.0):
        assert manager.call_with_retry("chunk-1") == '{"ok": true}'
        with job_budget.clip_step_budget(30.0):
            assert manager.call_with_retry("chunk-2") == '{"ok": true}'

    # Chunk 1 failed over from deepseek-v4-flash -> qwen3.8-flash; chunk 2 inside clip_step_budget reused qwen3.8-flash.
    assert seen == ["deepseek-v4-flash", "qwen3.8-flash", "qwen3.8-flash"]
    # Settings were never mutated, and outside the job the original ordering is restored.
    assert manager.settings["model_name"] == "deepseek-v4-flash"
    assert degrade.same_provider_candidates("apimart", "deepseek-v4-flash")[0] == "deepseek-v4-flash"
    assert degrade.should_degrade_to_next(_http_err(524, "cloudflare timeout")) is True


@pytest.mark.parametrize("failure_mode", ["http_400", "http_429", "http_503", "timeout", "invalid_json", "truncated"])
def test_vision_call_fails_over_to_same_provider_preset_candidate(monkeypatch, failure_mode):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    sent_models: list[str] = []

    def fake_urlopen(req, timeout=None):
        payload = json.loads(req.data.decode("utf-8"))
        model = payload["model"]
        sent_models.append(model)
        if model == "gpt-4o-mini":
            if failure_mode == "http_400":
                raise _urllib_http_err(400, {"error": {"message": "bad request on relay"}})
            if failure_mode == "http_429":
                raise _urllib_http_err(429, {"error": {"message": "rate limited"}})
            if failure_mode == "http_503":
                raise _urllib_http_err(503, {"error": {"message": "overloaded"}})
            if failure_mode == "timeout":
                raise TimeoutError("vision timed out")
            if failure_mode == "invalid_json":
                body = {"choices": [{"message": {"content": "not json"}, "finish_reason": "stop"}]}
            else:
                body = {"choices": [{"message": {"content": '{"events": ['}, "finish_reason": "length"}]}
            return _FakeHTTPResponse(body)
        return _FakeHTTPResponse({"choices": [{"message": {"content": '{"events": [{"t": 1}]}'}, "finish_reason": "stop"}]})

    monkeypatch.setattr(intelligence.urllib.request, "urlopen", fake_urlopen)
    config = {
        "api_key": "sk-test",
        "base_url": "https://api.cometapi.com/v1",
        "model": "gpt-4o-mini",
        "provider": "cometapi",
        "model_source": "preset",
        "identity": {"provider": "cometapi", "config_source": "preset"},
    }
    res = intelligence.vision_call([{"type": "text", "text": "describe"}], config=config, allow_frame_stepdown=False)
    assert res == {"events": [{"t": 1}]}
    assert sent_models == ["gpt-4o-mini", "gemini-2.5-flash"]


def test_vision_call_does_not_failover_on_auth_quota_or_user_source(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)

    for status, body, source in (
        (401, {"error": {"code": "invalid_api_key", "message": "bad key"}}, "preset"),
        (429, {"error": {"code": "insufficient_quota", "message": "out of quota"}}, "preset"),
        (400, {"error": {"message": "bad request"}}, "user"),
    ):
        sent: list[str] = []

        def fake_urlopen(req, timeout=None, _status=status, _body=body, _sent=sent):
            _sent.append(json.loads(req.data.decode("utf-8"))["model"])
            raise _urllib_http_err(_status, _body)

        monkeypatch.setattr(intelligence.urllib.request, "urlopen", fake_urlopen)
        config = {
            "api_key": "sk-test",
            "base_url": "https://api.cometapi.com/v1",
            "model": "gpt-4o-mini",
            "provider": "cometapi",
            "model_source": source,
            "identity": {"provider": "cometapi", "config_source": "preset"},
        }
        with pytest.raises(intelligence.VisionRequestError):
            intelligence.vision_call([{"type": "text", "text": "describe"}], config=config, allow_frame_stepdown=False)
        assert sent == ["gpt-4o-mini"]


class _FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))
        self.headers = {"Content-Type": "application/json"}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

"""Regression tests for v1.6.9 Ollama Trial Run 400 (D#695), local response_format 400, and Gemini 503 2-hop fallback."""
from __future__ import annotations

import io
import json
from types import SimpleNamespace

import httpx
import requests

from backend.core import job_budget
from backend.core.llm_providers import (
    GeminiProvider,
    OpenAIProvider,
    clear_thinking_param_rejection_cache,
    gemini_fallback_candidates,
    thinking_param_rejected,
)
from backend.services import provider_validation as pv


def test_d695_ollama_qwen35_trial_run_strips_thinking_params_on_400(monkeypatch):
    clear_thinking_param_rejection_cache()
    seen_bodies: list[dict] = []

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            body = dict(kwargs.get("json") or {})
            seen_bodies.append(body)
            if "think" in body or "reasoning_effort" in body:
                return httpx.Response(
                    400,
                    json={"error": {"message": "invalid field: think"}},
                    request=httpx.Request("POST", url),
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"topics": [{"title": "开场", "start": "00:00:01", "end": "00:00:20"}]},
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ]
                },
                request=httpx.Request("POST", url),
            )

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    try:
        result = pv.trial_run(
            "http://127.0.0.1:11434/v1",
            "ollama",
            "qwen3.5:9b",
            sleep=lambda *_: None,
        )
        assert result["trial_passed"] is True
        assert result["trial_json_ok"] is True
        assert result["trial_context_ok"] is True
        assert any("think" in b or "reasoning_effort" in b for b in seen_bodies)
        assert thinking_param_rejected("http://127.0.0.1:11434/v1", "qwen3.5:9b") is True
    finally:
        clear_thinking_param_rejection_cache()


def test_response_format_400_on_local_qwen35_does_not_poison_thinking_cache(monkeypatch):
    clear_thinking_param_rejection_cache()

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            body = dict(kwargs.get("json") or {})
            if "response_format" in body:
                return httpx.Response(
                    400,
                    json={"error": {"message": "unsupported response_format"}},
                    request=httpx.Request("POST", url),
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"topics": [{"title": "开场", "start": "00:00:01", "end": "00:00:20"}]},
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ]
                },
                request=httpx.Request("POST", url),
            )

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    try:
        result = pv.trial_run(
            "http://127.0.0.1:11434/v1",
            "ollama",
            "qwen3.5:9b",
            sleep=lambda *_: None,
        )
        assert result["trial_passed"] is True
        assert thinking_param_rejected("http://127.0.0.1:11434/v1", "qwen3.5:9b") is False
    finally:
        clear_thinking_param_rejection_cache()


def test_ollama_openai_provider_strips_response_format_on_local_400(monkeypatch):
    clear_thinking_param_rejection_cache()
    sent_payloads: list[dict] = []

    class _BadRequest(Exception):
        def __init__(self, msg: str):
            super().__init__(msg)
            self.status_code = 400

    def fake_create(_client, payload, _timeout, _remaining):
        sent_payloads.append(dict(payload))
        if "response_format" in payload:
            raise _BadRequest("unsupported response_format for this model")
        return SimpleNamespace(chunks=[])

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", fake_create)
    monkeypatch.setattr(
        "backend.core.llm_stream.collect_sdk",
        lambda _resp: SimpleNamespace(content='{"clips": []}', usage=None, finish_reason="stop"),
    )
    monkeypatch.setattr("backend.core.llm_degrade.consume_chunk_call", lambda: True)

    provider = OpenAIProvider(api_key="ollama", model_name="qwen2.5:7b", base_url="http://127.0.0.1:11434/v1")
    res = provider.call("hello", response_format={"type": "json_object"})
    assert res.content == '{"clips": []}'
    assert len(sent_payloads) == 2
    assert "response_format" in sent_payloads[0]
    assert "response_format" not in sent_payloads[1]


def test_gemini_38_flash_503_recovers_via_second_fallback_tier(monkeypatch):
    cands = gemini_fallback_candidates("gemini-3.8-flash", 503, active_clip_job=True)
    assert cands == ("gemini-3.5-flash-lite", "gemini-3.7-flash")
    # Non-clip-job 503 still preserves existing retry policy without silent model switching.
    assert gemini_fallback_candidates("gemini-3.8-flash", 503, active_clip_job=False) == ()

    seen_urls: list[str] = []

    def fake_post(url, headers=None, json=None, auth=None, timeout=None, stream=False):
        seen_urls.append(url)
        resp = requests.Response()
        resp.url = url
        if "gemini-3.8-flash" in url or "gemini-3.5-flash-lite" in url:
            resp.status_code = 503
            resp.raw = io.BytesIO(b'{"error":{"status":"UNAVAILABLE","message":"overloaded"}}')
        else:
            resp.status_code = 200
            resp.raw = io.BytesIO(
                json.dumps({"candidates": [{"content": {"parts": [{"text": "recovered-37"}]}, "finishReason": "STOP"}]}).encode()
                if False
                else b'{"candidates":[{"content":{"parts":[{"text":"recovered-37"}]},"finishReason":"STOP"}]}'
            )
        return resp

    provider = GeminiProvider("AIza-test", model_name="gemini-3.8-flash", base_url="https://generativelanguage.googleapis.com/v1beta")
    with monkeypatch.context() as mp, job_budget.bound_clip_job():
        mp.setattr(requests, "post", fake_post)
        res = provider.call("hello")
    assert res.content == "recovered-37"
    assert res.model == "gemini-3.7-flash"
    assert len(seen_urls) == 3
    assert "gemini-3.8-flash" in seen_urls[0]
    assert "gemini-3.5-flash-lite" in seen_urls[1]
    assert "gemini-3.7-flash" in seen_urls[2]


def test_gemini_25_flash_404_chains_through_two_overloaded_3x_tiers(monkeypatch):
    cands = gemini_fallback_candidates("gemini-2.5-flash", 404)
    assert cands == ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.7-flash")
    seen_urls: list[str] = []

    def fake_post(url, headers=None, json=None, auth=None, timeout=None, stream=False):
        seen_urls.append(url)
        resp = requests.Response()
        resp.url = url
        if "gemini-2.5-flash" in url:
            resp.status_code = 404
            resp.raw = io.BytesIO(b'{"error":{"status":"NOT_FOUND","message":"not found"}}')
        elif "gemini-3.8-flash" in url or "gemini-3.5-flash-lite" in url:
            resp.status_code = 503
            resp.raw = io.BytesIO(b'{"error":{"status":"UNAVAILABLE","message":"high demand"}}')
        else:
            resp.status_code = 200
            resp.raw = io.BytesIO(b'{"candidates":[{"content":{"parts":[{"text":"ok-37"}]},"finishReason":"STOP"}]}')
        return resp

    provider = GeminiProvider("AIza-test", model_name="gemini-2.5-flash", base_url="https://generativelanguage.googleapis.com/v1beta")
    with monkeypatch.context() as mp, job_budget.bound_clip_job():
        mp.setattr(requests, "post", fake_post)
        res = provider.call("hello")
    assert res.content == "ok-37"
    assert res.model == "gemini-3.7-flash"
    assert len(seen_urls) == 4

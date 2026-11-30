"""Regression tests for local Ollama HTTP 400 compatibility retries (qwen3/3.5, gemma4)."""
import io
import json
import urllib.error
import urllib.request

from backend.core import llm_providers
from backend.core.llm_providers import OpenAIProvider
from backend.services.studio import intelligence


class _Fake400Error(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.status_code = 400


class _FakeCollected:
    def __init__(self, text: str):
        self.content = text
        self.usage = None
        self.finish_reason = "stop"
        self.model = "qwen3.5:4b"


def test_openai_provider_retries_local_ollama_generic_400_without_thinking_params(monkeypatch):
    seen_payloads = []

    def fake_create_openai_chat(_client, payload, _timeout, _remaining):
        seen_payloads.append(dict(payload))
        if len(seen_payloads) == 1:
            # Terse Ollama 400 message without the words "thinking" or "reasoning"
            raise _Fake400Error("Error code: 400 - {'error': {'message': 'invalid option'}}")
        return object()

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", fake_create_openai_chat)
    monkeypatch.setattr("backend.core.llm_stream.collect_sdk", lambda _resp: _FakeCollected('{"ok": true}'))
    monkeypatch.setattr("backend.core.llm_degrade.consume_chunk_call", lambda: True)

    provider = OpenAIProvider(api_key="ollama", model_name="qwen3.5:4b", base_url="http://127.0.0.1:11434/v1")
    resp = provider.call("Return JSON", {"a": 1})

    assert resp.content == '{"ok": true}'
    assert len(seen_payloads) == 2
    assert seen_payloads[0].get("extra_body", {}).get("think") is False
    assert seen_payloads[0].get("extra_body", {}).get("reasoning_effort") == "none"
    assert "extra_body" not in seen_payloads[1]


def test_intelligence_vision_call_strips_reasoning_effort_on_local_ollama_400(monkeypatch):
    seen_bodies = []

    class FakeResp:
        headers = {"Content-Type": "application/json"}

        def __init__(self):
            self._buf = io.BytesIO(json.dumps({
                "choices": [{"message": {"content": '{"summary": "ok"}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }).encode())

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n=-1):
            return self._buf.read(n)

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        seen_bodies.append(body)
        if len(seen_bodies) == 1:
            raise urllib.error.HTTPError(
                req.full_url,
                400,
                "Bad Request",
                hdrs={},
                fp=io.BytesIO(b'{"error":{"message":"invalid option"}}'),
            )
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("backend.core.llm_degrade.consume_chunk_call", lambda: True)

    out = intelligence.vision_call(
        [{"type": "text", "text": "Describe"}],
        config={
            "provider": "ollama",
            "api_key": "ollama",
            "model": "gemma4:12b",
            "base_url": "http://127.0.0.1:11434/v1",
            "timeout": 30,
        },
    )
    assert out == {"summary": "ok"}
    assert len(seen_bodies) == 2
    assert seen_bodies[0].get("think") is False
    assert seen_bodies[0].get("reasoning_effort") == "none"
    assert "think" not in seen_bodies[1]
    assert "reasoning_effort" not in seen_bodies[1]

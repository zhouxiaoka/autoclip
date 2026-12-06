"""Discussion #695: Ollama qwen3.5:9b Quick Test succeeds while Test & Enable fails with UNKNOWN."""
import json
import httpx

from backend.services import provider_validation


def test_ollama_qwen35_probe_sends_think_false(monkeypatch):
    seen_bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode('utf-8'))
        seen_bodies.append(body)
        if body.get('think') is False:
            return httpx.Response(200, json={
                'choices': [{'message': {'role': 'assistant', 'content': '{"ok":true}'}, 'finish_reason': 'stop'}]
            })
        # Without think=false, qwen3.5:9b spends the entire probe budget in reasoning.
        return httpx.Response(200, json={
            'choices': [{'message': {'role': 'assistant', 'content': '', 'reasoning': 'The user said ok...'}, 'finish_reason': 'length'}]
        })

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda *a, **kw: real_client(*a, transport=transport, **kw))

    err = provider_validation._probe('http://localhost:11434/v1', '', 'qwen3.5:9b', 'ollama')
    assert err is None
    assert len(seen_bodies) == 1
    assert seen_bodies[0].get('think') is False


def test_ollama_probe_retries_without_think_if_server_rejects_400(monkeypatch):
    seen_bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode('utf-8'))
        seen_bodies.append(body)
        if 'think' in body:
            return httpx.Response(400, json={'error': {'message': 'unknown parameter: think'}})
        return httpx.Response(200, json={
            'choices': [{'message': {'role': 'assistant', 'content': '{"ok":true}'}, 'finish_reason': 'stop'}]
        })

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda *a, **kw: real_client(*a, transport=transport, **kw))

    err = provider_validation._probe('http://localhost:11434/v1', '', 'qwen3.5:9b', 'ollama')
    assert err is None
    assert len(seen_bodies) == 2
    assert seen_bodies[0].get('think') is False
    assert 'think' not in seen_bodies[1]


def test_reasoning_only_200_after_retry_counts_as_reachable(monkeypatch):
    seen_bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode('utf-8'))
        seen_bodies.append(body)
        return httpx.Response(200, json={
            'choices': [{
                'message': {'role': 'assistant', 'content': '', 'reasoning': 'Thinking deeply...'},
                'finish_reason': 'length',
            }]
        })

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda *a, **kw: real_client(*a, transport=transport, **kw))

    err = provider_validation._probe('http://localhost:11434/v1', '', 'deepseek-r1:8b', 'ollama')
    assert err is None
    assert len(seen_bodies) == 2

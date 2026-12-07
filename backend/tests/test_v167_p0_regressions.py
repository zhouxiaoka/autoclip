"""v1.6.7 P0/P1 regression tests derived from live PostHog v1.6.6 failure clusters."""
from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from PIL import Image


def _jpeg_bytes(size=(640, 360), color=(120, 140, 160)) -> bytes:
    buf = io.BytesIO()
    Image.new('RGB', size, color=color).save(buf, format='JPEG', quality=80)
    return buf.getvalue()


def test_ollama_model_not_found_404_classified_as_model_not_found_and_falls_back_in_validation(monkeypatch):
    """PostHog v1.6.6: Ollama HTTP 404 'model ... not found' was misclassified as bad_base_url."""
    from backend.core.provider_model_fetch import AccountModelList
    from backend.core.upstream_errors import UpstreamErrorType, classify_upstream_error
    from backend.services import provider_validation as pv

    for body in (
        '{"error":{"message":"model \'qwen2.5:7b\' not found","type":"api_error"}}',
        '{"error":{"message":"model \\"qwen2.5:7b\\" not found, try pulling it first"}}',
    ):
        info = classify_upstream_error(404, body)
        assert info.error_type is UpstreamErrorType.MODEL_NOT_FOUND

    probed = []

    def fake_get_models(base, api_key, provider, **kwargs):
        models = ['qwen3:8b']
        fetched = AccountModelList(
            ok=True,
            source='live',
            models=models,
            recommended={},
            base_url_host='localhost',
        )
        return models, None, fetched

    def fake_probe(base, api_key, model, **kwargs):
        probed.append(model)
        if model == 'qwen2.5:7b':
            return pv._with_detail(
                classify_upstream_error(404, '{"error":{"message":"model \'qwen2.5:7b\' not found"}}'),
                404,
            )
        return None

    monkeypatch.setattr(pv, '_get_models', fake_get_models)
    monkeypatch.setattr(pv, '_probe', fake_probe)
    conn = pv.ai_models.Connection(id='ol1', name='Ollama', provider='ollama', base_url='http://localhost:11434/v1')
    res = pv._validate_resolved(conn, 'qwen2.5:7b', purpose='analysis')
    assert res.ok is True
    assert res.validated_model == 'qwen3:8b'
    assert probed == ['qwen2.5:7b', 'qwen3:8b']


def test_gemini_3_flash_preview_404_and_chained_404_then_503_fallback(monkeypatch):
    """PostHog v1.6.6: gemini-3-flash-preview 404 (39 calls) & 2.5 404 -> 3.8 503 chain."""
    from backend.core import job_budget
    from backend.core.llm_providers import GeminiProvider, gemini_fallback_candidates

    # 1. gemini-3-flash-preview uses hyphen after '3', must fall back to active 3.x tiers (not retired 2.5).
    cands = gemini_fallback_candidates('gemini-3-flash-preview', 404)
    assert cands == ('gemini-3.5-flash-lite', 'gemini-3.8-flash')

    # 2. Chained 404 (gemini-2.5-flash) -> 503 (gemini-3.8-flash) -> 200 (gemini-3.5-flash-lite).
    seen = []

    def fake_post(url, headers=None, json=None, auth=None, timeout=None, stream=False):
        seen.append(url)
        resp = requests.Response()
        resp.url = url
        if 'gemini-2.5-flash' in url:
            resp.status_code = 404
            resp.raw = io.BytesIO(b'{"error":{"status":"NOT_FOUND","message":"models/gemini-2.5-flash is not found"}}')
        elif 'gemini-3.8-flash' in url:
            resp.status_code = 503
            resp.raw = io.BytesIO(b'{"error":{"status":"UNAVAILABLE","message":"high demand"}}')
        else:
            resp.status_code = 200
            resp.raw = io.BytesIO(b'{"candidates":[{"content":{"parts":[{"text":"chain-ok"}]},"finishReason":"STOP"}]}')
        return resp

    provider = GeminiProvider('AIza-test-key', model_name='gemini-2.5-flash', base_url='https://generativelanguage.googleapis.com/v1beta')
    with monkeypatch.context() as mp, job_budget.bound_clip_job():
        mp.setattr(requests, 'post', fake_post)
        res = provider.call('hello')
    assert res.content == 'chain-ok'
    assert res.model == 'gemini-3.5-flash-lite'
    assert len(seen) == 3


def test_openai_provider_strips_top_level_reasoning_effort_and_retries_local_400_non_stream(monkeypatch):
    """PostHog v1.6.6: local Ollama HTTP 400 must strip top-level reasoning_effort and retry non-stream."""
    from backend.core import llm_stream
    from backend.core.llm_providers import OpenAIProvider, _strip_thinking_extra_body

    # 1. Top-level reasoning_effort must be stripped by _strip_thinking_extra_body.
    stripped = _strip_thinking_extra_body({'model': 'qwen2.5:7b', 'reasoning_effort': 'none', 'messages': []})
    assert stripped is not None
    assert 'reasoning_effort' not in stripped

    # 2. Local URL HTTP 400 without thinking params retries once with stream=False.
    calls = []

    def fake_create(client, payload, timeout, refresh):
        calls.append(dict(payload))
        if payload.get('stream') is True:
            err = RuntimeError('Bad Request')
            err.status_code = 400  # type: ignore[attr-defined]
            raise err
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='local-ok'), finish_reason='stop')],
            usage=None,
            model=payload['model'],
        )

    monkeypatch.setattr(llm_stream, 'create_openai_chat', fake_create)
    provider = OpenAIProvider(api_key='', model_name='qwen2.5:7b-q4km', base_url='http://localhost:11434/v1')
    res = provider.call('hello')
    assert res.content == 'local-ok'
    assert len(calls) == 2
    assert calls[0]['stream'] is True
    assert calls[1]['stream'] is False


def test_vision_call_400_vision_unsupported_substitutes_preset_model_and_classifies_error(monkeypatch):
    """PostHog v1.6.6: APIMart deepseek-v4-flash HTTP 400 on vision substitutes a live vision model."""
    from backend.core import model_recovery
    from backend.services.studio import intelligence

    model_recovery.clear_remembered_models()
    seen_models = []

    class _FakeResp:
        def __init__(self, body: bytes):
            self._buf = io.BytesIO(body)
            self.headers = {'Content-Type': 'application/json'}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, n=-1):
            return self._buf.read(n)

    def fake_urlopen(req, timeout=None):
        payload = json.loads(req.data.decode('utf-8'))
        model = payload['model']
        seen_models.append(model)
        if model == 'deepseek-v4-flash':
            raise urllib.error.HTTPError(
                req.full_url,
                400,
                'Bad Request',
                {},
                io.BytesIO(b'{"error":{"message":"model deepseek-v4-flash does not support image_url input"}}'),
            )
        return _FakeResp(json.dumps({'choices': [{'message': {'content': '{"best": 1}'}, 'finish_reason': 'stop'}]}).encode())

    monkeypatch.setattr('urllib.request.urlopen', fake_urlopen)
    monkeypatch.setattr(model_recovery, 'resolve_available_model', lambda **kwargs: 'qwen3.8-flash')

    cfg = {
        'base_url': 'https://api.apimart.ai/v1',
        'api_key': 'sk-test',
        'model': 'deepseek-v4-flash',
        'provider': 'apimart',
        'model_source': 'preset',
        'quick_screening': True,
    }
    ans = intelligence.vision_call([{'type': 'text', 'text': 'pick'}], config=cfg)
    assert ans == {'best': 1}
    assert seen_models == ['deepseek-v4-flash', 'qwen3.8-flash']

    # User-locked model must classify as vision_unsupported instead of opaque unknown.
    seen_models.clear()
    cfg_user = {**cfg, 'model_source': 'user'}
    with pytest.raises(intelligence.VisionRequestError) as exc_info:
        intelligence.vision_call([{'type': 'text', 'text': 'pick'}], config=cfg_user)
    assert exc_info.value.code == 'vision_unsupported'
    assert exc_info.value.http_status == 400


def test_cover_frame_circuit_breaker_and_local_ollama_candidate_cap(monkeypatch):
    """PostHog v1.6.6: cover_frame must trip circuit breaker on 400/429 and cap local Ollama frames."""
    from backend.services.studio import cover_design, intelligence, vision_settings

    cover_design.clear_cover_vision_circuit()
    jpeg = _jpeg_bytes()
    candidates = [(jpeg, 0.5, 100.0, True, float(i)) for i in range(6)]
    calls = []

    def fake_vision_call(content, config=None, **kwargs):
        calls.append((content, config))
        raise intelligence.VisionRequestError('provider_error', 'bad request', http_status=400)

    monkeypatch.setattr(intelligence, 'source_frame_analysis_allowed', lambda: True)
    monkeypatch.setattr(intelligence, 'vision_call', fake_vision_call)
    monkeypatch.setattr(
        vision_settings,
        'effective',
        lambda: {'base_url': 'http://localhost:11434/v1', 'api_key': '', 'model': 'qwen2.5vl:7b', 'provider': 'ollama'},
    )

    # First call: capped to <= 3 images for local Ollama, fails with 400 and trips breaker.
    assert cover_design._choose_with_vision(candidates, 'Guest', 'Host') is None
    assert len(calls) == 1
    image_parts = [p for p in calls[0][0] if isinstance(p, dict) and p.get('type') == 'image_url']
    assert len(image_parts) == 3

    # Second call on the same (base_url, model): skipped immediately without another HTTP call.
    assert cover_design._choose_with_vision(candidates, 'Guest', 'Host') is None
    assert len(calls) == 1


def test_dashscope_cloud_asr_strips_v1_suffix_before_api_v1(tmp_path):
    """PostHog v1.6.6: DashScope base_url ending in /v1 must not become /v1/api/v1 (404)."""
    from backend.services import ai_model_settings as ai
    from backend.services import cloud_transcription

    wav = tmp_path / 'a.wav'
    wav.write_bytes(b'RIFF0000WAVEfmt ')
    seen_urls = []

    class _FakeResp:
        status_code = 200
        is_error = False
        headers = {'content-type': 'application/json'}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{}'

        def json(self):
            return {'output': {'sentences': [{'sentence_end': True, 'text': 'hi', 'begin_time': 0, 'end_time': 1000}]}}

    class _FakeClient:
        def stream(self, method, url, headers=None, json=None):
            seen_urls.append(url)
            return _FakeResp()

    conn = ai.Connection(
        id='ds1',
        name='DashScope',
        provider='dashscope',
        api_key='sk-test',
        base_url='https://dashscope.aliyuncs.com/v1',
    )
    rows, _ = cloud_transcription._send_chunk(_FakeClient(), conn, 'qwen-audio-3.1-asr-flash', wav, 'auto')
    assert len(rows) == 1
    assert seen_urls == ['https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation']

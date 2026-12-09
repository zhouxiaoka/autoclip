"""Discussion #716: MiniMax CN & Intl presets must support OpenAI-compatible Token Plan keys."""
import json
import httpx
import pytest

from backend.core import provider_presets
from backend.core.provider_url import normalize_provider_base_url
from backend.services import ai_model_settings as ai_models
from backend.services import provider_validation


def test_minimax_presets_use_openai_compatible_v1_endpoints():
    cn = provider_presets.get_provider('minimax-cn')
    intl = provider_presets.get_provider('minimax')
    assert cn is not None and intl is not None
    assert cn.protocol == 'openai-completions'
    assert cn.base_url == 'https://api.minimaxi.com/v1'
    assert cn.default_model == 'MiniMax-M3.1-Flash'
    assert 'MiniMax-M3.1-Flash' in cn.candidates['analysis']
    assert intl.protocol == 'openai-completions'
    assert intl.base_url == 'https://api.minimax.io/v1'
    assert intl.default_model == 'MiniMax-M3.1-Flash'
    assert 'MiniMax-M3.1-Flash' in intl.candidates['analysis']
    for preset in (cn, intl):
        candidates = preset.candidates['analysis']
        assert candidates[:2] == ('MiniMax-M3.1-Flash', 'MiniMax-M3')
        assert 'MiniMax-M4' in candidates[2:]


def test_minimax_anthropic_and_legacy_urls_normalize_to_openai_v1():
    assert normalize_provider_base_url('https://api.minimaxi.com/anthropic', 'compatible') == 'https://api.minimaxi.com/v1'
    assert normalize_provider_base_url('https://api.minimax.io/anthropic', 'compatible') == 'https://api.minimax.io/v1'
    assert normalize_provider_base_url('https://api.minimaxi.com/v1/text/chatcompletion_v2', 'compatible') == 'https://api.minimaxi.com/v1'


@pytest.mark.parametrize("model", ["MiniMax-M3.1-Flash", "MiniMax-M4"])
def test_minimax_token_plan_validation_succeeds_when_models_endpoint_is_404(monkeypatch, model):
    seen_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((request.method, str(request.url), request.headers.get('authorization')))
        if request.url.path.endswith('/models'):
            return httpx.Response(404, json={'error': {'message': 'not found'}})
        if request.url.path.endswith('/chat/completions'):
            body = json.loads(request.content.decode('utf-8'))
            assert body['model'] == model
            return httpx.Response(200, json={
                'choices': [{'message': {'role': 'assistant', 'content': '{"ok": true}'}, 'finish_reason': 'stop'}]
            })
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda *a, **kw: real_client(*a, transport=transport, **kw))

    conn = ai_models.Connection(
        id='minimax-cn-test',
        name='MiniMax Token Plan',
        provider='compatible',
        base_url='https://api.minimaxi.com/anthropic',
        api_key='sk-cp-token-plan-test-key',
    )
    res = provider_validation._validate_resolved(conn, model, purpose='analysis')
    assert res.ok is True, f'Expected ok=True, got {res}'
    assert res.normalized_base_url == 'https://api.minimaxi.com/v1'
    assert any(
        method == 'POST' and url == 'https://api.minimaxi.com/v1/chat/completions' and auth == 'Bearer sk-cp-token-plan-test-key'
        for method, url, auth in seen_requests
    )

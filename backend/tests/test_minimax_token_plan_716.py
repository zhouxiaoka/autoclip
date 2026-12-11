"""Discussion #716: MiniMax CN & Intl presets must support OpenAI-compatible Token Plan keys."""
import io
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


@pytest.mark.parametrize('provider', ['minimax', 'minimax-cn'])
def test_m4_analysis_connection_routes_frames_without_discovery(monkeypatch, provider):
    from backend.core import model_registry, model_router
    from backend.services.studio import intelligence, vision_settings

    monkeypatch.setattr(model_registry, '_read', lambda: {})
    preset = provider_presets.get_provider(provider)
    connection = ai_models.Connection(
        id='mini', name='MiniMax', provider='compatible', base_url=preset.base_url,
        api_key='offline-fixture', validation_status='ok',
    )
    settings = ai_models.ModelSettings(
        connections=[connection],
        analysis=ai_models.Assignment(connection_id='mini', model='MiniMax-M4', model_source='user'),
    )
    routes = model_router.resolve_capability_chain(settings, 'vision')
    assert [(r.model_id, r.reason) for r in routes] == [('MiniMax-M4', 'analysis_multimodal_reuse')]
    assert ai_models.sees_images(settings, settings.analysis)
    assert ai_models.public(settings)['routing_summary']['capabilities']['vision']['status'] == 'ready'
    listed = model_registry._records(connection, [{'id': 'MiniMax-M4'}], {})
    assert listed[0]['capability'] == 'multimodal'
    custom = connection.model_copy(update={'base_url': 'https://relay.example.test/v1'})
    assert model_registry.lookup_capability(custom, 'MiniMax-M4') is None
    openai_relay = custom.model_copy(update={'provider': 'openai'})
    assert model_registry.lookup_capability(openai_relay, 'MiniMax-M4') is None
    relay = settings.model_copy(update={'connections': [custom]})
    assert ai_models.vision_endpoint(relay) is None
    for legacy_connection, expected in [(connection, 'MiniMax-M4'), (custom, '')]:
        endpoint = ai_models.chat_endpoint(legacy_connection, 'MiniMax-M4')
        monkeypatch.setattr(vision_settings, 'text_model_endpoint', lambda: endpoint)
        assert vision_settings._with_text_model({})['model'] == expected
    assert model_router.resolve_capability_chain(relay, 'vision') == []
    assert ai_models.public(relay)['routing_summary']['capabilities']['vision']['mode'] == 'subtitle_only'
    assert model_router.resolve_capability_chain(relay, 'vision', {'mini': ['MiniMax-M4']}) == []
    advertised = {'mini': [{'id': 'MiniMax-M4', 'capability': 'multimodal'}]}
    assert [r.reason for r in model_router.resolve_capability_chain(relay, 'vision', advertised)] == [
        'discovered_fallback'
    ]
    override = relay.analysis.model_copy(update={'capability': 'multimodal'})
    pinned = relay.model_copy(update={'vision': override})
    assert [r.reason for r in model_router.resolve_capability_chain(pinned, 'vision')] == ['explicit_user']
    frame = {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jxC8AAAAASUVORK5CYII='}}

    def capture(request, **kwargs):
        assert request.full_url == preset.base_url + '/chat/completions'
        assert request.get_header('Authorization') == 'Bearer offline-fixture'
        body = json.loads(request.data)
        assert body['model'] == 'MiniMax-M4'
        assert body['messages'][0]['content'] == [frame]
        assert (body.get('thinking') or {}).get('type') != 'disabled'
        response = {'choices': [{'message': {'content': json.dumps({'events': []})}}]}
        return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(intelligence.urllib.request, 'urlopen', capture)
    config = ai_models.chat_endpoint(connection, routes[0].model_id)
    assert intelligence.vision_call([frame], config={**config, 'model_source': 'user'}) == {'events': []}

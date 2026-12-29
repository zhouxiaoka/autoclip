"""AI/ML API lists routes, not unique model IDs."""
import asyncio
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx

from backend.core import model_catalog, model_registry
from backend.core.provider_model_fetch import fetch_provider_models
from backend.services.ai_model_settings import Connection

BASE = 'https://api.aimlapi.com/v1'
ROWS = [
    {'id': 'reader', 'type': 'anthropic/messages'},
    {'id': 'reader', 'type': 'openai/chat-completions',
     'modalities': {'input': ['image', 'text'], 'output': ['audio', 'text']}},
    {'id': 'writer', 'type': 'openai/chat-completions', 'modalities': {'input': ['text'], 'output': ['text']}},
    {'id': 'painter', 'type': 'openai/image-editing'},
    {'id': 'painter', 'type': 'openai/image-generations', 'modalities': {'input': ['image', 'text'], 'output': ['image']}},
    {'id': 'gemini-movie', 'type': 'internal/video-generations/submit'},
    {'id': 'editor', 'type': 'openai/image-editing', 'modalities': {'output': ['image']}},
    {'id': 'ocr', 'type': 'internal/optical-character-recognition', 'modalities': {'output': ['text']}},
]


def test_picker_uses_supported_routes_and_caches_result(monkeypatch, tmp_path):
    monkeypatch.setattr(model_registry, '_path', lambda: tmp_path / 'registry.json')
    monkeypatch.setattr(model_registry, '_ensure_metadata', AsyncMock())
    fetch = AsyncMock(return_value={'data': ROWS})
    monkeypatch.setattr(model_catalog, '_http_get_json', fetch)
    conn = Connection(id='demo', name='demo', provider='compatible', base_url=BASE, api_key='test')
    live = asyncio.run(model_registry.discover(conn, refresh=True))
    rows = {row['id']: row for row in live['models']}
    assert rows['reader']['kind'] == 'language'
    assert rows['reader']['capability'] == 'multimodal'
    assert rows['writer']['capability'] == 'text'
    assert rows['gemini-movie']['kind'] == 'video'
    assert {key for key, row in rows.items() if row['analysis']} == {'reader', 'writer'}
    assert {key for key, row in rows.items() if row['image']} == {'painter'}
    assert fetch.call_args.kwargs['params'] == {'include': 'modalities,capabilities'}
    assert asyncio.run(model_registry.discover(conn))['models'] == live['models']
    fetch.assert_awaited_once()


def test_validation_uses_chat_routes_only():
    def get(url, **kwargs):
        assert parse_qs(urlsplit(url).query) == {'include': ['modalities,capabilities']}
        return httpx.Response(200, json={'data': ROWS})

    result = fetch_provider_models(base_url=BASE, api_key='test', http=get)
    assert result.models == ['reader', 'writer']
    assert result.capabilities == {'reader': 'multimodal', 'writer': 'text'}


def test_legacy_chat_list_is_host_scoped(monkeypatch):
    fetch = AsyncMock(return_value={'data': ROWS})
    monkeypatch.setattr(model_catalog, '_http_get_json', fetch)
    assert asyncio.run(model_catalog.fetch_openai_compatible_models(BASE, 'test')) == ['reader', 'writer']
    other = 'https://api.aimlapi.com.example.org/v1'
    assert asyncio.run(model_catalog.fetch_openai_compatible_models(other, 'test')) == [r['id'] for r in ROWS]


def test_dual_routes_do_not_depend_on_order():
    from backend.core.aimlapi_models import select_routes
    routes = [
        {'id': 'dual', 'type': 'openai/chat-completions'},
        {'id': 'dual', 'type': 'openai/image-generations'},
    ]
    for items in (routes, routes[::-1]):
        assert select_routes(items, chat_only=True) == []
        assert [row['type'] for row in select_routes(items)] == ['openai/image-generations']
    assert select_routes(['legacy', {'id': 'old'}]) == ['legacy', {'id': 'old'}]


def test_legacy_catalog_keeps_live_images_separate_from_chat(monkeypatch):
    image = 'openai/gpt-image-2.6-flare'
    rows = ROWS + [{'id': image, 'type': 'openai/image-generations'}]
    monkeypatch.setattr(model_catalog, '_cache', {})
    fetch = AsyncMock(return_value={'data': rows})
    monkeypatch.setattr(model_catalog, '_http_get_json', fetch)
    for refresh in (True, False):
        result = asyncio.run(model_catalog.list_available_models('openai', 'test', BASE, refresh))
        assert image in result.image_models
        assert 'reader' in result.models
        assert not {image, 'painter', 'gemini-movie', 'editor'} & set(result.models)
    fetch.assert_awaited_once()


def test_account_access_includes_non_chat_routes(monkeypatch):
    from backend.core import provider_model_fetch
    from backend.services import provider_validation

    image = 'openai/gpt-image-2'
    rows = ROWS + [{'id': image, 'type': 'openai/image-generations'},
                   {'id': 'speech', 'type': 'openai/audio-transcriptions'}]
    monkeypatch.setattr(provider_model_fetch, '_default_http_get',
                        lambda *args, **kwargs: httpx.Response(200, json={'data': rows}))
    conn = Connection(id='demo', name='demo', provider='compatible', base_url=BASE, api_key='test')
    assert provider_validation.validate_connection(conn, image, purpose='cover').ok
    assert provider_validation.validate_connection(conn, 'speech', purpose='transcription').ok
    assert not provider_validation.validate_connection(conn, 'missing', purpose='cover').ok


def test_image_only_page_keeps_cursor_and_does_not_pollute_chat():
    image = 'openai/gpt-image-2'

    def get(url, **kwargs):
        params = parse_qs(urlsplit(url).query)
        if 'after' not in params:
            return httpx.Response(200, json={'data': [{'id': image, 'type': 'openai/image-generations'}],
                                             'has_more': True})
        assert params['after'] == [image]
        return httpx.Response(200, json={'data': ROWS})

    result = fetch_provider_models(base_url=BASE, api_key='test', http=get)
    assert result.ok and result.pages == 2
    assert image in result.account_ids
    assert result.models == ['reader', 'writer']
    assert 'account_ids' not in result.as_api()


def test_flux_is_only_offered_for_images_even_on_cache_hit(monkeypatch):
    image = 'black-forest-labs/flux-pro'
    rows = [{'id': image, 'type': 'openai/image-generations'}, *ROWS]
    monkeypatch.setattr(model_catalog, '_cache', {})
    fetch = AsyncMock(return_value={'data': rows})
    monkeypatch.setattr(model_catalog, '_http_get_json', fetch)
    for refresh in (True, False):
        result = asyncio.run(model_catalog.list_available_models('openai', 'test', BASE, refresh))
        assert image in result.image_models
        assert image not in result.models
        assert 'reader' in result.models
    fetch.assert_awaited_once()


def test_cover_membership_beyond_chat_limit(monkeypatch):
    from backend.core import provider_model_fetch
    from backend.services import provider_validation

    image = 'openai/gpt-image-2'
    rows = [{'id': f'chat-{i}', 'type': 'openai/chat-completions'}
            for i in range(provider_model_fetch.MAX_MODELS + 1)]
    rows.append({'id': image, 'type': 'openai/image-generations'})
    monkeypatch.setattr(provider_model_fetch, '_default_http_get',
                        lambda *args, **kwargs: httpx.Response(200, json={'data': rows}))
    conn = Connection(id='demo', name='demo', provider='compatible', base_url=BASE, api_key='test')
    assert provider_validation.validate_connection(conn, image, purpose='cover').ok
    result = fetch_provider_models(base_url=BASE, api_key='test')
    assert result.truncated and len(result.models) == provider_model_fetch.MAX_MODELS
    assert image in result.account_ids and image not in result.models


def test_image_only_page_survives_later_transport_failure(monkeypatch):
    from backend.core import provider_model_fetch
    from backend.services import provider_validation

    image = 'openai/gpt-image-2'

    def get(url, **kwargs):
        if 'after' in parse_qs(urlsplit(url).query):
            raise httpx.ReadTimeout('second page')
        return httpx.Response(200, json={'data': [{'id': image, 'type': 'openai/image-generations'}],
                                         'has_more': True})

    monkeypatch.setattr(provider_model_fetch, '_default_http_get', get)
    result = fetch_provider_models(base_url=BASE, api_key='test')
    assert result.ok and result.truncated and result.pages == 2
    assert result.account_ids == {image} and not result.models
    conn = Connection(id='demo', name='demo', provider='compatible', base_url=BASE, api_key='test')
    assert provider_validation.validate_connection(conn, image, purpose='cover').ok


def test_image_only_page_survives_expired_deadline(monkeypatch):
    from types import SimpleNamespace
    from backend.core import provider_model_fetch

    ticks = iter([0, 0, 2])
    monkeypatch.setattr(provider_model_fetch, 'time', SimpleNamespace(monotonic=ticks.__next__))
    image = 'openai/gpt-image-2'
    page = {'data': [{'id': image, 'type': 'openai/image-generations'}], 'has_more': True}
    result = fetch_provider_models(base_url=BASE, api_key='test', timeout=1,
                                   http=lambda *a, **kw: httpx.Response(200, json=page))
    assert result.ok and result.truncated and result.pages == 1
    assert result.account_ids == {image} and not result.models


def test_chat_limit_does_not_stop_account_pagination(monkeypatch):
    from backend.core import provider_model_fetch

    monkeypatch.setattr(provider_model_fetch, 'MAX_MODELS', 1)
    image = 'black-forest-labs/flux-pro'

    def get(url, **kwargs):
        if 'after' not in parse_qs(urlsplit(url).query):
            return httpx.Response(200, json={'data': ROWS, 'has_more': True})
        return httpx.Response(200, json={'data': [{'id': image, 'type': 'openai/image-generations'}]})

    result = fetch_provider_models(base_url=BASE, api_key='test', http=get)
    assert result.ok and result.truncated and result.pages == 2
    assert result.models == ['reader']
    assert {image, 'reader', 'writer'} <= result.account_ids

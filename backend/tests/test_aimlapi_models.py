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

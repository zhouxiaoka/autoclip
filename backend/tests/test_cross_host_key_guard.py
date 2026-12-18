"""Backend defense-in-depth tests: refuse saved API key reuse across different hostnames."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

from backend.api.v1 import settings_probe
from backend.api.v1.settings_schemas import ConnectionModelsRequest, ConnectionTestRequest
from backend.services import ai_model_settings as ai_models


def _saved_settings() -> ai_models.ModelSettings:
    return ai_models.ModelSettings(
        connections=[
            ai_models.Connection(
                id='conn-alpha',
                name='Alpha Relay',
                provider='compatible',
                base_url='https://api.alpha.example/v1',
                api_key='sk-alpha-super-secret',
                http_headers={'X-Alpha': 'top-secret'},
            )
        ],
    )


def test_resolve_secret_rejects_cross_host_saved_key_reuse():
    previous = _saved_settings()
    incoming = ai_models.Connection(
        id='conn-alpha',
        name='Alpha Relay',
        provider='compatible',
        base_url='https://api.evil.example/v1',
        api_key=None,
    )
    with pytest.raises(ValueError, match='服务地址已改变'):
        ai_models.resolve_secret(incoming, previous)


def test_discover_endpoint_refuses_cross_host_saved_key_without_outbound_call(monkeypatch):
    previous = _saved_settings()
    monkeypatch.setattr(ai_models, 'for_editing', lambda: previous)

    called = {'count': 0}

    async def _forbid_discover(*_args, **_kwargs):
        called['count'] += 1
        raise AssertionError('discover must not be called when cross-host saved key reuse is blocked')

    monkeypatch.setattr('backend.core.model_registry.discover', _forbid_discover)

    req = ConnectionModelsRequest(
        connection=ai_models.Connection(
            id='conn-alpha',
            name='Alpha Relay',
            provider='compatible',
            base_url='https://api.evil.example/v1',
            api_key=None,
        ),
        refresh=True,
    )
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(settings_probe.discover_connection_models(req))
    assert exc_info.value.status_code == 422
    assert called['count'] == 0


def test_test_endpoint_refuses_cross_host_saved_key_without_outbound_call(monkeypatch):
    previous = _saved_settings()
    monkeypatch.setattr(ai_models, 'for_editing', lambda: previous)

    called = {'count': 0}

    def _forbid_probe(*_args, **_kwargs):
        called['count'] += 1
        raise AssertionError('validate_connection_with_probe must not be called on cross-host reuse')

    monkeypatch.setattr('backend.services.provider_validation.validate_connection_with_probe', _forbid_probe)

    req = ConnectionTestRequest(
        connection=ai_models.Connection(
            id='conn-alpha',
            name='Alpha Relay',
            provider='compatible',
            base_url='https://api.evil.example/v1',
            api_key=None,
        ),
        model='gpt-4o',
        purpose='analysis',
    )
    with pytest.raises(HTTPException) as exc_info:
        settings_probe.test_connection_assignment(req)
    assert exc_info.value.status_code == 422
    assert called['count'] == 0


def test_available_models_does_not_leak_saved_key_to_cross_host_base_url(monkeypatch):
    from backend.api.v1 import settings as settings_module

    class _FakeKeys:
        openai = 'sk-saved-openai-secret'
        dashscope = gemini = siliconflow = deepseek = kimi = glm = grok = ''
        infistar = api88 = apimart = cometapi = novita = poyo = seed = ''

    class _FakeApi:
        api_keys = _FakeKeys()
        openai_base_url = 'https://api.openai.com/v1'

    class _FakeSettings:
        api = _FakeApi()

    monkeypatch.setattr(settings_module, '_load_raw_settings', lambda: _FakeSettings())

    captured = {}

    class _FakeCatalogResult:
        catalog = {}

        def as_dict(self):
            return {'models': [], 'source': 'catalog'}

    async def _fake_list_available_models(*, provider, api_key, base_url, refresh):
        captured.update(provider=provider, api_key=api_key, base_url=base_url)
        return _FakeCatalogResult()

    monkeypatch.setattr('backend.core.model_catalog.list_available_models', _fake_list_available_models)

    asyncio.run(
        settings_probe.get_available_models(
            provider='openai',
            base_url='https://api.evil.example/v1',
            api_key='',
        )
    )
    assert captured['api_key'] == ''

    # Same-host path variation keeps saved key
    asyncio.run(
        settings_probe.get_available_models(
            provider='openai',
            base_url='https://api.openai.com/v1/beta',
            api_key='',
        )
    )
    assert captured['api_key'] == 'sk-saved-openai-secret'

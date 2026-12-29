"""Translate AI/ML API's per-endpoint rows to AutoClip's one row per ID."""
from urllib.parse import urlsplit

INCLUDE = 'modalities,capabilities'
_CHAT = 'openai/chat-completions'
_IMAGE = 'openai/image-generations'
_VIDEO = 'internal/video-generations/submit'


def is_aimlapi(url: str) -> bool:
    return urlsplit(url or "").hostname == 'api.aimlapi.com'


def select_routes(items: list, *, chat_only=False, legacy_catalog=False) -> list:
    from backend.core.model_catalog import is_chat_model, is_image_model

    # Preserve the normal compatible-provider fallback for an ID-only response.
    if not any(isinstance(row, dict) and row.get('type') for row in items):
        return items

    # Some image generators also expose a chat route. Prefer the direct
    # generation route over chat, then video, then unsupported protocols.
    priority = {_IMAGE: 3, _CHAT: 2, _VIDEO: 1}
    selected = {}
    for row in items:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            continue
        name = row['id']
        route = str(row.get('type') or '')
        previous = selected.get(name)
        if previous and priority.get(previous['type'], 0) >= priority.get(route, 0):
            continue
        selected[name] = {**row, 'type': route}

    result = []
    for row in selected.values():
        route = row['type']
        if route == _CHAT:
            if (chat_only or legacy_catalog) and not is_chat_model(row['id'], official=False):
                continue
            # A chat model with optional audio output still returns text here.
            row['supported_endpoint_types'] = ['/v1/chat/completions']
            row['output_modalities'] = ['text']
        elif legacy_catalog:
            # The legacy cache only stores IDs and splits them by image markers.
            if route != _IMAGE or not is_image_model(row['id']):
                continue
        elif chat_only:
            continue
        elif route == _IMAGE:
            row['supported_endpoint_types'] = ['/v1/images/generations']
        else:
            # Keep media visible without treating edit, OCR, batch or
            # Responses-only endpoints as chat or cover generation.
            row['supported_endpoint_types'] = [route]
        result.append(row)
    return result

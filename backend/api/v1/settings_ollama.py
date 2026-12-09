"""Local Ollama detection and model pull SSE endpoints (mounted under /settings)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

def register_routes(router: APIRouter) -> None:
    router.get('/ollama/detect')(ollama_detect_local)
    router.post('/ollama/pull')(ollama_pull_model)


class OllamaPullRequest(BaseModel):
    """One-click pull for the T3 recommended local models."""
    model: str = Field(min_length=1, max_length=200)
    base_url: str = Field(default='http://127.0.0.1:11434/v1', max_length=500)


_OLLAMA_EMBED_RE = ('embed', 'bge-', 'rerank', 'nomic-')
_OLLAMA_PREFERRED_PREFIXES = ('qwen3.5', 'qwen3', 'qwen2.5', 'gemma4', 'gemma3', 'deepseek', 'llama3')


def _pick_recommended_ollama_model(models: list[str], *, low_spec: bool = False) -> Optional[str]:
    from backend.core.hardware_profile import ollama_model_fits_low_spec

    chat_models = [m for m in models if not any(tok in m.lower() for tok in _OLLAMA_EMBED_RE)]
    if low_spec:
        chat_models = [m for m in chat_models if ollama_model_fits_low_spec(m)]
    if not chat_models:
        return None
    for prefix in _OLLAMA_PREFERRED_PREFIXES:
        for m in chat_models:
            if m.lower().startswith(prefix):
                return m
    return chat_models[0]


def ollama_detect_local(base_url: str = Query(default='http://127.0.0.1:11434/v1', max_length=500)):
    """Fast local-only probe (800ms) for a running Ollama daemon and its installed models."""
    from urllib.parse import urlparse
    import httpx
    from backend.core import hardware_profile
    from backend.core.llm_providers import is_local_url

    hw = hardware_profile.detect()
    raw_base = (base_url or '').strip() or 'http://127.0.0.1:11434/v1'
    if not is_local_url(raw_base):
        raise HTTPException(status_code=400, detail='Ollama detect only allowed for local addresses')
    parsed = urlparse(raw_base if '://' in raw_base else 'http://' + raw_base)
    host = parsed.hostname or '127.0.0.1'
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    root = f"{parsed.scheme or 'http'}://{host}:{port}"
    if raw_base.rstrip('/').endswith('/v1'):
        root = raw_base.rstrip('/')[:-3].rstrip('/') or root
    normalized_v1 = root.rstrip('/') + '/v1'
    try:
        with httpx.Client(timeout=0.8, trust_env=False) as client:
            resp = client.get(root.rstrip('/') + '/api/tags')
            if resp.status_code != 200:
                return {
                    'available': False,
                    'base_url': normalized_v1,
                    'models': [],
                    'recommended_model': None,
                    'low_spec': hw['low_spec'],
                    'ram_tier': hw['ram_tier'],
                }
            data = resp.json() if resp.content else {}
    except Exception:  # noqa: BLE001 - local daemon not running is normal
        return {
            'available': False,
            'base_url': normalized_v1,
            'models': [],
            'recommended_model': None,
            'low_spec': hw['low_spec'],
            'ram_tier': hw['ram_tier'],
        }
    names: list[str] = []
    for item in (data.get('models') if isinstance(data, dict) else []) or []:
        if isinstance(item, dict) and isinstance(item.get('name'), str) and item['name'].strip():
            names.append(item['name'].strip())
    return {
        'available': True,
        'base_url': normalized_v1,
        'models': names,
        'recommended_model': _pick_recommended_ollama_model(names, low_spec=hw['low_spec']),
        'low_spec': hw['low_spec'],
        'ram_tier': hw['ram_tier'],
    }


def ollama_pull_model(body: OllamaPullRequest):
    """Proxy Ollama ``POST /api/pull`` as SSE progress events.

    Never returns keys. Body lines are ``data: {json}\\n\\n`` with
    ``status`` / ``completed`` / ``total`` / ``done`` / ``error`` only.
    """
    import json as _json
    from urllib.parse import urlparse
    import httpx
    from fastapi.responses import StreamingResponse
    from backend.core.llm_providers import is_local_url

    model = body.model.strip()
    if not model or any(ch in model for ch in ('\n', '\r', ' ')):
        raise HTTPException(status_code=422, detail='Invalid model name')
    raw_base = (body.base_url or '').strip() or 'http://127.0.0.1:11434/v1'
    try:
        parsed = urlparse(raw_base if '://' in raw_base else 'http://' + raw_base)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail='Invalid base_url') from exc
    if not is_local_url(raw_base):
        raise HTTPException(status_code=400, detail='Ollama pull only allowed for local addresses')
    host = parsed.hostname or '127.0.0.1'
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    # Ollama native API lives on the root, not /v1.
    root = f"{parsed.scheme or 'http'}://{host}:{port}"
    if raw_base.rstrip('/').endswith('/v1'):
        root = raw_base.rstrip('/')[:-3].rstrip('/') or root

    def events():
        url = root.rstrip('/') + '/api/pull'
        try:
            with httpx.stream('POST', url, json={'name': model, 'stream': True},
                              timeout=None, trust_env=False) as response:
                if response.status_code >= 400:
                    yield f"data: {_json.dumps({'error': 'pull_failed', 'status': response.status_code}, ensure_ascii=False)}\n\n"
                    return
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        payload = _json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(payload, dict):
                        continue
                    out = {}
                    if isinstance(payload.get('status'), str):
                        out['status'] = payload['status'][:120]
                    if isinstance(payload.get('completed'), int):
                        out['completed'] = payload['completed']
                    if isinstance(payload.get('total'), int):
                        out['total'] = payload['total']
                    if payload.get('done') is True or payload.get('status') == 'success':
                        out['done'] = True
                    if isinstance(payload.get('error'), str):
                        out['error'] = payload['error'][:200]
                    yield f"data: {_json.dumps(out, ensure_ascii=False)}\n\n"
                    if out.get('done') or out.get('error'):
                        return
        except httpx.HTTPError as exc:
            yield f"data: {_json.dumps({'error': 'unreachable', 'status': str(exc)[:120]}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

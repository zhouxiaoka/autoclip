from types import SimpleNamespace

from backend.core import model_registry
from backend.services.ai_model_settings import Connection


def _conn():
    return SimpleNamespace(provider='api88', base_url='https://api.88api.ai/v1')


def _row(rows, name):
    return next(r for r in rows if r['id'] == name)


def test_gateway_endpoint_types_split_video_tts_task_from_language():
    chat = ['openai', 'openai-response', 'anthropic', 'gemini']
    raw = [
        {'id': 'claude-opus-5', 'owned_by': 'advanced_custom', 'supported_endpoint_types': chat},
        {'id': 'gpt-image-2', 'owned_by': 'openai', 'supported_endpoint_types': ['image-generation', 'openai']},
        {'id': 'veo-3.1', 'owned_by': 'task plugin', 'supported_endpoint_types': ['openai-video']},
        {'id': 'seedance-2.0', 'owned_by': 'task plugin', 'supported_endpoint_types': ['openai']},
        {'id': 'gemini-3.1-tts', 'owned_by': 'vertex-ai', 'supported_endpoint_types': ['gemini', 'openai']},
        {'id': 'gemini-3-stt', 'owned_by': 'google gemini', 'supported_endpoint_types': ['gemini', 'openai']},
    ]
    rows = model_registry._records(_conn(), raw, {})
    assert _row(rows, 'claude-opus-5')['kind'] == 'language' and _row(rows, 'claude-opus-5')['analysis']
    assert _row(rows, 'gpt-image-2')['kind'] == 'image' and not _row(rows, 'gpt-image-2')['analysis']
    assert _row(rows, 'veo-3.1')['kind'] == 'video' and not _row(rows, 'veo-3.1')['analysis']
    assert not _row(rows, 'seedance-2.0')['analysis']
    for name in ('gemini-3.1-tts', 'gemini-3-stt'):
        assert not _row(rows, name)['analysis'] and _row(rows, name)['kind'] == 'audio'


def test_enabled_model_ids_default_none_and_dedupe():
    assert Connection(id='c0', name='x', provider='openai').enabled_model_ids is None
    c = Connection(id='c1', name='88API', provider='openai', enabled_model_ids=[' claude-opus-5 ', 'claude-opus-5', ''])
    assert c.enabled_model_ids == ['claude-opus-5']
    assert Connection(id='c2', name='x', provider='openai', enabled_model_ids=[]).enabled_model_ids == []


def test_router_architecture_strings_and_support_apis_classify_chat_and_block_video():
    """Routers like Shengsuanyun return architecture.input/output strings and support_apis."""
    conn = SimpleNamespace(provider='shengsuanyun', base_url='https://router.shengsuanyun.com/api/v1')
    raw = [
        {
            'id': 'tencent/hy4-flash',
            'context_window': 1000000,
            'architecture': {'input': 'text+image', 'output': 'text'},
            'support_apis': ['/v1/chat/completions', '/v1/messages', '/v1/responses'],
        },
        {
            'id': 'deepseek/deepseek-r1',
            'context_window': 131072,
            'architecture': {'input': 'text', 'output': 'text'},
            'support_apis': ['/v1/chat/completions'],
        },
        {
            'id': 'doubao-seedance-2-5-flash',
            'architecture': {'input': 'text+image', 'output': 'video'},
            'support_apis': ['/v1/videos/generations'],
        },
        {
            'id': 'sandai/magi-2',
            'architecture': {'input': 'text', 'output': 'video'},
            'support_apis': ['/v1/videos/generations'],
        },
        # Even without metadata, known video-generation families must not get manual analysis roles.
        {'id': 'doubao-seedance-2-5-bare'},
        {'id': 'sandai/magi-2-bare'},
    ]
    rows = model_registry._records(conn, raw, {})
    hy4 = _row(rows, 'tencent/hy4-flash')
    assert hy4['kind'] == 'language'
    assert hy4['analysis'] is True
    assert hy4['capability'] == 'multimodal'
    assert hy4['context_tokens'] == 1000000

    ds = _row(rows, 'deepseek/deepseek-r1')
    assert ds['kind'] == 'language'
    assert ds['analysis'] is True
    assert ds['capability'] == 'text'
    assert ds['context_tokens'] == 131072

    for vid in ('doubao-seedance-2-5-flash', 'sandai/magi-2'):
        row = _row(rows, vid)
        assert row['kind'] == 'video'
        assert row['analysis'] is False
        assert 'manual_roles' not in row

    for bare_vid in ('doubao-seedance-2-5-bare', 'sandai/magi-2-bare'):
        row = _row(rows, bare_vid)
        assert row['analysis'] is False
        assert 'manual_roles' not in row

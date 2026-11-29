"""Ensure all backend PostHog /capture/ senders emit anonymous events ($process_person_profile=False)."""
import json
import urllib.request

from backend.core import llm_emit
from backend.services import mcp_telemetry
from backend.services.studio.qa import telemetry as qa_telemetry


class _DummyResp:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_backend_posthog_senders_disable_person_profile_processing(monkeypatch):
    captured = []

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode('utf-8'))
        if isinstance(body, dict) and isinstance(body.get('event'), str):
            captured.append(body)
        return _DummyResp()

    monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
    monkeypatch.setattr(qa_telemetry, '_key', lambda: 'phc_test_key')
    monkeypatch.setattr(qa_telemetry, '_analytics_allowed', lambda: True)
    monkeypatch.setattr(qa_telemetry, 'anonymous_distinct_id', lambda: '00000000-0000-0000-0000-000000000001')

    # 1. llm_emit._post_event
    assert llm_emit._post_event('studio_qa_checked', {'platform': 'douyin'}, envelope={}) is True

    # 2. qa_telemetry.emit_checked
    qa_telemetry.emit_checked({'checks': [{'checker': 'avsync', 'outcome': 'pass', 'bucket': 'ok'}]}, 'douyin')

    # 3. mcp_telemetry._post
    assert mcp_telemetry._post('mcp_tool_called', {'tool': 'produce'}) is True

    assert len(captured) == 3
    for payload in captured:
        assert payload['properties'].get('$process_person_profile') is False, payload

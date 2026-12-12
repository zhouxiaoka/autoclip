"""A model may choose existing quote IDs, never provide edit points or change the draft."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import studio
from backend.core.database import get_db
from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.quota_precheck import QuotaExhausted

URL = "/studio/p1/drafts/d1/quote-remix/suggest"
QUOTES = [
    {"number": 7, "text": "The sky is not the limit.", "duration": 4, "locked": True},
    {"number": 3, "text": "I was flying.", "duration": 5.9, "locked": False},
    {"number": 5, "text": "Where will you be?", "duration": 5, "locked": True},
    {"number": 1, "text": "Welcome", "duration": 2, "locked": False},
]
BODY = {"topic": "flight", "limit": 15, "quotes": QUOTES}


@pytest.fixture
def api(monkeypatch):
    app = FastAPI()
    app.include_router(studio.router, prefix="/studio")
    app.dependency_overrides[get_db] = lambda: None
    state = {"drafts": [{"id": "d1", "title": "unrelated private title"}]}
    monkeypatch.setattr(studio, "project_or_404", lambda pid, db: object())
    monkeypatch.setattr(studio.store, "read", lambda pid: state if pid == "p1" else {"drafts": []})
    monkeypatch.setattr(studio.store, "save_draft", lambda *_args, **_kwargs: pytest.fail("unexpected save"))
    model = Mock(return_value={"order": [7, 3, 5], "reason": "  End on a question.  "})
    monkeypatch.setattr(studio.intelligence, "text_json", model)
    with TestClient(app) as client:
        yield client, model
    assert state == {"drafts": [{"id": "d1", "title": "unrelated private title"}]}


def test_suggest_only_returns_ids_and_optional_reason(api):
    client, model = api
    model.assert_not_called()
    response = client.post(URL, json=BODY)
    assert response.status_code == 200
    assert response.json() == {"order": [7, 3, 5], "reason": "End on a question."}
    assert model.call_count == 1
    assert model.call_args.args[1] == {**BODY, "limit": 14.958}
    model.return_value = {"order": [7, 1, 3, 5]}
    assert client.post(URL, json={"quotes": QUOTES, "limit": 0}).json() == {"order": [7, 1, 3, 5], "reason": ""}


@pytest.mark.parametrize("limit", [15, 30, 60])
def test_fit_reserves_one_output_frame_before_and_after_model_call(api, limit):
    client, model = api
    # 30 fps scene lengths, from the editor. The last optional frame takes
    # the total over the reserved budget even though it fits the nominal limit.
    quotes = [
        {**QUOTES[0], "duration": limit - 2 / 30},
        {**QUOTES[1], "duration": 1 / 30},
    ]
    body = {"quotes": quotes, "limit": limit}
    model.return_value = {"order": [7, 3]}
    assert client.post(URL, json=body).status_code == 502
    model.return_value = {"order": [7]}
    assert client.post(URL, json=body).json()["order"] == [7]
    quotes[1]["locked"] = True
    assert client.post(URL, json=body).status_code == 422
    assert model.call_count == 2


@pytest.mark.parametrize("reply", [
    None, [7, 5], {}, {"order": []}, {"order": [7, 7, 5]}, {"order": [7, 99, 5]},
    {"order": [7, True, 5]}, {"order": [7, "1", 5]}, {"order": [7, 1.0, 5]},
    {"order": [7, 3]}, {"order": [7, 1, 3, 5]}, {"order": [7, 5], "reason": ["unsafe"]},
    {"order": [7, 5], "start": 0}, {"order": [7, 5], "text": "private model reply"},
])
def test_bad_answer_is_rejected_without_exposing_content(api, monkeypatch, reply):
    client, model = api
    capture = Mock()
    monkeypatch.setattr(studio, "capture_studio_exception", capture)
    model.return_value = reply
    response = client.post(URL, json=BODY)
    assert response.status_code == 502
    error = capture.call_args.args[0]
    assert isinstance(error, ModelResponseInvalid)
    for text in ("private model reply", QUOTES[0]["text"]):
        assert text not in response.text and text not in str(error)


@pytest.mark.parametrize("change", [
    {"quotes": []}, {"quotes": QUOTES + QUOTES[:1]}, {"limit": 10}, {"limit": False}, {"topic": "x" * 301},
    {"quotes": [{**QUOTES[0], "text": "  "}]}, {"quotes": [{**QUOTES[0], "number": True}]},
    {"quotes": [{**QUOTES[0], "duration": 0}]}, {"quotes": [{**QUOTES[0], "duration": 16}]},
    {"quotes": [{**QUOTES[0], "locked": False, "duration": 16}]},
    {"quotes": [{**QUOTES[0], "number": n + 1, "duration": 0.2} for n in range(31)]},
])
def test_invalid_or_infeasible_request_never_calls_model(api, change):
    client, model = api
    assert client.post(URL, json={**BODY, **change}).status_code == 422
    model.assert_not_called()


def test_wrong_project_or_missing_draft_never_calls_model(api):
    client, model = api
    for url in (URL.replace("/p1/", "/p2/"), URL.replace("/d1/", "/missing/")):
        assert client.post(url, json=BODY).status_code == 404
    model.assert_not_called()


def test_quota_and_provider_failures_are_recoverable(api):
    client, model = api
    model.side_effect = [QuotaExhausted(), RuntimeError("private model reply"), {"order": [7, 5]}]
    quota = client.post(URL, json=BODY)
    assert quota.status_code == 422 and quota.json()["detail"]["code"] == "insufficient_quota"
    failure = client.post(URL, json=BODY)
    assert failure.status_code == 502 and "private model reply" not in failure.text
    assert client.post(URL, json=BODY).json()["order"] == [7, 5]
    assert model.call_count == 3


def test_quote_remix_retries_locally_without_sending_captions_to_a_backup(api, monkeypatch):
    from backend.core import provider_failover
    from backend.core.llm_manager import LLMManager
    from backend.services import ai_model_settings as ai
    from backend.services.studio.intelligence_parts.json_and_text import text_json

    client, model = api
    model.side_effect = text_json  # Exercise Studio's real JSON, retry and routing layers.
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr("backend.core.llm_emit._submit_event", lambda *args, **kwargs: None)
    settings = ai.ModelSettings(
        connections=[
            ai.Connection(id="local", name="Local", provider="ollama", base_url="http://127.0.0.1:11434/v1"),
            ai.Connection(id="cloud", name="Cloud", provider="deepseek", api_key="fixture", validation_status="ok"),
        ],
        analysis=ai.Assignment(connection_id="local", model="qwen2.5:14b"),
    )
    monkeypatch.setattr(ai, "load", lambda: settings)
    error = RuntimeError("HTTP 503")
    error.status_code = 503
    manager = LLMManager.__new__(LLMManager)
    manager.settings = {"connection_id": "local", "llm_provider": "ollama", "model_name": "qwen2.5:14b"}
    manager._reload_if_settings_changed = lambda: None
    manager.get_current_provider_info = lambda: {"available": True, "provider": "ollama"}
    manager.call = Mock(side_effect=error)
    # Both the client and the concurrency gate consult the shared manager.
    monkeypatch.setattr("backend.core.llm_manager._llm_manager", manager)
    cloud = Mock(return_value='{"order":[7,5]}')
    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _: SimpleNamespace(call=cloud))

    response = client.post(URL, json=BODY)
    cloud.assert_not_called()
    assert response.status_code == 502
    assert manager.call.call_count > 1
    assert all("allow_backup_connections" not in call.kwargs for call in manager.call.call_args_list)

    # A subsequent ordinary Studio call still has its usual failover policy.
    assert text_json("ordinary request", {}) == {"order": [7, 5]}
    cloud.assert_called_once()
    assert cloud.call_args.args[1] == {}

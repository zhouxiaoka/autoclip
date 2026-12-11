"""Asynchronous non-terminal event queue and PostHog HTTP delivery."""
from __future__ import annotations

import json
import logging
import threading
from typing import Any

logger = logging.getLogger("backend.core.llm_emit")


def _emit():
    from backend.core import llm_emit

    return llm_emit


class Rejected(Exception):
    """The capture endpoint refused this payload. 408 and 429 are not refusals."""


def _submit_event(event: str, properties: dict[str, Any], *, envelope: dict[str, Any] | None = None) -> bool:
    """Queue one non-terminal event. Returns when the item is queued, never when the network finishes."""
    from backend.services.studio.qa import telemetry as qa_telemetry

    e = _emit()
    if not qa_telemetry._key() or not qa_telemetry._analytics_allowed():
        return False
    try:
        blob = json.dumps(properties, ensure_ascii=False)
    except (TypeError, ValueError):
        return False
    if "sk-" in blob.lower() or "authorization" in blob.lower():
        logger.warning("refusing to post an event that looks like it contains a secret")
        return False
    with e._events_guard:
        if len(e._events) >= e._EVENT_LIMIT:
            e._events.popleft()
            logger.warning("llm event queue dropped the oldest item")
        e._events.append((event, properties, envelope))
        e._events_idle.clear()
        if e._events_worker is None or not e._events_worker.is_alive():
            e._events_worker = threading.Thread(target=e._drain_events, name="studio-llm-event", daemon=True)
            e._events_worker.start()
    e._events_wake.set()
    return True


def _drain_events() -> None:
    e = _emit()
    while True:
        with e._events_guard:
            if e._events:
                event, properties, envelope = e._events.popleft()
                e._events_sending = True
            else:
                e._events_sending = False
                e._events_idle.set()
                event = None
        if event is None:
            e._events_wake.wait()
            e._events_wake.clear()
            continue
        try:
            if envelope is None:
                e._post_event(event, properties)
            else:
                e._post_event(event, properties, envelope=envelope)
        except Exception:  # noqa: BLE001 - a telemetry failure must not kill the sender
            logger.warning("%s was not delivered", event)
        finally:
            with e._events_guard:
                e._events_sending = False
                if not e._events:
                    e._events_idle.set()


def wait_until_idle(timeout: float = 3) -> bool:
    """Test helper: block until queued non-terminal events have been handed to the sender."""
    e = _emit()
    deadline = e.time.monotonic() + timeout
    while e.time.monotonic() < deadline:
        with e._events_guard:
            if not e._events and not e._events_sending:
                return True
        e._events_idle.wait(0.02)
    with e._events_guard:
        return not e._events and not e._events_sending


def _post_event(
    event: str,
    properties: dict[str, Any],
    *,
    envelope: dict[str, Any] | None = None,
    timestamp: str | None = None,
) -> bool:
    from backend.core.event_catalog import envelope_properties, validate_event
    from backend.services.studio.qa import telemetry as qa_telemetry

    key = qa_telemetry._key()
    if not key or not qa_telemetry._analytics_allowed():
        return False
    blob = json.dumps(properties, ensure_ascii=False)
    if "sk-" in blob.lower() or "authorization" in blob.lower():
        logger.warning("refusing to post an event that looks like it contains a secret")
        return False
    posted = {
        **properties,
        **(envelope if envelope is not None else envelope_properties()),
        "studio_schema_version": 2,
    }
    problems = validate_event(event, posted, envelope=True)
    if problems:
        logger.warning("%s failed catalog checks: %s", event, "; ".join(problems))
    payload = {
        "api_key": key,
        "event": event,
        "distinct_id": qa_telemetry.anonymous_distinct_id(),
        "properties": {**posted, "$process_person_profile": False},
    }
    if timestamp:
        payload["timestamp"] = timestamp
    e = _emit()
    body = json.dumps(payload).encode()
    request = e.urllib.request.Request(
        f"{qa_telemetry._HOST}/capture/",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with e.urllib.request.urlopen(request, timeout=1.5):
            return True
    except e.urllib.error.HTTPError as error:
        status = int(getattr(error, "code", 0) or 0)
        if 400 <= status < 500 and status not in (408, 429):
            logger.warning("%s was rejected", event)
            raise Rejected(status) from None
        logger.warning("%s was not delivered", event)
        return False
    except (OSError, TypeError, ValueError, e.urllib.error.URLError):
        logger.warning("%s was not delivered", event)
        return False

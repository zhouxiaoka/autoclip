"""Client-side Sentry volume budgets, polling dedup, and per-device daily caps."""
from __future__ import annotations

import json
import logging
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger("backend.core.sentry_setup")


def _sentry():
    from backend.core import sentry_setup

    return sentry_setup


def _exception_frames(event: dict):
    for value in (event.get("exception") or {}).get("values") or []:
        for frame in (value.get("stacktrace") or {}).get("frames") or []:
            yield value, frame


def _polling_endpoint(event: dict) -> Optional[str]:
    s = _sentry()
    for _value, frame in _exception_frames(event):
        fn = frame.get("function")
        mod = str(frame.get("module") or "")
        if fn in s.POLLING_FUNCTIONS and mod.startswith("backend."):
            return fn
        if (mod, fn) in s._POLLING_QUALIFIED:
            return f"{mod}.{fn}"
    return None


def _volume_key(event: dict) -> tuple:
    """Client-side stand-in for the issue fingerprint."""
    fingerprint = event.get("fingerprint")
    if fingerprint:
        return ("fingerprint",) + tuple(str(part) for part in fingerprint)
    parts: list = []
    for value in (event.get("exception") or {}).get("values") or []:
        parts.append(str(value.get("type")))
        for frame in (value.get("stacktrace") or {}).get("frames") or []:
            parts.append((frame.get("module") or frame.get("filename"), frame.get("function")))
    return ("default",) + tuple(parts)


def _volume_allows(event: dict) -> bool:
    s = _sentry()
    now = s._clock()
    with s._volume_lock:
        endpoint = _polling_endpoint(event)
        if endpoint is not None:
            if endpoint in s._polling_reported:
                return False
            s._polling_reported.add(endpoint)
            return True
        key = _volume_key(event)
        sent = s._volume_sent.get(key)
        if sent is None:
            sent = s._volume_sent[key] = deque()
            while len(s._volume_sent) > s._VOLUME_MAX_KEYS:
                s._volume_sent.popitem(last=False)
        else:
            s._volume_sent.move_to_end(key)
        while sent and now - sent[0] >= s._VOLUME_WINDOW_SECONDS:
            sent.popleft()
        if len(sent) >= s.EVENTS_PER_FINGERPRINT_PER_HOUR:
            return False
        sent.append(now)
        return True


def _daily_path() -> Optional[Path]:
    s = _sentry()
    privacy = s._privacy_path()
    if privacy is None:
        return None
    return privacy.with_name(s._DAILY_FILE)


def _read_daily(path: Optional[Path]) -> dict:
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_daily(path: Optional[Path], state: dict) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        logger.debug("Sentry daily counter was not saved", exc_info=True)


def _sampled_in(event: dict) -> bool:
    s = _sentry()
    token = str(event.get("event_id") or "").replace("-", "")
    try:
        bucket = int(token, 16)
    except ValueError:
        return False
    return bucket % s.DAILY_SAMPLE_EVERY == 0


def _daily_state() -> tuple[str, Optional[Path], dict, int]:
    s = _sentry()
    day = datetime.now(timezone.utc).date().isoformat()
    path = _daily_path()
    state = _read_daily(path)
    if state.get("day") != day:
        state = {"day": day, "sent": s._daily_memory.get(day, 0) if path is None else 0}
    return day, path, state, int(state.get("sent") or 0)


def _daily_would_send(event: dict) -> bool:
    """Peek. Volume-rejected events must not consume this counter."""
    s = _sentry()
    with s._daily_lock:
        _day, _path, _state, sent = _daily_state()
    if sent >= s.DAILY_HARD_CAP:
        return False
    if sent >= s.DAILY_FULL_FIDELITY and not s._sampled_in(event):
        return False
    return True


def _daily_record(event: dict) -> None:
    s = _sentry()
    with s._daily_lock:
        day, path, state, sent = _daily_state()
        if sent >= s.DAILY_HARD_CAP:
            return
        if sent >= s.DAILY_FULL_FIDELITY and not s._sampled_in(event):
            return
        sent += 1
        state["sent"] = sent
        s._daily_memory.clear()
        s._daily_memory[day] = sent
        _write_daily(path, state)


def _before_send_limited(event: dict, hint: Optional[dict] = None) -> Optional[dict]:
    """SDK hook: privacy first, then the daily peek, then the fingerprint budget."""
    s = _sentry()
    clean = s.before_send(event, hint)
    if clean is None or not s._daily_would_send(clean) or not s._volume_allows(clean):
        return None
    s._daily_record(clean)
    return clean

"""One studio_qa_checked event from the process that ran the checkers.

The desktop window, Docker, CLI and MCP all finish renders without the UI
observer. This post is a no-op unless a project key is configured and
privacy.json has not set analytics to false. Payloads are enums and counts.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from backend.core import _telemetry_config
from backend.core.event_catalog import envelope_properties
from backend.services.studio.features import DEFAULTS, VARIANTS
from backend.services.studio.qa.loudness import TARGETS
from backend.services.studio.qa.report import BUCKETS, CHECKERS

logger = logging.getLogger(__name__)

_HOST = os.environ.get('AUTOCLIP_POSTHOG_HOST', _telemetry_config.BUNDLED_POSTHOG_HOST or 'https://us.i.posthog.com').rstrip('/')
_OUTCOMES = frozenset({'pass', 'fail', 'skip'})
_QA_VARIANTS = VARIANTS['qa_gate_blocking']
# Anonymous device ids only. Paths, emails and free text never qualify.
_ANONYMOUS_ID = re.compile(r'^(?:[A-Fa-f0-9]{32}|[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12})$')
_TRUE_VALUES = frozenset({'1', 'true', 'yes', 'on'})
_FALSE_VALUES = frozenset({'0', 'false', 'no', 'off'})


def _is_test_or_ci() -> bool:
    """Return True inside pytest or CI runners so bundled fallback keys never fire in automated tests."""
    if os.environ.get('PYTEST_CURRENT_TEST'):
        return True
    ci_val = os.environ.get('CI', '').strip().lower()
    return ci_val in _TRUE_VALUES


def _host() -> str:
    for name in ('AUTOCLIP_POSTHOG_HOST', 'VITE_PUBLIC_POSTHOG_HOST'):
        value = os.environ.get(name, '').strip().rstrip('/')
        if value:
            return value
    bundled = (_telemetry_config.BUNDLED_POSTHOG_HOST or '').strip().rstrip('/')
    return bundled or _HOST


def _key() -> str:
    for name in ('AUTOCLIP_POSTHOG_KEY', 'VITE_PUBLIC_POSTHOG_KEY'):
        value = os.environ.get(name, '').strip()
        if value:
            return value
    if _is_test_or_ci():
        return ''
    bundled = (_telemetry_config.BUNDLED_POSTHOG_KEY or '').strip()
    return bundled if bundled.startswith('phc_') else ''


_runtime_off = False


def set_runtime_analytics_off(off: bool) -> None:
    """in-process kill switch, flipped before privacy.json is written so API and
    worker threads in this process stop at once — and stay off if the disk write fails."""
    global _runtime_off
    _runtime_off = bool(off)


def _analytics_allowed() -> bool:
    """Product default is on (no privacy.json). privacy.json analytics:false and opt-out env vars disable collection.
    A privacy.json file that exists but cannot be read/parsed never allows collection."""
    if _runtime_off:
        return False
    if os.environ.get('DO_NOT_TRACK', '').strip().lower() in _TRUE_VALUES:
        return False
    if os.environ.get('AUTOCLIP_DISABLE_TELEMETRY', '').strip().lower() in _TRUE_VALUES:
        return False
    if os.environ.get('AUTOCLIP_ANALYTICS', '').strip().lower() in _FALSE_VALUES:
        return False
    try:
        from backend.core.sentry_setup import _privacy_path
        path = _privacy_path()
        if path is None or not path.exists():
            return True
        data = json.loads(path.read_text(encoding='utf-8'))
    except Exception:  # noqa: BLE001 - fail closed
        return False
    if not isinstance(data, dict) or data.get('analytics') is False:
        return False
    return True


def _identity_path() -> Path | None:
    try:
        from backend.core.sentry_setup import _privacy_path
        path = _privacy_path()
    except Exception:  # noqa: BLE001 - identity lookup must not break the event
        return None
    if path is None:
        return None
    return path.with_name('analytics.json')


def _read_id(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get('distinct_id')
    if isinstance(value, str) and _ANONYMOUS_ID.fullmatch(value):
        return value
    return None


def stored_distinct_id() -> str | None:
    """UI persistence wins after a reset; the launch env is a startup fallback."""
    stored = _read_id(_identity_path())
    if stored:
        return stored
    value = os.getenv('AUTOCLIP_ANONYMOUS_DEVICE_ID', '')
    return value if _ANONYMOUS_ID.fullmatch(value) else None


def remember_distinct_id(value: str) -> bool:
    """Store the UI's anonymous id so later backend events join the same person."""
    if not isinstance(value, str) or _ANONYMOUS_ID.fullmatch(value) is None:
        return False
    path = _identity_path()
    if path is None:
        return False
    try:
        if _read_id(path) == value:
            _adopt_distinct_id(value)
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f'{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp')
        try:
            temporary.write_text(json.dumps({'distinct_id': value}), encoding='utf-8')
            temporary.replace(path)
        except OSError:
            temporary.unlink(missing_ok=True)
            return False
    except OSError:
        return False
    ok = _read_id(path) == value
    if ok:
        _adopt_distinct_id(value)
    return ok


def _adopt_distinct_id(value: str) -> None:
    """File already has ``value``. Align this process's Sentry user.

    Same-process events read the file first (``stored_distinct_id``). The launch
    env stays the fallback for a missing file, including after the file is removed.
    """
    try:
        from backend.core.sentry_setup import sync_anonymous_user
        sync_anonymous_user(value)
    except Exception:  # noqa: BLE001 - Sentry identity is optional
        logger.debug("Sentry user was not aligned with PostHog distinct_id")


def anonymous_distinct_id() -> str:
    """The id already on this machine. A fresh uuid is written only when none exists."""
    path = _identity_path()
    found = stored_distinct_id()
    if found:
        return found
    minted = uuid.uuid4().hex
    if path is not None and remember_distinct_id(minted):
        return _read_id(path) or minted
    return minted


def _qa_variant(value: str | None) -> str:
    if value == 'blocking':
        value = 'block'
    if value in _QA_VARIANTS:
        return value
    return str(DEFAULTS['qa_gate_blocking'])


def emit_checked(report: dict, strategy_id: str, *, variant: str | None = None) -> None:
    """POST one event with an outcome (and bucket) for each checker. Never raises."""
    key = _key()
    if not key or not _analytics_allowed():
        return
    try:
        properties = {
            **envelope_properties(),
            'qa_mode': 'shadow',
            'duration_ms': max(0, min(60_000, int(report.get('duration_ms') or 0))),
            'studio_schema_version': 2,
            '$feature/qa_gate_blocking': _qa_variant(variant),
        }
        if strategy_id in TARGETS:
            properties['strategy_id'] = strategy_id
        for check in report.get('checks') or []:
            if not isinstance(check, dict):
                continue
            name = check.get('checker')
            if name not in CHECKERS:
                continue
            outcome = check.get('outcome')
            bucket = check.get('bucket')
            if outcome in _OUTCOMES:
                properties[f'qa_{name}'] = outcome
            if isinstance(bucket, str) and bucket in BUCKETS:
                properties[f'qa_{name}_bucket'] = bucket
        body = json.dumps({
            'api_key': key,
            'event': 'studio_qa_checked',
            'distinct_id': anonymous_distinct_id(),
            'properties': {**properties, '$process_person_profile': False},
        }).encode()
        request = urllib.request.Request(
            f'{_host()}/capture/', data=body, headers={'Content-Type': 'application/json'}, method='POST',
        )
        with urllib.request.urlopen(request, timeout=1.5):
            return
    except (OSError, TypeError, ValueError, urllib.error.URLError):
        logger.warning('QA event was not delivered')

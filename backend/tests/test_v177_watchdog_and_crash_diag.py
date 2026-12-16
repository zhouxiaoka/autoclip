"""Regression tests for PR 1: signed Windows NTSTATUS mapping and stderr crash diagnostics."""
from __future__ import annotations

import sys
import types

from backend.core import sentry_setup
from backend.services.studio import shutdown_marker


def test_crash_exit_from_text_handles_signed_windows_ntstatus_codes():
    # Rust ExitStatus::code() returns signed i32 on Windows; negative NTSTATUS must not collapse to nonzero_other.
    assert shutdown_marker.crash_exit_from_text('exit:-1073741819') == 'access_violation'  # 0xC0000005
    assert shutdown_marker.crash_exit_from_text('exit:-1073741571') == 'stack_overflow'    # 0xC00000FD
    assert shutdown_marker.crash_exit_from_text('exit:-1073740940') == 'heap_corruption'   # 0xC0000374
    assert shutdown_marker.crash_exit_from_text('exit:-1073740791') == 'abort'             # 0xC0000409
    assert shutdown_marker.crash_exit_from_text('exit:3221226505') == 'abort'              # unsigned 0xC0000409
    assert shutdown_marker.crash_exit_from_text('exit:1') == 'nonzero_other'
    assert shutdown_marker.crash_exit_from_text('watchdog_timeout') == 'watchdog_timeout'


def test_crash_diag_helpers_format_hex_and_redact_stderr_tail(tmp_path, monkeypatch):
    monkeypatch.setenv(shutdown_marker.MARKER_DIR_ENV, str(tmp_path))
    instance = 'a' * 32
    (tmp_path / instance).write_text('exit:-1073740791', encoding='ascii')
    (tmp_path / f'{instance}.stderr').write_text(
        'Fatal error in C:\\Users\\alice\\AppData\\Local\\app.py with key sk-1234567890abcdef and https://secret.example/v1\n'
        'STATUS_STACK_BUFFER_OVERRUN',
        encoding='utf-8',
    )

    assert shutdown_marker.read_raw_exit_hex(instance) == '0xC0000409'
    tail = shutdown_marker.read_crash_stderr_tail(instance)
    assert 'STATUS_STACK_BUFFER_OVERRUN' in tail
    assert 'sk-1234567890abcdef' not in tail
    assert 'alice' not in tail
    assert 'secret.example' not in tail


def test_capture_crash_recovery_attaches_sanitized_crash_diag_context(tmp_path, monkeypatch):
    monkeypatch.setenv(shutdown_marker.MARKER_DIR_ENV, str(tmp_path))
    instance = 'b' * 32
    (tmp_path / instance).write_text('exit:42', encoding='ascii')
    (tmp_path / f'{instance}.stderr').write_text('RuntimeError: native encoder exit at /Users/bob/video.mp4', encoding='utf-8')

    from contextlib import contextmanager

    captured_events: list[dict] = []

    class _FakeScope:
        def __init__(self):
            self.tags: dict[str, str] = {}
            self.fingerprint = None

        def set_tag(self, k: str, v: str):
            self.tags[k] = v

    @contextmanager
    def _new_scope():
        yield _FakeScope()

    fake_sentry = types.SimpleNamespace(
        new_scope=_new_scope,
        capture_event=lambda ev: captured_events.append(ev) or 'ev-id',
    )
    monkeypatch.setitem(sys.modules, 'sentry_sdk', fake_sentry)
    monkeypatch.setattr(sentry_setup, '_initialized', True)
    monkeypatch.setattr(sentry_setup, 'crash_reports_enabled', lambda: True)
    sentry_setup._crash_reported.discard(instance)

    event_id = sentry_setup.capture_crash_recovery(
        instance,
        {'restart_reason': 'crash', 'crash_exit': 'nonzero_other', 'crash_stage': 'render'},
    )
    assert event_id == 'ev-id'
    assert len(captured_events) == 1
    diag = captured_events[0].get('contexts', {}).get('crash_diag', {})
    assert diag.get('exit_hex') == 'exit:42'
    assert 'native encoder exit' in diag.get('stderr_tail', '')
    assert '/Users/bob' not in diag.get('stderr_tail', '')

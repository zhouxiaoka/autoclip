"""Regression suite for 2026-12-05 Sentry P2 4-pack: 8Z, 93, 8W, and 8N/8P/92/8V."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError as SAOperationalError

from backend.core import database, sentry_setup
from backend.core.project_cancellation import JobStopped, ProjectDeleted
from backend.services.studio import nle_export
from backend.services.studio.templates import registry


def test_detect_local_nle_draft_dirs_survives_windows_permission_oserror(monkeypatch):
    """PYTHON-FASTAPI-8Z: inaccessible draft directories must not raise OSError."""
    class _LockedPath:
        def is_dir(self):
            raise PermissionError('Access is denied')

    monkeypatch.setattr(nle_export, '_candidate_draft_roots', lambda: {'jianying': [_LockedPath()], 'capcut': [_LockedPath()]})
    out = nle_export.detect_local_nle_draft_dirs()
    assert out == {
        'jianying': {'detected': False, 'path': ''},
        'capcut': {'detected': False, 'path': ''},
    }


def test_load_user_templates_survives_unreadable_directory_oserror(monkeypatch):
    """PYTHON-FASTAPI-93: unreadable user templates folder must return {} instead of 500."""
    class _UnreadableRoot:
        def is_dir(self):
            return True

        def iterdir(self):
            raise PermissionError('Access is denied')

    assert registry.load_user_templates(root=_UnreadableRoot()) == {}


def test_sentry_before_send_drops_project_deleted_and_job_stopped(monkeypatch):
    """PYTHON-FASTAPI-8W: normal user deletion/stop signals are never reported to Sentry."""
    monkeypatch.setattr(sentry_setup, 'crash_reports_enabled', lambda: True)
    for exc in (ProjectDeleted('p1'), JobStopped('p1')):
        event = {'exception': {'values': [{'type': type(exc).__name__}]}}
        hint = {'exc_info': (type(exc), exc, None)}
        assert sentry_setup.before_send(event, hint) is None


def test_retrying_sqlite_session_retries_transient_lock_and_does_not_retry_corruption(monkeypatch):
    """PYTHON-FASTAPI-8N/8P/92/8V: transient SQLite lock retries and succeeds; malformed DB fails fast."""
    monkeypatch.setattr(database.time, 'sleep', lambda _s: None)

    attempts = {'n': 0}

    def flaky_commit(self):
        attempts['n'] += 1
        if attempts['n'] < 3:
            raise SAOperationalError('COMMIT', {}, sqlite3.OperationalError('database is locked'))

    monkeypatch.setattr(database.Session, 'commit', flaky_commit)
    sess = database.RetryingSQLiteSession()
    sess.commit()
    assert attempts['n'] == 3

    corrupt_attempts = {'n': 0}

    def corrupt_commit(self):
        corrupt_attempts['n'] += 1
        raise SAOperationalError('COMMIT', {}, sqlite3.OperationalError('database disk image is malformed'))

    monkeypatch.setattr(database.Session, 'commit', corrupt_commit)
    with pytest.raises(SAOperationalError):
        sess.commit()
    assert corrupt_attempts['n'] == 1

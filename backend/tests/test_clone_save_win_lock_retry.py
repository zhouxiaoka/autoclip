"""TDD regressions for Style Clone -> Save Windows Defender / indexer WinError 5 lock retry."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core.failure_codes import UserFacingError
from backend.services.studio.templates import cloner
from backend.services.studio.templates.cloner_parts import jobs as cloner_jobs


def _setup_ready_clone_job(tmp_path: Path, monkeypatch, job_id: str, tid: str) -> Path:
    jdir = tmp_path / 'clone_jobs' / job_id
    src_tpl = jdir / 'tpl' / tid
    (src_tpl / 'preview').mkdir(parents=True)
    (src_tpl / 'template.yaml').write_text(f'id: {tid}\n', encoding='utf-8')
    (src_tpl / 'preview' / 'preview.mp4').write_bytes(b'mp4')

    monkeypatch.setattr(cloner, '_job_dir', lambda jid: tmp_path / 'clone_jobs' / jid)
    monkeypatch.setattr(cloner, 'synthesize_template_dir', lambda *_a, **_kw: None)
    monkeypatch.setattr(
        cloner.registry,
        'load_folder',
        lambda _p: SimpleNamespace(
            id=tid,
            effective_meta=lambda: SimpleNamespace(package_version='1.0.0'),
        ),
    )

    with cloner._jobs_lock:
        cloner._jobs[job_id] = {
            'status': 'ready',
            'template_id': tid,
            'revisions': [SimpleNamespace(apply=lambda patch: SimpleNamespace(patch=patch))],
        }
    return tmp_path / 'user_templates'


def test_save_clone_job_retries_transient_winerror_5_and_succeeds(tmp_path, monkeypatch):
    user_root = _setup_ready_clone_job(tmp_path, monkeypatch, 'job-win-lock-ok', 'amber_editorial_6')
    orig_rename = os.rename
    calls = {'count': 0}

    def flaky_rename(src, dst):
        calls['count'] += 1
        if calls['count'] <= 2:
            err = PermissionError(13, 'Access is denied')
            err.winerror = 5
            raise err
        return orig_rename(src, dst)

    monkeypatch.setattr(cloner.os, 'rename', flaky_rename)
    if hasattr(cloner_jobs, 'time'):
        monkeypatch.setattr(cloner_jobs.time, 'sleep', lambda _d: None)

    result = cloner.save_clone_job('job-win-lock-ok', user_root=user_root)
    assert result == {'installed': 'amber_editorial_6', 'version': '1.0.0'}
    assert calls['count'] == 3
    assert (user_root / 'amber_editorial_6' / 'template.yaml').is_file()
    assert list(user_root.glob('.amber_editorial_6.staging-*')) == []


def test_save_clone_job_exhausted_winerror_5_raises_user_facing_error_and_cleans_staging(tmp_path, monkeypatch):
    user_root = _setup_ready_clone_job(tmp_path, monkeypatch, 'job-win-lock-fail', 'amber_editorial_7')
    calls = {'count': 0}

    def always_locked(_src, _dst):
        calls['count'] += 1
        err = PermissionError(13, 'Access is denied')
        err.winerror = 5
        raise err

    monkeypatch.setattr(cloner.os, 'rename', always_locked)
    if hasattr(cloner_jobs, 'time'):
        monkeypatch.setattr(cloner_jobs.time, 'sleep', lambda _d: None)

    with pytest.raises(UserFacingError) as exc:
        cloner.save_clone_job('job-win-lock-fail', user_root=user_root)

    assert exc.value.code == 'disk'
    assert calls['count'] == 6  # initial try + 5 retries
    assert not (user_root / 'amber_editorial_7').exists()
    assert list(user_root.glob('.amber_editorial_7.staging-*')) == []

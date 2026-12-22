"""Regression tests for v1.7.5 Sentry hygiene items & screening disk-space preflight.

Covers:
1. PYTHON-FASTAPI-BQ: catalog.py Windows file-lock retry + 409 file_locked API mapping.
2. PYTHON-FASTAPI-6C: planning.py weak-model Recommendation JSON coercion (while keeping strict rejection for garbage).
3. PYTHON-FASTAPI-BN: audio.py has_audio() returns False cleanly on non-zero ffprobe / invalid JSON / timeout.
4. PYTHON-FASTAPI-BS/BR: text_processor.py parse_srt() logs warning (not error) on malformed SRT.
5. Screening phase preflight: pipeline._inspect() checks heavy-job disk space before running screening.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend.api.v1.studio_routes import templates as templates_route
from backend.services.studio import audio, planning
from backend.services.studio.templates import catalog
from backend.utils.text_processor import TextProcessor


def test_bq_retry_file_op_succeeds_after_transient_permission_error():
    calls = {'n': 0}

    def flaky():
        calls['n'] += 1
        if calls['n'] < 3:
            raise PermissionError(13, 'WinError 32: file in use')

    with patch.object(catalog.time, 'sleep', return_value=None):
        catalog._retry_file_op(flaky, attempts=4, base_delay=0.01)
    assert calls['n'] == 3


def test_bq_retry_file_op_raises_locked_error_and_route_maps_to_409():
    def always_locked():
        raise PermissionError(13, 'WinError 32: file in use')

    with patch.object(catalog.time, 'sleep', return_value=None):
        with pytest.raises(catalog.TemplateCatalogLockedError) as exc_info:
            catalog._retry_file_op(always_locked, attempts=3, base_delay=0.01)
    assert exc_info.value.code == 'file_locked'

    with patch.object(catalog, 'install_remote_template', side_effect=catalog.TemplateCatalogLockedError('locked')):
        with pytest.raises(HTTPException) as http_exc:
            templates_route.install_template('editorial')
    assert http_exc.value.status_code == 409
    assert http_exc.value.detail['error_code'] == 'file_locked'


def test_6c_coerce_recommendation_tolerates_weak_model_json_drift():
    weak_payload = {
        'content_type': 'Gameplay ',
        'goal': 'HIGHLIGHT',
        'reason': '  精彩团战画面  ',
        'confidence': 85,
        'aspect': 'vertical',
        'duration': 5,
        'suggested_goals': 'promo',
    }
    coerced = planning._coerce_recommendation_payload(weak_payload)
    rec = planning.Recommendation.model_validate(coerced)
    assert rec.content_type == 'gameplay'
    assert rec.goal == 'highlight'
    assert rec.confidence == pytest.approx(0.85)
    assert rec.aspect == 'original'
    assert rec.duration == 10
    assert rec.suggested_goals == ['promo']


def test_6c_coerce_recommendation_still_rejects_unrelated_garbage():
    with pytest.raises(ValidationError):
        planning.Recommendation.model_validate(planning._coerce_recommendation_payload({'unexpected': 123}))
    with pytest.raises(ValidationError):
        planning.Recommendation.model_validate(planning._coerce_recommendation_payload({}))


def test_bn_has_audio_returns_false_on_nonzero_ffprobe_and_bad_json():
    bad_proc = subprocess.CompletedProcess(args=['ffprobe'], returncode=1, stdout='', stderr='Invalid data')
    with patch.object(audio.subprocess, 'run', return_value=bad_proc):
        assert audio.has_audio(Path('broken.mp4')) is False

    malformed_proc = subprocess.CompletedProcess(args=['ffprobe'], returncode=0, stdout='not-json', stderr='')
    with patch.object(audio.subprocess, 'run', return_value=malformed_proc):
        assert audio.has_audio(Path('broken.mp4')) is False

    with patch.object(audio.subprocess, 'run', side_effect=subprocess.TimeoutExpired(cmd='ffprobe', timeout=30)):
        assert audio.has_audio(Path('slow.mp4')) is False

    ok_proc = subprocess.CompletedProcess(args=['ffprobe'], returncode=0, stdout='{"streams":[{"index":1}]}', stderr='')
    with patch.object(audio.subprocess, 'run', return_value=ok_proc):
        assert audio.has_audio(Path('good.mp4')) is True


def test_bs_br_parse_srt_logs_warning_instead_of_error_on_malformed_file(tmp_path, caplog):
    srt_file = tmp_path / 'bad.srt'
    srt_file.write_text('1\n00:00:01,000 --> 00:00:02,000\nhello\n', encoding='utf-8')
    with patch('pysrt.from_string', side_effect=ValueError('malformed timestamp')):
        with caplog.at_level(logging.WARNING, logger='backend.utils.text_processor'):
            result = TextProcessor.parse_srt(srt_file)
    assert result == []
    assert any(rec.levelno == logging.WARNING for rec in caplog.records)
    assert not any(rec.levelno >= logging.ERROR for rec in caplog.records)


def test_screening_inspect_runs_disk_space_preflight_before_recommend(tmp_path):
    from backend.core.failure_codes import UserFacingError
    from backend.services.studio.jobs_parts import pipeline
    from backend.services.studio.models import ImportOptions

    called = {'paths': None, 'recommend': False}

    def fake_disk_check(paths):
        called['paths'] = tuple(paths)
        raise UserFacingError('磁盘空间不足', code='insufficient_disk_space')

    class _FakeStore:
        INSTANCE = 'test'

        def directory(self, project_id):
            return tmp_path / project_id

        def change(self, project_id, fn):
            pass

        def raise_owned_read_error(self, error):
            pass

        def now(self):
            return ''

    class _FakeFacade:
        store = _FakeStore()

        def monotonic(self):
            return 0.0

        def mark_project(self, *args, **kwargs):
            pass

        def capture_studio_exception(self, *args, **kwargs):
            pass

        def _error_text(self, err):
            return str(err)

    with (
        patch.object(pipeline, 'jobs_facade', return_value=_FakeFacade()),
        patch('backend.core.desktop_env_guard.check_heavy_job_disk_space', side_effect=fake_disk_check),
        patch('backend.services.studio.planning.recommend', side_effect=lambda *a, **k: called.__setitem__('recommend', True)),
    ):
        pipeline._inspect('proj-disk-full', ImportOptions(), url=None, browser=None)

    assert called['paths'] == (tmp_path / 'proj-disk-full',)
    assert called['recommend'] is False

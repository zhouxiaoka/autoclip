"""Regression tests for Sentry DW/DX/DY (unreadable source) & DT (Windows .tmp write retry/ENOSPC)."""
from __future__ import annotations

import errno
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core.failure_codes import UserFacingError
from backend.services.studio import intelligence, preview, render, store
from backend.services.studio.render_parts import encoder


# ---------------------------------------------------------------------------
# 1. DW: sampling_and_analysis._sampling_bounds -> source_unreadable
# ---------------------------------------------------------------------------

def test_dw_sampling_bounds_missing_or_empty_file_raises_source_unreadable(tmp_path):
    missing = tmp_path / 'gone.mp4'
    with pytest.raises(UserFacingError) as exc_missing:
        intelligence._sampling_bounds(missing)
    assert exc_missing.value.code == 'source_unreadable'

    empty = tmp_path / 'empty.mp4'
    empty.write_bytes(b'')
    with pytest.raises(UserFacingError) as exc_empty:
        intelligence._sampling_bounds(empty)
    assert exc_empty.value.code == 'source_unreadable'


def test_dw_sampling_bounds_no_video_stream_or_corrupt_stderr_raises_source_unreadable(tmp_path, monkeypatch):
    video = tmp_path / 'audio_only.mp4'
    video.write_bytes(b'not-empty-payload')

    # Case A: ffprobe returns empty streams (no video track)
    monkeypatch.setattr(
        intelligence.subprocess,
        'run',
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout=b'{"streams": []}', stderr=b''),
    )
    with pytest.raises(UserFacingError) as exc_no_stream:
        intelligence._sampling_bounds(video)
    assert exc_no_stream.value.code == 'source_unreadable'

    # Case B: ffprobe fails with typical corrupt-source stderr
    def raise_corrupt(*a, **kw):
        raise subprocess.CalledProcessError(1, a[0], stderr=b'moov atom not found\nInvalid data found when processing input')

    monkeypatch.setattr(intelligence.subprocess, 'run', raise_corrupt)
    with pytest.raises(UserFacingError) as exc_corrupt:
        intelligence._sampling_bounds(video)
    assert exc_corrupt.value.code == 'source_unreadable'


# ---------------------------------------------------------------------------
# 2. DX: render_parts/encoder._render_tier2_deterministic_fallback
# ---------------------------------------------------------------------------

def _minimal_draft():
    return SimpleNamespace(scenes=[SimpleNamespace(start=0.0, end=3.0)])


def test_dx_tier2_fallback_missing_or_corrupt_source_raises_source_unreadable(tmp_path, monkeypatch):
    folder = tmp_path / 'work'
    folder.mkdir()
    partial = folder / 'partial.mp4'
    bad_video = tmp_path / 'corrupt.mp4'
    bad_video.write_bytes(b'corrupt-bytes')

    def fail_corrupt(cmd, **kw):
        return subprocess.CompletedProcess(
            cmd,
            1,
            stdout='',
            stderr='[mov,mp4] moov atom not found\nInvalid data found when processing input',
        )

    monkeypatch.setattr(render.project_cancellation, 'checkpoint', lambda *_a, **_kw: None)
    monkeypatch.setattr(render.project_cancellation, 'run', fail_corrupt)
    monkeypatch.setattr(render.audio, 'scene_duration', lambda _s: 3.0)

    with pytest.raises(UserFacingError) as exc:
        encoder._render_tier2_deterministic_fallback(
            project_id='p-dx',
            video=bad_video,
            draft=_minimal_draft(),
            folder=folder,
            partial=partial,
            w=720,
            h=1280,
            target_fps=30.0,
            keep_audio=False,
            warnings=[],
            reason='scene_encode_failed',
            cause=RuntimeError('Tier 1 failed: raw ffmpeg error'),
        )
    assert exc.value.code == 'source_unreadable'


def test_dx_tier2_fallback_enospc_raises_disk_user_facing_error(tmp_path, monkeypatch):
    folder = tmp_path / 'work'
    folder.mkdir()
    partial = folder / 'partial.mp4'
    video = tmp_path / 'ok.mp4'
    video.write_bytes(b'valid-bytes')

    def fail_enospc(cmd, **kw):
        return subprocess.CompletedProcess(
            cmd,
            1,
            stdout='',
            stderr='av_interleaved_write_frame(): No space left on device',
        )

    monkeypatch.setattr(render.project_cancellation, 'checkpoint', lambda *_a, **_kw: None)
    monkeypatch.setattr(render.project_cancellation, 'run', fail_enospc)
    monkeypatch.setattr(render.audio, 'scene_duration', lambda _s: 3.0)

    with pytest.raises(UserFacingError) as exc:
        encoder._render_tier2_deterministic_fallback(
            project_id='p-dx-disk',
            video=video,
            draft=_minimal_draft(),
            folder=folder,
            partial=partial,
            w=720,
            h=1280,
            target_fps=30.0,
            keep_audio=False,
            warnings=[],
            reason='scene_encode_failed',
            cause=RuntimeError('Tier 1 failed'),
        )
    assert exc.value.code == 'disk'


# ---------------------------------------------------------------------------
# 3. DY: preview._convert -> source_unreadable / disk
# ---------------------------------------------------------------------------

def test_dy_preview_convert_corrupt_source_classifies_source_unreadable(tmp_path, monkeypatch):
    source = tmp_path / 'broken.mp4'
    source.write_bytes(b'broken-bytes')
    output = tmp_path / 'out' / 'preview.mp4'
    token = 'tok-dy-corrupt'
    captured: list[Exception] = []

    monkeypatch.setattr(preview, '_can_remux', lambda *_a, **_kw: False)
    monkeypatch.setattr(preview.project_cancellation, 'checkpoint', lambda *_a, **_kw: None)
    monkeypatch.setattr(preview, 'capture_studio_exception', lambda err, _stage: captured.append(err))

    def fail_ffmpeg(cmd, **kw):
        raise subprocess.CalledProcessError(
            1,
            cmd,
            stderr=b'Invalid data found when processing input',
        )

    monkeypatch.setattr(preview.project_cancellation, 'run', fail_ffmpeg)
    preview._convert('p-dy', source, output, token, automatic=False)

    assert len(captured) == 1
    assert isinstance(captured[0], UserFacingError)
    assert captured[0].code == 'source_unreadable'
    assert preview._states[token]['status'] == 'failed'


def test_dy_preview_convert_enospc_classifies_disk(tmp_path, monkeypatch):
    source = tmp_path / 'ok.mp4'
    source.write_bytes(b'video-bytes')
    output = tmp_path / 'out' / 'preview.mp4'
    token = 'tok-dy-disk'
    captured: list[Exception] = []

    monkeypatch.setattr(preview, '_can_remux', lambda *_a, **_kw: False)
    monkeypatch.setattr(preview.project_cancellation, 'checkpoint', lambda *_a, **_kw: None)
    monkeypatch.setattr(preview, 'capture_studio_exception', lambda err, _stage: captured.append(err))

    def fail_disk(cmd, **kw):
        raise subprocess.CalledProcessError(
            1,
            cmd,
            stderr=b'No space left on device',
        )

    monkeypatch.setattr(preview.project_cancellation, 'run', fail_disk)
    preview._convert('p-dy-disk', source, output, token, automatic=False)

    assert len(captured) == 1
    assert isinstance(captured[0], UserFacingError)
    assert captured[0].code == 'disk'
    assert preview._states[token]['status'] == 'failed'


# ---------------------------------------------------------------------------
# 4. DT: store_parts/persistence.write Windows lock retry & ENOSPC -> disk
# ---------------------------------------------------------------------------

def test_dt_persistence_write_retries_windows_lock_and_succeeds(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(store, 'sleep', lambda _d: None)
    (tmp_path / 'projects' / 'proj-dt-lock').mkdir(parents=True)

    orig_write_text = Path.write_text
    attempts = {'count': 0}

    def flaky_write_text(self, *args, **kwargs):
        if self.name.startswith('studio.') and self.name.endswith('.tmp'):
            attempts['count'] += 1
            if attempts['count'] <= 2:
                err = PermissionError(13, 'Sharing violation')
                err.winerror = 32
                raise err
        return orig_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', flaky_write_text)

    store.write('proj-dt-lock', {'status': 'ready', 'version': 1})
    assert attempts['count'] == 3
    saved = json.loads((tmp_path / 'projects' / 'proj-dt-lock' / 'metadata' / 'studio.json').read_text(encoding='utf-8'))
    assert saved['status'] == 'ready'


def test_dt_persistence_write_enospc_and_winerror_112_raise_disk_error(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    (tmp_path / 'projects' / 'proj-dt-enospc').mkdir(parents=True)
    (tmp_path / 'projects' / 'proj-dt-win112').mkdir(parents=True)
    orig_write_text = Path.write_text

    # Case A: POSIX ENOSPC
    def fail_enospc(self, *args, **kwargs):
        if self.name.endswith('.tmp'):
            raise OSError(errno.ENOSPC, 'No space left on device')
        return orig_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', fail_enospc)
    with pytest.raises(UserFacingError) as exc_posix:
        store.write('proj-dt-enospc', {'status': 'ready'})
    assert exc_posix.value.code == 'disk'

    # Case B: Windows ERROR_DISK_FULL (winerror=112)
    def fail_win112(self, *args, **kwargs):
        if self.name.endswith('.tmp'):
            err = OSError(28, 'There is not enough space on the disk')
            err.winerror = 112
            raise err
        return orig_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', fail_win112)
    with pytest.raises(UserFacingError) as exc_win:
        store.write('proj-dt-win112', {'status': 'ready'})
    assert exc_win.value.code == 'disk'

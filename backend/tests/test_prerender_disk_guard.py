"""Red-first regressions for Wave 1 (1-8) pre-render disk space guard & ENOSPC classification."""
from __future__ import annotations

import errno
import shutil
from types import SimpleNamespace

import pytest

from backend.core.failure_codes import user_visible_error
from backend.core.sentry_setup import studio_error_code
from backend.services.studio import render


def test_prerender_disk_guard_raises_enospc_when_output_drive_is_low(tmp_path, monkeypatch):
    monkeypatch.setattr(render, 'directory', lambda _pid: tmp_path / 'renders')
    monkeypatch.setattr(
        shutil,
        'disk_usage',
        lambda _p: SimpleNamespace(total=10 * 1024**3, used=9_900_000_000, free=64 * 1024 * 1024),
    )

    with pytest.raises(OSError) as caught:
        render._check_render_disk_space('proj-low-disk', 60.0)

    assert caught.value.errno == errno.ENOSPC
    assert studio_error_code(caught.value) == 'disk'
    assert '磁盘' in user_visible_error(caught.value) or '空间' in user_visible_error(caught.value)


def test_prerender_disk_guard_allows_sufficient_space_and_fails_open_on_stat_error(tmp_path, monkeypatch):
    monkeypatch.setattr(render, 'directory', lambda _pid: tmp_path / 'renders')
    monkeypatch.setattr(
        shutil,
        'disk_usage',
        lambda _p: SimpleNamespace(total=100 * 1024**3, used=10 * 1024**3, free=2 * 1024**3),
    )
    render._check_render_disk_space('proj-ok', 120.0)

    def broken_stat(_p):
        raise OSError(errno.EIO, 'statvfs unavailable')

    monkeypatch.setattr(shutil, 'disk_usage', broken_stat)
    render._check_render_disk_space('proj-fail-open', 120.0)


@pytest.mark.parametrize('stderr', [
    'av_interleaved_write_frame(): No space left on device',
    'Error writing trailer: There is not enough space on the disk.',
    'muxer failed: ENOSPC while flushing',
])
def test_ffmpeg_disk_full_stderr_detected(stderr):
    assert render._stderr_indicates_disk_full(stderr) is True


def test_ffmpeg_normal_stderr_not_classified_as_disk_full():
    assert render._stderr_indicates_disk_full('Invalid data found when processing input') is False
    assert render._stderr_indicates_disk_full('') is False

"""Regression suite for v1.7.0 Axe 6: Desktop environment & media pre-clean self-healing."""
from __future__ import annotations

import errno
import json
import subprocess
from collections import namedtuple
from types import SimpleNamespace

import pytest

from backend.core import desktop_env_guard as deg


def test_keep_awake_reference_counting_and_exception_cleanup(monkeypatch):
    events: list[str] = []
    monkeypatch.setattr(deg, '_acquire_os_wake_lock', lambda: events.append('acquire'))
    monkeypatch.setattr(deg, '_release_os_wake_lock', lambda: events.append('release'))

    assert deg.active_wake_lock_count() == 0
    with deg.keep_awake():
        assert deg.active_wake_lock_count() == 1
        with deg.keep_awake():
            assert deg.active_wake_lock_count() == 2
        assert deg.active_wake_lock_count() == 1
        assert events == ['acquire']
    assert deg.active_wake_lock_count() == 0
    assert events == ['acquire', 'release']

    # Exception inside block still releases the wake lock cleanly.
    with pytest.raises(RuntimeError):
        with deg.keep_awake():
            raise RuntimeError('boom')
    assert deg.active_wake_lock_count() == 0
    assert events == ['acquire', 'release', 'acquire', 'release']


def test_keep_awake_macos_and_windows_hooks(monkeypatch):
    # macOS caffeinate spawn & terminate
    terminated = []

    class _FakeProc:
        def poll(self):
            return None

        def terminate(self):
            terminated.append('term')

        def wait(self, timeout=None):
            return 0

    spawned = []
    monkeypatch.setattr(deg.sys, 'platform', 'darwin')
    monkeypatch.setattr(deg.shutil, 'which', lambda name: '/usr/bin/caffeinate' if name == 'caffeinate' else None)
    monkeypatch.setattr(deg.subprocess, 'Popen', lambda cmd, **kw: spawned.append(cmd) or _FakeProc())
    with deg.keep_awake():
        assert spawned and spawned[0][:3] == ['/usr/bin/caffeinate', '-i', '-w']
    assert terminated == ['term']

    # Windows SetThreadExecutionState acquire & release
    win_flags = []
    fake_kernel32 = SimpleNamespace(SetThreadExecutionState=lambda flag: win_flags.append(flag))
    monkeypatch.setattr(deg.sys, 'platform', 'win32')
    monkeypatch.setattr(deg.ctypes, 'windll', SimpleNamespace(kernel32=fake_kernel32), raising=False)
    with deg.keep_awake():
        assert win_flags == [deg.ES_CONTINUOUS | deg.ES_SYSTEM_REQUIRED]
    assert win_flags == [deg.ES_CONTINUOUS | deg.ES_SYSTEM_REQUIRED, deg.ES_CONTINUOUS]


def test_short_ascii_workdir_and_stage_safe_media_input_handles_non_ascii_and_long_paths(monkeypatch, tmp_path):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))

    assert deg.needs_short_ascii_path('/Users/中文目录/我的视频.mp4') is True
    assert deg.needs_short_ascii_path('/a/' + 'x' * 190 + '.mp4') is True
    assert deg.needs_short_ascii_path('/tmp/plain.mp4') is False

    cn_dir = tmp_path / '中文测试路径_视频素材'
    cn_dir.mkdir()
    src = cn_dir / '演示视频.mp4'
    src.write_bytes(b'fake-video-bytes')

    with deg.short_ascii_workdir(prefix='qa') as workdir:
        assert workdir.is_dir()
        staged = deg.stage_safe_media_input(src, workdir)
        assert staged != src
        assert staged.is_file()
        assert staged.read_bytes() == b'fake-video-bytes'
        assert all(ord(c) < 128 for c in staged.name)
        saved_dir = workdir
    assert not saved_dir.exists()


def test_heavy_job_disk_space_precheck_blocks_under_2gb(monkeypatch, tmp_path):
    Usage = namedtuple('Usage', ['total', 'used', 'free'])
    monkeypatch.setattr(deg.shutil, 'disk_usage', lambda _p: Usage(10**11, 10**11 - 500 * 1024 * 1024, 500 * 1024 * 1024))
    with pytest.raises(OSError) as caught:
        deg.check_heavy_job_disk_space((tmp_path,))
    assert caught.value.errno == errno.ENOSPC
    assert '2 GB' in str(caught.value)

    # Passes cleanly when >= 2 GiB free
    monkeypatch.setattr(deg.shutil, 'disk_usage', lambda _p: Usage(10**11, 10**10, 5 * 1024**3))
    deg.check_heavy_job_disk_space((tmp_path,))


def test_ffmpeg_asr_extract_args_includes_fault_tolerant_preclean_flags():
    cmd = deg.ffmpeg_asr_extract_args('/tmp/in.mp4', '/tmp/out.wav', ffmpeg_bin='ffmpeg', max_file_bytes=123456)
    assert '-err_detect' in cmd and 'ignore_err' in cmd
    assert '-fflags' in cmd and '+genpts+discardcorrupt' in cmd
    assert '-ar' in cmd and '16000' in cmd
    assert '-ac' in cmd and '1' in cmd
    assert '-c:a' in cmd and 'pcm_s16le' in cmd
    assert '-fs' in cmd and '123456' in cmd


def test_probe_media_anomalies_detects_vfr_and_10bit_hevc(monkeypatch):
    fake_out = json.dumps({
        'streams': [{
            'r_frame_rate': '60/1',
            'avg_frame_rate': '29.4/1',
            'pix_fmt': 'yuv420p10le',
            'time_base': '1/90000',
        }],
    })
    monkeypatch.setattr(
        deg.subprocess,
        'run',
        lambda *a, **k: subprocess.CompletedProcess(a[0], 0, stdout=fake_out, stderr=''),
    )
    anomalies = deg.probe_media_anomalies('/tmp/iphone_hdr.mov')
    assert anomalies.is_vfr is True
    assert anomalies.is_10bit is True
    assert anomalies.needs_normalization is True

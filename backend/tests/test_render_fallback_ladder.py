"""Regression tests for the 2-Tier Deterministic Render Fallback Ladder (encoder.py)."""
from __future__ import annotations

import errno
import json
import logging
import subprocess
from pathlib import Path

import pytest

from backend.core import project_cancellation
from backend.services.studio import render as studio_render
from backend.services.studio.models import Draft, Scene
from backend.services.studio.render_parts import encoder
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path


def _make_test_video(path: Path, duration: float = 3.0) -> Path:
    cmd = [
        get_ffmpeg_path(), '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', f'testsrc2=size=640x360:rate=30:duration={duration}',
        '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={duration}',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '128k',
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=30)
    return path


def _ffprobe_streams(path: Path) -> dict:
    proc = subprocess.run(
        [get_ffprobe_path(), '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)],
        check=True,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=20,
    )
    return json.loads(proc.stdout)


def _setup_project(tmp_path: Path, monkeypatch) -> tuple[str, Path, Draft]:
    pid = 'proj-ladder'
    proj_dir = tmp_path / pid
    (proj_dir / 'output' / 'studio').mkdir(parents=True)
    video = _make_test_video(proj_dir / 'source.mp4', duration=3.0)
    monkeypatch.setattr(studio_render, 'directory', lambda _p: proj_dir)
    monkeypatch.setattr(studio_render, '_check_render_disk_space', lambda *_a, **_kw: None)
    draft = Draft(
        id='d-ladder',
        title='Ladder Test',
        scenes=[Scene(id='s1', label='S1', start=0.0, end=2.0)],
        aspect='landscape',
        layout='fit',
        subtitles=False,
    )
    return pid, video, draft


def test_tier1_success_never_invokes_tier2(tmp_path, monkeypatch):
    """Happy path: Tier 1 succeeds with zero Tier 2 fallback invocations."""
    pid, video, draft = _setup_project(tmp_path, monkeypatch)
    tier2_called = []
    monkeypatch.setattr(
        encoder,
        '_render_tier2_deterministic_fallback',
        lambda **_kw: tier2_called.append(True),
    )

    result = encoder._encode_draft(
        pid, video, draft, 'job-t1', lambda _p: None,
        {'width': 640, 'height': 360, 'fps': 30.0},
        640, 360, [], True, [], '', None,
        brand_outro=False, html_template=None, html_fallback=None,
        features=None, safe_area='none', requested_template=None,
    )
    assert not tier2_called
    out_mp4 = tmp_path / pid / 'output' / 'studio' / 'job-t1.mp4'
    assert out_mp4.is_file() and out_mp4.stat().st_size > 0
    assert result['duration'] > 1.5


def test_tier1_concat_called_process_error_recovers_via_tier2_with_valid_mp4(tmp_path, monkeypatch, caplog):
    """PYTHON-FASTAPI-74: Tier 1 concat CalledProcessError triggers Tier 2 and produces a real ffprobe-valid MP4."""
    pid, video, draft = _setup_project(tmp_path, monkeypatch)
    real_run = project_cancellation.run

    def _fail_tier1_concat(cmd, *args, **kwargs):
        if kwargs.get('check') and isinstance(cmd, list) and '-f' in cmd and 'concat' in cmd and any('parts.txt' in str(c) and 'tier2_parts.txt' not in str(c) for c in cmd):
            raise subprocess.CalledProcessError(1, cmd, stderr='Non-monotonous DTS in output stream')
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(project_cancellation, 'run', _fail_tier1_concat)

    with caplog.at_level(logging.WARNING):
        warnings: list[str] = []
        result = encoder._encode_draft(
            pid, video, draft, 'job-t2', lambda _p: None,
            {'width': 640, 'height': 360, 'fps': 30.0},
            640, 360, warnings, True, [], '', None,
            brand_outro=False, html_template=None, html_fallback=None,
            features=None, safe_area='none', requested_template=None,
        )

    out_mp4 = tmp_path / pid / 'output' / 'studio' / 'job-t2.mp4'
    assert out_mp4.is_file() and out_mp4.stat().st_size > 0
    probe = _ffprobe_streams(out_mp4)
    v_streams = [s for s in probe.get('streams', []) if s.get('codec_type') == 'video']
    assert v_streams and v_streams[0]['codec_name'] == 'h264'
    assert v_streams[0]['pix_fmt'] == 'yuv420p'
    assert float(probe['format']['duration']) >= 1.5
    assert any('Render fallback ladder tier=2 succeeded' in rec.message for rec in caplog.records)
    assert '复杂渲染失败，已自动降级为兼容模式成片' in result['warnings']


def test_strict_captions_prevent_clean_reencode_after_concat_failure(tmp_path, monkeypatch):
    pid, video, draft = _setup_project(tmp_path, monkeypatch)
    draft = draft.model_copy(update={'subtitles': True})
    real_run = project_cancellation.run

    def fail_concat(cmd, *args, **kwargs):
        if kwargs.get('check') and 'concat' in cmd:
            raise subprocess.CalledProcessError(1, cmd, stderr='concat failed')
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(project_cancellation, 'run', fail_concat)
    monkeypatch.setattr(encoder, '_render_tier2_deterministic_fallback',
                        lambda **kw: pytest.fail('strict captions would be dropped'))
    from backend.core.failure_codes import UserFacingError
    with pytest.raises(UserFacingError, match='join scenes with required captions'):
        encoder._encode_draft(
            pid, video, draft, 'strict', lambda _p: None,
            {'width': 640, 'height': 360, 'fps': 30.0},
            640, 360, [], True, [], '', None,
            brand_outro=False, html_template=None, html_fallback=None,
            features={'qa_gate_blocking': 'block'}, safe_area='none', requested_template=None,
        )


def test_disk_full_and_cancellation_never_enter_tier2(tmp_path, monkeypatch):
    """Disk full (ENOSPC) and user cancellation (JobStopped) must propagate directly without Tier 2."""
    pid, video, draft = _setup_project(tmp_path, monkeypatch)
    tier2_called = []
    monkeypatch.setattr(
        encoder,
        '_render_tier2_deterministic_fallback',
        lambda **_kw: tier2_called.append(True),
    )

    # Case A: ENOSPC from concat stderr
    real_run = project_cancellation.run

    def _enospc_concat(cmd, *args, **kwargs):
        if kwargs.get('check') and isinstance(cmd, list) and '-f' in cmd and 'concat' in cmd:
            raise subprocess.CalledProcessError(1, cmd, stderr='av_interleaved_write_frame(): No space left on device')
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(project_cancellation, 'run', _enospc_concat)
    with pytest.raises(OSError) as exc_info:
        encoder._encode_draft(
            pid, video, draft, 'job-enospc', lambda _p: None,
            {'width': 640, 'height': 360, 'fps': 30.0},
            640, 360, [], True, [], '', None,
            brand_outro=False, html_template=None, html_fallback=None,
            features=None, safe_area='none', requested_template=None,
        )
    assert exc_info.value.errno == errno.ENOSPC
    assert not tier2_called

    # Case B: User cancellation (JobStopped)
    def _cancelled_run(cmd, *args, **kwargs):
        raise project_cancellation.JobStopped(pid)

    monkeypatch.setattr(project_cancellation, 'run', _cancelled_run)
    with pytest.raises(project_cancellation.JobStopped):
        encoder._encode_draft(
            pid, video, draft, 'job-cancel', lambda _p: None,
            {'width': 640, 'height': 360, 'fps': 30.0},
            640, 360, [], True, [], '', None,
            brand_outro=False, html_template=None, html_fallback=None,
            features=None, safe_area='none', requested_template=None,
        )
    assert not tier2_called

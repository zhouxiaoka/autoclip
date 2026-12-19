"""Regression tests for SR-99% PR 2:
1. encoder.py catching subprocess.TimeoutExpired -> Tier-2 deterministic fallback
2. < 2 GB pre-flight disk guard for Studio render & Style Clone download/extraction
3. timeline_empty 1x bounded relaxed-threshold retry before local_quick_cut fallback
"""
from __future__ import annotations

import errno
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core.failure_codes import UserFacingError
from backend.core.sentry_setup import studio_error_code
from backend.pipeline import step3_scoring
from backend.services.studio import jobs as studio_jobs
from backend.services.studio import render as studio_render
from backend.services.studio.jobs_parts import content_analysis
from backend.services.studio.models import Draft, Scene
from backend.services.studio.render_parts import encoder
from backend.services.studio.templates.cloner_parts import media_and_vision


def test_encoder_timeout_expired_activates_tier2_deterministic_fallback(tmp_path, monkeypatch):
    """Previously subprocess.TimeoutExpired bypassed Tier-2 fallback and surfaced as frame_extract_failed."""
    project_dir = tmp_path / 'proj-timeout'
    out_dir = project_dir / 'output' / 'studio'
    out_dir.mkdir(parents=True)
    video = project_dir / 'input.mp4'
    video.write_bytes(b'source-video')

    monkeypatch.setattr(studio_render, 'directory', lambda _pid: project_dir)
    monkeypatch.setattr(studio_render, '_check_render_disk_space', lambda *_a, **_kw: None)
    monkeypatch.setattr(studio_render, '_build_filter', lambda *_a, **_kw: ('[0:v]null[vout]', 'vout'))
    monkeypatch.setattr(studio_render, 'slice_srt', lambda *_a, **_kw: '')
    monkeypatch.setattr(studio_render, '_probe', lambda _p: {'duration': 10.0, 'width': 1080, 'height': 1920, 'fps': 30.0})
    monkeypatch.setattr(studio_render, '_decoded_video_seconds', lambda *_a, **_kw: 10.0)
    monkeypatch.setattr(studio_render, '_tolerance', lambda _fps: 0.5)
    monkeypatch.setattr(studio_render.project_cancellation, 'checkpoint', lambda *_a, **_kw: None)

    from backend.services import video_encoder
    monkeypatch.setattr(video_encoder, 'resolve_target_fps', lambda _fps: 30)
    monkeypatch.setattr(
        video_encoder,
        'run_with_fallback',
        lambda *_a, **_kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd=['ffmpeg'], timeout=180)),
    )

    tier2_calls: list[dict] = []

    def fake_tier2(*, partial: Path, warnings: list[str], reason: str, cause: Exception, **_kw):
        tier2_calls.append({'reason': reason, 'cause_type': type(cause).__name__})
        partial.write_bytes(b'valid-tier2-mp4')
        warnings.append('复杂渲染失败，已自动降级为兼容模式成片')

    monkeypatch.setattr(encoder, '_render_tier2_deterministic_fallback', fake_tier2)
    monkeypatch.setattr(
        'backend.services.output_branding.append_outro',
        lambda src, dst, **_kw: (dst.write_bytes(src.read_bytes()), False)[1],
    )

    draft = Draft(
        id='d-timeout',
        title='Long Windows Render',
        aspect='portrait',
        layout='crop',
        subtitles=False,
        scenes=[Scene(id='s1', start=0.0, end=10.0)],
    )
    res = encoder._encode_draft(
        'proj-timeout', video, draft, 'job-t1', lambda _p: None,
        {'duration': 10.0, 'width': 1920, 'height': 1080, 'fps': 30.0},
        1080, 1920, [], False, [], '', None,
        brand_outro=False, html_template=None, html_fallback=None,
        features={}, safe_area='xiaohongshu', requested_template=None,
    )
    assert len(tier2_calls) == 1
    assert tier2_calls[0] == {'reason': 'scene_encode_timeout', 'cause_type': 'TimeoutExpired'}
    assert (out_dir / 'job-t1.mp4').read_bytes() == b'valid-tier2-mp4'
    assert res['duration'] == 10.0


def test_two_gb_disk_guard_blocks_low_space_for_render_and_style_clone(tmp_path, monkeypatch):
    assert studio_render._MIN_RENDER_DISK_BYTES == 2 * 1024 * 1024 * 1024
    assert media_and_vision.MIN_CLONE_DISK_BYTES == 2 * 1024 * 1024 * 1024

    low_free = int(1.5 * 1024 * 1024 * 1024)
    ok_free = 2 * 1024 * 1024 * 1024

    # 1. Studio render pre-flight guard rejects 1.5 GB (< 2 GB) with ENOSPC / disk code
    monkeypatch.setattr(studio_render, 'directory', lambda _pid: tmp_path / 'renders')
    monkeypatch.setattr(
        shutil, 'disk_usage',
        lambda _p: SimpleNamespace(total=100 * 1024**3, used=98 * 1024**3, free=low_free),
    )
    with pytest.raises(OSError) as render_err:
        studio_render._check_render_disk_space('proj-low', 60.0)
    assert render_err.value.errno == errno.ENOSPC
    assert studio_error_code(render_err.value) == 'disk'

    # 2. Style Clone download & frame extraction reject 1.5 GB (< 2 GB) BEFORE spawning yt-dlp/ffmpeg
    clone_dir = tmp_path / 'clone'
    with pytest.raises(UserFacingError) as dl_err:
        media_and_vision.download_reference_url('https://example.com/v.mp4', clone_dir)
    assert dl_err.value.code == 'disk'

    with pytest.raises(UserFacingError) as frame_err:
        media_and_vision.extract_reference_frames(tmp_path / 'in.mp4', clone_dir)
    assert frame_err.value.code == 'disk'

    # 3. Exact 2.0 GB free passes both guards cleanly
    monkeypatch.setattr(
        shutil, 'disk_usage',
        lambda _p: SimpleNamespace(total=100 * 1024**3, used=98 * 1024**3, free=ok_free),
    )
    studio_render._check_render_disk_space('proj-ok', 60.0)
    media_and_vision.check_clone_disk_space(clone_dir)


def test_timeline_empty_performs_single_bounded_relaxed_retry_then_allows_lqc_fallback(tmp_path, monkeypatch):
    video = tmp_path / 'input.mp4'
    video.write_bytes(b'fake')

    # Case 1: First call raises timeline_empty, relaxed 1x retry observes lowered min_score & succeeds
    observed_calls: list[dict] = []

    def flaky_run_content(project_id, vid, *args):
        observed_calls.append({
            'args': args,
            'min_score': step3_scoring.resolve_min_score_threshold(),
        })
        if len(observed_calls) == 1:
            raise UserFacingError('empty', code='timeline_empty')
        return [{'id': 'c1', 'start_time': '00:00:00,000', 'end_time': '00:00:20,000', 'generated_title': 'Recovered'}]

    monkeypatch.setattr(studio_jobs, 'run_content', flaky_run_content)
    clips = content_analysis.run_content_with_timeline_retry('proj-1', video, 180, 'youtube_long')
    assert len(clips) == 1
    assert len(observed_calls) == 2
    assert observed_calls[0]['args'] == (180, 'youtube_long')
    assert observed_calls[0]['min_score'] >= 0.7
    assert observed_calls[1]['args'] == ()
    assert observed_calls[1]['min_score'] == pytest.approx(content_analysis.RELAXED_TIMELINE_MIN_SCORE)
    # Threshold restored after context exit
    assert step3_scoring.resolve_min_score_threshold() >= 0.7

    # Case 2: Both attempts raise timeline_empty -> strictly bounded to 2 total calls (never infinite loops)
    always_empty_calls = 0

    def always_empty(*_a, **_kw):
        nonlocal always_empty_calls
        always_empty_calls += 1
        raise UserFacingError('still empty', code='timeline_empty')

    monkeypatch.setattr(studio_jobs, 'run_content', always_empty)
    with pytest.raises(UserFacingError) as exc_info:
        content_analysis.run_content_with_timeline_retry('proj-2', video)
    assert exc_info.value.code == 'timeline_empty'
    assert always_empty_calls == 2

    # Case 3: Non-timeline_empty error (e.g. llm_auth_invalid) is NOT retried
    auth_calls = 0

    def auth_fail(*_a, **_kw):
        nonlocal auth_calls
        auth_calls += 1
        raise UserFacingError('bad key', code='llm_auth_invalid')

    monkeypatch.setattr(studio_jobs, 'run_content', auth_fail)
    with pytest.raises(UserFacingError) as auth_err:
        content_analysis.run_content_with_timeline_retry('proj-3', video)
    assert auth_err.value.code == 'llm_auth_invalid'
    assert auth_calls == 1

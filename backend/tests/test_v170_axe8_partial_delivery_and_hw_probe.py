"""v1.7.0 Axe 8 tests: per-clip independent delivery (plain safe retry & partial success)
and persistent 0.5s hardware encoder probe cache.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from backend.services import video_encoder as ve
from backend.services.studio import jobs, store
from backend.services.studio.models import Draft, Packaging, Scene
from backend.utils.video_processor import VideoProcessor


def test_hardware_encoder_probe_cache_hit_invalidation_and_broken_persistence(tmp_path, monkeypatch):
    cache_path = tmp_path / 'encoder_probe_cache.json'
    fake_ffmpeg = tmp_path / 'ffmpeg'
    fake_ffmpeg.write_bytes(b'ffmpeg-v1')

    monkeypatch.delenv('AUTOCLIP_VIDEO_ENCODER', raising=False)
    monkeypatch.setattr(ve, '_chosen', None)
    monkeypatch.setattr(ve, '_broken', set())
    monkeypatch.setattr(ve, '_candidates', lambda: ['h264_nvenc', 'h264_qsv'])
    monkeypatch.setattr('backend.utils.ffmpeg_utils.get_ffmpeg_path', lambda: str(fake_ffmpeg))

    probed_calls: list[str] = []

    def fake_works(_ffmpeg: str, name: str) -> bool:
        probed_calls.append(name)
        return name == 'h264_nvenc'

    monkeypatch.setattr(ve, '_works', fake_works)

    # 1. Cold probe runs hardware test and persists cache
    r1 = ve.probe_and_cache_encoder(cache_path=cache_path)
    assert r1['encoder'] == 'h264_nvenc'
    assert r1['cached'] is False
    assert probed_calls == ['h264_nvenc']
    assert cache_path.is_file()

    # 2. Simulated restart: in-memory state cleared, cache hits with zero subprocess probes
    monkeypatch.setattr(ve, '_chosen', None)
    monkeypatch.setattr(ve, '_broken', set())
    probed_calls.clear()
    r2 = ve.probe_and_cache_encoder(cache_path=cache_path)
    assert r2['encoder'] == 'h264_nvenc'
    assert r2['cached'] is True
    assert probed_calls == []

    # 3. Runtime mark_broken persists libx264 fallback so next restart skips broken NVENC
    ve.mark_broken('h264_nvenc', cache_path=cache_path)
    assert ve._chosen == 'libx264'
    saved = json.loads(cache_path.read_text(encoding='utf-8'))
    assert saved['encoder'] == 'libx264'
    assert 'h264_nvenc' in saved['broken']

    monkeypatch.setattr(ve, '_chosen', None)
    monkeypatch.setattr(ve, '_broken', set())
    r3 = ve.probe_and_cache_encoder(cache_path=cache_path)
    assert r3['encoder'] == 'libx264'
    assert r3['cached'] is True
    assert probed_calls == []

    # 4. Changing ffmpeg binary invalidates fingerprint and triggers fresh probe
    fake_ffmpeg.write_bytes(b'ffmpeg-v2-upgraded-binary')
    monkeypatch.setattr(ve, '_chosen', None)
    monkeypatch.setattr(ve, '_broken', set())
    r4 = ve.probe_and_cache_encoder(cache_path=cache_path)
    assert r4['cached'] is False
    assert r4['encoder'] == 'h264_nvenc'
    assert probed_calls == ['h264_nvenc']


def test_render_degrades_complex_clip_to_plain_safe_cut_instead_of_failing(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'get_projects_directory', lambda: tmp_path / 'projects')
    pid = 'proj_plain_retry'
    (tmp_path / 'projects' / pid / 'metadata').mkdir(parents=True)
    store.change(
        pid,
        lambda data: data.update(
            jobs=[{'job_id': 'j1', 'status': 'queued', 'percent': 0, 'draft_id': 'd1', 'title': 'Clip 1', 'instance': store.INSTANCE}],
            output_variants=[{'id': 'v1', 'draft_id': 'd1', 'render_job_id': 'j1', 'status': 'running'}],
            generation={'status': 'rendering', 'auto_start': True, 'instance': store.INSTANCE},
        ),
    )

    monkeypatch.setattr(jobs, 'source', lambda _pid: tmp_path / 'src.mp4')
    monkeypatch.setattr(jobs, '_design_covers', lambda *_a, **_k: None)
    monkeypatch.setattr(jobs, 'capture_studio_exception', lambda *_a, **_k: None)
    monkeypatch.setattr(jobs, 'sync_project_completion', lambda *_a, **_k: False)

    seen_calls: list[tuple[Draft, dict]] = []

    def flaky_render_draft(project_id, video, draft, job_id, progress, **kwargs):
        seen_calls.append((draft, dict(kwargs)))
        if len(seen_calls) == 1:
            raise RuntimeError('HTML overlay chromium filtergraph failed')
        return {'filename': 'clip1.mp4', 'duration': 10.0, 'width': 1080, 'height': 1920, 'warnings': []}

    monkeypatch.setattr(jobs, 'render_draft', flaky_render_draft)

    complex_draft = Draft(
        id='d1',
        title='Styled Clip',
        scenes=[Scene(id='s1', start=0.0, end=10.0)],
        subtitles=True,
        title_style='impact',
        packaging=Packaging(template='interview_zh', audience_language='zh'),
    )
    jobs._render(pid, complex_draft, 'j1', brand_outro=True, html_template='editorial')

    assert len(seen_calls) == 2
    retry_draft, retry_kwargs = seen_calls[1]
    assert retry_draft.packaging is None
    assert retry_draft.subtitles is False
    assert retry_draft.title_style == 'plain'
    assert retry_kwargs == {'brand_outro': False}

    after = store.read(pid)
    job = after['jobs'][0]
    assert job['status'] == 'completed'
    assert job['result']['degraded_plain_render'] is True
    assert any('纯净成片' in w for w in job['result']['warnings'])
    assert after['output_variants'][0]['status'] == 'completed'
    assert after['generation']['status'] == 'completed'


def test_three_clip_batch_delivers_two_surviving_clips_when_clip_two_fails_permanently(tmp_path, monkeypatch):
    """When clip 2/3 fails even after plain retry, clips 1 and 3 still complete and settle as partial (2/3 delivered)."""
    monkeypatch.setattr(store, 'get_projects_directory', lambda: tmp_path / 'projects')
    pid = 'proj_partial_3clips'
    (tmp_path / 'projects' / pid / 'metadata').mkdir(parents=True)

    drafts = [
        Draft(id=f'd{i}', title=f'Clip {i}', scenes=[Scene(id=f's{i}', start=0.0, end=8.0)], subtitles=True)
        for i in (1, 2, 3)
    ]
    store.change(
        pid,
        lambda data: data.update(
            drafts=[d.model_dump() for d in drafts],
            jobs=[
                {'job_id': f'j{i}', 'status': 'queued', 'percent': 0, 'draft_id': f'd{i}', 'title': f'Clip {i}', 'instance': store.INSTANCE}
                for i in (1, 2, 3)
            ],
            output_variants=[
                {'id': f'v{i}', 'draft_id': f'd{i}', 'render_job_id': f'j{i}', 'status': 'running'}
                for i in (1, 2, 3)
            ],
            generation={'status': 'rendering', 'auto_start': True, 'instance': store.INSTANCE},
        ),
    )

    monkeypatch.setattr(jobs, 'source', lambda _pid: tmp_path / 'src.mp4')
    monkeypatch.setattr(jobs, '_design_covers', lambda *_a, **_k: None)
    monkeypatch.setattr(jobs, 'capture_studio_exception', lambda *_a, **_k: None)
    monkeypatch.setattr(jobs, 'sync_project_completion', lambda *_a, **_k: False)

    def render_with_clip2_dead(project_id, video, draft, job_id, progress, **kwargs):
        if draft.id == 'd2':
            raise RuntimeError('corrupt GOP in clip 2')
        return {'filename': f'{draft.id}.mp4', 'duration': 8.0, 'width': 1080, 'height': 1920, 'warnings': []}

    monkeypatch.setattr(jobs, 'render_draft', render_with_clip2_dead)

    for idx, draft in enumerate(drafts, start=1):
        jobs._render(pid, draft, f'j{idx}', brand_outro=False)

    after = store.read(pid)
    statuses = {v['id']: v['status'] for v in after['output_variants']}
    assert statuses == {'v1': 'completed', 'v2': 'failed', 'v3': 'completed'}
    assert after['generation']['status'] == 'partial'
    assert after['generation']['completed_variant_count'] == 2
    assert after['analysis']['status'] == 'completed'
    assert after['analysis']['outcome'] == 'partial'
    # Failed clip v2 remains retryable
    assert [v['id'] for v in jobs.resumable_failed_variants(after)] == ['v2']


def test_video_processor_extract_clip_retries_with_libx264_and_batch_keeps_surviving_clips(tmp_path, monkeypatch):
    clips_dir = tmp_path / 'clips'
    collections_dir = tmp_path / 'collections'
    vp = VideoProcessor(clips_dir=str(clips_dir), collections_dir=str(collections_dir))
    src = tmp_path / 'in.mp4'
    src.write_bytes(b'src')

    cmds: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        cmds.append(list(cmd))
        out = Path(cmd[-1])
        # Clip 1 fails first pass (primary) and succeeds on libx264容错 retry
        if out.name.startswith('1_'):
            if '-err_detect' in cmd:
                out.write_bytes(b'clip1-libx264')
                return subprocess.CompletedProcess(cmd, 0, '', '')
            return subprocess.CompletedProcess(cmd, 1, '', 'hw encode error')
        # Clip 2 fails both passes
        if out.name.startswith('2_'):
            return subprocess.CompletedProcess(cmd, 1, '', 'unrecoverable')
        # Clip 3 succeeds on first pass
        out.write_bytes(b'clip3-ok')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setattr('backend.utils.video_processor.get_ffmpeg_path', lambda: 'ffmpeg')

    delivered = vp.batch_extract_clips(
        src,
        [
            {'id': '1', 'title': 'one', 'start_time': 0.0, 'end_time': 5.0},
            {'id': '2', 'title': 'two', 'start_time': 5.0, 'end_time': 10.0},
            {'id': '3', 'title': 'three', 'start_time': 10.0, 'end_time': 15.0},
        ],
    )
    assert [p.name for p in delivered] == ['1_one.mp4', '3_three.mp4']
    assert any('-err_detect' in c and 'libx264' in c for c in cmds)

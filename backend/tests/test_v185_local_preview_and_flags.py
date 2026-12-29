"""Regression tests for v1.8.5 multi-locale local preview language routing and AutoMotion flag lockstep."""
from __future__ import annotations

import json
from pathlib import Path

from backend.services.studio import features


def test_automotion_beta_flag_lockstep_and_safe_off():
    root = Path(__file__).resolve().parents[2]
    fe_defaults = json.loads((root / 'frontend' / 'src' / 'analytics' / 'flags.defaults.json').read_text(encoding='utf-8'))
    assert features.DEFAULTS['studio_automotion_beta_v1'] is True
    assert fe_defaults['studio_automotion_beta_v1'] is True
    assert features.safe_off('studio_automotion_beta_v1') is False
    resolved = features.resolve_features({'studio_automotion_beta_v1': True, 'autoclip_safe_mode': True}, env='')
    assert resolved['studio_automotion_beta_v1'] is False


def test_local_preview_source_language_does_not_force_zh_for_international_platforms(monkeypatch, tmp_path):
    from backend.services.studio import local_preview

    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'\x00' * 2048)

    captured = {}

    monkeypatch.setattr(local_preview, 'check_heavy_job_disk_space', lambda *_a, **_kw: None)
    monkeypatch.setattr(local_preview, 'resolve_preview_template', lambda tid: (tid, tid, False))
    monkeypatch.setattr(local_preview, 'probe_video_info', lambda _p: (1920, 1080, 15.0))
    monkeypatch.setattr(local_preview, 'get_project_directory', lambda pid: tmp_path / pid)
    monkeypatch.setattr(local_preview, '_trim_video', lambda src, dst, _dur: dst.write_bytes(src.read_bytes()))
    monkeypatch.setattr(local_preview, '_try_local_asr_for_preview', lambda *_a, **_kw: (None, []))
    monkeypatch.setattr(local_preview.store, 'change', lambda _pid, fn: fn({'drafts': [], 'jobs': []}))
    monkeypatch.setattr(local_preview.jobs, 'export', lambda _pid, draft, **_kw: captured.update(draft=draft) or {'job_id': 'j1', 'status': 'queued'})

    class _FakeDB:
        def add(self, obj):
            captured['project'] = obj

        def commit(self):
            pass

    local_preview.start_local_preview(
        _FakeDB(),
        video_path=video,
        original_filename='bonjour_demo.mp4',
        template_id='editorial',
        platform='youtube_shorts',
        language='source',
    )

    assert captured['draft'].language == 'source'
    assert captured['draft'].packaging.audience_language == 'en'
    assert captured['project'].processing_config['creative']['language'] == 'source'

    # Domestic platform with source still defaults packaging to zh while keeping draft.language='source'
    captured.clear()
    local_preview.start_local_preview(
        _FakeDB(),
        video_path=video,
        original_filename='demo.mp4',
        template_id='editorial',
        platform='xiaohongshu',
        language='source',
    )
    assert captured['draft'].language == 'source'
    assert captured['draft'].packaging.audience_language == 'zh'

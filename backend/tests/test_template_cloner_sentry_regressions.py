"""Regression tests for 2026-12-05 Sentry Cloner cluster: PYTHON-FASTAPI-95/8M/8S/8R/8Q."""
from __future__ import annotations

import logging
import threading
from pathlib import Path

import pytest

from backend.core.failure_codes import UserFacingError
from backend.services.studio.templates import cloner, registry


def test_override_user_templates_root_is_thread_local_and_never_corrupts_concurrent_reads(tmp_path):
    """PYTHON-FASTAPI-95 / 8M: preview root override must not affect concurrent threads."""
    override_dir = tmp_path / 'preview_root'
    override_dir.mkdir()
    real_root = registry.user_templates_root()
    entered = threading.Event()
    release = threading.Event()
    other_thread_roots: list[Path] = []

    def worker():
        with registry.override_user_templates_root(override_dir):
            assert registry.user_templates_root() == override_dir
            entered.set()
            assert release.wait(timeout=2.0)
        assert registry.user_templates_root() == real_root

    t = threading.Thread(target=worker)
    t.start()
    try:
        assert entered.wait(timeout=2.0)
        # Main thread / concurrent API requests still see the real user_templates_root.
        other_thread_roots.append(registry.user_templates_root())
    finally:
        release.set()
        t.join(timeout=2.0)

    assert other_thread_roots == [real_root]
    assert registry.user_templates_root() == real_root


def test_infer_blueprint_salvages_valid_fields_when_llm_returns_malformed_schema():
    """PYTHON-FASTAPI-8S: invalid fields from Vision LLM must not raise ValidationError."""
    def bad_vision(_content):
        return {
            'name_zh': '赛博霓虹',
            'name_en': 'Cyber Neon',
            'accent_color': '#00FFAA',
            'caption_motion': 'totally_invented_motion',
            'vignette_strength': 99.0,
            'font_scale': 'XXL',
            'category': 'unknown_cat',
        }

    bp = cloner.infer_blueprint(frames=[], prompt_hint='neon look', vision_caller=bad_vision)
    assert bp.name_zh == '赛博霓虹'
    assert bp.accent_color == '#00FFAA'
    assert bp.caption_motion in ('karaoke_pill', 'spring_pop', 'blur_in', 'kinetic_slam', 'serif_focus')
    assert 0.0 <= bp.vignette_strength <= 0.75


def test_render_clone_preview_clamps_scene_within_short_source_duration(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-8R: preview scene end must stay strictly within probed video duration."""
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))

    tpl_dir = cloner.synthesize_template_dir('clamp_test', cloner.StyleBlueprint(), tmp_path / 'clamp_test')
    vid = tmp_path / 'short.mp4'
    vid.write_bytes(b'00')

    seen_drafts = []

    def fake_render(proj, vid_src, draft, name, cb, **kwargs):
        seen_drafts.append(draft)
        out = tmp_path / 'projects' / proj / 'output' / 'studio' / f'{name}.mp4'
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b'mp4')
        return {'template': kwargs.get('html_template')}

    monkeypatch.setattr(cloner, '_probe_duration', lambda _p: 1.42)
    monkeypatch.setattr('backend.services.studio.render.render_draft', fake_render)
    monkeypatch.setattr('backend.services.studio.store.directory', lambda proj: tmp_path / 'projects' / proj)
    monkeypatch.setattr(cloner, '_ffmpeg_bin', lambda: 'ffmpeg')
    monkeypatch.setattr(cloner.subprocess, 'run', lambda *a, **k: None)

    cloner.render_clone_preview(tpl_dir, 'clamp_test', lang='zh', source_video=vid)
    assert len(seen_drafts) == 1
    scene = seen_drafts[0].scenes[0]
    assert 0.0 <= scene.start < scene.end < 1.42
    cues = seen_drafts[0].packaging.cues
    assert cues[0].start < cues[0].end <= cues[1].start < cues[1].end <= scene.end


def test_download_reference_url_uses_recovery_and_logs_user_failure_at_warning(monkeypatch, tmp_path, caplog):
    """PYTHON-FASTAPI-8Q: reference download reuses download_with_recovery and logs user failures at WARNING."""
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))

    called = {}

    def fake_recovery(url, options):
        called['url'] = url
        called['options'] = options
        raise RuntimeError('HTTP Error 403: Forbidden')

    monkeypatch.setattr('backend.utils.download_recovery.download_with_recovery', fake_recovery)
    monkeypatch.setattr('backend.utils.ffmpeg_utils.get_ffmpeg_path', lambda: 'ffmpeg')
    monkeypatch.setattr('backend.utils.ffmpeg_utils.ytdlp_js_runtimes', lambda: {})

    with pytest.raises(UserFacingError):
        cloner.download_reference_url('https://example.com/private', tmp_path / 'ref')
    assert called['url'] == 'https://example.com/private'

    with caplog.at_level(logging.WARNING, logger=cloner.logger.name):
        job = cloner.start_clone_job(reference_url='https://example.com/private', render_preview=False, sync_run=True)
    assert job['status'] == 'failed'
    assert not any(rec.levelno >= logging.ERROR for rec in caplog.records)

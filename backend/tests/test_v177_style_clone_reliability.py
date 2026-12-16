"""Regression tests for v1.7.7 Style Clone Beta observability & fallback fixes."""
from __future__ import annotations

import subprocess
import sys
import types
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.core.failure_codes import UserFacingError
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.templates import cloner


def _minimal_blueprint_payload() -> dict:
    return {
        'name_zh': '赛博霓虹',
        'name_en': 'Cyber Neon',
        'desc_zh': '高对比霓虹字幕',
        'desc_en': 'High contrast neon captions',
        'accent_color': '#FFE548',
        'text_color': '#FFFFFF',
        'caption_motion': 'pop',
        'header_style': 'none',
        'font_style': 'bold',
        'font_scale': 'M',
        'depth_enabled': False,
        'grain_enabled': False,
        'category': 'street',
    }


def _make_fake_frames(tmp_path: Path, count: int = 6) -> list[Path]:
    from PIL import Image

    out: list[Path] = []
    for idx in range(count):
        p = tmp_path / f'frame_{idx + 1:02d}.jpg'
        Image.new('RGB', (64, 64), color=(20, 20, 20)).save(p, format='JPEG')
        out.append(p)
    return out


def _install_fake_sentry(monkeypatch):
    captured: list[tuple[Exception, dict[str, str]]] = []

    class _FakeScope:
        def __init__(self):
            self.tags: dict[str, str] = {}

        def set_tag(self, k: str, v: str):
            self.tags[k] = v

    active_scope: list[_FakeScope] = []

    @contextmanager
    def _new_scope():
        sc = _FakeScope()
        active_scope.append(sc)
        try:
            yield sc
        finally:
            active_scope.pop()

    def _capture_exception(exc: Exception):
        tags = dict(active_scope[-1].tags) if active_scope else {}
        captured.append((exc, tags))
        return 'fake-event-id'

    fake_mod = types.SimpleNamespace(new_scope=_new_scope, capture_exception=_capture_exception)
    monkeypatch.setitem(sys.modules, 'sentry_sdk', fake_mod)

    from backend.core import sentry_setup

    monkeypatch.setattr(sentry_setup, '_initialized', True)
    monkeypatch.setattr(sentry_setup, 'crash_reports_enabled', lambda: True)
    return captured


def test_clone_job_captures_unexpected_exception_to_sentry_and_exposes_codes(tmp_path, monkeypatch):
    monkeypatch.setattr(cloner, 'get_data_directory', lambda: tmp_path)
    captured = _install_fake_sentry(monkeypatch)

    def _boom(**_kwargs):
        raise RuntimeError('unexpected internal crash')

    monkeypatch.setattr(cloner, 'infer_blueprint', _boom)
    job = cloner.start_clone_job(prompt_hint='霓虹字幕', render_preview=False, sync_run=True)

    assert job['status'] == 'failed'
    assert job['step'] == 'analyze'
    assert job['source_kind'] == 'none'
    assert job['error_code'] == 'unexpected'
    assert job['clone_error_code'] == 'unexpected'
    assert len(captured) == 1
    exc, tags = captured[0]
    assert isinstance(exc, RuntimeError)
    assert tags['area'] == 'template_clone'
    assert tags['clone_step'] == 'analyze'
    assert tags['clone_source_kind'] == 'none'
    assert tags['clone_error_code'] == 'unexpected'


def test_clone_job_records_preview_missing_runtime_and_reports_to_sentry(tmp_path, monkeypatch):
    monkeypatch.setattr(cloner, 'get_data_directory', lambda: tmp_path)
    captured = _install_fake_sentry(monkeypatch)

    monkeypatch.setattr(cloner, 'render_clone_preview', lambda *_a, **_kw: (_ for _ in ()).throw(
        UserFacingError('缺少 Chromium', code='preview_missing_runtime')
    ))
    job = cloner.start_clone_job(
        prompt_hint='极简白字',
        vision_caller=lambda _c: _minimal_blueprint_payload(),
        render_preview=True,
        sync_run=True,
    )

    assert job['status'] == 'failed'
    assert job['step'] == 'render'
    assert job['error_code'] == 'missing_resource'
    assert job['clone_error_code'] == 'preview_missing_runtime'
    assert len(captured) == 1
    assert captured[0][1]['clone_error_code'] == 'preview_missing_runtime'


def test_clone_job_vision_unsupported_skips_sentry_spam(tmp_path, monkeypatch):
    monkeypatch.setattr(cloner, 'get_data_directory', lambda: tmp_path)
    captured = _install_fake_sentry(monkeypatch)

    monkeypatch.setattr(cloner, 'infer_blueprint', lambda **_kw: (_ for _ in ()).throw(
        UserFacingError('当前模型不支持视觉', code='vision_unsupported')
    ))
    job = cloner.start_clone_job(prompt_hint='测试', render_preview=False, sync_run=True)

    assert job['status'] == 'failed'
    assert job['error_code'] == 'validation'
    assert job['clone_error_code'] == 'vision_unsupported'
    assert captured == []


def test_prompt_only_infer_blueprint_uses_text_json_without_vision_call(monkeypatch):
    from backend.services.studio import intelligence as intel

    called = {'text': 0, 'vision': 0}

    def _fake_text_json(prompt, data):
        called['text'] += 1
        assert '霓虹街头风' in data
        return _minimal_blueprint_payload()

    def _forbid_vision(_content):
        called['vision'] += 1
        raise AssertionError('vision_call must not be invoked for prompt-only clone when text_json succeeds')

    monkeypatch.setattr(intel, 'text_json', _fake_text_json)
    monkeypatch.setattr(intel, 'vision_call', _forbid_vision)

    bp = cloner.infer_blueprint(frames=[], prompt_hint='霓虹街头风')
    assert called == {'text': 1, 'vision': 0}
    assert bp.name_en == 'Cyber Neon'


def test_infer_blueprint_raises_actionable_vision_unsupported_error(tmp_path):
    frames = _make_fake_frames(tmp_path, count=2)

    def _reject_vision(_content):
        raise VisionRequestError('vision_unsupported', 'Model does not support image input', http_status=400)

    with pytest.raises(UserFacingError) as exc_info:
        cloner.infer_blueprint(frames=frames, vision_caller=_reject_vision)

    assert exc_info.value.code == 'vision_unsupported'
    assert '不支持图片/视觉' in str(exc_info.value)


def test_infer_blueprint_retries_stills_only_when_timing_sheet_call_fails(tmp_path, monkeypatch):
    frames = _make_fake_frames(tmp_path, count=6)
    dummy_vid = tmp_path / 'ref.mp4'
    dummy_vid.write_bytes(b'fake-mp4')

    from backend.services.studio.templates.cloner_parts import reference_motion

    monkeypatch.setattr(reference_motion, 'timing_sheet', lambda _p: b'\xff\xd8\xff\xd9')
    monkeypatch.setattr(reference_motion, 'analyze', lambda *_a, **_kw: None)

    calls: list[int] = []

    def _flaky_vision(content):
        img_count = sum(1 for item in content if item.get('type') == 'image_url')
        calls.append(img_count)
        if len(calls) == 1:
            assert 'timing strip' in content[0]['text']
            raise RuntimeError('upstream payload too large')
        assert 'timing strip' not in content[0]['text']
        return _minimal_blueprint_payload()

    bp = cloner.infer_blueprint(frames=frames, reference_video=dummy_vid, vision_caller=_flaky_vision)
    assert len(calls) == 2
    assert bp.name_en == 'Cyber Neon'


def test_infer_blueprint_does_not_retry_on_hard_stop_auth_error(tmp_path, monkeypatch):
    frames = _make_fake_frames(tmp_path, count=6)
    dummy_vid = tmp_path / 'ref.mp4'
    dummy_vid.write_bytes(b'fake-mp4')

    from backend.services.studio.templates.cloner_parts import reference_motion

    monkeypatch.setattr(reference_motion, 'timing_sheet', lambda _p: b'\xff\xd8\xff\xd9')

    calls = 0

    def _auth_fail(_content):
        nonlocal calls
        calls += 1
        raise VisionRequestError('authentication', 'Invalid API key', http_status=401)

    with pytest.raises(UserFacingError) as exc_info:
        cloner.infer_blueprint(frames=frames, reference_video=dummy_vid, vision_caller=_auth_fail)

    assert calls == 1
    assert exc_info.value.code == 'authentication'


def test_render_clone_preview_downgrade_missing_runtime_raises_structured_code(tmp_path, monkeypatch):
    monkeypatch.setattr(cloner, 'get_data_directory', lambda: tmp_path)
    bp = cloner._safe_validate_blueprint(_minimal_blueprint_payload())
    tpl_dir = cloner.synthesize_template_dir('cyber_neon', bp, tmp_path / 'tpl' / 'cyber_neon')
    src = tmp_path / 'src.mp4'
    src.write_bytes(b'fake')
    monkeypatch.setattr(cloner, '_probe_duration', lambda _p: 5.0)

    with (
        patch(
            'backend.services.studio.render.render_draft',
            return_value={'template': 'classic', 'template_render': {'downgrade_reason': 'missing_runtime'}},
        ),
        pytest.raises(UserFacingError) as exc_info,
    ):
        cloner.render_clone_preview(tpl_dir, 'cyber_neon', lang='zh', source_video=src)

    assert exc_info.value.code == 'preview_missing_runtime'
    assert 'Chromium' in str(exc_info.value)


def test_render_clone_preview_survives_missing_optional_webm_and_webp_codecs(tmp_path, monkeypatch):
    monkeypatch.setattr(cloner, 'get_data_directory', lambda: tmp_path)
    bp = cloner._safe_validate_blueprint(_minimal_blueprint_payload())
    tpl_dir = cloner.synthesize_template_dir('cyber_neon', bp, tmp_path / 'tpl' / 'cyber_neon')
    src = tmp_path / 'src.mp4'
    src.write_bytes(b'fake')
    monkeypatch.setattr(cloner, '_probe_duration', lambda _p: 5.0)
    monkeypatch.setattr(cloner, '_ffmpeg_bin', lambda: 'ffmpeg')

    def _fake_render_draft(proj, *_a, **_kw):
        from backend.services.studio.store import directory

        out = directory(proj) / 'output' / 'studio' / 'cyber_neon_zh.mp4'
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b'rendered-mp4')
        return {'template': 'cyber_neon', 'template_render': {'downgrade_reason': 'none'}}

    def _fake_run(cmd, check=False, **_kw):
        if 'libvpx-vp9' in cmd or 'libwebp' in cmd:
            raise subprocess.CalledProcessError(1, cmd)
        Path(cmd[-1]).write_bytes(b'mp4-preview')
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(cloner.subprocess, 'run', _fake_run)
    with patch('backend.services.studio.render.render_draft', side_effect=_fake_render_draft):
        res = cloner.render_clone_preview(tpl_dir, 'cyber_neon', lang='zh', source_video=src)

    assert res['mp4'].is_file()
    assert res['webm'] is None
    assert res['poster'] is None


def test_clone_job_secondary_en_preview_failure_falls_back_to_zh_preview(tmp_path, monkeypatch):
    monkeypatch.setattr(cloner, 'get_data_directory', lambda: tmp_path)

    def _partial_preview(tpl_dir, _tid, *, lang='zh', source_video=None):
        if lang == 'en':
            raise RuntimeError('en preview font timeout')
        mp4 = tpl_dir / 'preview' / 'preview.mp4'
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.write_bytes(b'zh-mp4')
        return {'mp4': mp4, 'webm': None, 'poster': None}

    monkeypatch.setattr(cloner, 'render_clone_preview', _partial_preview)
    job = cloner.start_clone_job(
        prompt_hint='极简白字',
        vision_caller=lambda _c: _minimal_blueprint_payload(),
        render_preview=True,
        sync_run=True,
    )

    assert job['status'] == 'ready'
    assert job['step'] == 'ready'
    assert job['preview_zh_url'] is not None
    assert job['preview_en_url'] == job['preview_zh_url']
    assert job['poster_url'] is None

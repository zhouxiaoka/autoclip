"""Regression tests for v1.8.5 T+24h high-ROI backend fixes:
1. full_frame / full_frame_pending default subtitles ON when speech subtitles exist (never double-stacking burned captions or silent clips).
2. chromium_missing root cause fix (chrome-headless-shell binary detection, external ms-playwright cache discovery, stale error refresh, safe background warmup).
3. automotion_beta_requested always includes normalized `aspect` ('portrait' | 'landscape').
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.services import packaging_runtime as runtime
from backend.services.studio import jobs as studio_jobs
from backend.services.studio.jobs_parts.content_analysis import _apply_strategy
from backend.services.studio.jobs_parts.framing_packaging import _draft_has_speech_subtitles


def _base_visual_draft(*, origin: str = 'visual-promo', subtitles: bool = False, cues: list | None = None) -> dict:
    draft = {
        'id': 'draft-full-frame-1',
        'title': 'Product Demo',
        'hook': 'Watch this workflow',
        'scenes': [{'id': 's1', 'start': 0.0, 'end': 12.0}],
        'language': 'zh',
        'aspect': 'portrait',
        'layout': 'blur',
        'subtitles': subtitles,
        'origin': origin,
    }
    if cues is not None:
        draft['packaging'] = {
            'template': 'interview_zh',
            'audience_language': 'zh',
            'title_lines': ['Product Demo'],
            'cues': cues,
            'captions_enabled': subtitles,
        }
    return draft


# ── 1. full_frame default subtitles ──────────────────────────────────────────

def test_full_frame_visual_promo_enables_subtitles_when_speech_srt_exists():
    """full_frame / full_frame_pending visual-promo with valid SRT speech enables subtitles by default."""
    draft = _base_visual_draft(origin='visual-promo', subtitles=False, cues=[{'start': 0.5, 'end': 3.0, 'text': '你好世界'}])
    out = _apply_strategy(
        draft,
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing='full_frame',
        has_speech_subtitles=True,
    )
    assert out.preserve_full_frame is True
    assert out.subtitles is True
    assert out.packaging is not None and out.packaging.captions_enabled is True


def test_full_frame_pending_enables_subtitles_for_visual_highlight_with_speech():
    draft = _base_visual_draft(origin='visual-highlight', subtitles=False)
    out = _apply_strategy(
        draft,
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing='full_frame_pending',
        has_speech_subtitles=True,
    )
    assert out.subtitles is True


def test_full_frame_captions_burned_subtitles_never_double_stacks():
    """Source with burned-in subtitles (`full_frame_captions`) must stay subtitles=False."""
    draft = _base_visual_draft(origin='visual-promo', subtitles=False, cues=[{'start': 0.5, 'end': 3.0, 'text': '你好'}])
    out = _apply_strategy(
        draft,
        'douyin',
        burned_subtitles=True,
        output_captions=True,
        framing='full_frame_captions',
        has_speech_subtitles=True,
    )
    assert out.subtitles is False


def test_full_frame_silent_clip_and_explicit_opt_out_stay_off():
    """Pure silent clips (no SRT cues) and explicit output_captions=False keep subtitles=False."""
    silent = _base_visual_draft(origin='visual-promo', subtitles=False)
    out_silent = _apply_strategy(
        silent,
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing='full_frame',
        has_speech_subtitles=False,
    )
    assert out_silent.subtitles is False

    opt_out = _base_visual_draft(origin='visual-promo', subtitles=False, cues=[{'start': 0.5, 'end': 3.0, 'text': '你好'}])
    out_disabled = _apply_strategy(
        opt_out,
        'douyin',
        burned_subtitles=False,
        output_captions=False,
        framing='full_frame',
        has_speech_subtitles=True,
    )
    assert out_disabled.subtitles is False
    assert out_disabled.packaging is not None and out_disabled.packaging.captions_enabled is False

    # Non-visual draft where user explicitly toggled subtitles=False must stay False
    user_off = _base_visual_draft(origin='ai', subtitles=False)
    out_user_off = _apply_strategy(
        user_off,
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing='full_frame',
        has_speech_subtitles=True,
    )
    assert out_user_off.subtitles is False

    # User-edited visual draft (revision > 1) with saved subtitles=False must preserve opt-out
    edited_visual_off = {**_base_visual_draft(origin='visual-promo', subtitles=False), 'revision': 2}
    out_edited_visual = _apply_strategy(
        edited_visual_off,
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing='full_frame',
        has_speech_subtitles=True,
    )
    assert out_edited_visual.subtitles is False


def test_draft_has_speech_subtitles_detects_srt_entries_and_silent_clips():
    draft = {'scenes': [{'start': 10.0, 'end': 20.0}]}
    cache_with_speech = {
        'entries': [{'start_time': '00:00:12,000', 'end_time': '00:00:15,000', 'text': '这是有效语音字幕'}]
    }
    cache_outside_scene = {
        'entries': [{'start_time': '00:00:01,000', 'end_time': '00:00:03,000', 'text': '不在当前片段'}]
    }
    assert _draft_has_speech_subtitles(draft, cache_with_speech) is True
    assert _draft_has_speech_subtitles(draft, cache_outside_scene) is False
    assert _draft_has_speech_subtitles(draft, {'entries': []}) is False
    assert hasattr(studio_jobs, '_draft_has_speech_subtitles')


# ── 2. chromium_missing discovery & self-heal hardening ──────────────────────

def test_chrome_headless_shell_binary_name_is_detected_on_mac_and_windows(tmp_path: Path, monkeypatch):
    """Playwright >= 1.49 ships `chrome-headless-shell` / `chrome-headless-shell.exe`; must not report chromium_missing."""
    monkeypatch.setattr(runtime, '_data_dir', lambda: tmp_path)
    monkeypatch.setattr(runtime, 'find_system_browser', lambda: None)

    for rel in (
        'chromium_headless_shell-1248/chrome-headless-shell-mac-arm64/chrome-headless-shell',
        'chromium_headless_shell-1248/chrome-headless-shell-win64/chrome-headless-shell.exe',
    ):
        root = tmp_path / 'test_case' / rel.split('/')[-1]
        binary = root / rel
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(b'stub')
        assert runtime._shell_payload_present(root) is True
        assert runtime._find_shell_binary_in(root) == binary


def test_external_playwright_browsers_path_is_discovered_and_passed_to_launch_kwargs(tmp_path: Path, monkeypatch):
    """If PLAYWRIGHT_BROWSERS_PATH holds a valid chrome-headless-shell, browser_plan and launch_kwargs use it."""
    data_dir = tmp_path / 'data'
    ext_cache = tmp_path / 'ms-playwright'
    binary = ext_cache / 'chromium_headless_shell-1248' / 'chrome-headless-shell-mac-arm64' / 'chrome-headless-shell'
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_bytes(b'stub')

    monkeypatch.setattr(runtime, '_data_dir', lambda: data_dir)
    monkeypatch.setattr(runtime, 'find_system_browser', lambda: None)
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', str(ext_cache))

    assert runtime.headless_shell_installed() is True
    plan = runtime.browser_plan()
    assert plan['ready'] is True
    assert plan['needs_download'] is False
    assert plan['executable'] == str(binary)
    assert runtime.launch_kwargs()['executable_path'] == str(binary)


def test_stale_install_error_clears_cleanly_once_runtime_becomes_ready(tmp_path: Path, monkeypatch):
    """Once browser/runtime becomes ready, stale error state and install-error.txt clear without restart."""
    monkeypatch.setattr(runtime, '_data_dir', lambda: tmp_path)
    runtime._write_install_error('stale browser error')
    runtime._runtime_import_error = 'stale import error'
    runtime._set_state(status='error', progress=0, message='stale browser error')
    monkeypatch.setattr(runtime, 'is_installed', lambda: True)
    monkeypatch.setattr(runtime, 'browser_plan', lambda: {
        'ready': True, 'mode': 'channel', 'channel': 'chrome', 'executable': '/bin/chrome', 'needs_download': False,
    })

    st = runtime.get_status()
    assert st['status'] == 'installed'
    assert st['progress'] == 100
    assert runtime._runtime_import_error == ''
    assert not runtime._error_path().exists()


def test_maybe_warmup_background_respects_test_offline_and_single_attempt(monkeypatch):
    """Background warmup is suppressed in pytest/CI and offline mode, and runs at most once per process."""
    started_calls: list[int] = []
    monkeypatch.setattr(runtime, 'is_installed', lambda: False)
    monkeypatch.setattr(runtime, 'start_install', lambda: (started_calls.append(1), {'started': True})[1])
    monkeypatch.setattr(runtime, '_auto_warmup_attempted', False)

    # Under pytest, strictly suppressed
    assert runtime.maybe_warmup_background() is False
    assert started_calls == []

    # Under offline mode outside pytest, strictly suppressed
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.delenv('CI', raising=False)
    monkeypatch.setenv('AUTOCLIP_OFFLINE', '1')
    assert runtime.maybe_warmup_background() is False
    assert started_calls == []

    # Outside pytest/CI and online: fires once, second call is single-flight no-op
    monkeypatch.delenv('AUTOCLIP_OFFLINE', raising=False)
    monkeypatch.delenv('AUTOCLIP_NO_AUTO_WARMUP', raising=False)
    assert runtime.maybe_warmup_background() is True
    assert runtime.maybe_warmup_background() is False
    assert len(started_calls) == 1


# ── 3. automotion_beta_requested aspect attribute ────────────────────────────

def test_automotion_beta_requested_emits_aspect_for_both_manual_and_auto_paths():
    """Both manual trigger and auto-enqueue `automotion_beta_requested` emit normalized `aspect`."""
    src = (Path(__file__).resolve().parents[1] / 'services' / 'studio' / 'jobs_parts' / 'automotion_beta.py').read_text(encoding='utf-8')
    # Verify both call sites pass `aspect`
    idx1 = src.find('_emit_beta_event("automotion_beta_requested"')
    assert idx1 != -1
    snippet1 = src[max(0, idx1 - 300):idx1 + 120]
    assert '"aspect": resolved_aspect' in snippet1

    idx2 = src.find('"automotion_beta_requested",\n                        {')
    assert idx2 != -1
    snippet2 = src[idx2:idx2 + 300]
    assert '"aspect": claimed_aspect' in snippet2

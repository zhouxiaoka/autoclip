"""Regression tests for PYTHON-FASTAPI-6D (Windows render.py fallback) and SIWC 8Y/8X/96."""
from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from backend.core.openai_responses_transport import ResponsesResult, ResponsesTransportError
from backend.services.studio import intelligence, planning, render
from backend.services.studio.models import Draft, ImportOptions, Scene


def test_render_level4_ultimate_software_fallback_rescues_windows_encoder_failure(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-6D: when classic + bare + crop renders all fail, Level 4 libx264 safe cut succeeds."""
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))

    video = tmp_path / 'in.mp4'
    subprocess.run(
        [
            get_ffmpeg_path(), '-v', 'error', '-y',
            '-f', 'lavfi', '-i', 'color=c=blue:s=320x240:d=2:r=30',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
            str(video),
        ],
        check=True,
    )
    out_dir = tmp_path / 'proj'
    (out_dir / 'output' / 'studio').mkdir(parents=True)
    monkeypatch.setattr(render, 'directory', lambda _pid: out_dir)

    real_run = render.project_cancellation.run
    calls: list[list[str]] = []

    def flaky_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        # Fail standard packaging/bare scene commands (which use -filter_complex); let Level 4 safe -vf & concat run for real.
        if '-filter_complex' in cmd and not ('-f' in cmd and 'concat' in cmd):
            return subprocess.CompletedProcess(cmd, 1, stdout='', stderr='Error reinitializing filters')
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(render.project_cancellation, 'run', flaky_run)
    monkeypatch.setattr('backend.services.video_encoder.run_with_fallback', lambda build, run: run(build('h264_nvenc')))

    draft = Draft(
        id='d6d',
        title='Win6D',
        scenes=[Scene(id='s1', start=0.0, end=1.5)],
        aspect='portrait',
        layout='blur',
        subtitles=False,
        original_audio=True,
    )
    res = render.render_draft('proj', video, draft, 'job6d', lambda _p: None)
    assert any('-vf' in cmd and 'libx264' in cmd for cmd in calls)
    assert (out_dir / 'output' / 'studio' / 'job6d.mp4').is_file()
    assert '复杂渲染失败，已自动降级为兼容模式成片' in (res.get('warnings') or [])


def test_siwc_vision_transient_transport_error_retries_with_frame_stepdown_and_succeeds(monkeypatch):
    """Sentry 8Y/8X/96: transient SIWC 503/stream failure retries once with reduced frames before failing."""
    monkeypatch.setattr('time.sleep', lambda _s: None)
    monkeypatch.setattr('backend.services.chatgpt_siwc.ensure_access_token', lambda *a, **k: 'tok')

    seen_image_counts: list[int] = []

    def fake_responses_stream(*, api_base, model, input_messages, token_provider, timeout):
        parts = input_messages[0]['content']
        n_img = sum(1 for p in parts if isinstance(p, dict) and p.get('type') == 'image_url')
        seen_image_counts.append(n_img)
        if len(seen_image_counts) == 1:
            raise ResponsesTransportError('provider_error', 'upstream 503', http_status=503)
        return ResponsesResult(content='{"events": [{"t": 1}]}', finish_reason='stop', usage={}, model=model)

    monkeypatch.setattr('backend.core.openai_responses_transport.call_responses_stream', fake_responses_stream)

    content = [{'type': 'text', 'text': 'describe'}] + [
        {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,AAA{i}'}}
        for i in range(14)
    ]
    cfg = {
        'provider': 'chatgpt_subscription',
        'auth_mode': 'oauth_siwc',
        'connection_id': 'chatgpt_subscription',
        'base_url': 'https://chatgpt.com/backend-api/codex',
        'model': 'gpt-6.2-sol',
        'api_key': '',
    }
    out = intelligence.vision_call(content, config=cfg, allow_frame_stepdown=True)
    assert out == {'events': [{'t': 1}]}
    assert len(seen_image_counts) == 2
    assert seen_image_counts[1] < seen_image_counts[0]


def test_siwc_vision_screening_failure_degrades_to_subtitle_even_in_visual_mode(monkeypatch, tmp_path):
    """Sentry 8Y/8X/96: ChatGPT Subscription vision outage degrades to subtitles when SRT is available."""
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))

    video = tmp_path / 'input.mp4'
    video.write_bytes(b'00')
    (tmp_path / 'input.srt').write_text('1\n00:00:00,000 --> 00:00:12,000\nHello world.\n\n', encoding='utf-8')

    monkeypatch.setattr(intelligence, '_probe', lambda _v: {'duration': 60.0, 'audio': True, 'width': 1280, 'height': 720})
    monkeypatch.setattr(intelligence, 'ready', lambda: True)
    monkeypatch.setattr(intelligence, 'sample', lambda *a, **k: [])
    monkeypatch.setattr(
        'backend.services.studio.vision_settings.effective',
        lambda: {'provider': 'chatgpt_subscription', 'auth_mode': 'oauth_siwc', 'base_url': 'https://chatgpt.com/backend-api/codex', 'model': 'gpt-6.2-sol'},
    )
    monkeypatch.setattr(
        intelligence,
        'vision_call',
        lambda *a, **k: (_ for _ in ()).throw(intelligence.VisionRequestError('connection', 'SIWC stream dropped')),
    )
    monkeypatch.setattr(
        planning.analysis_preferences,
        'load',
        lambda: planning.analysis_preferences.AnalysisPreferences(analysis_mode='visual', allow_visual_screening=True),
    )

    plan = planning.recommend(video, ImportOptions(auto_start=True))
    assert plan['recommended_analysis'] == 'subtitle'
    assert plan.get('degrade_reason') == planning.VISION_FALLBACK_CODE

"""Red-first regressions for vision_call active-job transient/Gemini-429/proxy recovery and render loudnorm/crop fallback."""
from __future__ import annotations

import io
import json
import subprocess
import urllib.error
from http.client import RemoteDisconnected


def test_vision_call_retries_gemini_429_to_lite_and_503_during_active_clip_job(monkeypatch):
    """During an active clip job, vision_call falls back on official Gemini 429 (rate limit) and retries transient 503 once."""
    from backend.core import job_budget, model_recovery
    from backend.services.studio import intelligence as vision

    model_recovery.clear_remembered_models()
    monkeypatch.setattr(vision.time, 'sleep', lambda _s: None)

    # 1. Official Gemini 429 rate-limit during active clip job falls back to lite tier.
    seen_urls = []

    def fake_urlopen_gemini(req, timeout=None):
        seen_urls.append(req.full_url)
        if 'gemini-3.8-flash:' in req.full_url:
            body = io.BytesIO(b'{"error":{"code":429,"status":"RESOURCE_EXHAUSTED","message":"Rate limit per minute"}}')
            raise urllib.error.HTTPError(req.full_url, 429, 'Too Many Requests', {}, body)
        payload = {
            'candidates': [{'content': {'parts': [{'text': '{"events":[]}'}]}, 'finishReason': 'STOP'}],
            'usageMetadata': {'promptTokenCount': 10, 'candidatesTokenCount': 2},
        }
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(vision.urllib.request, 'urlopen', fake_urlopen_gemini)
    cfg = {
        'provider': 'gemini',
        'base_url': 'https://generativelanguage.googleapis.com/v1beta/openai',
        'model': 'gemini-3.8-flash',
        'api_key': 'gem-key',
        'timeout': 10,
    }
    with job_budget.clip_step_budget(60):
        out = vision.vision_call([{'type': 'text', 'text': 'scan'}], config=cfg)
    assert out == {'events': []}
    assert len(seen_urls) == 2
    assert 'gemini-3.8-flash:' in seen_urls[0]
    assert 'gemini-3.5-flash-lite:' in seen_urls[1]

    # 2. Compatible provider 503 during active clip job retries once and succeeds.
    compat_calls = []

    def fake_urlopen_503(req, timeout=None):
        compat_calls.append(1)
        if len(compat_calls) == 1:
            body = io.BytesIO(b'{"error":{"message":"upstream overloaded"}}')
            raise urllib.error.HTTPError(req.full_url, 503, 'Service Unavailable', {}, body)
        return io.BytesIO(json.dumps({'choices': [{'message': {'content': '{"events":[]}'}}]}).encode())

    monkeypatch.setattr(vision.urllib.request, 'urlopen', fake_urlopen_503)
    compat_cfg = {
        'base_url': 'https://api.example.test/v1',
        'model': 'qwen-vl-max',
        'api_key': 'sk-test',
        'timeout': 10,
    }
    with job_budget.clip_step_budget(60):
        out2 = vision.vision_call([{'type': 'text', 'text': 'scan'}], config=compat_cfg)
    assert out2 == {'events': []}
    assert len(compat_calls) == 2

    # 3. Dropped socket (RemoteDisconnected) during active clip job retries once and succeeds.
    drop_calls = []

    def fake_urlopen_drop(req, timeout=None):
        drop_calls.append(1)
        if len(drop_calls) == 1:
            raise RemoteDisconnected('Remote end closed connection without response')
        return io.BytesIO(json.dumps({'choices': [{'message': {'content': '{"events":[]}'}}]}).encode())

    monkeypatch.setattr(vision.urllib.request, 'urlopen', fake_urlopen_drop)
    with job_budget.clip_step_budget(60):
        out3 = vision.vision_call([{'type': 'text', 'text': 'scan'}], config=compat_cfg)
    assert out3 == {'events': []}
    assert len(drop_calls) == 2


def test_render_concat_falls_back_from_loudnorm_to_plain_aresample(tmp_path, monkeypatch):
    """When concat ffmpeg with loudnorm filter fails, render_draft retries concat with plain aresample instead of aborting."""
    from backend.services.studio import audio, render
    from backend.services.studio.models import Draft, Scene
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    source = tmp_path / 'source.mp4'
    subprocess.run(
        [
            get_ffmpeg_path(), '-v', 'error', '-y',
            '-f', 'lavfi', '-i', 'color=c=blue:s=320x240:d=2:r=30',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
            str(source),
        ],
        check=True,
    )
    proj_dir = tmp_path / 'proj'
    (proj_dir / 'output' / 'studio').mkdir(parents=True)
    monkeypatch.setattr(render, 'directory', lambda _pid: proj_dir)
    monkeypatch.setattr(audio, 'measure_loudnorm', lambda *a, **k: {'input_i': '-18.0', 'input_tp': '-2.0', 'input_lra': '5.0', 'input_thresh': '-28.0', 'target_offset': '0.0'})

    real_run = render.project_cancellation.run
    concat_filters: list[str] = []

    def flaky_loudnorm_run(cmd, *args, **kwargs):
        if '-f' in cmd and 'concat' in cmd and '-af' in cmd:
            af_val = cmd[cmd.index('-af') + 1]
            concat_filters.append(af_val)
            if 'loudnorm=' in af_val:
                raise subprocess.CalledProcessError(1, cmd, stderr=b'Error applying loudnorm filter')
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(render.project_cancellation, 'run', flaky_loudnorm_run)

    draft = Draft(
        id='d1',
        title='test',
        scenes=[Scene(id='s1', start=0.0, end=1.5, label='intro')],
        aspect='landscape',
        layout='fit',
        subtitles=False,
    )
    result = render.render_draft('proj', source, draft, 'job-loudnorm-1', lambda _p: None)
    assert result['duration'] > 1.0
    assert (proj_dir / 'output' / 'studio' / 'job-loudnorm-1.mp4').is_file()
    assert len(concat_filters) == 2
    assert 'loudnorm=' in concat_filters[0]
    assert 'aresample=' in concat_filters[1]
    assert 'loudnorm=' not in concat_filters[1]

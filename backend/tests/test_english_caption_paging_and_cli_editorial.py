"""TDD regressions for PR 3 (fix/english-caption-paging-and-cli-editorial-framing).

Covers Customer #0 Bad Case #2:
1. English single-language captions on `editorial` (screen_chars=8) must NOT flash 1-3 word
   fragments ("Like", "cards There's"); instead each screen holds ~5-8 natural words (~28-36 chars).
2. Chinese captions on `editorial` preserve their tight 8-CJK-char pacing (zero regression).
3. CLI/MCP `render_from_plan` surfaces explicit top-level & per-output `warnings` when an
   explicitly requested non-classic template downgrades (e.g. missing_runtime / Playwright absent).
4. `portrait_layout` ('auto'/'crop'/'blur') + `framing.py` + `packaging_render.picture_only()`
   honors 2-shot `mode='fit'` spans on `editorial` without cropping faces or empty chairs.
"""
from __future__ import annotations

from pathlib import Path

from backend.services import zero_key_pipeline
from backend.services.studio import overlay_fill, packaging_render, render as studio_render
from backend.services.studio.models import Draft, Scene


# ---------------------------------------------------------------------------
# 1. English vs Chinese editorial caption paging
# ---------------------------------------------------------------------------

def test_english_editorial_captions_do_not_fragment_into_tiny_word_flashes():
    cues = [
        {
            'start': 0.0,
            'end': 4.8,
            'text': "I don't want us to go back to using punch cards. There's no reason to stop the car when we can build a steering wheel.",
        },
        {
            'start': 4.9,
            'end': 8.2,
            'text': "Like, there's a huge difference between slowing down responsibly and abandoning progress altogether.",
        },
    ]
    packaging = {
        'template': 'editorial',
        'audience_language': 'en',
        'source_language': 'en',
        'captions_enabled': True,
        'cues': cues,
        'title_lines': ['AI Governance'],
    }
    scenes = [Scene(id='s1', label='s1', start=0.0, end=8.5)]
    fill = overlay_fill.build_fill(
        packaging,
        duration=8.5,
        fps=30,
        template='editorial',
        scenes=scenes,
        subtitle_mode='single',
    )
    screens = [
        ''.join(seg.get('s', '') for seg in (m.get('zh') or [])).strip()
        for m in (fill.get('moments') or [])
    ]
    screens = [s for s in screens if s]
    assert screens, 'expected non-empty caption screens'

    # Before fix, screen_chars=8 (14 Latin chars) chopped this into 17 tiny 1-3 word flashes (incl. 1-word "Like").
    # After fix, natural 4-6 word screens yield <= 10 screens total with zero 1-word orphans.
    word_counts = [len(s.split()) for s in screens]
    assert len(screens) <= 10, f'too many fragmented screens ({len(screens)}): {screens}'
    assert max(word_counts) >= 5, f'screens too short ({word_counts}): {screens}'
    assert not any(w == 1 for w in word_counts), f'1-word orphan flash detected: {screens}'


def test_chinese_editorial_captions_preserve_compact_eight_char_pacing():
    cues = [
        {
            'start': 0.0,
            'end': 4.2,
            'text': '我们不需要把车彻底停下来，而是需要装上方向盘和刹车系统。',
        },
    ]
    packaging = {
        'template': 'editorial',
        'audience_language': 'zh',
        'source_language': 'zh',
        'captions_enabled': True,
        'cues': cues,
        'title_lines': ['治理'],
    }
    scenes = [Scene(id='s1', label='s1', start=0.0, end=4.5)]
    fill = overlay_fill.build_fill(
        packaging,
        duration=4.5,
        fps=30,
        template='editorial',
        scenes=scenes,
        subtitle_mode='single',
    )
    screens = [
        ''.join(seg.get('s', '') for seg in (m.get('zh') or [])).strip()
        for m in (fill.get('moments') or [])
    ]
    screens = [s for s in screens if s]
    # 27 CJK chars with screen_chars=15 should split into >= 2 balanced screens (not 1 giant wall)
    assert len(screens) >= 2, f'Chinese editorial pacing regressed: {screens}'


# ---------------------------------------------------------------------------
# 2. CLI/MCP render_from_plan explicit downgrade warnings
# ---------------------------------------------------------------------------

def test_zero_key_render_from_plan_surfaces_downgrade_warnings_prominently(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    pid = 'proj-zk-warn'
    raw = tmp_path / 'projects' / pid / 'raw'
    raw.mkdir(parents=True)
    (raw / 'input.mp4').write_bytes(b'fake-mp4')

    monkeypatch.setattr(
        studio_render,
        '_probe',
        lambda _p: {'duration': 60.0, 'width': 1920, 'height': 1080, 'fps': 30.0},
    )
    monkeypatch.setattr(studio_render, '_source_duration_for_render', lambda _p, _i: 60.0)
    monkeypatch.setattr(studio_render, 'clamp_scenes_to_video_stream', lambda scenes, _i: scenes)
    monkeypatch.setattr(studio_render, 'validate_scenes', lambda _s, _d: None)
    monkeypatch.setattr(zero_key_pipeline, '_render_local_cover', lambda *_a, **_kw: None)

    def fake_downgraded_render(project_id, video_path, draft, job_id, _cb, **kwargs):
        out_dir = tmp_path / 'projects' / project_id / 'output' / 'studio'
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f'{job_id}.mp4').write_bytes(b'mp4')
        return {
            'ok': True,
            'template': 'classic',
            'requested_template': 'editorial',
            'template_render': {
                'template': 'classic',
                'requested_template': 'editorial',
                'downgraded': True,
                'downgrade_reason': 'missing_runtime',
                'failure_reason': 'runtime',
                'outcome': 'downgraded',
            },
            'warnings': [],
        }

    monkeypatch.setattr(studio_render, 'render_draft', fake_downgraded_render)

    plan = {
        'clips': [{'id': 'c1', 'title': 'Demo', 'start': 0.0, 'end': 20.0}],
        'platforms': ['douyin'],
        'template': 'editorial',
        'portrait_layout': 'blur',
    }
    res = zero_key_pipeline.render_from_plan(pid, plan, export_kits=False)
    assert res['ok'] is True
    assert res.get('warnings'), 'top-level warnings must surface template downgrade'
    assert any('editorial' in w and 'packaging_runtime_missing' in w for w in res['warnings']), res['warnings']
    assert res['outputs'][0].get('warnings'), 'per-output warnings must surface template downgrade'


# ---------------------------------------------------------------------------
# 3. portrait_layout + framing.py fit_spans linkage on editorial
# ---------------------------------------------------------------------------

def test_editorial_picture_only_honors_framing_fit_spans_for_wide_two_shot():
    scene = Scene(
        id='s1',
        label='Two-shot interview',
        start=0.0,
        end=10.0,
        crop_x=0.35,
        crop_track=[
            {'start': 0.0, 'crop_x': 0.35, 'mode': 'crop'},
            {'start': 4.0, 'crop_x': 0.5, 'mode': 'fit'},
            {'start': 7.5, 'crop_x': 0.65, 'mode': 'crop'},
        ],
    )
    draft = Draft(
        id='d1',
        title='Interview',
        scenes=[scene],
        aspect='portrait',
        layout='crop',
        html_template='editorial',
    )
    graph, label = packaging_render.picture_only(draft, scene, 1080, 1920)
    assert label
    # Dual-branch fit + crop filter graph must include both blurred backdrop fit and crop enable span
    assert 'overlay=' in graph and 'between(t,3.99' in graph, graph

"""TDD regressions for PR 1 (fix/cli-render-pipeline-and-safe-hook).

Covers the 60 Minutes Dario Amodei CLI bad-case root causes:
1. 1920x1080 landscape plain hook font size & <=2-line adaptive wrap (never 115px / 4 lines).
2. Opening hook vs 0-4.5s subtitle deduplication (overlap >= 0.65 -> skip burning hook).
3. Non-duplicate hook still burns cleanly with safe font size & <=2 lines.
4. ExternalClipSpec.burn_hook defaults to False (hook is metadata-only unless burn_hook=True).
5. zero_key_pipeline inherits strategy.title_style / subtitle_style / title_motion (X -> editorial).
6. zero_key_pipeline auto-installs remote catalog templates on demand (offline graceful fallback)
   and runs template_matcher_v2 when template is omitted (preserving template='classic' opt-out).
7. zero_key_pipeline invokes framing.py for portrait crop (and degrades gracefully when cv2 missing).
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import zero_key_pipeline
from backend.services.studio import render as studio_render
from backend.services.studio.templates import catalog, registry as template_registry


# ---------------------------------------------------------------------------
# 1. Plain hook typography & 0-4.5s subtitle deduplication
# ---------------------------------------------------------------------------

def test_plain_hook_fontsize_and_wrap_safe_for_1080p_landscape():
    # 1920x1080 landscape must NOT produce 115px font or 4-line center block
    fs = studio_render.plain_hook_fontsize(1920, 1080)
    assert 38 <= fs <= 46, f'expected 38-46px on 1080p landscape, got {fs}'

    hook = "I don't want us to go back to using punch cards."
    wrapped = studio_render.format_plain_hook(hook, 1920, 1080)
    lines = wrapped.splitlines()
    assert 1 <= len(lines) <= 2, f'expected <=2 lines, got {len(lines)}: {lines}'
    assert max(len(line) for line in lines) <= 38


def test_opening_hook_deduplicates_against_first_4_5s_subtitles():
    hook = "I don't want us to go back to using punch cards."
    entries = [
        (2842.98, 2846.20, "I don't want us to go back to using punch cards"),
        (2846.50, 2850.00, "We have to figure out how to govern this safely."),
    ]
    assert studio_render.should_skip_duplicate_hook(hook, entries, scene_start=2842.98) is True

    # Also verify real TextProcessor.parse_srt dict format ('start_time'/'end_time' HH:MM:SS,mmm)
    srt_dict_entries = [
        {'index': 1, 'start_time': '00:47:22,980', 'end_time': '00:47:26,200', 'text': "I don't want us to go back to using punch cards"},
    ]
    assert studio_render.should_skip_duplicate_hook(hook, srt_dict_entries, scene_start=2842.98) is True

    # Distinct non-overlapping headline must NOT be skipped
    distinct_hook = "Why AI Safety Cannot Wait"
    assert studio_render.should_skip_duplicate_hook(distinct_hook, entries, scene_start=2842.98) is False

    # Same sentence occurring AFTER 4.5s window must NOT suppress opening hook
    late_entries = [
        (2842.98, 2845.00, "Let me give you a concrete example."),
        (2852.00, 2856.00, "I don't want us to go back to using punch cards."),
    ]
    assert studio_render.should_skip_duplicate_hook(hook, late_entries, scene_start=2842.98) is False


# ---------------------------------------------------------------------------
# 2. zero_key_pipeline: burn_hook, strategy inheritance, remote install, V2 match, framing
# ---------------------------------------------------------------------------

def _stub_zero_key_env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    pid = 'proj-zk-test'
    raw = tmp_path / 'projects' / pid / 'raw'
    raw.mkdir(parents=True)
    video = raw / 'input.mp4'
    video.write_bytes(b'fake-mp4')
    (raw / 'input.srt').write_text(
        "1\n00:00:00,000 --> 00:00:04,000\nI don't want us to go back to using punch cards.\n",
        encoding='utf-8',
    )

    captured_drafts: list[dict] = []

    monkeypatch.setattr(
        studio_render,
        '_probe',
        lambda _p: {'duration': 120.0, 'width': 1920, 'height': 1080, 'fps': 30.0},
    )
    monkeypatch.setattr(studio_render, '_source_duration_for_render', lambda _p, _i: 120.0)
    monkeypatch.setattr(studio_render, 'clamp_scenes_to_video_stream', lambda scenes, _i: scenes)
    monkeypatch.setattr(studio_render, 'validate_scenes', lambda _s, _d: None)

    def fake_render_draft(project_id, video_path, draft, job_id, _cb, **kwargs):
        out_dir = tmp_path / 'projects' / project_id / 'output' / 'studio'
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f'{job_id}.mp4').write_bytes(b'rendered-mp4')
        captured_drafts.append({'draft': draft, 'kwargs': kwargs})
        return {'ok': True, 'video_path': str(out_dir / f'{job_id}.mp4')}

    monkeypatch.setattr(studio_render, 'render_draft', fake_render_draft)
    monkeypatch.setattr(zero_key_pipeline, '_render_local_cover', lambda *_a, **_kw: None)
    return pid, captured_drafts


def test_zero_key_x_platform_inherits_editorial_and_burn_hook_defaults_false(tmp_path, monkeypatch):
    pid, captured = _stub_zero_key_env(tmp_path, monkeypatch)

    # Default burn_hook=False -> hook is NOT burned into draft.hook, strategy title_style='editorial' inherited
    plan = {
        'clips': [{
            'id': 'punchcards_final2',
            'title': "I don't want us to go back to using punch cards",
            'start': 0.0,
            'end': 30.0,
            'hook': "I don't want us to go back to using punch cards.",
            'cover_title': "We don't need to stop the car",
        }],
        'platforms': ['x'],
        'subtitles': True,
        'brand_outro': False,
    }
    res = zero_key_pipeline.render_from_plan(pid, plan, export_kits=False)
    assert res['ok'] is True
    assert len(captured) == 1
    from backend.services.platform_strategy import platform_strategy
    x_strategy = platform_strategy('x')
    draft = captured[0]['draft']
    assert draft.title_style == x_strategy.title_style == 'editorial'
    assert draft.subtitle_style == x_strategy.subtitle_style
    assert draft.title_motion == x_strategy.title_motion
    assert draft.hook == ''

    # Explicit burn_hook=True passes hook through to draft
    plan_burn = {
        **plan,
        'clips': [{**plan['clips'][0], 'burn_hook': True}],
    }
    captured.clear()
    zero_key_pipeline.render_from_plan(pid, plan_burn, export_kits=False)
    assert captured[0]['draft'].hook == "I don't want us to go back to using punch cards."


def test_zero_key_remote_template_auto_installs_and_omitted_uses_v2_matcher(tmp_path, monkeypatch):
    pid, captured = _stub_zero_key_env(tmp_path, monkeypatch)
    installed_slugs: set[str] = set()
    orig_is_valid = template_registry.is_valid_style

    monkeypatch.setattr(
        template_registry,
        'is_valid_style',
        lambda slug, **kw: (slug in installed_slugs) or orig_is_valid(slug, **kw),
    )
    monkeypatch.setattr(
        catalog,
        'get_remote_entry',
        lambda slug, **_kw: SimpleNamespace(id=slug) if slug == 'depth_zen' else None,
    )
    install_calls: list[str] = []

    def fake_install(slug, **_kw):
        install_calls.append(slug)
        installed_slugs.add(slug)
        return SimpleNamespace(id=slug)

    monkeypatch.setattr(catalog, 'install_remote_template', fake_install)

    # 1. Explicit uninstalled remote template -> auto-installs instead of raising ValueError
    plan = {
        'clips': [{'id': 'c1', 'title': 'Demo', 'start': 0.0, 'end': 20.0}],
        'platforms': ['douyin'],
        'template': 'depth_zen',
    }
    zero_key_pipeline.render_from_plan(pid, plan, export_kits=False)
    assert install_calls == ['depth_zen']
    assert captured[0]['kwargs']['html_template'] == 'depth_zen'

    # 2. Explicit template='classic' opts out of HTML packaging
    captured.clear()
    zero_key_pipeline.render_from_plan(pid, {**plan, 'template': 'classic'}, export_kits=False)
    assert captured[0]['kwargs']['html_template'] == 'classic'

    # 3. Omitted template on portrait platform calls template_matcher_v2
    from backend.services.studio import template_matcher_v2
    monkeypatch.setattr(
        template_matcher_v2,
        'match_templates_v2',
        lambda *_a, **_kw: ('v2', [SimpleNamespace(id='editorial', score=0.95, reason_code='default')]),
    )
    captured.clear()
    plan_auto = {
        'clips': [{'id': 'c2', 'title': 'Demo', 'start': 0.0, 'end': 20.0}],
        'platforms': ['douyin'],
    }
    zero_key_pipeline.render_from_plan(pid, plan_auto, export_kits=False)
    assert captured[0]['kwargs']['html_template'] == 'editorial'


def test_zero_key_portrait_crop_invokes_framing_and_attaches_crop_track(tmp_path, monkeypatch):
    """P0 Case 13 regression: crop_track must contain validated CropPoint objects, never raw dicts."""
    import warnings as py_warnings
    from backend.services.studio import framing
    from backend.services.studio.framing_parts import geometry as framing_geometry
    from backend.services.studio.models import CropPoint

    pid, captured = _stub_zero_key_env(tmp_path, monkeypatch)

    framing_called = {'scan': 0, 'auto': 0}
    monkeypatch.setattr(framing, 'is_installed', lambda: True)
    monkeypatch.setattr(
        framing,
        'scan_speakers',
        lambda _v, _scenes: (framing_called.__setitem__('scan', framing_called['scan'] + 1) or [{'shots': [], 'faces': 2, 'samples': 2}]),
    )

    real_auto_frame_track = [
        {'start': 0.0, 'crop_x': 0.78, 'mode': 'crop', 'face_band': [0.18, 0.46]},
        {'start': 10.0, 'crop_x': 0.5, 'mode': 'fit'},
    ]

    def fake_auto_frame(_v, draft, _w, _h, **_kw):
        framing_called['auto'] += 1
        return {
            'scenes': [
                {
                    'id': draft.scenes[0].id,
                    'faces': 2,
                    'crop_x': 0.78,
                    'crop_track': real_auto_frame_track,
                }
            ]
        }

    monkeypatch.setattr(framing, 'auto_frame', fake_auto_frame)

    # Confirm raw dicts (the pre-fix bug) would crash crop_expression with AttributeError
    from backend.services.studio.models import Scene
    buggy_scene = Scene(id='s_bug', start=0.0, end=20.0).model_copy(update={'crop_track': real_auto_frame_track})
    with pytest.raises(AttributeError, match="'dict' object has no attribute 'crop_x'"):
        framing_geometry.crop_expression(buggy_scene, 0.5)

    plan = {
        'clips': [{'id': 'c_crop', 'title': 'Interview', 'start': 0.0, 'end': 20.0}],
        'platforms': ['douyin'],
        'template': 'classic',
        'portrait_layout': 'crop',
    }
    zero_key_pipeline.render_from_plan(pid, plan, export_kits=False)
    assert framing_called['scan'] == 1
    assert framing_called['auto'] == 1

    draft = captured[0]['draft']
    scene = draft.scenes[0]
    assert scene.crop_x == pytest.approx(0.78)
    assert scene.crop_track is not None and len(scene.crop_track) == 2
    assert all(isinstance(pt, CropPoint) for pt in scene.crop_track)
    assert scene.crop_track[0].crop_x == pytest.approx(0.78)
    assert scene.crop_track[0].face_band == (0.18, 0.46)
    assert scene.crop_track[1].mode == 'fit'

    # Serialization emits zero PydanticSerializationUnexpectedValue UserWarnings
    with py_warnings.catch_warnings(record=True) as caught:
        py_warnings.simplefilter('always')
        dumped = draft.model_dump()
    assert dumped['scenes'][0]['crop_track'][0]['crop_x'] == pytest.approx(0.78)
    assert not [w for w in caught if issubclass(w.category, UserWarning)]

    # Real downstream boundary consumers (crop_expression + layout_filter + packaging_render) succeed
    expr = framing_geometry.crop_expression(scene, 0.5)
    assert isinstance(expr, str) and '0.78' in expr
    lfilter = framing_geometry.layout_filter(scene, 0.5, 1080, 1920)
    assert isinstance(lfilter, str) and 'crop=' in lfilter


def test_case_10_explicit_portrait_template_on_landscape_emits_aspect_mismatch_warning(tmp_path, monkeypatch):
    """Case 10: explicit --template cinema on landscape platform must surface aspect_mismatch in warnings[]."""
    pid, _captured = _stub_zero_key_env(tmp_path, monkeypatch)
    from backend.services.studio import render as studio_render, store
    from backend.services.studio.templates import registry as template_registry

    monkeypatch.setattr(template_registry, 'is_valid_style', lambda name: name == 'cinema')

    def fake_render_aspect_mismatch(project_id, video_path, draft, job_id, progress, **kwargs):
        out_dir = store.directory(project_id) / 'output' / 'studio'
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f'{job_id}.mp4'
        out.write_bytes(b'fake-mp4')
        return {
            'output_path': str(out),
            'warnings': [],
            'template_render': {
                'requested_template': 'cinema',
                'actual_template': 'classic',
                'downgraded': False,
                'outcome': 'skipped',
                'downgrade_reason': 'aspect_mismatch',
            },
        }

    monkeypatch.setattr(studio_render, 'render_draft', fake_render_aspect_mismatch)
    plan = {
        'clips': [{'id': 'c10', 'title': 'Landscape Clip', 'start': 0.0, 'end': 20.0}],
        'platforms': ['x'],
        'template': 'cinema',
    }
    res = zero_key_pipeline.render_from_plan(pid, plan, export_kits=False)
    assert res['warnings']
    assert any('aspect_mismatch' in w and 'cinema' in w for w in res['warnings'])
    assert any('aspect_mismatch' in w for w in res['outputs'][0]['warnings'])


def test_case_11_portrait_local_cover_passes_right_biased_crop_centre(tmp_path, monkeypatch):
    """Case 11: _render_local_cover passes right-biased crop_centre from draft track or face detector."""
    from backend.services.studio import cover_design
    from backend.services.studio.models import CropPoint, Draft, Scene

    seen_centres: list[float | None] = []
    monkeypatch.setattr(zero_key_pipeline, '_grab_frame_jpeg', lambda _v, _t: b'fake-jpeg')
    monkeypatch.setattr(cover_design, 'size_for', lambda _s: (1080, 1440))
    monkeypatch.setattr(cover_design, 'headline_lines', lambda s: [s])
    monkeypatch.setattr(cover_design, 'clean_cover_headline', lambda s: s)

    def fake_design(_frame, *, width, height, title_lines, crop_centre=None, **_kw):
        seen_centres.append(crop_centre)
        return b'cover-jpeg'

    monkeypatch.setattr(cover_design, 'design', fake_design)

    # 1. From draft crop_track (right-side speaker at crop_x=0.88)
    draft_with_track = Draft(
        id='d1',
        title='Right Speaker',
        aspect='portrait',
        layout='crop',
        scenes=[
            Scene(
                id='s1',
                start=0.0,
                end=20.0,
                crop_x=0.88,
                crop_track=[CropPoint(start=0.0, crop_x=0.88, mode='crop')],
            )
        ],
    )
    out1 = zero_key_pipeline._render_local_cover(
        tmp_path / 'v.mp4', 10.0, 'Right Speaker', 'douyin', tmp_path / 'c1.jpg',
        draft=draft_with_track, src_w=1920, src_h=1080,
    )
    assert out1 is not None and out1.is_file()
    assert seen_centres[0] is not None and seen_centres[0] > 0.65

    # 2. From single-frame face detector when draft has no crop track (e.g. blur layout)
    monkeypatch.setattr(zero_key_pipeline, '_detect_single_frame_face_centre', lambda _jpg: 0.79)
    draft_blur = Draft(
        id='d2',
        title='Blur Mode',
        aspect='portrait',
        layout='blur',
        scenes=[Scene(id='s1', start=0.0, end=20.0)],
    )
    out2 = zero_key_pipeline._render_local_cover(
        tmp_path / 'v.mp4', 10.0, 'Blur Mode', 'douyin', tmp_path / 'c2.jpg',
        draft=draft_blur, src_w=1920, src_h=1080,
    )
    assert out2 is not None and out2.is_file()
    assert seen_centres[1] == pytest.approx(0.79)


def test_case_12_framing_runtime_missing_warning_is_accurate_and_actionable(tmp_path, monkeypatch):
    """Case 12: framing_runtime_missing warning gives accurate desktop/blur guidance without fake CLI commands."""
    from backend.services.studio import framing
    from backend.services.studio.models import Draft, Scene

    monkeypatch.setattr(framing, 'is_installed', lambda: False)
    draft = Draft(
        id='d12',
        title='Missing Runtime',
        aspect='portrait',
        layout='crop',
        scenes=[Scene(id='s1', start=0.0, end=10.0)],
    )
    warnings_out: list[str] = []
    zero_key_pipeline._apply_zero_key_portrait_framing(
        tmp_path / 'v.mp4', draft, {'width': 1920, 'height': 1080}, None, warnings_out=warnings_out
    )
    assert len(warnings_out) == 1
    msg = warnings_out[0]
    assert 'framing_runtime_missing' in msg
    assert 'framing-runtime' in msg
    assert '--portrait-layout blur' in msg

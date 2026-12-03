"""Regression tests for zhouxiaoka/autoclip#765.

Covers:
1. Variant export in studio.py dropping portrait-only HTML templates when the draft
   is switched to landscape.
2. render_draft() skipping portrait-only HTML overlays (downgrade_reason='aspect_mismatch')
   when the output frame (w, h) is non-portrait, instead of stretching a 1080x1920 overlay.
3. packaging_render.scene_ass() and scene_video_graph() adapting PlayRes and coordinates
   cleanly for non-portrait frames while preserving portrait output.
4. editorial template CSS/JS safe-area narrowing for right-rail platforms (douyin),
   centered pop transformOrigin, and wrapping bounds on .p.acc emphasis spans.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.api.v1 import studio as studio_api
from backend.services.studio import packaging_html as html
from backend.services.studio import packaging_render, store
from backend.services.studio.models import (
    Draft,
    ExportDraftRequest,
    Packaging,
    PackagingCue,
    PackagingMark,
    PackagingSpeaker,
    Scene,
)
from backend.services.studio.render import render_draft

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / 'assets' / 'templates' / 'editorial'


def _make_landscape_source(root: Path) -> Path:
    (root / 'raw').mkdir(parents=True, exist_ok=True)
    source = root / 'raw' / 'input.mp4'
    subprocess.run(
        [
            'ffmpeg', '-v', 'error',
            '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=30:d=1',
            '-f', 'lavfi', '-i', 'sine=f=440:d=1',
            '-shortest', '-y', str(source),
        ],
        check=True,
        capture_output=True,
    )
    return source


def _probe_size(path: Path) -> tuple[int, int]:
    out = subprocess.check_output(
        [
            'ffprobe', '-v', 'error',
            '-select_streams', 'v:0',
            '-show_entries', 'stream=width,height',
            '-of', 'csv=p=0:s=x',
            str(path),
        ],
        text=True,
    ).strip()
    w, h = out.split('x')
    return int(w), int(h)


def _coords_from_ass(ass_text: str) -> list[tuple[int, int]]:
    points: list[tuple[int, int]] = []
    for x, y in re.findall(r'\\pos\((-?\d+),(-?\d+)\)', ass_text):
        points.append((int(x), int(y)))
    for x1, y1, x2, y2 in re.findall(r'\\move\((-?\d+),(-?\d+),(-?\d+),(-?\d+)', ass_text):
        # Skip off-screen slide-in x1 (e.g. nameplate starts at -640), check resting position
        points.append((int(x2), int(y2)))
        if int(x1) >= 0:
            points.append((int(x1), int(y1)))
    return points


def test_variant_export_drops_portrait_only_html_template_when_switched_to_landscape(monkeypatch):
    captured: list[dict] = []

    monkeypatch.setattr(studio_api, 'project_or_404', lambda _pid, _db: None)
    monkeypatch.setattr(studio_api, 'validate_draft', lambda _pid, _draft: None)
    monkeypatch.setattr(
        studio_api.jobs,
        'export',
        lambda project_id, draft, **kwargs: captured.append(
            {'project_id': project_id, 'aspect': draft.aspect, 'kwargs': kwargs}
        ) or {'job_id': 'j1'},
    )

    base_state = {
        'drafts': [
            {
                'id': 'd1',
                'title': 'Landscape re-export',
                'revision': 2,
                'aspect': 'landscape',
                'layout': 'fit',
                'scenes': [{'id': 's1', 'start': 0.0, 'end': 3.0}],
            }
        ],
        'output_variants': [
            {
                'variant_id': 'v1',
                'draft_id': 'd1',
                'strategy_id': 'douyin',
                'draft_revision': 2,
                'html_template': 'editorial',
                'branding': {'outro_enabled': False},
            }
        ],
    }
    monkeypatch.setattr(studio_api.store, 'read', lambda _pid: base_state)

    studio_api.export('p1', 'd1', ExportDraftRequest(revision=2, variant_id='v1'), db=SimpleNamespace())
    assert len(captured) == 1
    assert captured[0]['aspect'] == 'landscape'
    assert 'html_template' not in captured[0]['kwargs']
    assert captured[0]['kwargs']['html_fallback'] == 'aspect_mismatch'
    assert captured[0]['kwargs']['requested_template'] == 'editorial'
    assert captured[0]['kwargs']['brand_outro'] is False

    # Portrait draft keeps its editorial template kwargs
    base_state['drafts'][0]['aspect'] = 'portrait'
    studio_api.export('p1', 'd1', ExportDraftRequest(revision=2, variant_id='v1'), db=SimpleNamespace())
    assert len(captured) == 2
    assert captured[1]['kwargs']['html_template'] == 'editorial'

    # Standalone draft with html_template switched to landscape also records aspect_mismatch fallback
    standalone_state = {
        'drafts': [
            {
                'id': 'd2',
                'title': 'Standalone landscape',
                'revision': 1,
                'aspect': 'landscape',
                'layout': 'fit',
                'html_template': 'editorial',
                'scenes': [{'id': 's1', 'start': 0.0, 'end': 3.0}],
            }
        ],
        'output_variants': [],
    }
    monkeypatch.setattr(studio_api.store, 'read', lambda _pid: standalone_state)
    studio_api.export('p1', 'd2', ExportDraftRequest(revision=1), db=SimpleNamespace())
    assert len(captured) == 3
    assert 'html_template' not in captured[2]['kwargs']
    assert captured[2]['kwargs'] == {'html_fallback': 'aspect_mismatch', 'requested_template': 'editorial'}


def test_jobs_export_and_render_preserve_aspect_mismatch_telemetry(tmp_path, monkeypatch):
    from backend.services.studio import jobs

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_FLAGS', 'pkg_templates_v1=on')
    root = store.directory('p1')
    root.mkdir(parents=True)
    source = _make_landscape_source(root)
    draft = Draft(
        id='d1',
        title='Landscape fallback telemetry',
        revision=2,
        scenes=[Scene(id='s1', start=0.0, end=0.4)],
        subtitles=False,
        original_audio=False,
        aspect='landscape',
        layout='fit',
    )
    store.write('p1', {'drafts': [draft.model_dump()], 'jobs': [], 'output_variants': []})

    submitted = []
    monkeypatch.setattr(
        jobs,
        'render_executor',
        SimpleNamespace(submit=lambda fn, *args, **kwargs: submitted.append((fn, args, kwargs))),
    )

    queued = jobs.export('p1', draft, html_fallback='aspect_mismatch', requested_template='editorial')
    assert queued['template'] == 'classic'
    assert queued['requested_template'] == 'editorial'
    assert queued['html_fallback'] == 'aspect_mismatch'
    assert 'html_template' not in queued
    assert submitted[0][2]['html_fallback'] == 'aspect_mismatch'
    assert submitted[0][2]['requested_template'] == 'editorial'
    assert 'html_template' not in submitted[0][2]

    result = render_draft(
        'p1',
        source,
        draft,
        'job-fallback-aspect',
        lambda _p: None,
        html_fallback='aspect_mismatch',
        requested_template='editorial',
        features={'pkg_templates_v1': True},
    )
    assert result['template'] == 'classic'
    assert result['template_render']['outcome'] == 'skipped'
    assert result['template_render']['downgrade_reason'] == 'aspect_mismatch'
    assert result['template_render']['requested_template'] == 'editorial'

    flag_off = render_draft(
        'p1',
        source,
        draft,
        'job-fallback-flag-off',
        lambda _p: None,
        html_fallback='aspect_mismatch',
        requested_template='editorial',
        features={'pkg_templates_v1': False},
    )
    assert flag_off['template'] == 'classic'
    assert flag_off['template_render']['downgrade_reason'] == 'flag_off'
    assert flag_off['template_render']['outcome'] == 'completed'


@pytest.mark.parametrize('aspect', ['landscape', 'original'])
def test_render_draft_skips_portrait_html_overlay_on_landscape_frame(tmp_path, monkeypatch, aspect):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    root = store.directory('p1')
    root.mkdir(parents=True)
    source = _make_landscape_source(root)

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError('prepare_overlay must not run for mismatched non-portrait frames')

    monkeypatch.setattr(html, 'prepare_overlay', fail_if_called)

    packaging = Packaging(
        version=2,
        template='interview_zh',
        style='classic',
        audience_language='zh',
        cues=[PackagingCue(start=0.0, end=0.5, text='这是一段用于验证横屏导出字幕不会拉伸溢出的测试字幕')],
    )
    draft = Draft(
        id='d1',
        title='Landscape Test',
        scenes=[Scene(id='s1', start=0.0, end=0.5)],
        subtitles=True,
        original_audio=False,
        aspect=aspect,
        layout='fit',
        packaging=packaging,
    )
    result = render_draft(
        'p1',
        source,
        draft,
        f'job-{aspect}',
        lambda _p: None,
        html_template='editorial',
        features={'pkg_templates_v1': True},
    )

    assert result['template'] == 'classic'
    assert result['template_render']['downgrade_reason'] == 'aspect_mismatch'
    assert result['template_render']['outcome'] == 'skipped'
    assert result['template_render']['requested_template'] == 'editorial'
    assert result['width'] > result['height']
    out_w, out_h = _probe_size(root / 'output' / 'studio' / f'job-{aspect}.mp4')
    assert out_w > out_h


def test_render_draft_still_reports_flag_off_before_aspect_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    root = store.directory('p1')
    root.mkdir(parents=True)
    source = _make_landscape_source(root)

    draft = Draft(
        id='d1',
        title='Flag Off',
        scenes=[Scene(id='s1', start=0.0, end=0.4)],
        subtitles=False,
        original_audio=False,
        aspect='landscape',
        layout='fit',
    )
    result = render_draft(
        'p1',
        source,
        draft,
        'job-flag-off',
        lambda _p: None,
        html_template='editorial',
        features={'pkg_templates_v1': False},
    )
    assert result['template'] == 'classic'
    assert result['template_render']['downgrade_reason'] == 'flag_off'


@pytest.mark.parametrize(
    ('template', 'style', 'lang'),
    [
        ('interview_zh', 'classic', 'zh'),
        ('interview_zh', 'boxed', 'zh'),
        ('interview_zh', 'spotlight', 'zh'),
        ('podcast_en', 'boxed', 'en'),
        ('podcast_en', 'cinematic', 'en'),
        ('podcast_en', 'pop', 'en'),
    ],
)
def test_packaging_render_non_portrait_coordinates_stay_in_bounds(template, style, lang):
    scenes = [Scene(id='s1', start=0.0, end=6.0)]
    packaging = Packaging(
        version=2,
        template=template,
        style=style,
        audience_language=lang,
        cues=[
            PackagingCue(
                start=0.5,
                end=4.5,
                text='This is a long subtitle line designed to test horizontal wrapping cleanly',
                original='Original bilingual subtitle line for landscape scaling check',
            )
        ],
        speakers=[PackagingSpeaker(at=0.5, name='Speaker Name', role='Host')],
        tags=[PackagingMark(at=1.0, text='Key Takeaway')],
        highlights=[PackagingMark(at=1.0, text='subtitle')],
    )

    ass = packaging_render.scene_ass(packaging, scenes, 0, layout='fit', width=1920, height=1080)
    assert 'PlayResX: 1920' in ass
    assert 'PlayResY: 1080' in ass
    points = _coords_from_ass(ass)
    assert points
    for x, y in points:
        assert 0 <= x <= 1920, f'x={x} out of 1920 frame for {template}/{style}'
        assert 0 <= y <= 1080, f'y={y} out of 1080 frame for {template}/{style}'
    assert '\\pos(960,' in ass or '\\move(960,' in ass

    # Portrait output remains 1080x1920 and centered at 540
    portrait_ass = packaging_render.scene_ass(packaging, scenes, 0, layout='fit', width=1080, height=1920)
    assert 'PlayResX: 1080' in portrait_ass
    assert 'PlayResY: 1920' in portrait_ass
    assert '\\pos(540,' in portrait_ass or '\\move(540,' in portrait_ass


@pytest.mark.parametrize(('width', 'height'), [(160, 90), (320, 180), (720, 720)])
def test_packaging_render_small_non_portrait_nameplate_stays_in_bounds(width, height):
    scenes = [Scene(id='s1', start=0.0, end=6.0)]
    packaging = Packaging(
        version=2,
        template='interview_zh',
        style='classic',
        audience_language='zh',
        cues=[PackagingCue(start=0.5, end=4.5, text='测试小分辨率横屏字幕')],
        speakers=[PackagingSpeaker(at=0.5, name='Speaker Name', role='Host')],
    )
    ass = packaging_render.scene_ass(packaging, scenes, 0, layout='fit', width=width, height=height)
    assert f'PlayResX: {width}' in ass
    assert f'PlayResY: {height}' in ass
    for x, y in _coords_from_ass(ass):
        assert 0 <= x <= width, f'x={x} out of {width}'
        assert 0 <= y <= height, f'y={y} out of {height}'
    bar_match = re.search(r'PlateBar,,0,0,0,,\{\\an7\\move\(-?\d+,(\d+),(\d+),(\d+),.*?m 0 0 l (\d+) 0 \4 (\d+) 0 \5', ass)
    assert bar_match is not None
    bar_y, bar_x, _, bar_w, bar_h = (int(v) for v in bar_match.groups())
    assert 0 <= bar_x and bar_x + bar_w <= width
    assert 0 <= bar_y and bar_y + bar_h <= height
    role_match = re.search(r'PlateRole,,0,0,0,,\{\\an7\\move\(-?\d+,(\d+),(\d+),(\d+),', ass)
    assert role_match is not None
    role_y, role_x, _ = (int(v) for v in role_match.groups())
    assert 0 <= role_x <= width
    assert 0 <= role_y <= height


def test_scene_video_graph_window_layout_does_not_force_portrait_canvas_on_landscape(tmp_path):
    scene = Scene(id='s1', start=0.0, end=2.0)
    draft = Draft(
        id='d1',
        title='Window Landscape',
        scenes=[scene],
        aspect='landscape',
        layout='window',
    )
    ass_path = tmp_path / '0.ass'
    ass_path.write_text('[Script Info]\n', encoding='utf-8')
    graph, label = packaging_render.scene_video_graph(draft, scene, 0, ass_path, 1920, 1080)
    assert label == 'packaged'
    assert '1080x1920' not in graph
    assert '1920' in graph and '1080' in graph


def test_editorial_css_bounds_caption_and_accent_span_overflow():
    css = (TEMPLATE_DIR / 'style.css').read_text(encoding='utf-8')
    acc_block = css.split('#zh .p.acc {', 1)[1].split('}', 1)[0]
    assert 'max-width: 100%;' in acc_block
    assert 'overflow-wrap: anywhere;' in acc_block
    zh_block = css.split('#zh {', 1)[1].split('}', 1)[0]
    assert 'max-width: 100%;' in zh_block
    assert 'font-size: 52px;' in zh_block


def test_editorial_js_respects_douyin_right_rail_and_centers_pop_origin():
    node = shutil.which('node')
    if not node:
        pytest.skip('node binary not installed')

    script = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');

function makeNode(id) {
  let _html = '';
  let _text = '';
  const style = {};
  return {
    id,
    style,
    children: [],
    get innerHTML() { return _html; },
    set innerHTML(v) { _html = String(v); _text = _html.replace(/<[^>]+>/g, ''); },
    get textContent() { return _text; },
    set textContent(v) { _text = String(v); },
    get scrollWidth() {
      const size = parseFloat(style.fontSize) || (id === 'zh' ? 52 : 36);
      return Math.round(_text.length * size * 0.9);
    },
  };
}

function runWithSafeArea(safeArea) {
  const nodes = {};
  for (const id of ['h-l', 'kick', 'trk', 'f-l', 'cap', 'zh', 'en', 'gloss', 'num']) {
    nodes[id] = makeNode(id);
  }
  const sandbox = {
    window: {},
    document: {
      getElementById: (id) => nodes[id] || null,
      fonts: { check: () => true },
    },
    getComputedStyle: () => ({ webkitTextStrokeWidth: '0px' }),
  };
  sandbox.window = sandbox;
  vm.runInNewContext(code, sandbox);
  sandbox.setData({
    fps: 30,
    safe_area: safeArea,
    moments: [{
      t0: 0,
      t1: 3,
      zh: [{ s: '这是一段接近边界的中文长字幕测试内容', t0: 0, t1: 3, key: false, acc: false }],
      en: [{ w: 'Long', t0: 0, t1: 1 }, { w: 'subtitle', t0: 1, t1: 2 }, { w: 'line', t0: 2, t1: 3 }],
    }],
  });
  sandbox.renderFrame(0.05);
  return {
    capRight: nodes.cap.style.right,
    zhFont: nodes.zh.style.fontSize,
    zhOrigin: nodes.zh.style.transformOrigin,
    rects: sandbox.occupiedRects(0.5),
  };
}

const douyin = runWithSafeArea('douyin');
const xhs = runWithSafeArea('xiaohongshu');
console.log(JSON.stringify({ douyin, xhs }));
"""
    raw = subprocess.check_output(
        [node, '-e', script, str(TEMPLATE_DIR / 'template.js')],
        text=True,
    )
    data = json.loads(raw)

    assert data['douyin']['capRight'] == '140px'
    assert data['xhs']['capRight'] == '60px'
    assert data['douyin']['zhOrigin'] == '50% 60%'
    assert data['xhs']['zhOrigin'] == '50% 60%'

    douyin_sub = next(r for r in data['douyin']['rects'] if r['slot'] == 'subtitle')
    xhs_sub = next(r for r in data['xhs']['rects'] if r['slot'] == 'subtitle')
    assert douyin_sub['w'] == 880
    assert xhs_sub['w'] == 960

"""Unit & integration tests for Packaging Engine v2 (variables, ACMotion) and In-App AI Style Cloner."""
from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from backend.services.studio.templates import catalog, cloner, registry, user_vars
from backend.services.studio.templates.spec import TemplateVariableSpec


def test_template_variable_spec_and_user_vars_persistence(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    bp = cloner.StyleBlueprint(
        name_zh='霓虹穿影',
        name_en='Neon Depth',
        accent_color='#2d6bff',
        depth_enabled=True,
        grain_enabled=False,
        font_scale='M',
    )
    tpl_dir = cloner.synthesize_template_dir('neon_depth_test', bp, tmp_path / 'neon_depth_test')
    spec = registry.load_folder(tpl_dir)
    assert len(spec.variables) == 4
    assert spec.default_vars() == {
        'accent_color': '#2D6BFF',
        'font_scale': 'M',
        'depth_enabled': True,
        'grain_enabled': False,
    }
    assert spec.base.subject_layer is True
    assert spec.overlay.back_entry == 'back.html'

    # Persist overrides + verify invalid values are safely ignored
    merged = user_vars.write_user_vars(
        spec,
        {'accent_color': '#34D399', 'font_scale': 'L', 'grain_enabled': True, 'accent_color_bad': 'oops', 'unknown': 1},
        user_root=tmp_path / 'templates',
    )
    assert merged['accent_color'] == '#34D399'
    assert merged['font_scale'] == 'L'
    assert merged['grain_enabled'] is True
    assert merged['depth_enabled'] is True

    # Reload from disk
    again = user_vars.resolved_vars(spec, user_root=tmp_path / 'templates')
    assert again == merged


def test_variable_spec_rejects_invalid_color():
    with pytest.raises(Exception):
        TemplateVariableSpec(
            key='accent_color',
            kind='color',
            label={'zh': '颜色', 'en': 'Color'},
            default='not-a-hex',
        )


def test_clone_refine_revert_save_and_export_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    user_root = tmp_path / 'templates'

    def fake_vision(content):
        return {
            'name_zh': '金句跳词',
            'name_en': 'Gold Pop',
            'desc_zh': '高对比亮黄跳词风格',
            'desc_en': 'High-contrast gold kinetic caption style',
            'accent_color': '#FFE548',
            'caption_motion': 'karaoke_pill',
            'header_style': 'pill_hook',
            'depth_enabled': False,
        }

    job = cloner.start_clone_job(
        prompt_hint='亮黄跳词风格',
        depth_mode='off',
        render_preview=False,
        vision_caller=fake_vision,
        sync_run=True,
    )
    assert job['status'] == 'ready'
    assert job['revision'] == 1
    assert job['can_undo'] is False
    assert job['blueprint']['accent_color'] == '#FFE548'

    # Refine via variable override (0-token)
    r2 = cloner.refine_clone_job(
        job['job_id'],
        variable_overrides={'accent_color': '#34D399', 'font_scale': 'L'},
        render_preview=False,
    )
    assert r2['revision'] == 2
    assert r2['can_undo'] is True
    assert r2['blueprint']['accent_color'] == '#34D399'
    assert r2['blueprint']['font_scale'] == 'L'

    # Undo back to revision 1
    rev1 = cloner.revert_clone_job(job['job_id'], render_preview=False)
    assert rev1['revision'] == 1
    assert rev1['can_undo'] is False
    assert rev1['blueprint']['accent_color'] == '#FFE548'

    # Save into user_templates
    saved = cloner.save_clone_job(
        job['job_id'],
        name_zh='我的金句',
        name_en='My Gold',
        user_root=user_root,
    )
    tid = saved['installed']
    assert (user_root / tid / 'template.yaml').is_file()
    loaded = registry.get_loaded(tid, user_root=user_root)
    assert loaded is not None
    assert loaded.spec.name.zh == '我的金句'
    assert loaded.spec.name.en == 'My Gold'

    # Export as .zip and verify valid archive structure + re-importable via catalog
    fname, zbytes = cloner.export_template_zip(tid, user_root=user_root)
    assert fname.endswith('.zip')
    with zipfile.ZipFile(BytesIO(zbytes)) as zf:
        names = set(zf.namelist())
        assert f'{tid}/template.yaml' in names
        assert f'{tid}/ac-template-sdk.js' in names
        assert f'{tid}/template.js' in names

    # Re-import into a fresh isolated user_root
    other_root = tmp_path / 'other_user_templates'
    reimported = catalog.install_from_archive(zbytes, source_url='local-upload', user_root=other_root)
    assert reimported.spec.id == tid


def test_packaged_desktop_bundle_finds_sdk_example_and_ytdlp_without_repo_root(tmp_path, monkeypatch):
    """Installed desktop bundles ship only backend/ (no templates-catalog/ or global yt-dlp)."""
    repo_root = Path(__file__).resolve().parents[2]
    bundled_sdk = repo_root / 'backend' / 'assets' / 'templates' / '_shared' / 'ac-template-sdk.js'
    catalog_sdk = repo_root / 'templates-catalog' / '_shared' / 'ac-template-sdk.js'
    assert bundled_sdk.is_file()
    assert bundled_sdk.read_bytes() == catalog_sdk.read_bytes()

    # Shipping registry must skip _shared cleanly.
    shipping = registry.load_shipping()
    assert '_shared' not in shipping and 'editorial' in shipping

    # Simulate installed app where get_project_root() has no templates-catalog/ directory.
    monkeypatch.setattr(cloner, 'get_project_root', lambda: tmp_path)
    assert cloner._shared_sdk_path() == bundled_sdk
    assert cloner._example_source_video().is_file()

    # Packaged desktop app without global yt-dlp on PATH falls back to python -m yt_dlp.
    monkeypatch.setattr(cloner.shutil, 'which', lambda _name: None)
    cmd = cloner._ytdlp_cmd()
    assert cmd[-2:] == ['-m', 'yt_dlp']


def test_shared_sdk_labels_support_japanese_and_international_fallback():
    import json
    import shutil
    import subprocess

    node = shutil.which('node')
    assert node, 'node is required to evaluate ac-template-sdk.js'
    repo_root = Path(__file__).resolve().parents[2]
    sdk = repo_root / 'backend' / 'assets' / 'templates' / '_shared' / 'ac-template-sdk.js'
    script = (
        f'const fs = require("fs"); const vm = require("vm");'
        f'const ctx = {{ window: {{}} }}; ctx.globalThis = ctx; ctx.window = ctx;'
        f'vm.runInNewContext(fs.readFileSync({json.dumps(str(sdk))}, "utf8"), ctx);'
        f'console.log(JSON.stringify({{'
        f'  zh: ctx.ACTemplate.labels({{ audience_language: "zh" }}),'
        f'  en: ctx.ACTemplate.labels({{ audience_language: "en" }}),'
        f'  ja: ctx.ACTemplate.labels({{ audience_language: "ja" }}),'
        f'  ko: ctx.ACTemplate.labels({{ audience_language: "ko" }}),'
        f'  legacy: ctx.ACTemplate.labels({{}})'
        f'}}));'
    )
    out = subprocess.check_output([node, '-e', script], text=True)
    res = json.loads(out)
    assert res['zh']['host'] == '主持人：'
    assert res['en']['host'] == 'Host: '
    assert res['ja']['host'] == '司会：'
    assert res['ja']['guest'] == 'ゲスト：'
    assert res['ko'] == res['en']
    assert res['legacy'] == res['zh']


def test_pack_template_archive_bundles_shared_and_rejects_collision(tmp_path: Path) -> None:
    import io
    import zipfile
    from backend.services.studio.templates import cloner

    root = tmp_path / 'catalog'
    shared = root / '_shared'
    shared.mkdir(parents=True)
    (shared / 'ac-svg-kit.js').write_text('window.ACSvgKit = {};', encoding='utf-8')
    tpl = root / 'demo_tpl'
    tpl.mkdir()
    (tpl / 'index.html').write_text('<script src="../_shared/ac-svg-kit.js"></script>', encoding='utf-8')

    raw = cloner.pack_template_archive(tpl)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = set(zf.namelist())
        assert {'demo_tpl/index.html', 'demo_tpl/ac-svg-kit.js'} <= names
        assert './ac-svg-kit.js' in zf.read('demo_tpl/index.html').decode('utf-8')

    (tpl / 'ac-svg-kit.js').write_text('window.ACSvgKit = {conflict: true};', encoding='utf-8')
    with pytest.raises(ValueError, match='Shared asset collision'):
        cloner.pack_template_archive(tpl)


def test_reference_caption_geometry_survives_clone(tmp_path):
    raw = dict(caption_y=0.56, caption_px=91, caption_paint='line_box',
               uppercase=True, text_color='#111111', accent_color='#ffca00',
               caption_motion='kinetic_slam', caption_rows=2)
    bp = cloner.infer_blueprint(frames=[], vision_caller=lambda _: raw)
    assert bp.caption_paint == 'line_box'
    assert bp.header_style == 'none'
    dest = cloner.synthesize_template_dir('geometry', bp, tmp_path / 'geometry')
    spec = registry.load_folder(dest)
    assert spec.caption_layout.font_px == 91
    js = (dest / 'template.js').read_text()
    assert '"captionPaint": "line_box"' in js
    assert '"captionY": 0.56' in js


def test_clone_capture_key_tracks_motion_and_preserves_whole_line(tmp_path):
    import subprocess

    bp = cloner.StyleBlueprint(vignette_strength=0, caption_y=.41, caption_paint='line_box', caption_motion='kinetic_slam',
                               uppercase=True, text_color='#111111', accent_color='#FFCC00')
    dest = cloner.synthesize_template_dir('motion', bp, tmp_path / 'motion')
    script = """
    const fs = require('fs'), vm = require('vm'), assert = require('assert');
    const stage = {};
    const ctx = {document: {getElementById: () => stage, createElement: () => ({
      getContext: () => ({measureText: s => ({width: s.length * 30})})
    })}};
    ctx.window = ctx;
    for (const name of ['ac-template-sdk.js', 'template.js'])
      vm.runInNewContext(fs.readFileSync(name, 'utf8'), ctx);
    ctx.setData({audience_language:'en', kicker:'LIVE',
      moments:[{t0:0,t1:1,zh:[{s:'Once you <start>'}]}]});
    assert.notStrictEqual(ctx.renderFrame(0), ctx.renderFrame(.08));
    assert.strictEqual(ctx.renderFrame(.7), ctx.renderFrame(.75));
    const svg = stage.innerHTML;
    assert(svg.includes('translate(540,1075)'));
    assert(svg.includes('fill="#FFCC00"'));
    assert.strictEqual((svg.match(/<rect /g)||[]).length, 1);
    assert(svg.includes('&lt;START&gt;') && !svg.includes('LIVE'));
    """
    subprocess.run(['node', '-e', script], cwd=dest, check=True)


def test_clone_calibration_needs_consistent_evidence(tmp_path):
    from PIL import Image, ImageDraw
    from backend.services.studio.templates.cloner_parts.geometry import calibrate_caption

    bp = cloner.StyleBlueprint(caption_y=.5, caption_px=48, uppercase=True)
    frames = []
    for i in range(3):
        image = Image.new('RGB', (360, 640), 'black')
        draw = ImageDraw.Draw(image)
        for x in range(70, 290, 24):
            draw.rectangle((x, 312, x + 9, 329), fill='white')
        path = tmp_path / f'{i}.png'
        image.save(path)
        frames.append(path)
    assert calibrate_caption(bp, frames[:2]) == bp
    assert calibrate_caption(bp, frames).caption_px == 75
    salvaged = cloner._safe_validate_blueprint({'caption_y': -1, 'caption_px': 500, 'caption_paint': 'white_box'})
    assert salvaged.caption_y == .75 and salvaged.caption_px == 50
    assert salvaged.caption_paint == 'white_box'


def test_pill_hook_ignores_stray_live_kicker_and_blur_in_digest_tracks_opacity(tmp_path):
    """P0-3 & P1-2: pill_hook never invents LIVE from kicker; blur_in opacity changes bust capture_changed cache."""
    import asyncio
    import json
    import subprocess
    from backend.services.studio import packaging_html

    bp = cloner.StyleBlueprint(
        vignette_strength=0,
        header_style='pill_hook',
        caption_paint='white_box',
        caption_motion='blur_in',
        tilt_deg=-4,
        text_color='#111111',
        accent_color='#FFCC00',
    )
    dest = cloner.synthesize_template_dir('pill_and_blur', bp, tmp_path / 'pill_and_blur')
    script = """
    const fs = require('fs'), vm = require('vm'), assert = require('assert');
    const stage = {};
    const ctx = {document: {getElementById: () => stage, createElement: () => ({
      getContext: () => ({measureText: s => ({width: s.length * 24})})
    })}};
    ctx.window = ctx;
    for (const name of ['ac-template-sdk.js', 'template.js'])
      vm.runInNewContext(fs.readFileSync(name, 'utf8'), ctx);

    // 1. With kicker='LIVE' and no title_lines, pill_hook must not emit LIVE.
    ctx.setData({audience_language:'en', kicker:'LIVE', title_lines:[],
      moments:[{t0:0,t1:1,zh:[{s:'Hello world'}]}]});
    const d0 = ctx.renderFrame(0.0);
    const d1 = ctx.renderFrame(0.12);
    const d2 = ctx.renderFrame(0.7);
    const d3 = ctx.renderFrame(0.75);
    assert(!stage.innerHTML.includes('LIVE'), 'pill_hook must not invent LIVE from kicker');
    assert(stage.innerHTML.includes('rotate(-4)'), 'tilt_deg must be rendered');
    assert(stage.innerHTML.includes('fill="#FFFFFF"'), 'white_box strip must be rendered');
    assert.notStrictEqual(d0, d1, 'blur_in opacity transition must change frame digest');
    assert.strictEqual(d2, d3, 'steady-state frames should share identical digest');

    // 2. With title_lines=['Learning'] and kicker='LIVE', pill_hook renders Learning, not LIVE.
    ctx.setData({audience_language:'en', kicker:'LIVE', title_lines:['Learning'],
      moments:[{t0:0,t1:1,zh:[{s:'Hello world'}]}]});
    ctx.renderFrame(0.5);
    assert(stage.innerHTML.includes('Learning') && !stage.innerHTML.includes('LIVE'));
    console.log(JSON.stringify([d0, d1, d2, d3]));
    """
    out = subprocess.check_output(['node', '-e', script], cwd=dest, text=True)
    digests = json.loads(out)

    # Verify packaging_html.capture_changed actually captures the opacity transition and deduplicates steady frames.
    captured_indices: list[int] = []

    async def fake_render(_ordinal, t_sec):
        idx = min(len(digests) - 1, round(t_sec * 10))
        return digests[idx]

    async def fake_shoot(_ordinal, idx):
        captured_indices.append(idx)
        return b'png'

    frames = asyncio.run(packaging_html.capture_changed(4, 10, fake_render, fake_shoot, pages=1))
    assert captured_indices == [0, 1, 2]
    assert [f['count'] for f in frames] == [1, 1, 2]


def test_infer_blueprint_raises_on_vision_failure_instead_of_silent_default(tmp_path):
    """P1-3: Vision LLM failures must raise UserFacingError rather than silently returning a default blueprint."""
    from backend.core.failure_codes import UserFacingError

    frame = tmp_path / 'f0.jpg'
    frame.write_bytes(b'\xff\xd8\xff\xd9')

    def boom(_content):
        raise RuntimeError('upstream 500')

    with pytest.raises(UserFacingError):
        cloner.infer_blueprint(frames=[frame], prompt_hint='yellow box', vision_caller=boom)


def test_refine_font_scale_rescales_caption_px_and_rendered_font_size(tmp_path, monkeypatch):
    """Refining font_scale (M -> L -> S) must rescale caption_px proportionally so preview/export actually changes."""
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))

    job = cloner.start_clone_job(
        prompt_hint='bold yellow',
        depth_mode='off',
        render_preview=False,
        vision_caller=lambda _c: {'caption_px': 70, 'font_scale': 'M'},
        sync_run=True,
    )
    assert job['blueprint']['caption_px'] == 70
    assert job['blueprint']['font_scale'] == 'M'

    larger = cloner.refine_clone_job(job['job_id'], variable_overrides={'font_scale': 'L'}, render_preview=False)
    assert larger['blueprint']['font_scale'] == 'L'
    assert larger['blueprint']['caption_px'] == round(70 * 1.15)

    smaller = cloner.refine_clone_job(job['job_id'], variable_overrides={'font_scale': 'S'}, render_preview=False)
    assert smaller['blueprint']['font_scale'] == 'S'
    assert smaller['blueprint']['caption_px'] == round(larger['blueprint']['caption_px'] * (0.88 / 1.15))

    reverted = cloner.revert_clone_job(job['job_id'], render_preview=False)
    assert reverted['blueprint']['font_scale'] == 'L'
    assert reverted['blueprint']['caption_px'] == larger['blueprint']['caption_px']


def test_auto_match_embeds_font_and_rejects_one_frame(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(cloner._BACKEND_ROOT / 'assets/fonts/Poppins-Bold.ttf'), 24)
    frames, samples = [], []
    for i, text in enumerate(('Build better', 'Fresh ideas', 'Think again')):
        im = Image.new('RGB', (360, 640), 'black')
        ImageDraw.Draw(im).text((180, 320), text, fill='white', font=font, anchor='mm')
        f = tmp_path / f'{i}.png'
        im.save(f)
        frames.append(f)
        samples.append(dict(frame=i + 1, line=text, box=[round(v * 1000 / d) for v, d in zip(im.getbbox(), (360, 640, 360, 640))]))
    raw = dict(letter_samples=samples, caption_px=50, caption_y=0.5, caption_paint='plain')
    bp = cloner.infer_blueprint(frames=frames, vision_caller=lambda _: raw)
    assert bp.matched_face == 'poppins700'
    assert abs(bp.caption_px - 72) <= 5
    dest = cloner.synthesize_template_dir('test_fit', bp, tmp_path / 'test_fit')
    assert (dest / 'fonts/Poppins-Bold.ttf').is_file()
    assert (dest / 'fonts/Poppins-OFL.txt').is_file()
    assert 'font-weight:700' in (dest / 'style.css').read_text(encoding='utf-8')
    assert not cloner.infer_blueprint(frames=frames[:1], vision_caller=lambda _: raw).matched_face


def test_highlight_paging_preserves_spaces_for_latin_words():
    from backend.services.studio.overlay_fill import _phrases

    assert _phrases('Once you start', 6, 'start') == ['Once you', 'start']
    assert _phrases('Once you start', 4, 'you') == ['Once', 'you', 'start']


def test_clone_new_copy_drives_emoji_highlight_and_angle(tmp_path):
    """V3: angle_pattern, glow, hl highlight, and data-driven moment.emoji work; hardcoded word->emoji overfitting is gone."""
    import subprocess

    bp = cloner.StyleBlueprint(
        emoji_position='below',
        angle_pattern=[-4, 2],
        caption_paint='highlight',
        emphasis_scale=1.1,
        glow_px=6,
    )
    dest = cloner.synthesize_template_dir('auto_fx', bp, tmp_path / 'auto_fx')
    script = """
    const fs = require('fs'), vm = require('vm'), assert = require('assert');
    const stage = {};
    const ctx = {document:{getElementById:()=>stage, createElement:()=>({
       getContext:()=>({measureText:s=>({width:s.length*28})})
    })}};
    ctx.window=ctx;
    for (const f of ['ac-template-sdk.js','template.js'])
      vm.runInNewContext(fs.readFileSync(f,'utf8'),ctx);
    ctx.setData({audience_language:'en', moments:[
      {t0:0,t1:1,zh:[{s:'sell me this pen?',hl:'sell'}]},
      {t0:1,t1:2,zh:[{s:'reading books'}]},
      {t0:2,t1:3,emoji:'🎯',zh:[{s:'focus on craft'}]}]});
    ctx.renderFrame(.2);
    assert(stage.innerHTML.includes('rotate(-4)'));
    assert(stage.innerHTML.includes('drop-shadow(0 0 6px'));
    assert(/fill="#FFE548"[^>]+>sell<[/]text>/.test(stage.innerHTML));
    ctx.renderFrame(1.3);
    assert(stage.innerHTML.includes('rotate(2)'));
    assert(!stage.innerHTML.includes('📚'), 'must not hardcode word->emoji overfitting');
    ctx.renderFrame(2.2);
    assert(stage.innerHTML.includes('🎯'), 'explicit data-driven moment.emoji renders cleanly');
    """
    subprocess.run(['node', '-e', script], cwd=dest, check=True)


def test_v3_orthogonal_caption_spec_normalizes_legacy_blueprint():
    """V3 L1: legacy flat StyleBlueprint JSON auto-normalizes into the 7-axis orthogonal CaptionStyleSpec."""
    legacy_payload = {
        'name_zh': '复古黄底',
        'name_en': 'Retro Yellow',
        'accent_color': '#ffca00',
        'text_color': '#111111',
        'caption_y': 0.62,
        'caption_px': 86,
        'caption_paint': 'line_box',
        'uppercase': True,
        'caption_motion': 'kinetic_slam',
        'glow_px': 0,
        'angle_pattern': [-3, 3],
    }
    bp = cloner.StyleBlueprint.model_validate(legacy_payload).normalized()
    spec = bp.resolved_caption_spec()
    assert isinstance(spec, cloner.CaptionStyleSpec)
    assert spec.font.size_px == 86
    assert spec.fill.text_color == '#111111'
    assert spec.fill.accent_color == '#FFCA00'
    assert spec.fill.uppercase is True
    assert spec.stroke.width_px == 0  # box backdrop suppresses outline
    assert spec.glow.enabled is False
    assert spec.backdrop.mode == 'line'
    assert spec.backdrop.color == '#FFCA00'
    assert spec.geometry.anchor_y == 0.62
    assert spec.geometry.angle_pattern == 'alternating'
    assert spec.geometry.angles == [-3, 3]
    assert spec.motion.entry == 'slam'
    assert spec.motion.emphasis_mode == 'none'


def test_v3_cjk_offline_font_fitting_routes_to_cjk_pool_and_embeds_font(tmp_path):
    """V3 L2: CJK reference frames route to the OFL CJK candidate pool and embed the matched font + OFL."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(cloner._BACKEND_ROOT / 'assets/fonts/NotoSerifSC.ttf'), 26)
    font.set_variation_by_axes([700])
    frames, samples = [], []
    for i, text in enumerate(('深度思考与成长', '复利改变未来', '认知决定格局')):
        im = Image.new('RGB', (360, 640), 'black')
        ImageDraw.Draw(im).text((180, 420), text, fill='white', font=font, anchor='mm')
        f = tmp_path / f'cjk_{i}.png'
        im.save(f)
        frames.append(f)
        samples.append(
            dict(
                frame=i + 1,
                line=text,
                box=[round(v * 1000 / d) for v, d in zip(im.getbbox(), (360, 640, 360, 640))],
            )
        )
    raw = dict(letter_samples=samples, caption_px=64, caption_y=0.66, caption_paint='plain', font_style='serif')
    bp = cloner.infer_blueprint(frames=frames, vision_caller=lambda _: raw)
    assert bp.caption_script == 'cjk'
    assert bp.matched_face.startswith('notoserifsc')
    assert bp.matched_frames == 3
    dest = cloner.synthesize_template_dir('cjk_serif_fit', bp, tmp_path / 'cjk_serif_fit')
    assert (dest / 'fonts/NotoSerifSC.ttf').is_file()
    assert (dest / 'fonts/NotoSerifSC-OFL.txt').is_file()
    assert 'ACMatch' in (dest / 'style.css').read_text(encoding='utf-8')


def test_v3_pixel_color_eyedropper_calibrates_drifted_text_and_backdrop_colors(tmp_path):
    """V3 L2: calibrate_colors pulls drifted LLM hex guesses back to real sampled subtitle pixels."""
    from PIL import Image, ImageDraw
    from backend.services.studio.templates.cloner_parts.geometry import calibrate_colors

    frames = []
    samples = []
    for i in range(2):
        im = Image.new('RGB', (360, 640), '#1E2430')
        draw = ImageDraw.Draw(im)
        # Solid yellow plate (#FFCA00) with dark ink bars (#141414)
        draw.rectangle((40, 360, 320, 420), fill='#FFCA00')
        for x in range(60, 300, 22):
            draw.rectangle((x, 376, x + 10, 404), fill='#141414')
        p = tmp_path / f'color_{i}.png'
        im.save(p)
        frames.append(p)
        samples.append({'frame': i + 1, 'box': [110, 560, 890, 656]})

    bp = cloner.StyleBlueprint(
        caption_paint='line_box',
        caption_y=0.61,
        accent_color='#FFE84A',  # drifted from #FFCA00
        text_color='#2C2C2C',  # drifted from #141414
    )
    calibrated = calibrate_colors(bp, frames, samples)
    assert calibrated.accent_color == '#FFCA00'
    assert calibrated.text_color == '#141414'


def test_v3_dual_aspect_landscape_16x9_and_portrait_9x16_rendering(tmp_path):
    """V3 L2: synthesized template adapts cleanly to both 16:9 landscape and 9:16 portrait canvases."""
    import subprocess

    bp = cloner.StyleBlueprint(
        vignette_strength=0,
        caption_y=0.82,
        caption_px=56,
        caption_paint='plain',
        caption_motion='spring_pop',
    )
    dest = cloner.synthesize_template_dir('dual_aspect', bp, tmp_path / 'dual_aspect')
    script = """
    const fs = require('fs'), vm = require('vm'), assert = require('assert');
    const stage = {};
    const ctx = {document:{getElementById:()=>stage, createElement:()=>({
      getContext:()=>({measureText:s=>({width:s.length*24})})
    })}};
    ctx.window = ctx;
    for (const f of ['ac-template-sdk.js', 'template.js'])
      vm.runInNewContext(fs.readFileSync(f, 'utf8'), ctx);

    // 1. Landscape 16:9 (1920x1080)
    ctx.setData({aspect:'landscape', audience_language:'zh', moments:[{t0:0,t1:2,zh:[{s:'横屏知识访谈测试'}]}]});
    ctx.renderFrame(0.5);
    assert(stage.innerHTML.includes('width="1920" height="1080" viewBox="0 0 1920 1080"'));
    assert(stage.innerHTML.includes('translate(960,886)'));

    // 2. Portrait 9:16 (1080x1920)
    ctx.setData({aspect:'portrait', audience_language:'zh', moments:[{t0:0,t1:2,zh:[{s:'竖屏短视频测试'}]}]});
    ctx.renderFrame(0.5);
    assert(stage.innerHTML.includes('width="1080" height="1920" viewBox="0 0 1080 1920"'));
    assert(stage.innerHTML.includes('translate(540,1574)'));
    """
    subprocess.run(['node', '-e', script], cwd=dest, check=True)

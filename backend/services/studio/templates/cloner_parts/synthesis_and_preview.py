"""Template bundle synthesis, preview rendering, and zip archive packaging for template cloner."""
from __future__ import annotations

import hashlib
import io
import json
import re
import uuid
import zipfile
from pathlib import Path
from typing import Any, Literal

import yaml

from backend.core.failure_codes import UserFacingError
from backend.services.studio.templates.spec import is_valid_template_slug

from .caption_renderer import CAPTION_JS
from .layer_renderer import LAYER_JS


def _cl():
    from backend.services.studio.templates import cloner as m
    return m


def make_unique_slug(name_en: str, *, user_root: Path | None = None) -> str:
    cl = _cl()
    base = cl._SLUG_CLEAN_RE.sub('_', (name_en or 'custom_style').strip().lower()).strip('_')
    if not base or not base[0].isalpha():
        base = 'style_' + (base or 'custom')
    base = base[:24]
    existing = {item.spec.id for item in cl.registry.list_loaded(user_root=user_root)}
    cand = base
    idx = 2
    while cand in existing or not is_valid_template_slug(cand):
        cand = f'{base[:20]}_{idx}'
        idx += 1
    return cand


def _safe_rmtree(path: Path, *, retries: int = 5, ignore_errors: bool = False) -> None:
    """Remove a directory tree, tolerating brief Windows AV / video-player file locks."""
    cl = _cl()
    if not path.exists():
        return
    last_exc: OSError | None = None
    for attempt in range(retries):
        try:
            cl.shutil.rmtree(path)
            return
        except PermissionError as exc:
            last_exc = exc
        except OSError as exc:
            if getattr(exc, 'winerror', None) not in {5, 32, 33, 145}:
                if ignore_errors:
                    return
                raise
            last_exc = exc
        cl.time.sleep(0.08 * (attempt + 1))
    if ignore_errors:
        cl.shutil.rmtree(path, ignore_errors=True)
        return
    if last_exc is not None:
        raise last_exc


def _replace_with_retry(src: Path, dest: Path, *, retries: int = 5) -> None:
    """Atomically replace a preview asset on Windows even while a player briefly holds it."""
    cl = _cl()
    if not src.exists():
        return
    last_exc: OSError | None = None
    for attempt in range(retries):
        try:
            cl.os.replace(src, dest)
            return
        except PermissionError as exc:
            last_exc = exc
        except OSError as exc:
            if getattr(exc, 'winerror', None) not in {5, 32, 33}:
                raise
            last_exc = exc
        cl.time.sleep(0.08 * (attempt + 1))
    try:
        src.unlink(missing_ok=True)
    except OSError:
        pass
    if last_exc is not None:
        raise last_exc


def synthesize_template_dir(template_id: str, bp, dest_dir: Path) -> Path:
    """Deterministically generate a security-compliant, ACMotion-powered template directory.

    Accepts ``StyleDocument`` natively as the canonical IR; legacy ``StyleBlueprint`` inputs
    are converted once at the boundary via ``StyleDocument.from_blueprint()``.
    """
    cl = _cl()
    from .style_document import SCALES, SOURCE_FILE, StyleDocument, _ENTRIES, _paint

    if isinstance(bp, StyleDocument):
        document = bp.model_copy(update={'caption': bp.caption.normalized()})
    else:
        document = StyleDocument.from_blueprint(bp.normalized())
    settings = document.settings
    spec = document.caption
    if dest_dir.exists():
        # Refresh in place so an open Windows <video> handle inside preview/ does not trigger
        # PermissionError during refine/revert/save; clean stale non-preview entries safely.
        for child in list(dest_dir.iterdir()):
            if child.name == 'preview':
                continue
            try:
                if child.is_dir():
                    cl._safe_rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
            except OSError:
                pass
    dest_dir.mkdir(parents=True, exist_ok=True)
    cl.shutil.copy2(cl._shared_sdk_path(), dest_dir / 'ac-template-sdk.js')

    (dest_dir / SOURCE_FILE).write_text(document.model_dump_json(indent=2), encoding='utf-8')
    scale_map = SCALES
    # The target is a full-face crop with the eyes near 38% height. A reference
    # framed as a wide shot can otherwise put its chest-level captions over eyes.
    from .font_fit import FACES, ROOT

    face = FACES.get(spec.font.family)
    caption_y = max(0.56, spec.geometry.anchor_y)
    spec_dict: dict[str, Any] = {
        'id': template_id,
        'version': 2,
        'name': {'zh': settings.name_zh, 'en': settings.name_en},
        'fit': {'formats': {'vlog': 1.0, 'sit_down_interview': 0.95, 'podcast_studio': 0.9}, 'needs_face': True},
        'canvas': {'aspects': ['portrait', 'landscape'], 'overlay_px': [1080, 1920], 'fps': 30},
        'base': {
            'framing': 'full_face',
            'face_y': 0.38,
            'head_zone': [240, 1140],
            'zoom': {'mode': 'creep', 'creep': 0.02},
            'transitions': {'broll': 'none', 'max': 0},
            'grade': 'eq=contrast=1.05',
            'picture_layout': 'crop',
            'subject_layer': settings.depth_enabled,
        },
        'overlay': {
            'entry': 'index.html',
            **({'back_entry': 'back.html'} if settings.depth_enabled else {}),
            'slots': {'hook': {'top': 180, 'alt_top': 180}, 'subtitle': {'top': round(caption_y * 1920 - spec.font.size_px / 2), 'max_rows': spec.geometry.max_rows}},
            'safe_area': 'tiktok',
            'limits': {'emphasis_gap_s': 2.0},
        },
        'fields': {'required': ['title_lines', 'cues'], 'optional': ['kicker', 'emphasis', 'speakers']},
        'audio': {'bgm': 'none'},
        'cover': {'layout': 'street_9x16', 'from_overlay': True},
        'caption_layout': {
            'font_px': round(spec.font.size_px / (spec.geometry.max_rows ** 0.5)) if face else spec.font.size_px,
            'inset_px': 84,
            'source_limit': 36,
            'paging_mode': 'phrase',
            'bilingual_align': 'per_cue',
            'strip_speaker_prefix': True,
            'en_key_propagates': False,
            'burn_cover_title': True,
            'content_binding': 'focus_emoji' if settings.emoji_position != 'none' and settings.emoji_policy == 'auto' else 'focus',
            'keep_punctuation': True,
        },
        'meta': {
            'desc': {'zh': settings.desc_zh, 'en': settings.desc_en},
            'tags': ['custom', 'cloned', *(['depth', '3d'] if settings.depth_enabled else [])],
            'category': settings.category,
            'order': 10,
            'package_version': '1.0.0',
            **({'min_app_version': '1.6.3'} if settings.depth_enabled else {}),
            'author': 'My Clone',
            'preview_layout': 'crop',
        },
        'variables': [
            {'key': 'accent_color', 'kind': 'color', 'label': {'zh': '强调色', 'en': 'Accent'}, 'default': spec.fill.accent_color},
            {'key': 'font_scale', 'kind': 'select', 'label': {'zh': '字号', 'en': 'Size'}, 'default': settings.font_scale, 'options': ['S', 'M', 'L']},
            {'key': 'depth_enabled', 'kind': 'boolean', 'label': {'zh': '3D 景深', 'en': '3D Depth'}, 'default': settings.depth_enabled},
            {'key': 'grain_enabled', 'kind': 'boolean', 'label': {'zh': '胶片颗粒', 'en': 'Film Grain'}, 'default': settings.grain_enabled},
        ],
        'qa': {},
    }
    (dest_dir / 'template.yaml').write_text(
        yaml.safe_dump(spec_dict, allow_unicode=True, sort_keys=False),
        encoding='utf-8',
    )

    font_css = {
        'sans': "'PingFang SC', 'Noto Sans SC', 'Helvetica Neue', Arial, sans-serif",
        'serif': "'Songti SC', 'Noto Serif CJK SC', Georgia, serif",
        'condensed': "'Impact', 'PingFang SC', 'Noto Sans SC', sans-serif",
    }[settings.font_style]

    font_rule = preload = ''
    weight = 900
    if face:
        name, weight = face
        license_name = name.split('-')[0].split('.')[0] + '-OFL.txt'
        font_dir = dest_dir / 'fonts'
        font_dir.mkdir(exist_ok=True)
        for asset in (name, license_name):
            cl.shutil.copy2(ROOT / asset, font_dir / asset)
        font_rule = (
            f"@font-face{{font-family:ACMatch;font-weight:{weight};"
            f"src:url('./fonts/{name}') format('truetype');font-display:block}}"
        )
        font_css = "'ACMatch', " + font_css
        preload = f'<span style="position:absolute;opacity:0;font:{weight} 32px ACMatch">Aa中</span>'

    if spec.font.script == 'cjk' or (spec.font.script == 'mixed' and spec.font.family.startswith('noto')):
        for family in sorted({l.family for l in settings.layers} & {'sans', 'serif'}):
            alias = 'ACLayer' + family
            stem = 'Noto' + family.title() + 'SC'
            font_dir = dest_dir / 'fonts'
            font_dir.mkdir(exist_ok=True)
            for suffix in ('.ttf', '-OFL.txt'):
                cl.shutil.copy2(ROOT / (stem + suffix), font_dir / (stem + suffix))
            font_rule += (
                f"@font-face{{font-family:{alias};font-weight:100 900;"
                f"src:url('./fonts/{stem}.ttf') format('truetype');font-display:block}}"
            )
            preload += f'<span style="position:absolute;opacity:0;font:700 32px {alias}">中</span>'

    (dest_dir / 'style.css').write_text(
        '* { box-sizing: border-box; margin: 0; padding: 0; }\n'
        'html, body { width: 100%; height: 100%; overflow: hidden; background: transparent; }\n'
        '#stage { width: 100%; height: 100%; position: relative; }\n' + font_rule,
        encoding='utf-8',
    )
    (dest_dir / 'index.html').write_text(
        '<!doctype html><html lang="zh"><head><meta charset="utf-8"><link rel="stylesheet" href="./style.css"></head>\n'
        '<body>' + preload + '<div id="stage"></div><script src="./ac-template-sdk.js"></script><script src="./template.js"></script></body></html>\n',
        encoding='utf-8',
    )

    caption_motion = _ENTRIES[spec.motion.entry]
    paint = _paint(spec)
    cfg_json = json.dumps({
        'spec': spec.model_dump(mode='json'),
        'weight': spec.font.weight,
        'glow': spec.glow.radius_px if spec.glow.enabled else 0,
        'layers': [layer.model_dump() for layer in settings.layers],
        'emoji': settings.emoji_position,
        'angles': spec.geometry.angles,
        'emphasisScale': spec.motion.emphasis_scale,
        'captionPaint': paint,
        'captionY': caption_y,
        'captionPx': spec.font.size_px,
        'captionRows': spec.geometry.max_rows,
        'captionWidth': spec.geometry.max_width_ratio,
        'uppercase': spec.fill.uppercase,
        'tilt': spec.geometry.tilt_deg,
        'stroke': spec.stroke.width_px,
        'defaultScale': settings.font_scale,
        'defaultGrain': settings.grain_enabled,
        'fontFamily': font_css,
        'textColor': spec.fill.text_color,
        'accentColor': spec.fill.accent_color,
        'captionMotion': caption_motion,
        'headerStyle': settings.header_style,
        'vignette': settings.vignette_strength,
        'scaleMap': scale_map,
    }, ensure_ascii=False)

    template_js = f'''(function () {{
  'use strict';
  var CFG = {cfg_json};
  var state = {{}};
  var root = document.getElementById('stage');
  var mctx = document.createElement('canvas').getContext('2d');
  var esc = window.ACTemplate.esc;
  var M = window.ACMotion;

  function measureW(text, sz, weight, family, italic) {{
    mctx.font = ((italic == null ? CFG.spec.font.italic : italic) ? 'italic ' : '') + (weight || 800) + ' ' + sz + 'px ' + (family || CFG.fontFamily);
    return Math.max(1, mctx.measureText(text).width);
  }}

{LAYER_JS}

{CAPTION_JS}

  var lastRects = [];
  window.setData = function (fill) {{ state = fill || {{}}; lastRects = []; }};

  window.renderFrame = function (tSeconds) {{
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'zh';
    var accent = M.getVar(state, 'accent_color', CFG.accentColor);
    var scaleKey = M.getVar(state, 'font_scale', CFG.defaultScale);
    var fScale = (CFG.scaleMap[scaleKey] || 1.0) / CFG.scaleMap[CFG.defaultScale];
    var grainOn = M.getVar(state, 'grain_enabled', CFG.defaultGrain);

    var W = (state.canvas && state.canvas.width) || (state.aspect === 'landscape' ? 1920 : 1080);
    var H = (state.canvas && state.canvas.height) || (state.aspect === 'landscape' ? 1080 : 1920);
    var isLandscape = W > H;
    var parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '">'];
    if (CFG.vignette > 0.02) parts.push(M.renderVignette(CFG.vignette));
    // Rendering a full-canvas turbulence filter on every frame can exhaust
    // the overlay budget. Tile a small seamless patch on either canvas.
    if (grainOn) parts.push('<defs><filter id="noise" x="0" y="0" width="100%" height="100%">' +
      '<feTurbulence type="fractalNoise" baseFrequency=".82" numOctaves="2" stitchTiles="stitch"/></filter>' +
      '<pattern id="grain" patternUnits="userSpaceOnUse" width="128" height="128">' +
      '<rect width="128" height="128" filter="url(#noise)"/></pattern></defs>' +
      '<rect width="'+W+'" height="'+H+'" fill="url(#grain)" opacity=".06"/>');

    // Optional top header in face-safe zone
    var lines = (state.title_lines || []).filter(Boolean);
    var topText = (lines[0] || state.kicker || '').trim();
    var layerLayout = renderStyleLayers({{
      CFG: CFG,
      state: state,
      t: t,
      W: W,
      H: H,
      isLandscape: isLandscape,
      fScale: fScale,
      lines: lines,
      topText: topText,
      parts: parts,
      mctx: mctx,
      esc: esc,
    }});
    var hasTitle = layerLayout.hasTitle;
    var alignCaption = layerLayout.alignCaption;
    var anchorY = layerLayout.anchorY;
    fScale = layerLayout.fScale;
    var hold = layerLayout.hold;
    var protectedY = layerLayout.protectedY;
    var safeTop = layerLayout.safeTop;
    var occupied = layerLayout.occupied;
    var headerBand = layerLayout.headerBand;
    topText = layerLayout.topText;
    if (!hasTitle && topText && CFG.headerStyle !== 'none') {{
      var headerY = 0;
      if (protectedY) {{
        var headerRange = [[H*safeTop+12,H*safeTop+162],[protectedY[1]+8,protectedY[1]+158]].find(function(r){{
          return occupied.every(function(b){{return b === headerBand || r[1]<=b[0] || r[0]>=b[1];}});
        }});
        if (headerRange) headerY = headerRange[0]-112;
      }}
      parts.push('<g transform="translate(0 '+headerY+')">');
      var hp = M.easeOutCubic(t / 0.25);
      var midX = Math.round(W / 2);
      if (CFG.headerStyle === 'serif_title' && lines.length) {{
        var heading = lines.join(' ').toUpperCase();
        mctx.font = '900 126px Georgia,serif';
        var sz = Math.min(126, 126 * (W * 0.86) / Math.max(1, mctx.measureText(heading).width));
        parts.push('<text x="' + midX + '" y="' + Math.round(H * 0.117) + '" opacity="' + hp.toFixed(3) + '" text-anchor="middle" font-family="Georgia,serif" font-size="' + sz + '" font-weight="900" fill="' + accent + '">' + esc(heading) + '</text>');
      }} else if (CFG.headerStyle === 'pill_hook' && lines.length) {{
        var pillText = lines[0].trim();
        var pw = Math.min(W - 160, measureW(pillText, 30, 800) + 48);
        parts.push('<g opacity="' + hp.toFixed(3) + '">');
        parts.push('<rect x="' + ((W - pw) / 2).toFixed(1) + '" y="146" width="' + pw.toFixed(1) + '" height="50" rx="25" fill="' + accent + '"/>');
        parts.push('<text x="' + midX + '" y="180" text-anchor="middle" font-family="' + CFG.fontFamily + '" font-size="28" font-weight="800" fill="#14151A">' + esc(pillText.slice(0, 22)) + '</text>');
        parts.push('</g>');
      }} else if (CFG.headerStyle === 'issue_line') {{
        parts.push('<g opacity="' + hp.toFixed(3) + '">');
        parts.push('<line x1="84" y1="176" x2="' + (W - 84) + '" y2="176" stroke="#FFFFFF" stroke-opacity="0.45" stroke-width="2"/>');
        parts.push('<text x="' + midX + '" y="162" text-anchor="middle" font-family="' + CFG.fontFamily + '" font-size="24" letter-spacing="4" fill="#FFFFFF">' + esc(topText.slice(0, 26).toUpperCase()) + '</text>');
        parts.push('</g>');
      }} else if (CFG.headerStyle === 'kpi_pill') {{
        var kw = Math.min(700, W - 160);
        parts.push('<g opacity="' + hp.toFixed(3) + '">');
        parts.push('<rect x="' + ((W - kw) / 2).toFixed(1) + '" y="142" width="' + kw + '" height="68" rx="18" fill="#14151A" fill-opacity="0.78" stroke="#FFFFFF" stroke-opacity="0.18" stroke-width="2"/>');
        parts.push('<text x="' + midX + '" y="186" text-anchor="middle" font-family="' + CFG.fontFamily + '" font-size="32" font-weight="800" fill="' + accent + '">' + esc(topText.slice(0, 24)) + '</text>');
        parts.push('</g>');
      }}
      parts.push('</g>');
    }}

    var ret = renderStyleCaption({{
      CFG: CFG,
      state: state,
      root: root,
      t: t,
      lang: lang,
      accent: accent,
      fScale: fScale,
      W: W,
      H: H,
      parts: parts,
      esc: esc,
      M: M,
      measureW: measureW,
      alignCaption: alignCaption,
      anchorY: anchorY,
      hold: hold,
      occupied: occupied,
    }});
    lastRects = Array.isArray(layerLayout && layerLayout.layerRects) ? layerLayout.layerRects.slice() : [];
    return ret;
  }};

  window.occupiedRects = function () {{ return lastRects.slice(); }};
}})();
'''
    (dest_dir / 'template.js').write_text(template_js, encoding='utf-8')

    if settings.depth_enabled:
        (dest_dir / 'back.html').write_text(
            '<!doctype html><html lang="zh"><head><meta charset="utf-8"><link rel="stylesheet" href="./style.css"></head>\n'
            '<body>' + preload + '<div id="stage"></div><script src="./ac-template-sdk.js"></script><script src="./back.js"></script></body></html>\n',
            encoding='utf-8',
        )
        back_js = f'''(function () {{
  'use strict';
  var CFG = {cfg_json};
  var state = {{}};
  var root = document.getElementById('stage');
  var esc = window.ACTemplate.esc;
  var M = window.ACMotion;

  var lastBackRects = [];
  window.setData = function (fill) {{ state = fill || {{}}; lastBackRects = []; }};
  window.renderFrame = function (tSeconds) {{
    var t = Number(tSeconds) || 0;
    var W = (state.canvas && state.canvas.width) || (state.aspect === 'landscape' ? 1920 : 1080);
    var H = (state.canvas && state.canvas.height) || (state.aspect === 'landscape' ? 1080 : 1920);
    if (!M.getVar(state, 'depth_enabled', true)) {{
      lastBackRects = [];
      root.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '"></svg>';
      return 'BACK_OFF_' + W + 'x' + H;
    }}
    var accent = M.getVar(state, 'accent_color', CFG.accentColor);
    var moment = window.ACTemplate.momentAt(state, t);
    var lang = state.audience_language || 'zh';
    var chunks = M.chunkCaption(moment, lang, 4);
    var word = (chunks[0] || (state.title_lines && state.title_lines[0]) || 'FOCUS').replace(/[，。！？.,!?]/g, '').slice(0, 9).toUpperCase();
    var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
    var p = M.easeOutQuint(Math.max(0, t - mStart) / 0.36);
    var y = Math.round(H * 0.27) + (1 - p) * 28;
    var fz = word.length <= 4 ? 196 : (word.length <= 7 ? 156 : 124);
    var estW = Math.min(W, Math.round(word.length * fz * 0.62));
    lastBackRects = [{{ slot: 'back_word', kind: 'decoration', x: Math.max(0, Math.round((W - estW) / 2)), y: Math.max(0, Math.round(y - fz)), w: estW, h: Math.round(fz * 1.15) }}];
    root.innerHTML =
      '<svg xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '">' +
      '<g opacity="' + (0.25 + 0.72 * p).toFixed(3) + '">' +
      '<text x="' + Math.round(W / 2) + '" y="' + y.toFixed(1) + '" text-anchor="middle" font-family="' + CFG.fontFamily + '" font-size="' + fz + '" font-weight="900" fill="' + accent + '" fill-opacity="0.92">' + esc(word) + '</text>' +
      '</g></svg>';
    return 'BACK_' + W + 'x' + H + '_' + word + '_' + accent + '_' + Math.round(p * 10);
  }};
  window.occupiedRects = function () {{ return lastBackRects.slice(); }};
}})();
'''
        (dest_dir / 'back.js').write_text(back_js, encoding='utf-8')

    return dest_dir


def _probe_duration(video_path: Path) -> float:
    cl = _cl()
    ffprobe = cl._ffprobe_bin() or 'ffprobe'
    try:
        out = cl.subprocess.check_output(
            [ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', str(video_path)],
            text=True, encoding='utf-8', errors='replace', timeout=10,
        ).strip()
        val = float(out)
        return val if val > 0 else 10.0
    except Exception as exc:
        cl.logger.debug('Probe duration fallback to 10.0s for %s (%s: %s)', video_path, type(exc).__name__, exc)
        return 10.0


def render_clone_preview(
    template_dir: Path,
    template_id: str,
    *,
    lang: Literal['zh', 'en'] = 'zh',
    source_video: Path | None = None,
    user_root: Path | None = None,
) -> dict[str, Path]:
    """Validate synthesized template via load_folder and render 3s real-case preview assets."""
    cl = _cl()
    template_dir = template_dir.resolve()
    cl.registry.load_folder(template_dir)

    # Temporarily stage under isolated preview user_root so render_draft resolves it cleanly
    stage_root = template_dir.parent / '_preview_stage'
    tpl_root = stage_root / 'templates'
    tpl_dst = tpl_root / template_id
    if tpl_dst.exists():
        cl.shutil.rmtree(tpl_dst)
    cl.shutil.copytree(template_dir, tpl_dst)

    from backend.services.studio.models import Draft, Packaging, PackagingCue, Scene
    from backend.services.studio.render import render_draft
    from backend.services.studio.store import directory

    use_custom = bool(source_video and source_video.is_file())
    vid_src = source_video if use_custom else cl._example_source_video()
    assert vid_src is not None
    dur = cl._probe_duration(vid_src)
    if dur > 0.25:
        cap = round(max(0.2, dur - 0.05), 2)
        if use_custom:
            s0 = 0.0 if cap <= 3.5 else min(2.0, max(0.0, round(cap - 3.0, 2)))
            s1 = round(min(cap, s0 + 3.0), 2)
        elif cap >= 43.0:
            s0, s1 = 40.0, 43.0
        else:
            s0 = max(0.0, round(cap - 3.0, 2))
            s1 = cap
        if s1 - s0 < 0.2:
            s0 = max(0.0, round(s1 - 0.2, 2))
    else:
        s0, s1 = (0.0, 3.0) if use_custom else (40.0, 43.0)
    span = max(0.2, s1 - s0)
    cue_start = round(s0 + min(0.1, span * 0.1), 2)
    mid = round(s0 + span * 0.5, 2)
    if mid <= cue_start:
        mid = round(cue_start + span * 0.35, 2)
    cue_end = round(s1, 2)
    if cue_end <= mid:
        cue_end = round(mid + 0.05, 2)

    with cl.registry.override_user_templates_root(tpl_root):
        proj = f'clone_prev_{template_id}_{lang}'
        pdir = directory(proj)
        pdir.mkdir(parents=True, exist_ok=True)
        cues = (
            [
                PackagingCue(start=cue_start, end=mid, text='走过低谷之后，'),
                PackagingCue(start=mid, end=cue_end, text='回升才更有意思。'),
            ]
            if lang == 'zh'
            else [
                PackagingCue(start=cue_start, end=mid, text='After every tough downswing,'),
                PackagingCue(start=mid, end=cue_end, text='the upswing feels effortless.'),
            ]
        )
        draft = Draft(
            id=f'{template_id}_{lang}',
            title='好产品让复杂消失' if lang == 'zh' else 'Effortless Craft',
            scenes=[Scene(id='s1', start=round(s0, 2), end=round(s1, 2))],
            aspect='portrait',
            original_audio=False,
            layout='crop',
            crop_x=0.34,
            packaging=Packaging(version=2, template='editorial', audience_language=lang, source_language='en', cues=cues,
                                title_lines=['好产品让复杂消失' if lang == 'zh' else 'Effortless Craft'],
                                kicker='创作' if lang == 'zh' else 'STUDIO'),
        )
        res = render_draft(
            proj, vid_src, draft, f'{template_id}_{lang}', lambda _: None,
            html_template=template_id, features={'pkg_templates_v1': True},
        )
        if res.get('template') != template_id:
            tr = res.get('template_render')
            reason = ''
            if isinstance(tr, dict):
                reason = str(tr.get('downgrade_reason') or tr.get('failure_reason') or '')
            if reason == 'missing_runtime' or 'missing_runtime' in str(tr or ''):
                raise UserFacingError(
                    '本机缺少 HTML 模板试渲染运行环境（Chromium），请先在设置中安装或修复预览组件后重试',
                    code='preview_missing_runtime',
                )
            raise UserFacingError(f'试渲染未命中目标模板（{tr}）', code='preview_downgraded')
        rendered = pdir / 'output' / 'studio' / f'{template_id}_{lang}.mp4'

    prev_dir = template_dir / 'preview'
    prev_dir.mkdir(parents=True, exist_ok=True)
    ff = cl._ffmpeg_bin()
    suffix = '' if lang == 'zh' else '_en'
    mp4 = prev_dir / f'preview{suffix}.mp4'
    webm = prev_dir / f'preview{suffix}.webm'
    poster = prev_dir / f'poster{suffix}.webp'
    token = uuid.uuid4().hex[:6]
    mp4_tmp = prev_dir / f'.preview{suffix}.{token}.mp4'
    webm_tmp = prev_dir / f'.preview{suffix}.{token}.webm'
    poster_tmp = prev_dir / f'.poster{suffix}.{token}.webp'
    vf = 'scale=270:480:force_original_aspect_ratio=increase,crop=270:480,fps=24,format=yuv420p'
    webm_out: Path | None = None
    poster_out: Path | None = None
    try:
        try:
            cl.subprocess.run(
                [ff, '-nostdin', '-y', '-hide_banner', '-loglevel', 'error', '-i', str(rendered), '-an', '-vf', vf,
                 '-c:v', 'libx264', '-preset', 'fast', '-crf', '28', '-movflags', '+faststart', str(mp4_tmp)],
                check=True,
                stdin=cl.subprocess.DEVNULL,
                timeout=120,
            )
            cl._replace_with_retry(mp4_tmp, mp4)
        except (cl.subprocess.CalledProcessError, OSError) as exc:
            raise UserFacingError('预览视频编码失败，请检查本机 ffmpeg 环境后重试', code='preview_encode_failed') from exc

        try:
            cl.subprocess.run(
                [ff, '-nostdin', '-y', '-hide_banner', '-loglevel', 'error', '-i', str(rendered), '-an', '-vf', vf,
                 '-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '40', '-deadline', 'realtime', '-cpu-used', '6', str(webm_tmp)],
                check=True,
                stdin=cl.subprocess.DEVNULL,
                timeout=120,
            )
            cl._replace_with_retry(webm_tmp, webm)
            webm_out = webm
        except (cl.subprocess.CalledProcessError, cl.subprocess.TimeoutExpired, OSError) as exc:
            cl.logger.warning('Optional webm preview encode failed for %s (%s): %s', template_id, lang, exc)

        try:
            cl.subprocess.run(
                [ff, '-nostdin', '-y', '-hide_banner', '-loglevel', 'error', '-ss', '1.8', '-i', str(rendered), '-vframes', '1',
                 '-vf', 'scale=270:480', '-c:v', 'libwebp', '-quality', '80', str(poster_tmp)],
                check=True,
                stdin=cl.subprocess.DEVNULL,
                timeout=30,
            )
            cl._replace_with_retry(poster_tmp, poster)
            poster_out = poster
        except (cl.subprocess.CalledProcessError, cl.subprocess.TimeoutExpired, OSError) as exc:
            cl.logger.warning('Optional webp poster encode failed for %s (%s): %s', template_id, lang, exc)
    finally:
        for tmp_file in (mp4_tmp, webm_tmp, poster_tmp):
            tmp_file.unlink(missing_ok=True)
    return {'mp4': mp4, 'webm': webm_out, 'poster': poster_out}


def pack_template_archive(
    folder: Path,
    *,
    prefix: str | None = None,
    skip_en_previews: bool = False,
) -> bytes:
    """Pack a template directory into a deterministic .zip, bundling any referenced ../_shared/* assets."""
    cl = _cl()
    arc_prefix = prefix or folder.name
    shared_dirs = [d.resolve() for d in (folder.parent / '_shared', cl.registry.ASSET_ROOT / '_shared') if d.is_dir() and not d.is_symlink()]
    files = sorted(
        p
        for p in folder.rglob('*')
        if p.is_file()
        and not any(part.startswith('.') or part in ('__MACOSX', '__pycache__') for part in p.relative_to(folder).parts)
        and not (skip_en_previews and p.name.endswith(('_en.mp4', '_en.webm', '_en.webp')))
    )
    existing_digests: dict[str, str] = {}
    bundled_shared: dict[str, Path] = {}

    def _resolve_shared(shared_name: str) -> Path | None:
        if shared_name in bundled_shared:
            return bundled_shared[shared_name]
        for sdir in shared_dirs:
            cand = sdir / shared_name
            if cand.is_file() and not cand.is_symlink() and cand.resolve().parent == sdir:
                bundled_shared[shared_name] = cand
                return cand
        return None

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in files:
            rel_parts = path.relative_to(folder).parts
            rel = '/'.join(rel_parts)
            raw_bytes = path.read_bytes()
            if len(rel_parts) == 1 and path.suffix.lower() == '.html' and b'../_shared/' in raw_bytes:
                html = raw_bytes.decode('utf-8')
                html = re.sub(
                    r'\.\./_shared/([A-Za-z0-9_.-]+)',
                    lambda m: f'./{m.group(1)}' if _resolve_shared(m.group(1)) is not None else m.group(0),
                    html,
                )
                raw_bytes = html.encode('utf-8')
            existing_digests[rel] = hashlib.sha256(raw_bytes).hexdigest()
            zi = zipfile.ZipInfo(f'{arc_prefix}/{rel}', date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, raw_bytes)
        for shared_name, shared_path in sorted(bundled_shared.items()):
            shared_bytes = shared_path.read_bytes()
            if shared_name in existing_digests:
                if existing_digests[shared_name] != hashlib.sha256(shared_bytes).hexdigest():
                    raise ValueError(f'Shared asset collision in {folder.name}: {shared_name}')
                continue
            zi = zipfile.ZipInfo(f'{arc_prefix}/{shared_name}', date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, shared_bytes)
    return buf.getvalue()


def export_template_zip(template_id: str, *, user_root: Path | None = None) -> tuple[str, bytes]:
    """Package an installed template directory as a shareable standard .zip archive."""
    cl = _cl()
    loaded = cl.registry.get_loaded(template_id, user_root=user_root)
    if loaded is None:
        raise UserFacingError(f'未找到模板: {template_id}')
    ver = loaded.spec.effective_meta().package_version
    try:
        raw = cl.pack_template_archive(loaded.root, prefix=template_id, skip_en_previews=True)
    except ValueError as exc:
        raise UserFacingError(f'模板资源冲突，无法导出: {exc}') from exc
    return f'{template_id}-{ver}.zip', raw

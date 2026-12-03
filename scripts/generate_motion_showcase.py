#!/usr/bin/env python3
"""Batch showcase generator for AutoClip Motion Spec v3 (8 built-in components x 3 skins).

Designed for [GROWTH] & launch-demo production: given any 1080x1920 portrait base frame (PNG/JPG),
renders all 8 built-in storytelling components across 1 or all 3 skins using the production
``templates-catalog/_shared/ac-motion-kit.{css,js}`` and stitches a crisp HD showcase wall PNG.

Usage:
  python scripts/generate_motion_showcase.py --bg /path/to/portrait_frame.png --out /path/to/out_dir --skin all
"""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / 'templates-catalog' / '_shared'
FONTS_DIR = ROOT / 'backend' / 'assets' / 'fonts'
W, H = 1080, 1920

SKINS = ('kinetic_frameless', 'warm_paper_collage', 'swiss_editorial')


def showcase_cards() -> list[dict]:
    """Canonical showcase matrix covering all 8 permanent built-in Motion Spec v3 components."""
    return [
        {
            'id': '01_stat_kpi',
            'kind': 'stat_kpi',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'counter_roll', 'card_scale': 1.0, 'count_finish_sec': 0.55,
            'props': {'value': '119', 'unit': 'FPS', 'label': 'LOCAL 3D DEPTH RENDER', 'count_from': 0},
        },
        {
            'id': '02_bullet_list',
            'kind': 'bullet_list',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'stagger_cascade', 'card_scale': 1.0,
            'props': {
                'title': 'ONE-CLICK AUTO EDIT',
                'items': [
                    {'text': 'Trim silences & fillers', 'reveal_at': 0.0},
                    {'text': 'Word-anchored motion cards', 'reveal_at': 0.5},
                    {'text': 'Export to CapCut / PR', 'reveal_at': 2.2},
                ],
            },
        },
        {
            'id': '03_keyword_pop',
            'kind': 'keyword_pop',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'slam_spring', 'card_scale': 1.0,
            'props': {'text': 'JUST RECORD', 'sub': 'STOP EDITING · v1.7'},
        },
        {
            'id': '04_trend_spark',
            'kind': 'trend_spark',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'svg_stroke_draw', 'card_scale': 1.0, 'count_finish_sec': 0.55,
            'props': {'title': 'RETENTION LIFT', 'metric': '+3.4X', 'points': [12, 18, 29, 48, 76, 100], 'start_label': 'RAW', 'end_label': 'AUTO EDIT'},
        },
        {
            'id': '05_compare_ab',
            'kind': 'compare_ab',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'clip_wipe', 'card_scale': 1.0,
            'props': {'kicker': 'WORKFLOW SHIFT', 'left': {'label': 'MANUAL', 'value': '45 MIN'}, 'right': {'label': 'AUTOCLIP', 'value': '34 SEC'}, 'winner': 'right'},
        },
        {
            'id': '06_timeline_steps',
            'kind': 'timeline_steps',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'rule_draw', 'card_scale': 1.0,
            'props': {
                'title': 'PIPELINE',
                'steps': [
                    {'tag': '01', 'label': 'RECORD', 'reveal_at': 0.0},
                    {'tag': '02', 'label': 'AUTO EDIT', 'reveal_at': 0.5},
                    {'tag': '03', 'label': 'PUBLISH', 'reveal_at': 2.5},
                ],
            },
        },
        {
            'id': '07_quote_callout',
            'kind': 'quote_callout',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'clip_wipe', 'card_scale': 1.0,
            'props': {'quote': 'Pick the moment, not the timeline slider.', 'highlight': 'Pick the moment', 'author': 'AUTOCLIP STUDIO', 'source': 'MOTION SPEC V3'},
        },
        {
            'id': '08_chapter_stamp',
            'kind': 'chapter_stamp',
            'start': 0.0, 'end': 4.0, 'zone': 'lower_mid', 'top_px': 1210, 'depth_layer': 'front',
            'motion_in': 'rule_draw', 'card_scale': 1.0,
            'props': {'number': '01', 'kicker': 'THE NEW WORKFLOW', 'title': 'STOP EDITING. JUST RECORD.'},
        },
    ]


def render_showcase(bg_path: Path, out_dir: Path, skins: list[str], accent: str = '#FF4522') -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    mime = 'image/jpeg' if bg_path.suffix.lower() in ('.jpg', '.jpeg') else 'image/png'
    bg_uri = f'data:{mime};base64,' + base64.b64encode(bg_path.read_bytes()).decode('ascii')
    css_text = (SHARED / 'ac-motion-kit.css').read_text(encoding='utf-8')
    js_text = (SHARED / 'ac-motion-kit.js').read_text(encoding='utf-8')
    barlow = (FONTS_DIR / 'BarlowCondensed-Black.ttf').resolve().as_uri()
    anton = (FONTS_DIR / 'Anton-Regular.ttf').resolve().as_uri()
    font_css = (
        f"@font-face {{ font-family: 'ACDisplayCondensed'; src: url('{barlow}') format('truetype'); font-weight: 900; }}\n"
        f"@font-face {{ font-family: 'ACDisplayAnton'; src: url('{anton}') format('truetype'); font-weight: 400; }}\n"
        'html,body{margin:0;padding:0;width:1080px;height:1920px;overflow:hidden;background:#141416;}\n'
        '.bg-photo{position:fixed;inset:0;width:1080px;height:1920px;object-fit:cover;z-index:0;}\n'
        '#root{position:relative;z-index:1;}\n'
    )

    cards = showcase_cards()
    walls: list[Path] = []
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True, channel='chrome')
        page = browser.new_page(viewport={'width': W, 'height': H}, device_scale_factor=1)

        for skin in skins:
            skin_dir = out_dir / skin
            skin_dir.mkdir(parents=True, exist_ok=True)
            tiles: list[Path] = []
            for card in cards:
                payload = {
                    'skin': skin,
                    'style_recipe': {'skin': skin, 'variables': {'accent_color': accent, 'ink_color': '#FAF8F5', 'font_scale': 1.0}},
                    'cold_open': {'enabled': False},
                    'cards': [card],
                    'captions': [],
                }
                html = (
                    f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{font_css}{css_text}</style></head>'
                    f'<body><img class="bg-photo" src="{bg_uri}"><div id="root"></div><script>{js_text}</script>'
                    f'<script>window.__kit=window.ACMotionKit.mount(document.getElementById("root"),{json.dumps(payload, ensure_ascii=False)});'
                    'window.__kit.renderFrame(1.4);</script></body></html>'
                )
                hf = skin_dir / f'{card["id"]}.html'
                hf.write_text(html, encoding='utf-8')
                page.goto(hf.resolve().as_uri(), wait_until='load')
                page.evaluate('() => document.fonts.ready')
                page.evaluate('() => window.__kit.renderFrame(1.4)')
                png = skin_dir / f'{card["id"]}.png'
                page.screenshot(path=str(png))
                tiles.append(png)

            # Stitch 4x2 Contact Sheet wall per skin
            tw, th, pad = 360, 640, 16
            wall = Image.new('RGB', (pad * 5 + tw * 4, pad * 3 + th * 2), (18, 18, 22))
            draw = ImageDraw.Draw(wall)
            for idx, tile in enumerate(tiles):
                im = Image.open(tile).convert('RGB').resize((tw, th), Image.LANCZOS)
                cx = pad + (idx % 4) * (tw + pad)
                cy = pad + (idx // 4) * (th + pad)
                wall.paste(im, (cx, cy))
                draw.rectangle([cx, cy, cx + tw - 1, cy + th - 1], outline=(52, 52, 60), width=1)
            wall_path = out_dir / f'showcase_wall_{skin}.png'
            wall.save(wall_path, optimize=True)
            walls.append(wall_path)

        browser.close()
    return walls


def main() -> None:
    parser = argparse.ArgumentParser(description='Batch-render AutoClip Motion Spec v3 showcase walls (8 cards x 3 skins)')
    parser.add_argument('--bg', required=True, type=Path, help='1080x1920 portrait base frame (PNG/JPG)')
    parser.add_argument('--out', required=True, type=Path, help='Output directory for showcase walls')
    parser.add_argument('--skin', default='all', choices=[*SKINS, 'all'])
    parser.add_argument('--accent', default='#FF4522')
    args = parser.parse_args()
    target_skins = list(SKINS) if args.skin == 'all' else [args.skin]
    walls = render_showcase(args.bg, args.out, target_skins, accent=args.accent)
    for w in walls:
        print(w)


if __name__ == '__main__':
    main()

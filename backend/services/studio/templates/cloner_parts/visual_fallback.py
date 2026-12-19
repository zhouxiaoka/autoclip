"""Lightweight local visual rule fallback when Vision LLM analysis fails (Style Clone Beta).

Extracts a clean, editable, high-contrast ``StyleBlueprint`` purely from local keyframes
(luminance, aspect ratio, dominant vibrant accent color, and safe subtitle geometry)
so ``vision_failed`` / timeout / rate-limit / text-only model errors never dead-end the user.
"""
from __future__ import annotations

import colorsys
import re
from pathlib import Path
from typing import Any, Literal

# Curated high-contrast accent palette (hue_deg, hex, zh_name, en_name)
_ACCENT_PALETTE: tuple[tuple[float, str, str, str], ...] = (
    (12.0, '#FF5A5F', '绯红点睛', 'Crimson Cue'),
    (38.0, '#F59E0B', '琥珀暖光', 'Amber Warmth'),
    (54.0, '#FFE548', '明黄聚焦', 'Solar Yellow'),
    (154.0, '#34D399', '薄荷清透', 'Mint Clarity'),
    (216.0, '#2D6BFF', '钴蓝秩序', 'Cobalt Order'),
    (262.0, '#A78BFA', '柔紫微光', 'Soft Violet'),
)


def _hue_distance(a: float, b: float) -> float:
    diff = abs(a - b) % 360.0
    return min(diff, 360.0 - diff)


def _snap_accent_from_hue(hue_deg: float) -> tuple[str, str, str]:
    best = min(_ACCENT_PALETTE, key=lambda entry: _hue_distance(hue_deg, entry[0]))
    return best[1], best[2], best[3]


def _analyze_frames_locally(frames: list[Path]) -> dict[str, Any]:
    """Sample keyframes locally via PIL to estimate luminance, aspect, and vibrant accent hue."""
    luma_sum = 0.0
    luma_count = 0
    aspect_ratios: list[float] = []
    hue_bins: dict[int, float] = {}

    try:
        from PIL import Image
    except Exception:
        return {'avg_luma': 90.0, 'portrait': True, 'accent_hue': None}

    for frame_path in frames[:6]:
        try:
            with Image.open(frame_path) as img:
                w, h = img.size
                if w > 0 and h > 0:
                    aspect_ratios.append(w / float(h))
                small = img.convert('RGB').resize((48, 48))
                for r, g, b in small.getdata():
                    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
                    luma_sum += luma
                    luma_count += 1
                    hue, sat, val = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                    if sat >= 0.35 and 0.25 <= val <= 0.96:
                        bucket = int((hue * 360.0) // 15) * 15
                        hue_bins[bucket] = hue_bins.get(bucket, 0.0) + sat * val
        except Exception:
            continue

    avg_luma = (luma_sum / luma_count) if luma_count > 0 else 90.0
    portrait = True if not aspect_ratios else (sum(aspect_ratios) / len(aspect_ratios)) < 1.05
    accent_hue = max(hue_bins.items(), key=lambda kv: kv[1])[0] + 7.5 if hue_bins else None
    return {'avg_luma': avg_luma, 'portrait': portrait, 'accent_hue': accent_hue}


def _apply_prompt_hint_rules(raw: dict[str, Any], prompt_hint: str) -> None:
    text = (prompt_hint or '').strip()
    if not text:
        return
    low = text.lower()
    hex_m = re.search(r'#[0-9a-fA-F]{6}', text)
    if hex_m:
        raw['accent_color'] = hex_m.group(0).upper()
    elif any(k in low for k in ('蓝', 'blue', 'cobalt')):
        raw['accent_color'] = '#2D6BFF'
    elif any(k in low for k in ('绿', '薄荷', 'green', 'mint')):
        raw['accent_color'] = '#34D399'
    elif any(k in low for k in ('红', '绯', 'red', 'crimson')):
        raw['accent_color'] = '#FF5A5F'
    elif any(k in low for k in ('黄', '金', 'yellow', 'gold')):
        raw['accent_color'] = '#FFE548'
    if any(k in low for k in ('衬线', '宋体', '文艺', 'serif', 'editorial')):
        raw['font_style'] = 'serif'
    elif any(k in low for k in ('紧凑', '街头', 'condensed', 'street')):
        raw['font_style'] = 'condensed'
    if any(k in low for k in ('大字', '大一', 'bigger', 'large')):
        raw['font_scale'] = 'L'
    elif any(k in low for k in ('小字', '精致', 'small')):
        raw['font_scale'] = 'S'
    if any(k in low for k in ('颗粒', '胶片', 'film', 'grain')):
        raw['grain_enabled'] = True


def infer_blueprint_from_visual_rules(
    *,
    frames: list[Path],
    prompt_hint: str = '',
    depth_mode: Literal['auto', 'on', 'off'] = 'auto',
):
    """Build a deterministic, editable StyleBlueprint from local keyframe heuristics."""
    from backend.services.studio.templates import cloner as cl

    stats = _analyze_frames_locally(frames)
    avg_luma: float = float(stats['avg_luma'])
    portrait: bool = bool(stats['portrait'])
    accent_hue = stats['accent_hue']

    if accent_hue is not None:
        accent_hex, name_zh, name_en = _snap_accent_from_hue(float(accent_hue))
    elif avg_luma < 85.0:
        accent_hex, name_zh, name_en = '#FFE548', '暗调高光', 'Noir Highlight'
    else:
        accent_hex, name_zh, name_en = '#2D6BFF', '清透社论', 'Clean Editorial'

    bright_scene = avg_luma >= 165.0
    raw: dict[str, Any] = {
        'name_zh': name_zh,
        'name_en': name_en,
        'desc_zh': '基于参考画面色彩与安全区自动生成的本地可编辑模板',
        'desc_en': 'Editable local style inferred from reference color and safe-zone rules',
        'accent_color': accent_hex,
        'text_color': '#FFFFFF',
        'caption_align': 'center',
        'caption_y': 0.72 if portrait else 0.82,
        'caption_px': 66 if portrait else 54,
        'caption_width': 0.80 if portrait else 0.76,
        'caption_rows': 2,
        'caption_paint': 'black_box' if bright_scene else 'highlight',
        'uppercase': False,
        'stroke_px': 0 if bright_scene else 4,
        'tilt_deg': 0,
        'glow_px': 0,
        'emoji_position': 'none',
        'emphasis_scale': 1.08,
        'caption_motion': 'spring_pop',
        'header_style': 'none',
        'font_style': 'sans',
        'font_scale': 'M',
        'depth_enabled': depth_mode == 'on',
        'grain_enabled': avg_luma < 75.0,
        'vignette_strength': 0.18 if avg_luma < 95.0 else 0.08,
        'category': 'general',
    }
    _apply_prompt_hint_rules(raw, prompt_hint)
    if depth_mode == 'on':
        raw['depth_enabled'] = True
    elif depth_mode == 'off':
        raw['depth_enabled'] = False

    bp = cl._safe_validate_blueprint(raw)
    spec = bp.resolved_caption_spec()
    return bp.model_copy(update={'caption_spec': spec})

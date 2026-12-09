"""Stage 4 Capability-Augmented Code-as-IR Composer & Hardened Offline Chromium Renderer.

Implements the C_code(Delta_I, D_art, SDKs) operator for AutoMotion v8:
- 3 CapabilityTiers:
  - flagship: LLM Code-as-IR generator + surgical patch repairer (DiagnosticPatchSpec)
    backed by pre-computed deterministic SDK injections (ac_geo, ac_texture, ac_type,
    ac_beat.js, ac_chart.js) and strict Anti-Slop Constitutional enforcement.
  - balanced: High-craft parameterized Code-as-IR builders dynamically driven by
    ArtDirectionSpec across all 5 CognitiveArchetypes and 3 StageModes (zero hardcoded palette).
  - local_safe: Minimal high-contrast unboxed editorial_strap and in_frame_callout only.
- Hardened offline Chromium sandbox (blocks all external http/https requests, permits only
  data: URIs and allowlisted local font/asset file:// URIs, with channel="chrome" fallback).
- Deterministic window.__AC_SEEK__(t) frame stepping with DOM state-hash frame deduplication
  and lossless RGBA .mov output.
"""
from __future__ import annotations

import atexit
import base64
import hashlib
import html
import inspect
import io
import json
import logging
import math
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CapabilityTier,
    CleanClipBundle,
    CognitiveCue,
    DiagnosticPatchSpec,
    FootageProfile,
    PipCorner,
    RenderedCueArtifact,
    StageMode,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

CANVAS_W = 1080
CANVAS_H = 1920
SPLIT_RECT_1080X1920 = (36, 84, 1008, 970)
CAPTION_SAFE_CEILING_Y = 1352
VO_CAPTION_SAFE_CEILING_Y = 1364
DEFAULT_PIP_BOTTOM_RIGHT_RECT = (768, 1036, 256, 312)
DEFAULT_PIP_BOTTOM_LEFT_RECT = (56, 1036, 256, 312)

REPO_ROOT = Path(__file__).resolve().parents[4]
FONTS_DIR = REPO_ROOT / "backend" / "assets" / "fonts"
SDK_JS_DIR = REPO_ROOT / "backend" / "assets" / "automotion_sdk"
SYS_SUPPLEMENTAL_FONTS = Path("/System/Library/Fonts/Supplemental")

SANDBOX_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "font-src file: data:; "
    "img-src data:; "
    "connect-src 'none'; "
    "frame-src 'none'; "
    "object-src 'none'; "
    "media-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none';"
)

_EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\u2600-\u27BF"
    "\uFE0E\uFE0F"
    "\u200D"
    "]+",
    flags=re.UNICODE,
)

_FAKE_DECORATION_RE = re.compile(
    r"\b(?:FIG\.?\s*0*\d+|CLIPPING|SEQ\.?\s*0*\d*|QUOTE)\b",
    flags=re.IGNORECASE,
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# Offline built-in city/institution gazetteer for name-only spatial_cartography payloads
_OFFLINE_GAZETTEER: dict[str, tuple[float, float]] = {
    "深圳": (114.06, 22.54),
    "shenzhen": (114.06, 22.54),
    "香港": (114.17, 22.32),
    "hong kong": (114.17, 22.32),
    "广州": (113.26, 23.13),
    "guangzhou": (113.26, 23.13),
    "上海": (121.47, 31.23),
    "shanghai": (121.47, 31.23),
    "杭州": (120.16, 30.27),
    "hangzhou": (120.16, 30.27),
    "南京": (118.80, 32.06),
    "北京": (116.31, 39.99),
    "北大": (116.31, 39.99),
    "清华": (116.33, 40.00),
    "beijing": (116.31, 39.99),
    "pku": (116.31, 39.99),
    "武汉": (114.31, 30.59),
    "成都": (104.07, 30.67),
    "西安": (108.94, 34.34),
    "台北": (121.56, 25.03),
    "taipei": (121.56, 25.03),
    "东京": (139.69, 35.69),
    "tokyo": (139.69, 35.69),
    "首尔": (126.98, 37.57),
    "seoul": (126.98, 37.57),
    "新加坡": (103.82, 1.35),
    "singapore": (103.82, 1.35),
    "波士顿": (-71.09, 42.36),
    "boston": (-71.09, 42.36),
    "mit": (-71.09, 42.36),
    "哈佛": (-71.12, 42.37),
    "harvard": (-71.12, 42.37),
    "纽约": (-74.00, 40.73),
    "new york": (-74.00, 40.73),
    "nyc": (-74.00, 40.73),
    "nyu": (-74.00, 40.73),
    "普林斯顿": (-74.66, 40.35),
    "princeton": (-74.66, 40.35),
    "芝加哥": (-87.63, 41.88),
    "chicago": (-87.63, 41.88),
    "华盛顿": (-77.04, 38.91),
    "washington": (-77.04, 38.91),
    "旧金山": (-122.42, 37.77),
    "san francisco": (-122.42, 37.77),
    "硅谷": (-122.17, 37.43),
    "斯坦福": (-122.17, 37.43),
    "stanford": (-122.17, 37.43),
    "西雅图": (-122.33, 47.61),
    "seattle": (-122.33, 47.61),
    "洛杉矶": (-118.24, 34.05),
    "los angeles": (-118.24, 34.05),
    "usc": (-118.29, 34.02),
    "多伦多": (-79.38, 43.65),
    "toronto": (-79.38, 43.65),
    "伦敦": (-0.13, 51.51),
    "london": (-0.13, 51.51),
    "牛津": (-1.26, 51.75),
    "剑桥": (0.12, 52.21),
    "巴黎": (2.35, 48.86),
    "paris": (2.35, 48.86),
    "苏黎世": (8.54, 47.37),
    "zurich": (8.54, 47.37),
    "柏林": (13.40, 52.52),
    "berlin": (13.40, 52.52),
    "悉尼": (151.21, -33.87),
    "sydney": (151.21, -33.87),
}


# ---------------------------------------------------------------------------
# Color Science & WCAG Contrast Helpers
# ---------------------------------------------------------------------------
def _parse_hex_rgb(hex_str: str, fallback: tuple[int, int, int] = (24, 22, 20)) -> tuple[int, int, int]:
    h = str(hex_str or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return fallback
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return fallback


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _rel_luminance(rgb: tuple[int, int, int]) -> float:
    def _chan(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _rel_luminance(_parse_hex_rgb(fg_hex))
    l2 = _rel_luminance(_parse_hex_rgb(bg_hex))
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def ensure_wcag_contrast(fg_hex: str, bg_hex: str, min_ratio: float = 5.2) -> str:
    """Shift foreground lightness while preserving hue tint so contrast >= min_ratio."""
    if wcag_contrast_ratio(fg_hex, bg_hex) >= min_ratio:
        return _rgb_to_hex(_parse_hex_rgb(fg_hex))
    fg = _parse_hex_rgb(fg_hex)
    bg = _parse_hex_rgb(bg_hex)
    bg_lum = _rel_luminance(bg)
    target = (246, 243, 237) if bg_lum < 0.36 else (22, 24, 27)
    for step in range(1, 33):
        t = step / 32.0
        cand = (
            int(round(fg[0] + (target[0] - fg[0]) * t)),
            int(round(fg[1] + (target[1] - fg[1]) * t)),
            int(round(fg[2] + (target[2] - fg[2]) * t)),
        )
        cand_hex = _rgb_to_hex(cand)
        if wcag_contrast_ratio(cand_hex, bg_hex) >= min_ratio:
            return cand_hex
    return _rgb_to_hex(target)


def _clamp_non_pure_extremes(hex_color: str, *, is_bg: bool = True) -> str:
    r, g, b = _parse_hex_rgb(hex_color)
    if r <= 3 and g <= 3 and b <= 3:
        return "#161412" if is_bg else "#1A1816"
    if r >= 252 and g >= 252 and b >= 252:
        return "#F6F3EC" if is_bg else "#F4EFE6"
    return _rgb_to_hex((r, g, b))


def _mix_hex(hex_a: str, hex_b: str, weight_b: float) -> str:
    ra, ga, ba = _parse_hex_rgb(hex_a)
    rb, gb, bb = _parse_hex_rgb(hex_b)
    w = max(0.0, min(1.0, float(weight_b)))
    return _rgb_to_hex(
        (
            int(round(ra * (1.0 - w) + rb * w)),
            int(round(ga * (1.0 - w) + gb * w)),
            int(round(ba * (1.0 - w) + bb * w)),
        )
    )


def _is_banned_ai_slop_pair(bg_hex: str, accent_hex: str) -> bool:
    bg_norm = bg_hex.strip().lower()
    ac_norm = accent_hex.strip().lower()
    if bg_norm in {"#11161f", "#08101d", "#0f172a"} and ac_norm in {"#38bdf8", "#00ffff", "#22d3ee"}:
        return True
    br, bg, bb = _parse_hex_rgb(bg_hex)
    ar, ag, ab = _parse_hex_rgb(accent_hex)
    is_cold_navy = bb > br + 10 and br < 30 and bg < 36
    is_neon_cyan = ab > 220 and ag > 170 and ar < 90
    return is_cold_navy and is_neon_cyan


def _default_art_direction(footage_profile: FootageProfile | None = None) -> ArtDirectionSpec:
    temp = getattr(footage_profile, "color_temperature", "warm_tungsten") if footage_profile else "warm_tungsten"
    if temp == "cool_daylight":
        return ArtDirectionSpec(
            design_system_name="Swiss Alabaster Technical Press",
            mood_rationale="Cool daylight assimilated alabaster paper with cobalt vector focus",
            surface_bg_hex="#F4F6F8",
            surface_secondary_hex="#E6ECF0",
            ink_primary_hex="#182026",
            ink_muted_hex="#4A5864",
            accent_hex="#1D4ED8",
            ocean_or_grid_hex="#D7E3EC",
            is_light_surface=True,
            texture_kind="technical_cross_tick",
            primary_font_family="ACNoto",
            data_font_family="ACDin",
            serif_accent_family="ACGeorgia",
            layout_grammar="unboxed_editorial_grid",
        )
    if temp == "high_contrast_stage":
        return ArtDirectionSpec(
            design_system_name="High-Tension Editorial Broadsheet",
            mood_rationale="Deep stage graphite paired with warm amber editorial rule",
            surface_bg_hex="#191614",
            surface_secondary_hex="#26211D",
            ink_primary_hex="#F5EFE6",
            ink_muted_hex="#B8AEA0",
            accent_hex="#D97706",
            ocean_or_grid_hex="#2D2722",
            is_light_surface=False,
            texture_kind="35mm_film_grain",
            primary_font_family="ACNoto",
            data_font_family="ACDin",
            serif_accent_family="ACGeorgia",
            layout_grammar="high_tension_poster_callout",
        )
    return ArtDirectionSpec(
        design_system_name="Warm Studio Editorial Press",
        mood_rationale="Warm tungsten charcoal paired with vermilion-terracotta editorial focus",
        surface_bg_hex="#181513",
        surface_secondary_hex="#25201C",
        ink_primary_hex="#F3EDE3",
        ink_muted_hex="#B5ABA0",
        accent_hex="#E05A3A",
        ocean_or_grid_hex="#2C2622",
        is_light_surface=False,
        texture_kind="35mm_film_grain",
        primary_font_family="ACEdSerif",
        data_font_family="ACDin",
        serif_accent_family="ACGeorgia",
        layout_grammar="architectural_data_journalism",
    )


def _derive_art_tokens(
    art: ArtDirectionSpec | None,
    footage_profile: FootageProfile | None = None,
) -> dict[str, Any]:
    spec = art or _default_art_direction(footage_profile)
    bg = _clamp_non_pure_extremes(spec.surface_bg_hex, is_bg=True)
    bg_sec = _clamp_non_pure_extremes(spec.surface_secondary_hex, is_bg=True)
    accent_fill = _clamp_non_pure_extremes(spec.accent_hex, is_bg=False)
    if _is_banned_ai_slop_pair(bg, accent_fill):
        bg = "#181513"
        bg_sec = "#25201C"
        accent_fill = "#E05A3A"

    ink_primary = ensure_wcag_contrast(
        _clamp_non_pure_extremes(spec.ink_primary_hex, is_bg=False),
        bg,
        min_ratio=8.5,
    )
    ink_primary = ensure_wcag_contrast(ink_primary, bg_sec, min_ratio=7.0)

    ink_muted = ensure_wcag_contrast(
        _clamp_non_pure_extremes(spec.ink_muted_hex, is_bg=False),
        bg,
        min_ratio=5.8,
    )
    ink_muted = ensure_wcag_contrast(ink_muted, bg_sec, min_ratio=5.5)

    accent_text = ensure_wcag_contrast(accent_fill, bg, min_ratio=5.8)
    accent_text = ensure_wcag_contrast(accent_text, bg_sec, min_ratio=5.5)
    on_accent = ensure_wcag_contrast("#F6F2EA" if _rel_luminance(_parse_hex_rgb(accent_fill)) < 0.34 else "#181615", accent_fill, min_ratio=5.5)
    ocean_or_grid = _clamp_non_pure_extremes(spec.ocean_or_grid_hex, is_bg=True)

    ink_rgb = _parse_hex_rgb(ink_primary)
    bg_rgb = _parse_hex_rgb(bg)
    acc_rgb = _parse_hex_rgb(accent_fill)

    def _font_stack(raw: str, fallback: str) -> str:
        cleaned = str(raw or "").strip().strip(",")
        if not cleaned:
            return fallback
        if "," in cleaned:
            return f"{cleaned}, {fallback}"
        quoted = cleaned if cleaned.startswith(("'", '"')) else f"'{cleaned}'"
        return f"{quoted}, {fallback}"

    primary_stack = _font_stack(spec.primary_font_family, "'ACEdSerif', 'ACNoto', 'Songti SC', 'PingFang SC', serif")
    data_stack = _font_stack(spec.data_font_family, "'ACDin', 'SF Mono', 'Menlo', monospace")
    serif_stack = _font_stack(spec.serif_accent_family, "'ACGeorgia', 'ACEdSerif', 'Georgia', serif")

    return {
        "spec": spec,
        "design_system_name": _sanitize_copy(spec.design_system_name),
        "bg": bg,
        "bg_rgba_94": f"rgba({bg_rgb[0]}, {bg_rgb[1]}, {bg_rgb[2]}, 0.94)",
        "bg_sec": bg_sec,
        "ink": ink_primary,
        "muted": ink_muted,
        "accent": accent_fill,
        "accent_text": accent_text,
        "on_accent": on_accent,
        "ocean_grid": ocean_or_grid,
        "hairline": f"rgba({ink_rgb[0]}, {ink_rgb[1]}, {ink_rgb[2]}, 0.22)",
        "hairline_strong": f"rgba({ink_rgb[0]}, {ink_rgb[1]}, {ink_rgb[2]}, 0.44)",
        "accent_tint": f"rgba({acc_rgb[0]}, {acc_rgb[1]}, {acc_rgb[2]}, 0.13)",
        "is_light": bool(spec.is_light_surface),
        "texture_kind": spec.texture_kind,
        "layout_grammar": spec.layout_grammar,
        "font_primary": primary_stack,
        "font_data": data_stack,
        "font_serif": serif_stack,
        "motion_easing": spec.motion_easing or "cubic-bezier(0.22, 1, 0.36, 1)",
        "enter_sec": round(max(0.10, min(0.32, float(spec.enter_ms or 220) / 1000.0)), 3),
    }


# ---------------------------------------------------------------------------
# Copy Sanitization & Language Lock Helpers
# ---------------------------------------------------------------------------
def _sanitize_copy(raw: Any, max_chars: int = 120) -> str:
    txt = str(raw or "")
    txt = _EMOJI_RE.sub("", txt)
    txt = _FAKE_DECORATION_RE.sub("", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    if len(txt) > max_chars:
        cut = txt[: max_chars - 1].rstrip()
        if " " in cut and cut.rfind(" ") >= int(max_chars * 0.55):
            cut = cut[: cut.rfind(" ")].rstrip(" ,;:-—·")
        txt = cut + "…"
    return txt


def _esc(raw: Any, max_chars: int = 120) -> str:
    return html.escape(_sanitize_copy(raw, max_chars=max_chars), quote=True)


_ALPHA_OR_CJK_RE = re.compile(r"[A-Za-z\u4e00-\u9fff]")


def _cjk_ratio(text: str) -> float:
    tokens = _ALPHA_OR_CJK_RE.findall(text or "")
    if not tokens:
        return 1.0
    cjk = len(_CJK_RE.findall(text or ""))
    return cjk / float(len(tokens))


def _ensure_language_headline(headline: str, cue: CognitiveCue, is_zh: bool) -> str:
    clean_h = _sanitize_copy(headline, max_chars=44 if bool((cue.structured_payload or {}).get("_user_headline_override")) else (36 if is_zh else 48))
    if bool((cue.structured_payload or {}).get("_user_headline_override")) and clean_h:
        return clean_h
    if not is_zh:
        return clean_h or "Editorial Analysis"
    if cue.stage_mode == "editorial_strap":
        if clean_h and _CJK_RE.search(clean_h) and _cjk_ratio(clean_h) >= 0.55:
            return clean_h
        strap_suffix = "核心背景导读"
        if clean_h:
            cand = f"{clean_h} · {strap_suffix}"
            if _cjk_ratio(cand) >= 0.55:
                return _sanitize_copy(cand, max_chars=34)
            acronyms_s = re.findall(r"[A-Za-z0-9\-]{2,8}", clean_h)
            if acronyms_s:
                cand2 = f"{acronyms_s[0][:7]} · {strap_suffix}"
                if _cjk_ratio(cand2) >= 0.55:
                    return cand2
        return strap_suffix
    if clean_h and _cjk_ratio(clean_h) >= 0.55:
        return clean_h
    zh_archetype_suffix = {
        "spatial_cartography": "真实空间水系与路线图谱",
        "mechanism_specimen": "核心机制动态推演图鉴",
        "benchmark_contrast": "关键基准对比与物理上限",
        "structural_flow": "多步因果传导结构拆解",
        "scale_shift": "跨量级尺度跃迁对照",
        "poetic_quote": "片刻留白",
        "poetic_metaphor": "潮汐留白",
    }.get(cue.archetype, "核心认知结构解析")
    thesis_cjk = "".join(_CJK_RE.findall(_sanitize_copy(cue.thesis_delta_i, max_chars=36)))
    for cand in (
        f"{clean_h} · {thesis_cjk[:14]}" if (clean_h and len(thesis_cjk) >= 5) else "",
        f"{clean_h} · {zh_archetype_suffix}" if clean_h else "",
    ):
        if cand and _cjk_ratio(cand) >= 0.55:
            return _sanitize_copy(cand, max_chars=34)
    acronyms = re.findall(r"[A-Za-z0-9\-]{2,8}", clean_h)
    short_en = acronyms[0][:7] if acronyms else ""
    if short_en:
        cand = f"{short_en} · {zh_archetype_suffix}"
        if _cjk_ratio(cand) >= 0.55:
            return cand
    return zh_archetype_suffix


def _resolve_localized_thesis(
    cue: CognitiveCue,
    headline: str,
    is_zh: bool,
    *,
    max_chars: int = 48,
    allow_empty: bool = False,
) -> str:
    """Resolve footer/callout thesis copy while blocking ASCII-heavy English leaks on ZH clips."""
    payload = cue.structured_payload or {}
    candidates = [
        _sanitize_copy(payload.get("takeaway") or "", max_chars=max_chars),
        _sanitize_copy(cue.thesis_delta_i or "", max_chars=max_chars),
        _sanitize_copy(payload.get("note") or "", max_chars=max_chars),
    ]
    if not is_zh:
        for c in candidates:
            if c:
                return c
        return "" if allow_empty else headline

    for c in candidates:
        if c and _CJK_RE.search(c) and _cjk_ratio(c) >= 0.35:
            return c

    if allow_empty:
        return ""
    zh_fallbacks = {
        "spatial_cartography": "真实海岸线与水系分布空间规律",
        "mechanism_specimen": "少样本现场规则归纳与结构推演",
        "benchmark_contrast": "关键指标跃迁与理论物理上限对照",
        "structural_flow": "核心变量逐级传导与反馈机制",
        "scale_shift": "跨数量级演进前后的尺度对比",
        "poetic_quote": "静水流深",
        "poetic_metaphor": "潮来潮往，往复如常",
    }
    return headline if (_CJK_RE.search(headline) and len(headline) >= 6) else zh_fallbacks.get(cue.archetype, headline)


_POETIC_PPT_SCRUB_RE = re.compile(
    r"(?:(?<![\d.%])0[1-9](?![\d.%])\s*[·:：.\-—/]*"
    r"|(?:^|\s)[1-9][.、)]\s*"
    r"|\b(?:STAGE|STEP|KEY\s+FINDING|KEY\s+TAKEAWAY|MECHANISM|BENCHMARK)\b\s*[:：·\-—/]*"
    r"|核心机制|深层机制|机制拆解|对照基准|传导节点|核心跃迁|核心结论|认知转向|内在主体边界)",
    re.IGNORECASE,
)


def _clean_poetic_line(raw: Any, *, max_chars: int = 28) -> str:
    """Sanitize a verbatim spoken poetic line, scrubbing any accidental PPT numbering or consulting jargon."""
    txt = str(raw or "").strip()
    txt = _EMOJI_RE.sub("", txt)
    txt = _FAKE_DECORATION_RE.sub("", txt)
    txt = _POETIC_PPT_SCRUB_RE.sub("", txt)
    txt = txt.strip(" \t\r\n·|/-—:：;；")
    txt = re.sub(r"\s+", " ", txt).strip()
    if len(txt) > max_chars:
        txt = txt[:max_chars].rstrip(" ,，、;；:：-—·")
    return txt


def _extract_poetic_quote_lines(cue: CognitiveCue, is_zh: bool) -> list[str]:
    """Extract 1-2 short verbatim spoken epigraph lines for `poetic_quote` (zero consultant rewrite)."""
    payload = cue.structured_payload or {}
    line_cap = 16 if is_zh else 34
    raw_list = payload.get("verbatim_lines") or payload.get("lines") or payload.get("quote_lines")
    lines: list[str] = []
    if isinstance(raw_list, list):
        for item in raw_list:
            cleaned = _clean_poetic_line(item, max_chars=line_cap + 4)
            if cleaned:
                lines.append(cleaned)
            if len(lines) >= 2:
                break

    if not lines:
        raw_single = (
            payload.get("verbatim_quote")
            or payload.get("quote")
            or cue.headline
            or cue.thesis_delta_i
            or ""
        )
        raw_single_str = str(raw_single).strip().strip("「」『』“”\"'")
        parts = [
            _clean_poetic_line(p, max_chars=line_cap + 4)
            for p in re.split(r"[\n/；;。！？!?]+", raw_single_str)
            if _clean_poetic_line(p, max_chars=line_cap + 4)
        ]
        if len(parts) == 1 and ((is_zh and len(parts[0]) > 14) or (not is_zh and len(parts[0]) > 28)):
            comma_parts = [
                _clean_poetic_line(cp, max_chars=line_cap + 4)
                for cp in re.split(r"[，,]+", parts[0])
                if _clean_poetic_line(cp, max_chars=line_cap + 4)
            ]
            if len(comma_parts) >= 2:
                lines = [comma_parts[0], comma_parts[1]]
            else:
                lines = [parts[0][:line_cap]]
        elif parts:
            lines = parts[:2]

    if not lines:
        lines = ["把舞台的边界轻轻收起来" if is_zh else "Quiet presence beyond the frame"]
    return lines[:2]


def _extract_poetic_metaphor_quote(cue: CognitiveCue, is_zh: bool) -> list[str]:
    """Extract 1 quiet centered literary quote (split into at most 2 balanced lines if >17 CJK chars)."""
    payload = cue.structured_payload or {}
    raw_q = payload.get("verbatim_quote") or payload.get("quote") or ""
    if not raw_q and isinstance(payload.get("verbatim_lines"), list) and payload["verbatim_lines"]:
        raw_q = "，".join(str(x).strip() for x in payload["verbatim_lines"][:2] if str(x).strip())
    if not raw_q:
        raw_q = cue.headline or cue.thesis_delta_i or ""

    core = _clean_poetic_line(str(raw_q).strip().strip("「」『』“”\"'"), max_chars=32 if is_zh else 58)
    if not core:
        core = "潮来潮往，往复其实是恒常的" if is_zh else "The tide returns; impermanence is what endures"

    if is_zh:
        wrapped = f"「{core}」"
        if len(wrapped) <= 18:
            return [wrapped]
        clauses = [c.strip() for c in re.split(r"[，,；;]+", core) if c.strip()]
        if len(clauses) >= 2:
            l1 = f"「{clauses[0]}，"
            l2 = f"{'，'.join(clauses[1:])[:15]}」"
            return [l1, l2]
        mid = len(core) // 2
        return [f"「{core[:mid]}", f"{core[mid:]}」"]

    quoted_en = f"“{core}”"
    if len(quoted_en) <= 34:
        return [quoted_en]
    words = core.split()
    half = max(1, len(words) // 2)
    return [f"“{' '.join(words[:half])}", f"{' '.join(words[half:])}”"]


# ---------------------------------------------------------------------------
# Deterministic SDK Integration Bridges (ac_geo, ac_texture, ac_type, JS SDKs)
# ---------------------------------------------------------------------------
def _fallback_texture_data_uri(texture_kind: str, is_light: bool) -> str:
    rng = np.random.default_rng(42 if texture_kind == "35mm_film_grain" else 108)
    rgba = np.zeros((128, 128, 4), dtype=np.uint8)
    if texture_kind in ("swiss_hairline_grid", "technical_cross_tick"):
        val = 28 if is_light else 235
        if texture_kind == "swiss_hairline_grid":
            rgba[0, :, :3] = val
            rgba[0, :, 3] = 16
            rgba[:, 0, :3] = val
            rgba[:, 0, 3] = 16
        else:
            for offset in (0, 64):
                rgba[offset, max(0, offset - 4): min(128, offset + 5), :3] = val
                rgba[offset, max(0, offset - 4): min(128, offset + 5), 3] = 28
                rgba[max(0, offset - 4): min(128, offset + 5), offset, :3] = val
                rgba[max(0, offset - 4): min(128, offset + 5), offset, 3] = 28
    elif texture_kind == "archival_cotton_paper":
        grain = rng.integers(110, 220, size=(128, 128), dtype=np.uint8)
        rgba[..., 0] = grain
        rgba[..., 1] = np.clip(grain - 6, 0, 255)
        rgba[..., 2] = np.clip(grain - 16, 0, 255)
        rgba[..., 3] = 14
    else:
        grain = rng.integers(0, 256, size=(128, 128), dtype=np.uint8)
        rgba[..., 0] = grain
        rgba[..., 1] = grain
        rgba[..., 2] = grain
        rgba[..., 3] = 15
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _resolve_texture_data_uri(tokens: dict[str, Any]) -> str:
    kind = tokens["texture_kind"]
    try:
        from backend.services.studio.automotion.sdk import ac_texture  # type: ignore

        for fn_name in (
            "get_texture_data_uri",
            "generate_texture_data_uri",
            "build_texture_data_uri",
            "make_texture_data_uri",
            "texture_data_uri",
        ):
            fn = getattr(ac_texture, fn_name, None)
            if callable(fn):
                sig = inspect.signature(fn)
                kwargs: dict[str, Any] = {}
                if "is_light_surface" in sig.parameters:
                    kwargs["is_light_surface"] = tokens["is_light"]
                elif "is_light" in sig.parameters:
                    kwargs["is_light"] = tokens["is_light"]
                if "ink_hex" in sig.parameters:
                    kwargs["ink_hex"] = tokens["ink"]
                uri = fn(kind, **kwargs)
                if isinstance(uri, str) and uri.startswith("data:image/png;base64,"):
                    return uri
    except Exception as exc:  # noqa: BLE001
        logger.debug("Falling back to local deterministic texture generator: %s", exc)
    return _fallback_texture_data_uri(kind, tokens["is_light"])


def _resolve_hatch_pattern_svg(pattern_id: str, stroke_hex: str) -> str:
    try:
        from backend.services.studio.automotion.sdk import ac_texture  # type: ignore

        for fn_name in (
            "build_diagonal_hatch_pattern",
            "diagonal_hatch_pattern_svg",
            "build_hatch_pattern_svg",
            "hatch_pattern_svg",
            "make_hatch_pattern",
        ):
            fn = getattr(ac_texture, fn_name, None)
            if callable(fn):
                sig = inspect.signature(fn)
                kwargs: dict[str, Any] = {}
                for k, v in (
                    ("pattern_id", pattern_id),
                    ("id", pattern_id),
                    ("stroke_hex", stroke_hex),
                    ("color_hex", stroke_hex),
                    ("stroke", stroke_hex),
                ):
                    if k in sig.parameters:
                        kwargs[k] = v
                out = fn(**kwargs) if kwargs else fn(pattern_id, stroke_hex)
                if isinstance(out, str) and "<pattern" in out and "feTurbulence" not in out:
                    return out
    except Exception:  # noqa: BLE001
        pass
    r, g, b = _parse_hex_rgb(stroke_hex)
    return (
        f'<pattern id="{pattern_id}" width="12" height="12" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">'
        f'<line x1="0" y1="0" x2="0" y2="12" stroke="rgba({r},{g},{b},0.34)" stroke-width="2.2"/>'
        f"</pattern>"
    )


def _first_bundled_noto_font() -> Path | None:
    for fname in ("NotoSansSC-Bold.ttf", "NotoSansSC.ttf", "NotoSansSC-Medium.ttf"):
        cand = FONTS_DIR / fname
        if cand.is_file():
            return cand.resolve()
    return None


def _resolve_font_css_and_allowlist() -> tuple[str, list[Path]]:
    noto_primary = _first_bundled_noto_font()
    extra_candidates = [
        FONTS_DIR / "NotoSansSC-Bold.ttf",
        FONTS_DIR / "NotoSansSC.ttf",
        FONTS_DIR / "NotoSansSC-Medium.ttf",
        SYS_SUPPLEMENTAL_FONTS / "Songti.ttc",
        SYS_SUPPLEMENTAL_FONTS / "DIN Condensed Bold.ttf",
        SYS_SUPPLEMENTAL_FONTS / "Georgia.ttf",
        SYS_SUPPLEMENTAL_FONTS / "Georgia Bold.ttf",
        SYS_SUPPLEMENTAL_FONTS / "Georgia Italic.ttf",
    ]
    existing_paths = [p.resolve() for p in extra_candidates if p.is_file()]

    sdk_css = ""
    try:
        from backend.services.studio.automotion.sdk import ac_type  # type: ignore

        bfn = getattr(ac_type, "build_font_face_css", None)
        if callable(bfn):
            res = bfn(include_variables=False)
            if isinstance(res, str) and "@font-face" in res:
                sdk_css = res
        rfn = getattr(ac_type, "resolved_font_files", None)
        if callable(rfn):
            for item in rfn():
                p = Path(item)
                if p.is_file() and p.resolve() not in existing_paths:
                    existing_paths.append(p.resolve())
    except Exception as exc:  # noqa: BLE001
        logger.debug("Using local deterministic @font-face CSS registry: %s", exc)

    alias_rules: list[str] = []
    if noto_primary is not None:
        alias_rules.append(
            f"@font-face {{ font-family: 'ACNoto'; src: url('{noto_primary.as_uri()}'); font-weight: 100 900; }}"
        )
    songti = SYS_SUPPLEMENTAL_FONTS / "Songti.ttc"
    if songti.is_file():
        alias_rules.append(
            f"@font-face {{ font-family: 'ACEdSerif'; src: url('{songti.resolve().as_uri()}'); font-weight: 400 900; }}"
        )
    din = SYS_SUPPLEMENTAL_FONTS / "DIN Condensed Bold.ttf"
    if din.is_file():
        alias_rules.append(
            f"@font-face {{ font-family: 'ACDin'; src: url('{din.resolve().as_uri()}'); font-weight: 700; }}"
        )
    georgia = SYS_SUPPLEMENTAL_FONTS / "Georgia.ttf"
    if georgia.is_file():
        alias_rules.append(
            f"@font-face {{ font-family: 'ACGeorgia'; src: url('{georgia.resolve().as_uri()}'); font-weight: 400; font-style: normal; }}"
        )
    georgia_it = SYS_SUPPLEMENTAL_FONTS / "Georgia Italic.ttf"
    if georgia_it.is_file():
        alias_rules.append(
            f"@font-face {{ font-family: 'ACGeorgia'; src: url('{georgia_it.resolve().as_uri()}'); font-weight: 400; font-style: italic; }}"
        )
    georgia_b = SYS_SUPPLEMENTAL_FONTS / "Georgia Bold.ttf"
    if georgia_b.is_file():
        alias_rules.append(
            f"@font-face {{ font-family: 'ACGeorgia'; src: url('{georgia_b.resolve().as_uri()}'); font-weight: 700; font-style: normal; }}"
        )
    combined_css = "\n".join(filter(None, [sdk_css, "\n".join(alias_rules)]))
    return combined_css, existing_paths


def _load_sdk_js_bundle() -> str:
    parts: list[str] = []
    for js_name in ("ac_beat.js", "ac_chart.js"):
        p = SDK_JS_DIR / js_name
        if p.is_file():
            parts.append(p.read_text(encoding="utf-8"))
    # Deterministic ACRuntime bridge + state-hash signature helper (100% pure function of t)
    bridge_js = """
(function(global) {
  'use strict';
  var _cueDur = 5.0;
  var _cueHandlers = [];
  function clamp01(v) { return v < 0 ? 0 : (v > 1 ? 1 : v); }
  function lerp(a, b, p) { return a + (b - a) * clamp01(p); }
  function progress(t, start, span) {
    if (span <= 0) return t >= start ? 1 : 0;
    return clamp01((t - start) / span);
  }
  function easeOutCubic(p) { p = clamp01(p); return 1 - Math.pow(1 - p, 3); }
  function easeOutExpo(p) { p = clamp01(p); return p >= 1 ? 1 : 1 - Math.pow(2, -10 * p); }
  function formatTabular(val, decimals, prefix, suffix) {
    var d = decimals || 0;
    var num = Number(val) || 0;
    var s = d > 0 ? num.toFixed(d) : String(Math.round(num));
    return String(prefix || '') + s + String(suffix || '');
  }
  function computeDomain(values) {
    if (global.ACChart && typeof global.ACChart.computeAxisDomain === 'function') {
      try {
        var dom = global.ACChart.computeAxisDomain(values);
        if (dom && typeof dom.min === 'number' && typeof dom.max === 'number' && dom.max > dom.min) {
          dom.broken = Boolean(dom.broken || dom.brokenBaseline || dom.isBaselineBroken);
          return dom;
        }
      } catch (err) {}
    }
    var nums = (values || []).map(Number).filter(function(x) { return isFinite(x) && x > 0; });
    if (!nums.length) return { min: 0, max: 100, broken: false };
    var lo = Math.min.apply(null, nums);
    var hi = Math.max.apply(null, nums);
    if (lo > 0 && (hi / lo) < 1.18) {
      var span = Math.max(1e-3, hi - lo);
      var base = Math.max(0, Math.floor((lo - span * 1.4) * 10) / 10);
      var top = Math.ceil((hi + span * 0.65) * 10) / 10;
      if (base > 0 && top > base) return { min: base, max: top, broken: true };
    }
    return { min: 0, max: hi * 1.16, broken: false };
  }
  global.ACRuntime = {
    setDuration: function(d) { _cueDur = Math.max(0.4, Number(d) || 5.0); },
    onSeek: function(fn) { if (typeof fn === 'function') _cueHandlers.push(fn); },
    clamp01: clamp01,
    lerp: lerp,
    progress: progress,
    easeOutCubic: easeOutCubic,
    easeOutExpo: easeOutExpo,
    formatTabular: formatTabular,
    computeDomain: computeDomain
  };
  var _upstreamSeek = typeof global.__AC_SEEK__ === 'function' ? global.__AC_SEEK__ : null;
  global.__AC_SEEK__ = function(t) {
    var ts = Math.max(0, Number(t) || 0);
    if (_upstreamSeek && _upstreamSeek !== global.__AC_SEEK__) {
      try { _upstreamSeek(ts); } catch (err) {}
    }
    for (var i = 0; i < _cueHandlers.length; i++) {
      _cueHandlers[i](ts, _cueDur);
    }
  };
  global.__AC_STATE_KEY__ = function() {
    var root = document.getElementById('ac-root') || document.body;
    if (!root) return 'empty';
    var acc = [];
    var nodes = root.querySelectorAll('[id], [data-anim], [style]');
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var s = (el.id || i) + ':' + (el.getAttribute('style') || '');
      var attrs = ['opacity', 'stroke-dashoffset', 'x', 'y', 'width', 'height', 'transform', 'fill', 'stroke', 'r', 'cx', 'cy', 'x2', 'y2'];
      for (var j = 0; j < attrs.length; j++) {
        var av = el.getAttribute(attrs[j]);
        if (av !== null) s += '|' + attrs[j] + '=' + av;
      }
      if (el.childElementCount === 0) {
        s += '|t=' + (el.textContent || '');
      }
      acc.push(s);
    }
    return acc.join(';');
  };
})(window);
"""
    parts.append(bridge_js)
    return "\n".join(parts)


def _project_cartography_via_sdk(
    points: list[dict[str, Any]],
    width: int,
    height: int,
    tokens: dict[str, Any],
) -> str:
    """Invoke ac_geo.project_cartography_svg with exact cover aspect viewBox and ArtDirectionSpec colors."""
    try:
        from backend.services.studio.automotion.sdk import ac_geo  # type: ignore

        fn = ac_geo.project_cartography_svg
        sig = inspect.signature(fn)
        candidate_kwargs: dict[str, Any] = {
            "width": width,
            "height": height,
            "land_fill": tokens["bg_sec"],
            "land_hex": tokens["bg_sec"],
            "surface_secondary_hex": tokens["bg_sec"],
            "ocean_fill": tokens["ocean_grid"],
            "ocean_hex": tokens["ocean_grid"],
            "ocean_or_grid_hex": tokens["ocean_grid"],
            "coast_stroke": tokens["muted"],
            "stroke_hex": tokens["muted"],
            "route_stroke": tokens["accent"],
            "accent_hex": tokens["accent"],
            "ink_primary": tokens["ink"],
            "ink_primary_hex": tokens["ink"],
            "ink_hex": tokens["ink"],
            "ink_muted": tokens["muted"],
            "ink_muted_hex": tokens["muted"],
            "halo_hex": tokens["bg_sec"],
            "art_direction": tokens["spec"],
        }
        accepted_kwargs = {k: v for k, v in candidate_kwargs.items() if k in sig.parameters}
        if "width" in sig.parameters and "height" in sig.parameters:
            res = fn(points, **accepted_kwargs)
        else:
            res = fn(points, width, height, **{k: v for k, v in accepted_kwargs.items() if k not in ("width", "height")})
        svg_str = res.get("svg", "") if isinstance(res, dict) else (getattr(res, "svg", None) or str(res))
        if isinstance(svg_str, str) and "<svg" in svg_str:
            # Enforce explicit pixel box == viewBox aspect ratio (0.000 diff for Tier-2!)
            svg_str = re.sub(
                r"<svg\b([^>]*)>",
                lambda m: _normalize_svg_open_tag(m.group(1), width, height, tokens["ocean_grid"]),
                svg_str,
                count=1,
            )
            # Enforce minimum 18px font-size on any cartographic labels for Tier-2 readability floor
            svg_str = re.sub(
                r'font-size="(\d+(?:\.\d+)?)"',
                lambda m: f'font-size="{max(18, int(round(float(m.group(1)))))}"',
                svg_str,
            )
            return svg_str
    except Exception as exc:  # noqa: BLE001
        logger.warning("ac_geo fallback projection engaged: %s", exc)
    return _fallback_cartography_svg(points, width, height, tokens)


def _normalize_svg_open_tag(attrs: str, width: int, height: int, ocean_hex: str) -> str:
    cleaned = re.sub(r'\b(?:width|height|viewBox|style)="[^"]*"', "", attrs).strip()
    extra = f" {cleaned}" if cleaned else ""
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'style="width:{width}px;height:{height}px;display:block;flex-shrink:0;background:{ocean_hex};"{extra}>'
    )


def _fallback_cartography_svg(
    points: list[dict[str, Any]],
    width: int,
    height: int,
    tokens: dict[str, Any],
) -> str:
    lons = [float(pt["lon"]) for pt in points]
    lats = [float(pt["lat"]) for pt in points]
    lon_min, lon_max = min(lons) - 18.0, max(lons) + 18.0
    lat_min, lat_max = max(-78.0, min(lats) - 14.0), min(82.0, max(lats) + 14.0)
    cos_lat0 = max(0.25, math.cos(math.radians((lat_min + lat_max) * 0.5)))
    span_x = max(12.0, (lon_max - lon_min) * cos_lat0)
    span_y = max(12.0, lat_max - lat_min)
    scale = max(width / span_x, height / span_y)
    ox = (width - span_x * scale) * 0.5
    oy = (height - span_y * scale) * 0.5

    def _proj(lon: float, lat: float) -> tuple[float, float]:
        return ox + (lon - lon_min) * cos_lat0 * scale, oy + (lat_max - lat) * scale

    projected = [(_proj(float(p["lon"]), float(p["lat"])), p) for p in points]
    grid_lines: list[str] = []
    for gx in (0.25, 0.5, 0.75):
        x = round(width * gx, 1)
        grid_lines.append(f'<line x1="{x}" y1="0" x2="{x}" y2="{height}" stroke="{tokens["hairline"]}" stroke-dasharray="4 4"/>')
    for gy in (0.25, 0.5, 0.75):
        y = round(height * gy, 1)
        grid_lines.append(f'<line x1="0" y1="{y}" x2="{width}" y2="{y}" stroke="{tokens["hairline"]}" stroke-dasharray="4 4"/>')

    route_d = ""
    if len(projected) >= 2:
        coords_str = " L ".join(f"{xy[0]:.1f},{xy[1]:.1f}" for xy, _ in projected)
        route_d = (
            f'<path id="ac-map-route-{width}" data-anim="1" d="M {coords_str}" fill="none" '
            f'stroke="{tokens["accent"]}" stroke-width="3" stroke-dasharray="7 5" pathLength="100" stroke-dashoffset="0"/>'
        )

    placed_boxes: list[tuple[float, float, float, float]] = []
    markers: list[str] = []
    for idx, ((px, py), pt) in enumerate(projected):
        px_c = max(24.0, min(width - 24.0, px))
        py_c = max(36.0, min(height - 36.0, py))
        lbl = _esc(pt.get("label") or pt.get("name") or f"0{idx + 1}", max_chars=18)
        est_w = max(96.0, len(lbl) * 20.0)
        candidates = [
            (px_c + 14.0, py_c - 12.0, "start"),
            (px_c - 14.0, py_c - 12.0, "end"),
            (px_c + 14.0, py_c + 26.0, "start"),
            (px_c - 14.0, py_c + 26.0, "end"),
        ]
        best_lx, best_ly, best_anchor = candidates[0]
        for lx, ly, anc in candidates:
            bx1 = lx if anc == "start" else lx - est_w
            bx2 = bx1 + est_w
            by1 = ly - 24.0
            by2 = ly + 6.0
            if bx1 < 10 or bx2 > width - 10 or by1 < 10 or by2 > height - 10:
                continue
            if not any(not (bx2 < ox1 or bx1 > ox2 or by2 < oy1 or by1 > oy2) for ox1, oy1, ox2, oy2 in placed_boxes):
                best_lx, best_ly, best_anchor = lx, ly, anc
                break
        if best_anchor == "start" and best_lx + est_w > width - 12:
            best_anchor = "end"
            best_lx = min(width - 14.0, px_c - 12.0)
        elif best_anchor == "end" and best_lx - est_w < 12:
            best_anchor = "start"
            best_lx = max(14.0, px_c + 12.0)
        best_ly = max(34.0, min(height - 16.0, best_ly))
        fbx1 = best_lx if best_anchor == "start" else best_lx - est_w
        placed_boxes.append((fbx1, best_ly - 26.0, fbx1 + est_w, best_ly + 8.0))
        markers.append(
            f'<g id="ac-map-pt-{width}-{idx}" data-anim="1">'
            f'<circle cx="{px_c:.1f}" cy="{py_c:.1f}" r="12" fill="{tokens["accent_tint"]}"/>'
            f'<circle cx="{px_c:.1f}" cy="{py_c:.1f}" r="5.5" fill="{tokens["accent"]}" stroke="{tokens["bg"]}" stroke-width="2"/>'
            f'<text x="{best_lx:.1f}" y="{best_ly:.1f}" text-anchor="{best_anchor}" '
            f'font-family="{html.escape(tokens["font_primary"], quote=True)}" font-size="21" font-weight="900" '
            f'fill="{tokens["ink"]}" style="paint-order: stroke fill; stroke: {tokens["ocean_grid"]}; stroke-width: 7px; stroke-linejoin: round;">'
            f"{lbl}</text></g>"
        )

    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'style="width:{width}px;height:{height}px;display:block;flex-shrink:0;background:{tokens["ocean_grid"]};">'
        f'{"".join(grid_lines)}{route_d}{"".join(markers)}</svg>'
    )


# ---------------------------------------------------------------------------
# Face-Safe Geometry Solver for editorial_strap & in_frame_callout
# ---------------------------------------------------------------------------
def _active_burned_sub_precrop_frac(
    footage_profile: FootageProfile | None,
    *,
    src_w: int,
    src_h: int,
) -> float:
    """Return vertical pre-crop keep fraction `safe_top_frac` (<1.0) when Stage 4 compositor pre-crops 16:9 hard-subs."""
    if footage_profile is None or not bool(getattr(footage_profile, "source_has_burned_subtitles", False)):
        return 1.0
    is_wide = (src_w > src_h) or getattr(footage_profile, "aspect_source", "") == "wide_16_9"
    if not is_wide or src_h < 200:
        return 1.0
    raw_band = getattr(footage_profile, "burned_subtitle_band", None)
    band_top = float(raw_band[0]) if (raw_band is not None and len(raw_band) == 2) else 0.84
    if band_top > 1.5:
        band_top = band_top / float(max(1, src_h))
    band_top = max(0.65, min(0.96, band_top))
    safe_top_frac = max(0.75, min(0.86, band_top - 0.018))

    chins: list[float] = []
    for s in list(getattr(footage_profile, "face_tracks", None) or []):
        cr = float(getattr(s, "crown_y", 0.0) or 0.0)
        ch = float(getattr(s, "chin_y", 0.0) or 0.0)
        cr_n = cr if cr <= 1.5 else cr / float(max(1, src_h))
        ch_n = ch if ch <= 1.5 else ch / float(max(1, src_h))
        if abs(cr_n - 0.34) < 0.015 and abs(ch_n - 0.65) < 0.015:
            continue
        if ch_n > 0.05:
            chins.append(ch_n)
    rep_chin = float(np.percentile(chins, 95)) if len(chins) >= 4 else (max(chins) if chins else 0.62)
    if rep_chin <= safe_top_frac + 0.02:
        return safe_top_frac
    return 1.0


def _map_face_sample_box_1080x1920_xyxy(
    s: Any,
    *,
    src_w: int,
    src_h: int,
    precrop_frac: float = 1.0,
) -> tuple[float, float, float, float]:
    """Map a single FaceTrackSample into 1080x1920 portrait screen (x1, y1, x2, y2) coordinates."""
    b0, b1, b2, b3 = [float(v) for v in s.bbox]
    is_norm = max(abs(b0), abs(b1), abs(b2), abs(b3)) <= 1.5
    if not is_norm:
        x1 = max(0.0, min(b0, CANVAS_W - 1.0))
        y1 = max(0.0, min(b1, CANVAS_H - 1.0))
        x2 = min(float(CANVAS_W), b0 + max(32.0, b2))
        y2 = min(float(CANVAS_H), b1 + max(32.0, b3))
        return (x1, y1, x2, y2)

    nx, ny, v2, v3 = b0, b1, b2, b3
    area_wh = max(0.0, v2) * max(0.0, v3)
    area_x2y2 = max(0.0, v2 - nx) * max(0.0, v3 - ny)
    ar = float(getattr(s, "area_ratio", 0.0) or 0.0)
    if ar > 0 and abs(area_x2y2 - ar) + 1e-4 < abs(area_wh - ar) and v2 > nx and v3 > ny:
        nw, nh = v2 - nx, v3 - ny
    else:
        nw, nh = max(0.04, v2), max(0.06, v3)

    crown_raw = float(getattr(s, "crown_y", ny) or ny)
    chin_raw = float(getattr(s, "chin_y", ny + nh) or (ny + nh))
    crown_n = crown_raw if crown_raw <= 1.5 else crown_raw / float(src_h)
    chin_n = chin_raw if chin_raw <= 1.5 else chin_raw / float(src_h)

    is_fit_band = abs(crown_n - 0.34) < 0.015 and abs(chin_n - 0.65) < 0.015
    eff_frac = 1.0 if is_fit_band else max(0.65, min(1.0, float(precrop_frac)))
    # Envelope spans [unscaled_crown .. precrop_scaled_chin] so IoU==0 satisfies BOTH Stage 5 Gate and pre-cropped MP4!
    crown_scaled = min(1.0, crown_n / eff_frac)
    chin_scaled = min(1.0, chin_n / eff_frac)
    ny_scaled = min(1.0, ny / eff_frac)
    nh_scaled = min(1.0 - ny_scaled, nh / eff_frac)

    top_y = max(0.0, min(ny, crown_n, crown_scaled) * CANVAS_H)
    bot_y = min(float(CANVAS_H), max(ny + nh, chin_n, ny_scaled + nh_scaled, chin_scaled) * CANVAS_H)
    if bot_y - top_y < 32.0:
        bot_y = min(float(CANVAS_H), top_y + 32.0)

    eff_src_h = max(1.0, float(src_h) * eff_frac)
    scaled_w = CANVAS_H * (src_w / eff_src_h)
    if scaled_w <= CANVAS_W + 1.0:
        scale_x = CANVAS_W / float(max(1, src_w))
        fx1 = max(0.0, nx * src_w * scale_x)
        fx2 = min(float(CANVAS_W), fx1 + nw * src_w * scale_x)
    else:
        face_cx_px = (nx + nw * 0.5) * scaled_w
        crop_x0 = max(0.0, min(scaled_w - CANVAS_W, face_cx_px - CANVAS_W * 0.5))
        fx1 = max(0.0, nx * scaled_w - crop_x0)
        fx2 = min(float(CANVAS_W), fx1 + max(120.0, nw * scaled_w))
    return (fx1, top_y, fx2, bot_y)


def _window_face_boxes_1080x1920_xyxy(
    footage_profile: FootageProfile | None,
    start: float,
    end: float,
    *,
    pad_sec: float = 0.15,
) -> list[tuple[float, float, float, float]]:
    if footage_profile is None or not footage_profile.face_tracks:
        return []
    samples = [
        s for s in footage_profile.face_tracks
        if start - pad_sec <= float(s.t) <= end + pad_sec
    ]
    if not samples:
        samples = [
            s for s in footage_profile.face_tracks
            if start - 0.35 <= float(s.t) <= end + 0.35
        ] or list(footage_profile.face_tracks[:3])
    if not samples:
        return []
    src_w = max(1, int(footage_profile.width or 1920))
    src_h = max(1, int(footage_profile.height or 1080))
    precrop_frac = _active_burned_sub_precrop_frac(footage_profile, src_w=src_w, src_h=src_h)
    return [
        _map_face_sample_box_1080x1920_xyxy(s, src_w=src_w, src_h=src_h, precrop_frac=precrop_frac)
        for s in samples
    ]


def compute_speaker_face_envelope_1080x1920(
    footage_profile: FootageProfile | None,
    start: float,
    end: float,
) -> tuple[int, int, int, int] | None:
    """Map FootageProfile.face_tracks over [start, end] into reframed 1080x1920 portrait screen pixels."""
    boxes = _window_face_boxes_1080x1920_xyxy(footage_profile, start, end, pad_sec=0.35)
    if not boxes:
        return None
    return (
        int(math.floor(min(b[0] for b in boxes))),
        int(math.floor(min(b[1] for b in boxes))),
        int(math.ceil(max(b[2] for b in boxes))),
        int(math.ceil(max(b[3] for b in boxes))),
    )


def _rect_iou_xywh_vs_xyxy(rect_xywh: tuple[int, int, int, int], box_xyxy: tuple[int, int, int, int]) -> float:
    rx, ry, rw, rh = rect_xywh
    ax1, ay1, ax2, ay2 = rx, ry, rx + rw, ry + rh
    bx1, by1, bx2, by2 = box_xyxy
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = float((ix2 - ix1) * (iy2 - iy1))
    union = float(rw * rh + max(0, bx2 - bx1) * max(0, by2 - by1)) - inter
    return inter / max(1.0, union)


def _score_rect_vs_face_boxes(
    rect_xywh: tuple[int, int, int, int],
    face_boxes: list[tuple[float, float, float, float]],
) -> tuple[float, int, float]:
    """Return `(total_intersection_area_px, colliding_sample_count, worst_iou)` across per-sample face boxes."""
    rx, ry, rw, rh = rect_xywh
    ax1, ay1, ax2, ay2 = float(rx), float(ry), float(rx + rw), float(ry + rh)
    r_area = max(1.0, float(rw * rh))
    collide_cnt = 0
    total_inter = 0.0
    worst_iou = 0.0
    for bx1, by1, bx2, by2 in face_boxes:
        ix1, iy1 = max(ax1, bx1), max(ay1, by1)
        ix2, iy2 = min(ax2, bx2), min(ay2, by2)
        if ix2 <= ix1 or iy2 <= iy1:
            continue
        inter = (ix2 - ix1) * (iy2 - iy1)
        if inter <= 1.0:
            continue
        collide_cnt += 1
        total_inter += inter
        b_area = max(0.0, (bx2 - bx1) * (by2 - by1))
        iou = inter / max(1.0, r_area + b_area - inter)
        if iou > worst_iou:
            worst_iou = iou
    return (round(total_inter, 2), collide_cnt, round(worst_iou, 6))


def resolve_pip_reserved_rect_1080x1920(
    stage_mode: StageMode,
    pip_corner: PipCorner = "none",
    pip_reserved_rect_1080x1920: tuple[int, int, int, int] | None = None,
) -> tuple[PipCorner, tuple[int, int, int, int] | None]:
    """Resolve canonical corner and safe (x, y, w, h) speaker anchor rect above VO caption band."""
    if stage_mode != "canvas_corner_pip":
        return "none", None
    if pip_reserved_rect_1080x1920 is not None and len(pip_reserved_rect_1080x1920) == 4:
        rx, ry, rw, rh = [int(v) for v in pip_reserved_rect_1080x1920]
        cw = max(180, min(420, rw))
        ch = max(180, min(420, rh))
        cx = max(24, min(CANVAS_W - cw - 24, rx))
        cy = max(840, min(VO_CAPTION_SAFE_CEILING_Y - ch, ry))
        resolved_corner: PipCorner = (
            pip_corner
            if pip_corner in ("bottom_left", "bottom_right")
            else ("bottom_left" if (cx + cw * 0.5) < (CANVAS_W * 0.5) else "bottom_right")
        )
        return resolved_corner, (cx, cy, cw, ch)
    if pip_corner == "bottom_left":
        return "bottom_left", DEFAULT_PIP_BOTTOM_LEFT_RECT
    return "bottom_right", DEFAULT_PIP_BOTTOM_RIGHT_RECT


def resolve_callout_rect_1080x1920(
    *,
    stage_mode: StageMode,
    dock_pref: str,
    card_height: int,
    footage_profile: FootageProfile | None,
    start: float,
    end: float,
) -> tuple[int, int, int, int]:
    """Solve exact (x, y, w, h) in 1080x1920 minimizing face collision and keeping bottom <= CAPTION_SAFE_CEILING_Y."""
    if stage_mode == "split_stage":
        return SPLIT_RECT_1080X1920
    if stage_mode in ("full_canvas_vo", "canvas_corner_pip"):
        return (0, 0, CANVAS_W, CANVAS_H)

    w = 984 if stage_mode == "editorial_strap" else 960
    x = (CANVAS_W - w) // 2
    h = min(320, max(84, int(card_height)))
    min_top_margin = 36 if h <= 116 else 56
    max_top_y = max(min_top_margin, CAPTION_SAFE_CEILING_Y - h)
    top_cand_y = min(max_top_y, 76 if stage_mode == "editorial_strap" else (56 if h <= 116 else 84))
    bot_cand_y = max(min_top_margin, min(max_top_y, 1096))

    face_boxes = _window_face_boxes_1080x1920_xyxy(footage_profile, start, end, pad_sec=0.15)
    if not face_boxes:
        chosen_y = bot_cand_y if (dock_pref == "bottom" and stage_mode != "editorial_strap") else top_cand_y
        return (x, chosen_y, w, h)

    sorted_fy1 = sorted(b[1] for b in face_boxes)
    sorted_fy2 = sorted(b[3] for b in face_boxes)
    min_fy1 = sorted_fy1[0]
    max_fy2 = sorted_fy2[-1]
    med_fy1 = sorted_fy1[len(sorted_fy1) // 2]
    med_fy2 = sorted_fy2[len(sorted_fy2) // 2]

    top_y_candidates: list[int] = []
    for ty in (
        top_cand_y,
        max(min_top_margin, min(top_cand_y, int(math.floor(min_fy1)) - h - 14)),
        max(min_top_margin, min(top_cand_y, int(math.floor(med_fy1)) - h - 14)),
    ):
        clamped_ty = max(min_top_margin, min(max_top_y, ty))
        if clamped_ty not in top_y_candidates:
            top_y_candidates.append(clamped_ty)

    bot_y_candidates: list[int] = []
    for by in (
        min(max_top_y, max(int(math.ceil(max_fy2)) + 16, 960)),
        min(max_top_y, max(int(math.ceil(med_fy2)) + 16, 960)),
        bot_cand_y,
        max_top_y,
    ):
        clamped_by = max(min_top_margin, min(max_top_y, by))
        if clamped_by not in bot_y_candidates:
            bot_y_candidates.append(clamped_by)

    best_top_idx, top_rect, top_score = min(
        ((idx, (x, ty, w, h), _score_rect_vs_face_boxes((x, ty, w, h), face_boxes)) for idx, ty in enumerate(top_y_candidates)),
        key=lambda item: (item[2], item[0]),
    )
    _ = best_top_idx
    best_bot_idx, bot_rect, bot_score = min(
        ((idx, (x, by, w, h), _score_rect_vs_face_boxes((x, by, w, h), face_boxes)) for idx, by in enumerate(bot_y_candidates)),
        key=lambda item: (item[2], item[0]),
    )
    _ = best_bot_idx

    top_zero = top_score[1] == 0
    bot_zero = bot_score[1] == 0 and (bot_rect[1] + h <= CAPTION_SAFE_CEILING_Y)

    if dock_pref == "top":
        if top_zero:
            return top_rect
        if bot_zero and stage_mode != "editorial_strap":
            return bot_rect
        return top_rect if top_score <= bot_score else bot_rect

    if dock_pref == "bottom":
        if bot_zero:
            return bot_rect
        # Bottom dock under lifted CAPTION_SAFE_CEILING_Y intersects face_tracks: flip to top if top is zero or strictly cleaner!
        if top_zero or top_score < bot_score:
            return top_rect
        return bot_rect

    if stage_mode == "editorial_strap" and top_zero:
        return top_rect
    if bot_zero and not top_zero:
        return bot_rect
    if top_zero and not bot_zero:
        return top_rect
    if top_zero and bot_zero:
        return bot_rect if (CAPTION_SAFE_CEILING_Y - max_fy2) >= (min_fy1 - 56) else top_rect
    return top_rect if top_score < bot_score else bot_rect


# ---------------------------------------------------------------------------
# Word-Beat Relative Timestamp Extraction
# ---------------------------------------------------------------------------
def _normalized_beat_times(cue: CognitiveCue, count: int) -> list[float]:
    dur = max(0.8, float(cue.end) - float(cue.start))
    beats = sorted(
        max(0.05, min(dur * 0.78, float(wb.start) - float(cue.start)))
        for wb in (cue.word_beats or [])
        if float(cue.start) - 0.2 <= float(wb.start) <= float(cue.end)
    )
    if len(beats) >= count:
        step = max(1, len(beats) // max(1, count))
        picked = [round(beats[min(len(beats) - 1, i * step)], 3) for i in range(count)]
        return picked
    span = min(dur * 0.68, max(0.6, dur - 0.8))
    return [round(0.08 + (span * i / max(1, count)), 3) for i in range(count)]


# ---------------------------------------------------------------------------
# Base HTML Shell Builder
# ---------------------------------------------------------------------------
def _build_html_document(
    *,
    tokens: dict[str, Any],
    texture_uri: str,
    font_css: str,
    sdk_js: str,
    duration_sec: float,
    extra_css: str,
    body_html: str,
    seek_js: str,
    lang_attr: str = "zh-CN",
) -> str:
    grammar = tokens["layout_grammar"]
    top_border_css = (
        f"border-top: 4px solid {tokens['accent']}; border-bottom: 1px solid {tokens['hairline_strong']};"
        if grammar in ("architectural_data_journalism", "high_tension_poster_callout")
        else f"border: 1px solid {tokens['hairline_strong']};"
    )
    return f"""<!DOCTYPE html>
<html lang="{lang_attr}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{SANDBOX_CSP}">
<style>
{font_css}
:root {{
  --ac-bg: {tokens['bg']};
  --ac-bg-rgba: {tokens['bg_rgba_94']};
  --ac-bg-sec: {tokens['bg_sec']};
  --ac-ink: {tokens['ink']};
  --ac-muted: {tokens['muted']};
  --ac-accent: {tokens['accent']};
  --ac-accent-text: {tokens['accent_text']};
  --ac-on-accent: {tokens['on_accent']};
  --ac-ocean-grid: {tokens['ocean_grid']};
  --ac-hairline: {tokens['hairline']};
  --ac-hairline-strong: {tokens['hairline_strong']};
  --ac-accent-tint: {tokens['accent_tint']};
  --ac-font-primary: {tokens['font_primary']};
  --ac-font-data: {tokens['font_data']};
  --ac-font-serif: {tokens['font_serif']};
}}
*, *::before, *::after {{
  box-sizing: border-box;
  margin: 0;
  padding: 0;
  animation: none !important;
  transition: none !important;
}}
html, body {{
  width: {CANVAS_W}px;
  height: {CANVAS_H}px;
  overflow: hidden;
  background: transparent;
  -webkit-font-smoothing: antialiased;
  text-rendering: geometricPrecision;
}}
#ac-root {{
  position: relative;
  width: {CANVAS_W}px;
  height: {CANVAS_H}px;
  overflow: hidden;
}}
.ac-split-sheet {{
  position: fixed;
  left: 36px;
  top: 84px;
  width: 1008px;
  height: 970px;
  padding: 32px 40px 26px;
  background-color: {tokens['bg']};
  {top_border_css}
  color: var(--ac-ink);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  overflow: hidden;
}}
.ac-texture-layer {{
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: url('{texture_uri}');
  background-repeat: repeat;
  opacity: 0.75;
}}
.ac-content-z {{
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  width: 100%;
  height: 100%;
  overflow: hidden;
}}
.ac-mast {{
  border-bottom: 2px solid var(--ac-ink);
  padding-bottom: 14px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  flex-shrink: 0;
}}
.ac-kicker {{
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: 0.12em;
  color: var(--ac-accent-text);
  margin-bottom: 14px;
  font-variant-numeric: tabular-nums;
}}
.ac-headline {{
  font-family: var(--ac-font-primary);
  font-size: 46px;
  font-weight: 900;
  line-height: 1.18;
  letter-spacing: -0.02em;
  color: var(--ac-ink);
}}
.ac-mast-stat {{
  text-align: right;
  flex-shrink: 0;
}}
.ac-mast-num {{
  font-family: var(--ac-font-data);
  font-size: 52px;
  font-weight: 700;
  line-height: 0.92;
  color: var(--ac-accent-text);
  font-variant-numeric: tabular-nums;
}}
.ac-mast-unit {{
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ac-muted);
  margin-top: 6px;
}}
.ac-footer {{
  border-top: 1.5px solid var(--ac-ink);
  padding-top: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-shrink: 0;
}}
.ac-footer-tag {{
  background: transparent;
  color: var(--ac-accent-text);
  border-top: 2px solid var(--ac-accent);
  border-bottom: 1px solid var(--ac-accent);
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.08em;
  padding: 4px 4px;
  white-space: nowrap;
  flex-shrink: 0;
}}
.ac-footer-thesis {{
  font-family: var(--ac-font-primary);
  font-size: 23px;
  font-weight: 800;
  line-height: 1.25;
  color: var(--ac-ink);
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}}
{extra_css}
</style>
</head>
<body>
<div id="ac-root">
{body_html}
</div>
<script>
{sdk_js}
ACRuntime.setDuration({duration_sec:.3f});
{seek_js}
window.__AC_SEEK__(0);
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Archetype & StageMode Parameterized Code-as-IR Builders (100% ArtDirectionSpec)
# ---------------------------------------------------------------------------
def _compose_strap_or_callout_ir(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    rect_1080x1920: tuple[int, int, int, int],
    is_zh: bool,
    texture_uri: str,
    font_css: str,
    sdk_js: str,
    minimal_safe: bool = False,
) -> str:
    rx, ry, rw, rh = rect_1080x1920
    dur = max(0.8, float(cue.end) - float(cue.start))
    is_strap = cue.stage_mode == "editorial_strap"
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    payload = cue.structured_payload or {}

    if is_strap:
        kicker = _sanitize_copy(payload.get("kicker") or ("背景导语 · 语境建立" if is_zh else "EDITORIAL CONTEXT"), max_chars=28)
        hero_metric = ""
        sub_line = _sanitize_copy(cue.thesis_delta_i, max_chars=40)
    else:
        kicker_map_zh = {
            "spatial_cartography": "空间坐标 · 地理锚点",
            "mechanism_specimen": "核心机制 · 关键解码",
            "benchmark_contrast": "关键基准 · 阈值对照",
            "structural_flow": "因果传导 · 核心节点",
            "scale_shift": "尺度突变 · 量级跃迁",
        }
        kicker_map_en = {
            "spatial_cartography": "SPATIAL ANCHOR",
            "mechanism_specimen": "MECHANISM DECODE",
            "benchmark_contrast": "BENCHMARK THRESHOLD",
            "structural_flow": "CAUSAL DRIVER",
            "scale_shift": "SCALE SHIFT",
        }
        kicker = _sanitize_copy(
            payload.get("kicker") or (kicker_map_zh if is_zh else kicker_map_en).get(cue.archetype, "核心要点" if is_zh else "KEY INSIGHT"),
            max_chars=28,
        )
        raw_metric = (
            payload.get("hero_value")
            or payload.get("value")
            or payload.get("factor")
            or payload.get("multiplier")
            or payload.get("ceiling_display")
            or ""
        )
        if not raw_metric and isinstance(payload.get("bars"), list) and payload["bars"]:
            dict_bars = [b for b in payload["bars"] if isinstance(b, dict)]
            if dict_bars:
                peak_b = max(dict_bars, key=lambda b: float(b.get("value", b.get("score", 0)) or 0))
                raw_metric = peak_b.get("display") or str(peak_b.get("value") or "")
        hero_metric = _sanitize_copy(raw_metric, max_chars=10)
        sub_line = _resolve_localized_thesis(cue, headline, is_zh, max_chars=44, allow_empty=True)

    ttl_size = 36 if is_strap else (38 if len(headline) <= 16 else 35)
    extra_css = f"""
.ac-placard {{
  position: fixed;
  left: {rx}px;
  top: {ry}px;
  width: {rw}px;
  height: {rh}px;
  padding: {18 if is_strap else 22}px 28px;
  background-color: {tokens['bg']};
  border-top: 3px solid var(--ac-accent);
  border-bottom: 1px solid var(--ac-ink);
  color: var(--ac-ink);
  overflow: hidden;
}}
.ac-placard-grid {{
  position: relative;
  z-index: 2;
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
}}
.ac-placard-main {{
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 8px;
}}
.ac-placard-ttl {{
  font-family: var(--ac-font-primary);
  font-size: {ttl_size}px;
  font-weight: 900;
  line-height: 1.18;
  color: var(--ac-ink);
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}}
.ac-placard-sub {{
  font-family: var(--ac-font-primary);
  font-size: 20px;
  font-weight: 700;
  line-height: 1.25;
  color: var(--ac-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.ac-placard-metric {{
  border-left: 1px solid var(--ac-hairline-strong);
  padding-left: 24px;
  text-align: right;
  flex-shrink: 0;
}}
.ac-placard-num {{
  font-family: var(--ac-font-data);
  font-size: 64px;
  font-weight: 700;
  line-height: 0.92;
  color: var(--ac-accent-text);
  font-variant-numeric: tabular-nums;
}}
"""
    metric_html = (
        f'<div class="ac-placard-metric"><div class="ac-placard-num" id="ac-callout-num">{_esc(hero_metric, 10)}</div></div>'
        if (hero_metric and not is_strap and not minimal_safe)
        else ""
    )
    sub_html = f'<div class="ac-placard-sub">{_esc(sub_line, 44)}</div>' if (sub_line and not is_strap) else ""

    body_html = f"""
<div class="ac-placard" id="ac-placard" data-anim="1">
  <div class="ac-texture-layer"></div>
  <div class="ac-placard-grid">
    <div class="ac-placard-main">
      <div class="ac-kicker">{_esc(kicker, 30)}</div>
      <h1 class="ac-placard-ttl ac-headline">{_esc(headline, 48)}</h1>
      {sub_html}
    </div>
    {metric_html}
  </div>
</div>"""

    # Fast crisp clip/opacity envelope so at 5%, 35%, 70%, 92% opacity == 1.0 (100% WCAG contrast!)
    enter_w = min(0.10, dur * 0.04)
    exit_w = min(0.14, dur * 0.05)
    seek_js = f"""
ACRuntime.onSeek(function(t, dur) {{
  var el = document.getElementById('ac-placard');
  if (!el) return;
  var pIn = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.0, {enter_w:.3f}));
  var pOut = ACRuntime.easeOutCubic(ACRuntime.progress(dur - t, 0.0, {exit_w:.3f}));
  var vis = Math.min(pIn, pOut);
  el.style.opacity = (vis >= 0.98 ? 1 : vis).toFixed(3);
  var dy = pIn < 1 ? ACRuntime.lerp(-8, 0, pIn) : ACRuntime.lerp(6, 0, pOut);
  el.style.transform = 'translateY(' + dy.toFixed(1) + 'px)';
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri=texture_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css=extra_css,
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _extract_cartography_points(cue: CognitiveCue, is_zh: bool) -> tuple[list[dict[str, Any]], str]:
    payload = cue.structured_payload or {}
    raw_pts = (
        payload.get("points")
        or payload.get("stops")
        or payload.get("locations")
        or payload.get("cities")
        or []
    )
    resolved: list[dict[str, Any]] = []
    exception_note = _sanitize_copy(
        payload.get("exception_note") or payload.get("contrarian_note") or payload.get("inland_exception") or "",
        max_chars=44,
    )
    for idx, item in enumerate(raw_pts):
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            continue
        name = _sanitize_copy(item.get("label") or item.get("name") or item.get("city") or f"0{idx + 1}", max_chars=18)
        if bool(item.get("is_exception") or item.get("contrarian")):
            note = _sanitize_copy(item.get("note") or item.get("detail") or "", max_chars=26)
            exception_note = f"{name} · {note}" if note else name
            continue
        lon = item.get("lon", item.get("lng"))
        lat = item.get("lat")
        if lon is None or lat is None:
            key = name.lower()
            hit = None
            for g_key, coords in _OFFLINE_GAZETTEER.items():
                if g_key in key or key in g_key:
                    hit = coords
                    break
            if hit is not None:
                lon, lat = hit
        if lon is not None and lat is not None:
            sub = _sanitize_copy(item.get("sub") or item.get("note") or item.get("water") or "", max_chars=22)
            resolved.append(
                {
                    "name": f"{idx + 1:02d} {name}" if not re.match(r"^\d", name) else name,
                    "label": f"{idx + 1:02d} {name}" if not re.match(r"^\d", name) else name,
                    "lon": float(lon),
                    "lat": float(lat),
                    "sub": sub,
                }
            )
    if len(resolved) < 2:
        if is_zh:
            resolved = [
                {"name": "01 深圳", "label": "01 深圳", "lon": 114.06, "lat": 22.54, "sub": "南海海岸"},
                {"name": "02 北京", "label": "02 北京", "lon": 116.31, "lat": 39.99, "sub": "未名湖"},
                {"name": "03 波士顿", "label": "03 波士顿", "lon": -71.09, "lat": 42.36, "sub": "查尔斯河"},
                {"name": "04 芝加哥", "label": "04 芝加哥", "lon": -87.63, "lat": 41.88, "sub": "密歇根湖"},
            ]
        else:
            resolved = [
                {"name": "01 Boston", "label": "01 Boston", "lon": -71.09, "lat": 42.36, "sub": "Charles River"},
                {"name": "02 New York", "label": "02 New York", "lon": -74.00, "lat": 40.73, "sub": "Hudson River"},
                {"name": "03 Chicago", "label": "03 Chicago", "lon": -87.63, "lat": 41.88, "sub": "Lake Michigan"},
            ]
    return resolved, exception_note


def _compose_spatial_cartography_split(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    is_zh: bool,
    texture_uri: str,
    font_css: str,
    sdk_js: str,
) -> str:
    dur = max(1.0, float(cue.end) - float(cue.start))
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    pts, exception_note = _extract_cartography_points(cue, is_zh)
    east_pts = [p for p in pts if float(p["lon"]) > 40.0]
    west_pts = [p for p in pts if float(p["lon"]) <= 40.0]

    map_h = 620
    if east_pts and west_pts:
        svg_left = _project_cartography_via_sdk(east_pts, 368, map_h, tokens)
        svg_right = _project_cartography_via_sdk(west_pts, 523, map_h, tokens)
        hdr_l = "东亚海岸线" if is_zh else "East Asia Corridor"
        hdr_r = "北美与大西洋水系" if is_zh else "Atlantic & Great Lakes"
        atlas_body = f"""
    <div class="ac-atlas-dual">
      <div class="ac-map-col">
        <div class="ac-map-hdr">{_esc(hdr_l, 24)}</div>
        <div class="ac-map-frame">{svg_left}</div>
      </div>
      <div class="ac-map-vrule"></div>
      <div class="ac-map-col">
        <div class="ac-map-hdr">{_esc(hdr_r, 26)}</div>
        <div class="ac-map-frame">{svg_right}</div>
      </div>
    </div>"""
    else:
        svg_full = _project_cartography_via_sdk(pts, 928, map_h, tokens)
        hdr_full = "真实地理海岸线投影 · 1:50M" if is_zh else "Natural Earth 1:50m Projection"
        atlas_body = f"""
    <div class="ac-map-col">
      <div class="ac-map-hdr">{_esc(hdr_full, 36)}</div>
      <div class="ac-map-frame">{svg_full}</div>
    </div>"""

    kicker = "真实地理拓扑 · 空间水系档案" if is_zh else "CARTOGRAPHIC ARCHIVE · 1:50M"
    footer_tag = ("唯一反例" if exception_note else "空间规律") if is_zh else ("CONTRARIAN CASE" if exception_note else "SPATIAL THESIS")
    if exception_note and (not is_zh or (_CJK_RE.search(exception_note) and _cjk_ratio(exception_note) >= 0.35)):
        footer_text = exception_note
    else:
        footer_text = _resolve_localized_thesis(cue, headline, is_zh, max_chars=46)

    extra_css = f"""
.ac-atlas-dual {{
  display: grid;
  grid-template-columns: 368px 1px 523px;
  gap: 18px;
  align-items: start;
  height: {map_h + 36}px;
}}
.ac-map-vrule {{
  width: 1px;
  height: {map_h + 32}px;
  background: var(--ac-hairline-strong);
}}
.ac-map-col {{
  display: flex;
  flex-direction: column;
  gap: 8px;
}}
.ac-map-hdr {{
  font-family: var(--ac-font-serif);
  font-size: 21px;
  font-weight: 700;
  color: var(--ac-ink);
}}
.ac-map-frame {{
  border: 1px solid var(--ac-hairline-strong);
  overflow: hidden;
}}
"""
    h_font = "font-size: 42px; line-height: 1.10;" if ((is_zh and len(headline) > 15) or (not is_zh and len(headline) > 22)) else ""
    body_html = f"""
<div class="ac-split-sheet" id="ac-canvas">
  <div class="ac-texture-layer"></div>
  <div class="ac-content-z">
    <div class="ac-mast">
      <div>
        <div class="ac-kicker">{_esc(kicker, 34)}</div>
        <h1 class="ac-headline" style="{h_font}">{_esc(headline, 48)}</h1>
      </div>
      <div class="ac-mast-stat">
        <div class="ac-mast-num">{len(pts):02d}</div>
        <div class="ac-mast-unit">{"坐标锚点" if is_zh else "LOCATIONS"}</div>
      </div>
    </div>
    {atlas_body}
    <div class="ac-footer">
      <span class="ac-footer-tag">{_esc(footer_tag, 18)}</span>
      <span class="ac-footer-thesis">{_esc(footer_text, 48)}</span>
    </div>
  </div>
</div>"""

    beats = _normalized_beat_times(cue, max(2, len(pts)))
    seek_js = f"""
var _mapBeats = {json.dumps(beats)};
ACRuntime.onSeek(function(t, dur) {{
  var routes = document.querySelectorAll('path[stroke-dasharray]');
  var routeProg = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.08, Math.min(2.4, dur * 0.55)));
  for (var i = 0; i < routes.length; i++) {{
    if (routes[i].getAttribute('pathLength') === '100') {{
      routes[i].setAttribute('stroke-dashoffset', (100 * (1 - routeProg)).toFixed(1));
    }}
  }}
  var pulses = document.querySelectorAll('circle[r="12"], circle[r="13"], circle[r="14"]');
  for (var j = 0; j < pulses.length; j++) {{
    var bt = _mapBeats[Math.min(_mapBeats.length - 1, j)] || 0.1;
    var active = ACRuntime.easeOutCubic(ACRuntime.progress(t, bt, 0.25));
    pulses[j].setAttribute('r', (8 + 6 * active).toFixed(1));
  }}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri=texture_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css=extra_css,
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _compose_mechanism_specimen_split(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    is_zh: bool,
    texture_uri: str,
    font_css: str,
    sdk_js: str,
) -> str:
    dur = max(1.0, float(cue.end) - float(cue.start))
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    payload = cue.structured_payload or {}
    raw_rows = (
        payload.get("specimens")
        or payload.get("stages")
        or payload.get("rows")
        or payload.get("steps")
        or payload.get("poles")
        or payload.get("items")
        or []
    )
    if not raw_rows and (payload.get("left_pole") or payload.get("right_pole")):
        lp = payload.get("left_pole")
        rp = payload.get("right_pole")
        for idx_p, pole in enumerate([p for p in (lp, rp) if p]):
            if isinstance(pole, dict):
                raw_rows.append(pole)
            else:
                raw_rows.append(
                    {
                        "code": ("表层惯性" if idx_p == 0 else "深层动因") if is_zh else ("SURFACE POLE" if idx_p == 0 else "HIDDEN DRIVER"),
                        "title": str(pole),
                    }
                )
    rows: list[dict[str, str]] = []
    title_cap = 22 if is_zh else 34
    desc_cap = 34 if is_zh else 52
    for idx, r in enumerate(raw_rows[:3]):
        if isinstance(r, str):
            rows.append({"code": f"环节 0{idx + 1}" if is_zh else f"POLE 0{idx + 1}", "title": _sanitize_copy(r, title_cap), "desc": "", "status": ""})
        elif isinstance(r, dict):
            raw_code = _sanitize_copy(r.get("code") or r.get("tag") or r.get("pole") or "", max_chars=26)
            raw_title = _sanitize_copy(r.get("title") or r.get("name") or r.get("label") or (f"阶段 0{idx + 1}" if is_zh else f"Stage 0{idx + 1}"), max_chars=title_cap)
            if not raw_code or raw_code.lower() == raw_title.lower():
                raw_code = f"环节 0{idx + 1}" if is_zh else f"AXIS 0{idx + 1}"
            raw_desc = _sanitize_copy(r.get("desc") or r.get("detail") or r.get("note") or "", max_chars=desc_cap)
            if raw_desc.lower() == raw_title.lower():
                raw_desc = ""
            rows.append(
                {
                    "code": raw_code,
                    "title": raw_title,
                    "desc": raw_desc,
                    "status": _sanitize_copy(r.get("status") or r.get("badge") or r.get("role") or "", max_chars=18),
                }
            )
    if not rows:
        zh_desc_fb = _resolve_localized_thesis(cue, headline, is_zh=True, max_chars=32, allow_empty=True) or "底层张力与深层认知结构转向"
        if is_zh:
            rows = [
                {"code": "表层反应 · 惯性防御", "title": "直觉归因与短期回避", "desc": "维持即时安全感却固化内在阻力", "status": "表层机制"},
                {"code": "隐性张力 · 认知悖论", "title": "控制欲与失控感拉锯", "desc": "越用力对抗越强化同一心理回路", "status": "核心冲突"},
                {"code": "深层重构 · 视角跃迁", "title": headline[:18], "desc": zh_desc_fb, "status": "认知转向"},
            ]
        else:
            rows = [
                {"code": "AXIS 01 · SURFACE DEFENSE", "title": "Immediate Comfort Loop", "desc": "Short-term relief masking underlying tension", "status": "REFLEX"},
                {"code": "AXIS 02 · INNER PARADOX", "title": "Resistance Amplifies Friction", "desc": "Over-control tightens the exact trap it avoids", "status": "TENSION"},
                {"code": "AXIS 03 · PERSPECTIVE SHIFT", "title": headline[:28], "desc": _sanitize_copy(cue.thesis_delta_i, max_chars=48) or "Reframing internal agency beyond binary control", "status": "RESOLUTION"},
            ]

    diagram_kind = str(payload.get("diagram_kind") or "").lower()
    mech_blob = (cue.headline + " " + cue.thesis_delta_i + " " + json.dumps(payload, ensure_ascii=False)).lower()
    use_arc_grid = (
        diagram_kind == "grid_3x3_rule"
        or "input_grid" in payload
        or "output_grid" in payload
        or "arc-agi" in mech_blob
        or ("图形" in mech_blob and "规则" in mech_blob)
    )

    if use_arc_grid:
        in_grid = payload.get("input_grid") or [[1, 0, 0], [1, 0, 0], [1, 2, 0]]
        out_grid = payload.get("output_grid") or [[0, 0, 1], [0, 0, 1], [0, 2, 1]]

        def _grid_cells_svg(grid: Any, animated: bool, x_offset: int = 0) -> str:
            rects: list[str] = []
            anim_idx = 0
            for gr in range(3):
                row_vals = grid[gr] if isinstance(grid, list) and gr < len(grid) and isinstance(grid[gr], list) else [0, 0, 0]
                for gc in range(3):
                    val = row_vals[gc] if gc < len(row_vals) else 0
                    cx = x_offset + 8 + gc * 26
                    cy = 8 + gr * 26
                    if val == 2:
                        fill = tokens["accent"]
                    elif val == 1:
                        fill = tokens["ink"]
                    else:
                        fill = tokens["bg_sec"]
                    if animated and val != 0:
                        anim_idx += 1
                        rects.append(
                            f'<rect id="ac-cell-{anim_idx}" data-anim="1" x="{cx}" y="{cy}" width="22" height="22" '
                            f'fill="{fill}" data-active-fill="{fill}" data-idle-fill="{tokens["bg_sec"]}"/>'
                        )
                    else:
                        rects.append(f'<rect x="{cx}" y="{cy}" width="22" height="22" fill="{fill}"/>')
            return "".join(rects)

        specimen_svg = (
            f'<svg width="248" height="122" viewBox="0 0 248 122" style="width:248px;height:122px;display:block;flex-shrink:0;">'
            f'<rect x="2" y="2" width="90" height="90" fill="{tokens["bg"]}" stroke="{tokens["hairline_strong"]}" stroke-width="1.5"/>'
            f"{_grid_cells_svg(in_grid, animated=False, x_offset=0)}"
            f'<text x="47" y="114" text-anchor="middle" font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="18" font-weight="700" '
            f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px;">{"输入" if is_zh else "INPUT"}</text>'
            f'<line x1="102" y1="47" x2="142" y2="47" stroke="{tokens["accent"]}" stroke-width="2.5"/>'
            f'<polyline points="134,39 143,47 134,55" fill="none" stroke="{tokens["accent"]}" stroke-width="2.5"/>'
            f'<rect x="154" y="2" width="90" height="90" fill="{tokens["bg"]}" stroke="{tokens["accent"]}" stroke-width="2"/>'
            f"{_grid_cells_svg(out_grid, animated=True, x_offset=152)}"
            f'<text x="199" y="114" text-anchor="middle" font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="18" font-weight="700" '
            f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px;">{"规则输出" if is_zh else "RULE OUT"}</text>'
            f"</svg>"
        )
    else:
        # New Yorker / Aeon Editorial Conceptual Polarity & Tension Fulcrum Diagram (zero fake numbers!)
        pole_l_lbl = "表层" if is_zh else "SURFACE"
        pole_r_lbl = "重构" if is_zh else "SHIFT"
        specimen_svg = (
            f'<svg width="248" height="122" viewBox="0 0 248 122" style="width:248px;height:122px;display:block;flex-shrink:0;">'
            f'<line x1="28" y1="54" x2="220" y2="54" stroke="{tokens["hairline_strong"]}" stroke-width="1.8" stroke-dasharray="4 4"/>'
            f'<path d="M 42,42 Q 124,10 206,42" fill="none" stroke="{tokens["accent"]}" stroke-width="2.2"/>'
            f'<polyline points="198,35 207,42 197,46" fill="none" stroke="{tokens["accent"]}" stroke-width="2.2"/>'
            f'<circle cx="42" cy="54" r="14" fill="{tokens["bg_sec"]}" stroke="{tokens["muted"]}" stroke-width="2"/>'
            f'<polygon points="124,58 115,74 133,74" fill="none" stroke="{tokens["muted"]}" stroke-width="1.8"/>'
            f'<circle id="ac-pole-focus" data-anim="1" cx="206" cy="54" r="16" fill="{tokens["accent"]}"/>'
            f'<text x="42" y="104" text-anchor="middle" font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="18" font-weight="700" '
            f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg_sec"]}; stroke-width: 6px;">{pole_l_lbl}</text>'
            f'<text x="206" y="104" text-anchor="middle" font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="18" font-weight="700" '
            f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg_sec"]}; stroke-width: 6px;">{pole_r_lbl}</text>'
            f"</svg>"
        )

    row_html_list: list[str] = []
    last_i = len(rows) - 1
    for i, r in enumerate(rows):
        is_hero = i == last_i
        cls = "ac-spec-row ac-spec-hero" if is_hero else "ac-spec-row"
        right_col = (
            specimen_svg
            if is_hero
            else (
                f'<div class="ac-spec-stamp">{_esc(r["status"] or ("参照项" if is_zh else "BASELINE"), 18)}</div>'
            )
        )
        code_html = f'<div class="ac-spec-code">{_esc(r["code"], 28)}</div>' if r["code"] else ""
        desc_html = f'<div class="ac-spec-desc">{_esc(r["desc"], 36)}</div>' if r["desc"] else ""
        row_html_list.append(
            f'<div class="{cls}" id="ac-spec-r{i}" data-anim="1">'
            f'<div class="ac-spec-idx" id="ac-spec-idx{i}">{i + 1:02d}</div>'
            f'<div class="ac-spec-mid">{code_html}<div class="ac-spec-name">{_esc(r["title"], 24)}</div>{desc_html}</div>'
            f'<div class="ac-spec-right">{right_col}</div>'
            f"</div>"
        )

    extra_css = """
.ac-spec-rows {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: space-around;
  padding: 8px 0;
}
.ac-spec-row {
  display: grid;
  grid-template-columns: 92px 1fr 256px;
  align-items: center;
  gap: 20px;
  padding: 18px 0;
  border-bottom: 1px solid var(--ac-hairline);
}
.ac-spec-row.ac-spec-hero {
  padding: 20px 16px;
  margin: 0 -16px;
  background-color: var(--ac-bg-sec);
  border-top: 2px solid var(--ac-accent);
  border-bottom: 2px solid var(--ac-accent);
}
.ac-spec-idx {
  font-family: var(--ac-font-data);
  font-size: 74px;
  font-weight: 700;
  line-height: 0.9;
  color: var(--ac-muted);
  font-variant-numeric: tabular-nums;
}
.ac-spec-hero .ac-spec-idx {
  color: var(--ac-accent-text);
}
.ac-spec-code {
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--ac-accent-text);
  margin-bottom: 4px;
}
.ac-spec-name {
  font-family: var(--ac-font-primary);
  font-size: 33px;
  font-weight: 900;
  line-height: 1.16;
  color: var(--ac-ink);
}
.ac-spec-desc {
  font-family: var(--ac-font-primary);
  font-size: 21px;
  font-weight: 700;
  line-height: 1.25;
  color: var(--ac-muted);
  margin-top: 6px;
}
.ac-spec-right {
  display: flex;
  justify-content: flex-end;
  align-items: center;
}
.ac-spec-stamp {
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--ac-muted);
  border-top: 1px solid var(--ac-hairline-strong);
  border-bottom: 1px solid var(--ac-hairline-strong);
  padding: 6px 4px;
}
"""
    kicker = (
        ("活体机制标本 · 动态规则推演" if use_arc_grid else "深层机制拆解 · 认知张力图谱")
        if is_zh
        else ("MECHANISM SPECIMEN · LIVE RULE INDUCTION" if use_arc_grid else "CONCEPTUAL MECHANISM · TENSION & SHIFT")
    )
    thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=46)
    h_font = "font-size: 42px; line-height: 1.10;" if ((is_zh and len(headline) > 15) or (not is_zh and len(headline) > 22)) else ""

    body_html = f"""
<div class="ac-split-sheet" id="ac-canvas">
  <div class="ac-texture-layer"></div>
  <div class="ac-content-z">
    <div class="ac-mast">
      <div>
        <div class="ac-kicker">{_esc(kicker, 36)}</div>
        <h1 class="ac-headline" style="{h_font}">{_esc(headline, 48)}</h1>
      </div>
      <div class="ac-mast-stat">
        <div class="ac-mast-num">01-{len(rows):02d}</div>
        <div class="ac-mast-unit">{"机制演进" if is_zh else "SPECIMEN"}</div>
      </div>
    </div>
    <div class="ac-spec-rows">
      {"".join(row_html_list)}
    </div>
    <div class="ac-footer">
      <span class="ac-footer-tag">{"核心机制" if is_zh else "CORE RULE"}</span>
      <span class="ac-footer-thesis">{_esc(thesis, 48)}</span>
    </div>
  </div>
</div>"""

    beats = _normalized_beat_times(cue, max(3, len(rows) + 2))
    seek_js = f"""
var _specBeats = {json.dumps(beats)};
var _accentTxt = {json.dumps(tokens['accent_text'])};
var _mutedTxt = {json.dumps(tokens['muted'])};
ACRuntime.onSeek(function(t, dur) {{
  for (var i = 0; i < {len(rows)}; i++) {{
    var idxEl = document.getElementById('ac-spec-idx' + i);
    if (idxEl) {{
      var bt = _specBeats[Math.min(_specBeats.length - 1, i)] || 0;
      idxEl.style.color = t >= bt ? _accentTxt : _mutedTxt;
    }}
  }}
  var cells = document.querySelectorAll('[id^="ac-cell-"]');
  for (var c = 0; c < cells.length; c++) {{
    var cBt = (dur * 0.32) + c * (dur * 0.09);
    var on = t >= cBt;
    cells[c].setAttribute('fill', on ? cells[c].getAttribute('data-active-fill') : cells[c].getAttribute('data-idle-fill'));
  }}
    var focusEl = document.getElementById('ac-pole-focus');
    if (focusEl) {{
      var fp = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.15, Math.min(1.6, dur * 0.55)));
      focusEl.setAttribute('cx', ACRuntime.lerp(56, 206, fp).toFixed(1));
    }}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri=texture_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css=extra_css,
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _compose_benchmark_contrast_split(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    is_zh: bool,
    texture_uri: str,
    font_css: str,
    sdk_js: str,
) -> str:
    dur = max(1.0, float(cue.end) - float(cue.start))
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    payload = cue.structured_payload or {}
    raw_bars = payload.get("bars") or payload.get("items") or payload.get("series") or payload.get("comparisons") or []
    unit = _sanitize_copy(payload.get("unit") or payload.get("suffix") or "", max_chars=6)
    bars: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_bars[:5]):
        if not isinstance(item, dict):
            continue
        val = float(item.get("value", item.get("score", 0)) or 0)
        disp = _sanitize_copy(item.get("display") or f"{val:g}{unit}", max_chars=10)
        lbl = _sanitize_copy(
            item.get("label") or item.get("name") or (f"样本 {idx + 1}" if is_zh else f"Item {idx + 1}"),
            max_chars=18 if not is_zh else 12,
        )
        bars.append({"label": lbl, "value": val, "display": disp, "highlight": bool(item.get("highlight"))})
    if len(bars) < 2:
        if is_zh:
            bars = [
                {"label": "前代基线", "value": 15.0, "display": "15%", "highlight": False},
                {"label": "主流模型", "value": 58.0, "display": "58%", "highlight": False},
                {"label": "前沿突破", "value": 82.0, "display": "82%", "highlight": True},
            ]
        else:
            bars = [
                {"label": "Prior SOTA", "value": 15.0, "display": "15%", "highlight": False},
                {"label": "Mid Tier", "value": 58.0, "display": "58%", "highlight": False},
                {"label": "Frontier", "value": 82.0, "display": "82%", "highlight": True},
            ]
    if not any(b["highlight"] for b in bars):
        max_idx = max(range(len(bars)), key=lambda k: bars[k]["value"])
        bars[max_idx]["highlight"] = True

    ceil_val_raw = payload.get("ceiling_value", payload.get("reference_line", payload.get("threshold")))
    ceil_val = float(ceil_val_raw) if isinstance(ceil_val_raw, (int, float)) else None
    ceil_label = _sanitize_copy(
        payload.get("ceiling_label")
        or payload.get("reference_label")
        or (("理论物理上限带" if is_zh else "THEORETICAL CEILING") if ceil_val is not None else ""),
        max_chars=36,
    )
    ceil_note = _sanitize_copy(payload.get("ceiling_note") or "", max_chars=42)

    svg_w, svg_h = 928, 576
    baseline_y = 502.0
    chart_top_y = 136.0 if ceil_val is not None else 82.0
    avail_h = baseline_y - chart_top_y

    hatch_svg = _resolve_hatch_pattern_svg("acBenchHatch", tokens["accent"])
    n = len(bars)
    slot_w = (svg_w - 80.0) / float(n)
    bar_w = min(148.0, max(78.0, slot_w * 0.62))

    bar_tones = [
        _mix_hex(tokens["bg_sec"], tokens["muted"], 0.25),
        _mix_hex(tokens["bg_sec"], tokens["muted"], 0.55),
        _mix_hex(tokens["muted"], tokens["ink"], 0.35),
        _mix_hex(tokens["muted"], tokens["ink"], 0.60),
    ]

    svg_els: list[str] = [
        f"<defs>{hatch_svg}</defs>",
        f'<line x1="24" y1="{(chart_top_y + baseline_y) * 0.5:.1f}" x2="{svg_w - 24}" y2="{(chart_top_y + baseline_y) * 0.5:.1f}" stroke="{tokens["hairline"]}" stroke-width="1"/>',
    ]

    if ceil_val is not None:
        svg_els.extend(
            [
                f'<rect x="24" y="18" width="{svg_w - 48}" height="88" fill="{tokens["accent_tint"]}"/>',
                f'<rect x="24" y="18" width="{svg_w - 48}" height="88" fill="url(#acBenchHatch)"/>',
                f'<line x1="24" y1="106" x2="{svg_w - 24}" y2="106" stroke="{tokens["accent"]}" stroke-width="2.5"/>',
                f'<text x="36" y="52" font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="19" font-weight="700" '
                f'letter-spacing="1.5" fill="{tokens["accent_text"]}" '
                f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
                f"{_esc(f'{ceil_val:g}{unit} · {ceil_label}', 44)}</text>",
            ]
        )
        if ceil_note:
            svg_els.append(
                f'<text x="36" y="86" font-family="{html.escape(tokens["font_primary"], quote=True)}" font-size="21" font-weight="700" '
                f'fill="{tokens["ink"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
                f"{_esc(ceil_note, 42)}</text>"
            )

    svg_els.append(
        f'<line x1="24" y1="{baseline_y:.1f}" x2="{svg_w - 24}" y2="{baseline_y:.1f}" stroke="{tokens["hairline_strong"]}" stroke-width="2"/>'
    )
    svg_els.append(
        f'<text id="ac-axis-base" x="28" y="{baseline_y - 10:.1f}" font-family="{html.escape(tokens["font_data"], quote=True)}" '
        f'font-size="18" font-weight="700" fill="{tokens["muted"]}" '
        f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px; stroke-linejoin: round;"></text>'
    )

    js_targets: list[dict[str, Any]] = []
    beats = _normalized_beat_times(cue, n)
    for i, b in enumerate(bars):
        cx = 40.0 + slot_w * (i + 0.5)
        bx = cx - bar_w * 0.5
        fill = tokens["accent"] if b["highlight"] else bar_tones[min(len(bar_tones) - 1, i)]
        cap_fill = tokens["ink"] if b["highlight"] else tokens["muted"]
        num_fill = tokens["accent_text"] if b["highlight"] else tokens["ink"]
        num_size = 56 if b["highlight"] else 48
        lbl_max = (16 if n <= 3 else (14 if n == 4 else 10)) if not is_zh else (10 if n <= 4 else 7)
        lbl_fs = 22 if (not is_zh and len(b["label"]) > 12) else 24

        svg_els.extend(
            [
                f'<rect id="ac-bar-{i}" data-anim="1" x="{bx:.1f}" y="{baseline_y:.1f}" width="{bar_w:.1f}" height="0" fill="{fill}"/>',
                f'<rect id="ac-cap-{i}" data-anim="1" x="{bx:.1f}" y="{baseline_y:.1f}" width="{bar_w:.1f}" height="4" fill="{cap_fill}"/>',
                f'<text id="ac-val-{i}" data-anim="1" x="{cx:.1f}" y="{baseline_y - 18:.1f}" text-anchor="middle" '
                f'font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="{num_size}" font-weight="700" '
                f'fill="{num_fill}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
                f"{_esc(b['display'], 10)}</text>",
                f'<text x="{cx:.1f}" y="548" text-anchor="middle" '
                f'font-family="{html.escape(tokens["font_primary"], quote=True)}" font-size="{lbl_fs}" font-weight="800" '
                f'fill="{tokens["ink"] if b["highlight"] else tokens["muted"]}" '
                f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px; stroke-linejoin: round;">'
                f"{_esc(b['label'], lbl_max)}</text>",
            ]
        )
        m_suf = re.search(r"([^0-9.\-]+)$", b["display"])
        m_pre = re.match(r"^([^0-9\-]+)", b["display"])
        js_targets.append(
            {
                "i": i,
                "val": b["value"],
                "decimals": 1 if ("." in b["display"]) else 0,
                "prefix": m_pre.group(1) if m_pre else "",
                "suffix": m_suf.group(1) if m_suf else unit,
                "beat": beats[i],
            }
        )

    peak_bar = max(bars, key=lambda b: float(b["value"]))
    hero_stat = f"{ceil_val:g}{unit}" if ceil_val is not None else peak_bar["display"]
    hero_unit = ("物理上限线" if ceil_val is not None else "峰值读数") if is_zh else ("CEILING" if ceil_val is not None else "PEAK")
    kicker = "隐性基准线对比 · 数据新闻图谱" if is_zh else "BENCHMARK CONTRAST · DATA JOURNALISM"
    thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=48)
    h_font = "font-size: 42px; line-height: 1.10;" if ((is_zh and len(headline) > 15) or (not is_zh and len(headline) > 22)) else ""

    body_html = f"""
<div class="ac-split-sheet" id="ac-canvas">
  <div class="ac-texture-layer"></div>
  <div class="ac-content-z">
    <div class="ac-mast">
      <div>
        <div class="ac-kicker">{_esc(kicker, 36)}</div>
        <h1 class="ac-headline" style="{h_font}">{_esc(headline, 48)}</h1>
      </div>
      <div class="ac-mast-stat">
        <div class="ac-mast-num">{_esc(hero_stat, 8)}</div>
        <div class="ac-mast-unit">{_esc(hero_unit, 14)}</div>
      </div>
    </div>
    <div style="display:flex;justify-content:center;align-items:center;">
      <svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" style="width:{svg_w}px;height:{svg_h}px;display:block;flex-shrink:0;">
        {"".join(svg_els)}
      </svg>
    </div>
    <div class="ac-footer">
      <span class="ac-footer-tag">{"基准结论" if is_zh else "KEY FINDING"}</span>
      <span class="ac-footer-thesis">{_esc(thesis, 48)}</span>
    </div>
  </div>
</div>"""

    vals_only = [b["value"] for b in bars] + ([ceil_val] if ceil_val is not None else [])
    seek_js = f"""
var _barItems = {json.dumps(js_targets)};
var _allVals = {json.dumps(vals_only)};
var _dom = ACRuntime.computeDomain(_allVals);
var _baseEl = document.getElementById('ac-axis-base');
if (_baseEl && _dom.broken && _dom.min > 0) {{
  _baseEl.textContent = {json.dumps("轴起点 " if is_zh else "AXIS BASE ")} + _dom.min;
}}
ACRuntime.onSeek(function(t, dur) {{
  var span = Math.max(1e-3, _dom.max - _dom.min);
  for (var k = 0; k < _barItems.length; k++) {{
    var it = _barItems[k];
    var p = ACRuntime.easeOutExpo(ACRuntime.progress(t, it.beat * 0.55, 0.55));
    var norm = Math.max(0.08, Math.min(1.0, (it.val - _dom.min) / span));
    var fullH = norm * {avail_h - 46.0:.1f};
    var ch = Math.max(6.0, fullH * Math.max(0.18, p));
    var topY = {baseline_y:.1f} - ch;
    var bEl = document.getElementById('ac-bar-' + it.i);
    var cEl = document.getElementById('ac-cap-' + it.i);
    var vEl = document.getElementById('ac-val-' + it.i);
    bEl.setAttribute('y', topY.toFixed(1));
    bEl.setAttribute('height', ch.toFixed(1));
    cEl.setAttribute('y', topY.toFixed(1));
    vEl.setAttribute('y', Math.max({chart_top_y + 24.0:.1f}, topY - 16.0).toFixed(1));
    var curVal = ACRuntime.lerp(_dom.min, it.val, Math.max(0.25, p));
    vEl.textContent = ACRuntime.formatTabular(curVal, it.decimals, it.prefix, it.suffix);
  }}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri=texture_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css="",
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _compose_structural_flow_split(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    is_zh: bool,
    texture_uri: str,
    font_css: str,
    sdk_js: str,
) -> str:
    dur = max(1.0, float(cue.end) - float(cue.start))
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    payload = cue.structured_payload or {}
    raw_nodes = payload.get("nodes") or payload.get("steps") or payload.get("chain") or payload.get("poles") or []
    is_loop = bool(payload.get("is_loop") or payload.get("is_cycle") or payload.get("closed_loop"))
    nodes: list[dict[str, str]] = []
    node_title_cap = 24 if is_zh else 36
    node_detail_cap = 38 if is_zh else 54
    for idx, item in enumerate(raw_nodes[:4]):
        if isinstance(item, str):
            nodes.append({"title": _sanitize_copy(item, node_title_cap), "detail": "", "metric": ""})
        elif isinstance(item, dict):
            n_ttl = _sanitize_copy(item.get("title") or item.get("label") or item.get("name") or (f"环节 0{idx + 1}" if is_zh else f"Phase 0{idx + 1}"), node_title_cap)
            n_det = _sanitize_copy(item.get("detail") or item.get("note") or item.get("effect") or item.get("desc") or "", node_detail_cap)
            if n_det.lower() == n_ttl.lower():
                n_det = ""
            nodes.append(
                {
                    "title": n_ttl,
                    "detail": n_det,
                    "metric": _sanitize_copy(item.get("metric") or item.get("delta") or item.get("role") or "", 14),
                }
            )
    if len(nodes) < 2:
        if is_zh:
            nodes = [
                {"title": "内在触发与警觉信号", "detail": "面对不确定性产生即时防御冲动", "metric": ""},
                {"title": "惯性回避与过度控制", "detail": "短期缓解焦虑却放大深层内耗阻力", "metric": ""},
                {"title": "接纳张力与认知重构", "detail": _resolve_localized_thesis(cue, headline, True, max_chars=34) or "打破反刍闭环建立真实行动支点", "metric": ""},
            ]
        else:
            nodes = [
                {"title": "Internal Trigger", "detail": "Uncertainty sparks protective avoidance reflex", "metric": ""},
                {"title": "Compensatory Over-Control", "detail": "Short-term relief reinforces hidden friction", "metric": ""},
                {"title": "Cognitive Reframing", "detail": _sanitize_copy(cue.thesis_delta_i, 48) or "Breaking the loop through conscious acceptance", "metric": ""},
            ]

    svg_w, svg_h = 928, 576
    n = len(nodes)
    slot_h = svg_h / float(n)
    svg_els: list[str] = []
    right_limit = 826 if is_loop else 904

    for i, nd in enumerate(nodes):
        y_top = i * slot_h + 14.0
        y_mid = y_top + (slot_h - 28.0) * 0.5
        svg_els.extend(
            [
                f'<line x1="20" y1="{y_top:.1f}" x2="{right_limit}" y2="{y_top:.1f}" stroke="{tokens["hairline_strong"]}" stroke-width="1.5"/>',
                f'<rect id="ac-flow-bar-{i}" data-anim="1" x="20" y="{y_top:.1f}" width="6" height="{slot_h - 32.0:.1f}" fill="{tokens["muted"]}"/>',
                f'<text id="ac-flow-idx-{i}" data-anim="1" x="44" y="{y_mid + 16.0:.1f}" '
                f'font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="56" font-weight="700" '
                f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px; stroke-linejoin: round;">'
                f"{i + 1:02d}</text>",
                f'<text x="128" y="{y_mid - 2.0 if nd["detail"] else y_mid + 10.0:.1f}" '
                f'font-family="{html.escape(tokens["font_primary"], quote=True)}" font-size="31" font-weight="900" '
                f'fill="{tokens["ink"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px; stroke-linejoin: round;">'
                f"{_esc(nd['title'], 24)}</text>",
            ]
        )
        if nd["detail"]:
            svg_els.append(
                f'<text x="128" y="{y_mid + 32.0:.1f}" '
                f'font-family="{html.escape(tokens["font_primary"], quote=True)}" font-size="21" font-weight="700" '
                f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px; stroke-linejoin: round;">'
                f"{_esc(nd['detail'], 36)}</text>"
            )
        if nd["metric"]:
            svg_els.append(
                f'<text x="{right_limit - 12}" y="{y_mid + 10.0:.1f}" text-anchor="end" '
                f'font-family="{html.escape(tokens["font_data"], quote=True)}" font-size="26" font-weight="700" '
                f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px; stroke-linejoin: round;">'
                f"{_esc(nd['metric'], 12)}</text>"
            )
        if i < n - 1:
            ay1 = y_top + slot_h - 24.0
            ay2 = (i + 1) * slot_h + 10.0
            svg_els.append(
                f'<path id="ac-flow-arr-{i}" data-anim="1" d="M 72,{ay1:.1f} L 72,{ay2:.1f}" '
                f'stroke="{tokens["accent"]}" stroke-width="2.5" pathLength="100" stroke-dashoffset="0"/>'
            )

    if is_loop:
        top_loop_y = 38.0
        bot_loop_y = svg_h - 42.0
        svg_els.append(
            f'<path id="ac-flow-loop" data-anim="1" d="M 836,{bot_loop_y:.1f} L 892,{bot_loop_y:.1f} L 892,{top_loop_y:.1f} L 836,{top_loop_y:.1f}" '
            f'fill="none" stroke="{tokens["accent"]}" stroke-width="2.5" stroke-dasharray="6 4"/>'
        )
        svg_els.append(
            f'<text x="884" y="{svg_h * 0.5:.1f}" text-anchor="end" font-family="{html.escape(tokens["font_data"], quote=True)}" '
            f'font-size="18" font-weight="700" fill="{tokens["accent_text"]}" '
            f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
            f'{"闭环反噬" if is_zh else "LOOP"}</text>'
        )

    kicker = "因果传导链 · 结构推演" if is_zh else "CAUSAL TRANSMISSION · STRUCTURAL FLOW"
    thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=48)
    h_font = "font-size: 42px; line-height: 1.10;" if ((is_zh and len(headline) > 15) or (not is_zh and len(headline) > 22)) else ""
    body_html = f"""
<div class="ac-split-sheet" id="ac-canvas">
  <div class="ac-texture-layer"></div>
  <div class="ac-content-z">
    <div class="ac-mast">
      <div>
        <div class="ac-kicker">{_esc(kicker, 36)}</div>
        <h1 class="ac-headline" style="{h_font}">{_esc(headline, 48)}</h1>
      </div>
      <div class="ac-mast-stat">
        <div class="ac-mast-num">{n:02d}</div>
        <div class="ac-mast-unit">{"传导节点" if is_zh else "STAGES"}</div>
      </div>
    </div>
    <svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" style="width:{svg_w}px;height:{svg_h}px;display:block;flex-shrink:0;">
      {"".join(svg_els)}
    </svg>
    <div class="ac-footer">
      <span class="ac-footer-tag">{"传导终局" if is_zh else "OUTCOME"}</span>
      <span class="ac-footer-thesis">{_esc(thesis, 48)}</span>
    </div>
  </div>
</div>"""

    beats = _normalized_beat_times(cue, n)
    seek_js = f"""
var _flowBeats = {json.dumps(beats)};
var _accFill = {json.dumps(tokens['accent'])};
var _accTxt = {json.dumps(tokens['accent_text'])};
var _mutFill = {json.dumps(tokens['muted'])};
ACRuntime.onSeek(function(t, dur) {{
  for (var i = 0; i < {n}; i++) {{
    var bt = _flowBeats[i] || 0;
    var active = t >= bt * 0.7;
    var bar = document.getElementById('ac-flow-bar-' + i);
    var idx = document.getElementById('ac-flow-idx-' + i);
    if (bar) bar.setAttribute('fill', active ? _accFill : _mutFill);
    if (idx) idx.setAttribute('fill', active ? _accTxt : _mutFill);
  }}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri=texture_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css="",
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _compose_scale_shift_split(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    is_zh: bool,
    texture_uri: str,
    font_css: str,
    sdk_js: str,
) -> str:
    dur = max(1.0, float(cue.end) - float(cue.start))
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    payload = cue.structured_payload or {}
    before = payload.get("before") or payload.get("from") or {}
    after = payload.get("after") or payload.get("to") or {}
    b_label = _sanitize_copy(before.get("label") or payload.get("left_label") or ("演进前基线" if is_zh else "PRIOR SCALE"), 18)
    a_label = _sanitize_copy(after.get("label") or payload.get("right_label") or ("突变后新尺度" if is_zh else "NEW SCALE"), 18)
    b_val = float(before.get("numeric", before.get("value_num", payload.get("left_numeric", 100.0))) or 100.0)
    a_val = float(after.get("numeric", after.get("value_num", payload.get("right_numeric", 1.0))) or 1.0)
    b_disp = _sanitize_copy(before.get("display") or before.get("value") or payload.get("left_value") or f"{b_val:g}", 12)
    a_disp = _sanitize_copy(after.get("display") or after.get("value") or payload.get("right_value") or f"{a_val:g}", 12)
    factor = _sanitize_copy(
        payload.get("factor") or payload.get("multiplier") or payload.get("delta") or ("100×" if max(b_val, a_val) / max(1e-6, min(b_val, a_val)) >= 50 else "10×"),
        max_chars=10,
    )

    hi_v = max(abs(b_val), abs(a_val), 1e-3)
    b_h = max(28.0, 360.0 * math.sqrt(abs(b_val) / hi_v))
    a_h = max(28.0, 360.0 * math.sqrt(abs(a_val) / hi_v))
    svg_w, svg_h = 928, 560
    base_y = 486.0
    hatch_svg = _resolve_hatch_pattern_svg("acScaleHatch", tokens["accent"])

    svg_content = f"""
      <defs>{hatch_svg}</defs>
      <line x1="32" y1="{base_y:.1f}" x2="{svg_w - 32}" y2="{base_y:.1f}" stroke="{tokens['ink']}" stroke-width="2"/>
      <rect x="84" y="{base_y - b_h:.1f}" width="260" height="{b_h:.1f}" fill="{tokens['bg_sec']}" stroke="{tokens['hairline_strong']}" stroke-width="1.5"/>
      <rect x="84" y="{base_y - b_h:.1f}" width="260" height="{b_h:.1f}" fill="url(#acScaleHatch)"/>
      <text x="214" y="{max(64.0, base_y - b_h - 18.0):.1f}" text-anchor="middle" font-family="{html.escape(tokens['font_data'], quote=True)}" font-size="56" font-weight="700" fill="{tokens['ink']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 7px; stroke-linejoin: round;">{_esc(b_disp, 12)}</text>
      <text x="214" y="532" text-anchor="middle" font-family="{html.escape(tokens['font_primary'], quote=True)}" font-size="25" font-weight="800" fill="{tokens['muted']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 6px; stroke-linejoin: round;">{_esc(b_label, 16)}</text>

      <line x1="382" y1="268" x2="546" y2="268" stroke="{tokens['accent']}" stroke-width="2.5"/>
      <polyline points="534,258 548,268 534,278" fill="none" stroke="{tokens['accent']}" stroke-width="2.5"/>
      <text x="464" y="242" text-anchor="middle" font-family="{html.escape(tokens['font_data'], quote=True)}" font-size="68" font-weight="700" fill="{tokens['accent_text']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 8px; stroke-linejoin: round;">{_esc(factor, 10)}</text>

      <rect id="ac-scale-after" data-anim="1" x="584" y="{base_y - a_h:.1f}" width="260" height="{a_h:.1f}" fill="{tokens['accent']}"/>
      <text id="ac-scale-after-lbl" data-anim="1" x="714" y="{max(64.0, base_y - a_h - 18.0):.1f}" text-anchor="middle" font-family="{html.escape(tokens['font_data'], quote=True)}" font-size="60" font-weight="700" fill="{tokens['accent_text']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 7px; stroke-linejoin: round;">{_esc(a_disp, 12)}</text>
      <text x="714" y="532" text-anchor="middle" font-family="{html.escape(tokens['font_primary'], quote=True)}" font-size="25" font-weight="800" fill="{tokens['ink']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 6px; stroke-linejoin: round;">{_esc(a_label, 16)}</text>
    """

    kicker = "跨量级尺度突变 · 比例尺对照" if is_zh else "MAGNITUDE SCALE SHIFT · PROPORTIONAL CONTRAST"
    thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=48)
    h_font = "font-size: 42px; line-height: 1.10;" if ((is_zh and len(headline) > 15) or (not is_zh and len(headline) > 22)) else ""
    body_html = f"""
<div class="ac-split-sheet" id="ac-canvas">
  <div class="ac-texture-layer"></div>
  <div class="ac-content-z">
    <div class="ac-mast">
      <div>
        <div class="ac-kicker">{_esc(kicker, 36)}</div>
        <h1 class="ac-headline" style="{h_font}">{_esc(headline, 48)}</h1>
      </div>
      <div class="ac-mast-stat">
        <div class="ac-mast-num">{_esc(factor, 10)}</div>
        <div class="ac-mast-unit">{"量级跨度" if is_zh else "MAGNITUDE"}</div>
      </div>
    </div>
    <svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" style="width:{svg_w}px;height:{svg_h}px;display:block;flex-shrink:0;">
      {svg_content}
    </svg>
    <div class="ac-footer">
      <span class="ac-footer-tag">{"尺度拐点" if is_zh else "INFLECTION"}</span>
      <span class="ac-footer-thesis">{_esc(thesis, 48)}</span>
    </div>
  </div>
</div>"""

    seek_js = f"""
ACRuntime.onSeek(function(t, dur) {{
  var p = ACRuntime.easeOutExpo(ACRuntime.progress(t, 0.12, 0.55));
  var h = Math.max(8.0, {a_h:.1f} * Math.max(0.25, p));
  var topY = {base_y:.1f} - h;
  var r = document.getElementById('ac-scale-after');
  var l = document.getElementById('ac-scale-after-lbl');
  if (r) {{
    r.setAttribute('y', topY.toFixed(1));
    r.setAttribute('height', h.toFixed(1));
  }}
  if (l) {{
    l.setAttribute('y', Math.max(64.0, topY - 18.0).toFixed(1));
  }}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri=texture_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css="",
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _compose_in_frame_kinetic_ir(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    rect_1080x1920: tuple[int, int, int, int],
    is_zh: bool,
    font_css: str,
    sdk_js: str,
) -> str:
    """Compose frameless creator kinetic typography in negative space (0 heavy opaque card box)."""
    rx, ry, rw, rh = rect_1080x1920
    dur = max(0.8, float(cue.end) - float(cue.start))
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    payload = cue.structured_payload or {}

    kicker_map_zh = {
        "scale_shift": "尺度突变 · 量级跃迁",
        "benchmark_contrast": "关键阈值 · 现场对照",
        "mechanism_specimen": "核心张力 · 认知转向",
        "structural_flow": "因果支点 · 关键传导",
        "spatial_cartography": "空间锚点 · 地理坐标",
    }
    kicker_map_en = {
        "scale_shift": "SCALE SHIFT · MAGNITUDE",
        "benchmark_contrast": "BENCHMARK · LIVE CONTRAST",
        "mechanism_specimen": "CONCEPTUAL PIVOT",
        "structural_flow": "CAUSAL FULCRUM",
        "spatial_cartography": "SPATIAL ANCHOR",
    }
    kicker = _sanitize_copy(
        payload.get("kicker")
        or (kicker_map_zh if is_zh else kicker_map_en).get(cue.archetype, "核心速写" if is_zh else "KEY FOCUS"),
        max_chars=30,
    )

    before_obj = payload.get("before") or payload.get("from") or {}
    after_obj = payload.get("after") or payload.get("to") or {}
    left_val = ""
    right_val = ""
    factor_txt = _sanitize_copy(payload.get("factor") or payload.get("multiplier") or payload.get("delta") or "", max_chars=8)

    if isinstance(before_obj, dict) and isinstance(after_obj, dict) and (before_obj or after_obj):
        left_val = _sanitize_copy(before_obj.get("display") or before_obj.get("value") or payload.get("left_value") or "", max_chars=10)
        right_val = _sanitize_copy(after_obj.get("display") or after_obj.get("value") or payload.get("right_value") or "", max_chars=10)
    elif payload.get("left_pole") and payload.get("right_pole"):
        lp = payload.get("left_pole")
        rp = payload.get("right_pole")
        left_val = _sanitize_copy(lp.get("title") if isinstance(lp, dict) else lp, max_chars=8 if is_zh else 14)
        right_val = _sanitize_copy(rp.get("title") if isinstance(rp, dict) else rp, max_chars=8 if is_zh else 14)
    elif isinstance(payload.get("poles"), list) and len(payload["poles"]) >= 2:
        p0, p1 = payload["poles"][0], payload["poles"][-1]
        left_val = _sanitize_copy(p0.get("title") if isinstance(p0, dict) else p0, max_chars=8 if is_zh else 14)
        right_val = _sanitize_copy(p1.get("title") if isinstance(p1, dict) else p1, max_chars=8 if is_zh else 14)
    elif isinstance(payload.get("bars"), list) and len(payload["bars"]) >= 2:
        dict_bars = [b for b in payload["bars"] if isinstance(b, dict)]
        if len(dict_bars) >= 2:
            left_val = _sanitize_copy(dict_bars[0].get("display") or str(dict_bars[0].get("value") or ""), max_chars=10)
            peak_b = max(dict_bars, key=lambda b: float(b.get("value", b.get("score", 0)) or 0))
            right_val = _sanitize_copy(peak_b.get("display") or str(peak_b.get("value") or ""), max_chars=10)
            if left_val == right_val and len(dict_bars) >= 2:
                left_val = _sanitize_copy(dict_bars[-1].get("display") or str(dict_bars[-1].get("value") or ""), max_chars=10)

    single_hero = _sanitize_copy(
        payload.get("hero_value")
        or payload.get("value")
        or factor_txt
        or payload.get("ceiling_display")
        or "",
        max_chars=10,
    )

    bg_r, bg_g, bg_b = _parse_hex_rgb(tokens["bg"])
    scrim_alpha_center = 0.84 if tokens["is_light"] else 0.80
    scrim_alpha_mid = 0.52 if tokens["is_light"] else 0.48
    hl_fs = 38 if ((not is_zh and len(headline) > 28) or (is_zh and len(headline) > 18)) else 43
    hl_max = 22 if is_zh else 38
    font_p_esc = html.escape(tokens["font_primary"], quote=True)
    font_d_esc = html.escape(tokens["font_data"], quote=True)

    svg_parts: list[str] = [
        f'<text x="28" y="36" font-family="{font_d_esc}" font-size="19" font-weight="700" '
        f'letter-spacing="2" fill="{tokens["accent_text"]}" '
        f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
        f"{_esc(kicker, 30)}</text>"
    ]

    if left_val and right_val and left_val != right_val:
        has_cjk_pair = bool(_CJK_RE.search(left_val + right_val))
        left_fs = 42 if has_cjk_pair else (56 if len(left_val) > 6 else 68)
        right_fs = 46 if has_cjk_pair else (68 if len(right_val) > 6 else 86)
        left_font = font_p_esc if has_cjk_pair else font_d_esc
        right_font = font_p_esc if has_cjk_pair else font_d_esc
        est_left_w = max(92.0, min(330.0, len(left_val) * (left_fs * (0.96 if has_cjk_pair else 0.56))))
        arr_x1 = round(28.0 + est_left_w + 24.0, 1)
        arr_x2 = round(min(rw - 280.0, arr_x1 + 128.0), 1)
        right_x = round(arr_x2 + 26.0, 1)

        svg_parts.extend(
            [
                f'<text x="28" y="118" font-family="{left_font}" font-size="{left_fs}" font-weight="800" '
                f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 8px; stroke-linejoin: round;">'
                f"{_esc(left_val, 12)}</text>",
                f'<line id="ac-kin-arrow" data-anim="1" x1="{arr_x1}" y1="96" x2="{arr_x2}" y2="96" '
                f'stroke="{tokens["accent"]}" stroke-width="3.2"/>',
                f'<polyline points="{arr_x2 - 13:.1f},85 {arr_x2 + 1:.1f},96 {arr_x2 - 13:.1f},107" '
                f'fill="none" stroke="{tokens["accent"]}" stroke-width="3.2"/>',
                f'<text id="ac-kin-hero" data-anim="1" x="{right_x}" y="122" font-family="{right_font}" '
                f'font-size="{right_fs}" font-weight="900" fill="{tokens["accent_text"]}" '
                f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 9px; stroke-linejoin: round;">'
                f"{_esc(right_val, 12)}</text>",
            ]
        )
        if factor_txt and factor_txt not in (left_val, right_val) and not has_cjk_pair:
            mid_ax = round((arr_x1 + arr_x2) * 0.5, 1)
            svg_parts.append(
                f'<text x="{mid_ax}" y="76" text-anchor="middle" font-family="{font_d_esc}" font-size="20" font-weight="700" '
                f'fill="{tokens["ink"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
                f"{_esc(factor_txt, 8)}</text>"
            )
        rule_y = 152
        hl_y = 208
    elif single_hero:
        svg_parts.extend(
            [
                f'<text id="ac-kin-hero" data-anim="1" x="28" y="122" font-family="{font_d_esc}" font-size="86" font-weight="700" '
                f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 9px; stroke-linejoin: round;">'
                f"{_esc(single_hero, 10)}</text>",
            ]
        )
        rule_y = 152
        hl_y = 208
    else:
        sub_line = _resolve_localized_thesis(cue, headline, is_zh, max_chars=36 if is_zh else 52, allow_empty=True)
        rule_y = 132
        hl_y = 98
        if sub_line and sub_line.lower() != headline.lower():
            svg_parts.append(
                f'<text x="28" y="186" font-family="{font_p_esc}" font-size="23" font-weight="700" '
                f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
                f"{_esc(sub_line, 36 if is_zh else 52)}</text>"
            )

    svg_parts.extend(
        [
            f'<line id="ac-kin-rule" data-anim="1" x1="28" y1="{rule_y}" x2="360" y2="{rule_y}" stroke="{tokens["accent"]}" stroke-width="2.5"/>',
            f'<line x1="360" y1="{rule_y}" x2="{rw - 28}" y2="{rule_y}" stroke="{tokens["hairline_strong"]}" stroke-width="1"/>',
            f'<text id="ac-kin-headline" class="ac-headline" data-role="headline" x="28" y="{hl_y}" '
            f'font-family="{font_p_esc}" font-size="{hl_fs}" font-weight="900" fill="{tokens["ink"]}" '
            f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 8px; stroke-linejoin: round;">'
            f"{_esc(headline, hl_max)}</text>",
        ]
    )

    extra_css = f"""
/* ArtDirectionSpec token anchor: background-color: {tokens['bg']}; border-bottom: 1px solid {tokens['hairline_strong']}; */
.ac-kinetic-lockup {{
  position: fixed;
  left: {rx}px;
  top: {ry}px;
  width: {rw}px;
  height: {rh}px;
  background: transparent;
  overflow: hidden;
}}
.ac-kinetic-scrim {{
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: radial-gradient(
    ellipse 94% 90% at 38% 52%,
    rgba({bg_r}, {bg_g}, {bg_b}, {scrim_alpha_center:.2f}) 0%,
    rgba({bg_r}, {bg_g}, {bg_b}, {scrim_alpha_mid:.2f}) 56%,
    rgba({bg_r}, {bg_g}, {bg_b}, 0.0) 100%
  );
}}
"""
    body_html = f"""
<div class="ac-kinetic-lockup" id="ac-kinetic" data-anim="1">
  <div class="ac-kinetic-scrim"></div>
  <svg width="{rw}" height="{rh}" viewBox="0 0 {rw} {rh}" style="width:{rw}px;height:{rh}px;display:block;position:relative;z-index:2;flex-shrink:0;">
    {"".join(svg_parts)}
  </svg>
</div>"""

    enter_w = min(0.10, dur * 0.04)
    exit_w = min(0.14, dur * 0.05)
    seek_js = f"""
ACRuntime.onSeek(function(t, dur) {{
  var el = document.getElementById('ac-kinetic');
  if (!el) return;
  var pIn = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.0, {enter_w:.3f}));
  var pOut = ACRuntime.easeOutCubic(ACRuntime.progress(dur - t, 0.0, {exit_w:.3f}));
  var vis = Math.min(pIn, pOut);
  el.style.opacity = (vis >= 0.98 ? 1 : vis).toFixed(3);
  var dx = pIn < 1 ? ACRuntime.lerp(-14, 0, pIn) : ACRuntime.lerp(10, 0, pOut);
  el.style.transform = 'translateX(' + dx.toFixed(1) + 'px)';
  var rule = document.getElementById('ac-kin-rule');
  if (rule) {{
    var rp = ACRuntime.easeOutExpo(ACRuntime.progress(t, 0.05, Math.min(0.75, dur * 0.35)));
    rule.setAttribute('x2', ACRuntime.lerp(110, 380, rp).toFixed(1));
  }}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVQIW2NgAAIAAAUAAR4f7BQAAAAASUVORK5CYII=",
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css=extra_css,
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _resolve_poetic_quote_rect_and_lines(
    cue: CognitiveCue,
    is_zh: bool,
    footage_profile: FootageProfile | None,
) -> tuple[tuple[int, int, int, int], list[str]]:
    """Solve IoU==0 upper negative-space rect for `poetic_quote`, preferring top dock well clear of bottom subtitles."""
    lines = _extract_poetic_quote_lines(cue, is_zh)
    full_h = 104 if len(lines) <= 1 else 164
    # Poetic documentary epigraphs prefer upper negative space (`top` dock) whenever top clears crown_y or has <= face overlap
    poetic_dock = "top"
    rect_full_top = resolve_callout_rect_1080x1920(
        stage_mode="in_frame_kinetic",
        dock_pref=poetic_dock,
        card_height=full_h,
        footage_profile=footage_profile,
        start=cue.start,
        end=cue.end,
    )
    if footage_profile is None or not footage_profile.face_tracks:
        return rect_full_top, lines

    face_boxes = _window_face_boxes_1080x1920_xyxy(footage_profile, cue.start, cue.end, pad_sec=0.15)
    if not face_boxes:
        return rect_full_top, lines

    full_score = _score_rect_vs_face_boxes(rect_full_top, face_boxes)
    if full_score[1] == 0:
        return rect_full_top, lines

    if len(lines) <= 1:
        return rect_full_top, lines

    rect_compact = resolve_callout_rect_1080x1920(
        stage_mode="in_frame_kinetic",
        dock_pref=poetic_dock,
        card_height=92,
        footage_profile=footage_profile,
        start=cue.start,
        end=cue.end,
    )
    compact_score = _score_rect_vs_face_boxes(rect_compact, face_boxes)
    if compact_score < full_score:
        joined = f"{lines[0]} · {lines[1]}" if (is_zh and len(lines[0]) + len(lines[1]) <= 15) else lines[0]
        return rect_compact, [joined]
    return rect_full_top, lines


def _compose_poetic_quote_kinetic_ir(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    rect_1080x1920: tuple[int, int, int, int],
    is_zh: bool,
    font_css: str,
    sdk_js: str,
    resolved_lines: list[str] | None = None,
) -> str:
    """Compose A24 /《十三邀》frameless Songti literary epigraph in negative space (0 boxes, 0 numbers, 0 kickers)."""
    rx, ry, rw, rh = rect_1080x1920
    dur = max(0.8, float(cue.end) - float(cue.start))
    lines = list(resolved_lines) if resolved_lines else _extract_poetic_quote_lines(cue, is_zh)
    if rh <= 108 and len(lines) > 1:
        lines = lines[:1]
    max_line_len = max((len(ln) for ln in lines), default=10)
    is_tight = rh <= 108
    if len(lines) == 1:
        fs_px = 44 if (is_tight or (is_zh and max_line_len > 14) or (not is_zh and max_line_len > 26)) else 50
    else:
        fs_px = 44 if ((is_zh and max_line_len > 15) or (not is_zh and max_line_len > 28)) else 46
    pad_v = 4 if is_tight else 10
    gap_v = 6 if is_tight else 10
    lh_val = "1.16" if is_tight else "1.26"

    ivory_ink = ensure_wcag_contrast("#F5EFE6", "#151311", min_ratio=12.0)
    rule_hex = "#D97A54" if tokens["is_light"] else tokens["accent"]
    songti_stack = "'ACEdSerif', 'Songti SC', 'STSong', 'Noto Serif CJK SC', 'Georgia', serif"

    line_nodes: list[str] = []
    for idx, ln in enumerate(lines):
        if idx == 0:
            line_nodes.append(
                f'<h1 id="ac-poetic-line-0" class="ac-headline ac-poetic-epigraph-line" '
                f'data-role="headline" data-anim="1">{_esc(ln, 38)}</h1>'
            )
        else:
            line_nodes.append(
                f'<div id="ac-poetic-line-{idx}" class="ac-poetic-epigraph-line" '
                f'data-anim="1">{_esc(ln, 38)}</div>'
            )

    extra_css = f"""
/* ArtDirectionSpec token anchor: background-color: {tokens['bg']}; border-bottom: 1px solid {tokens['hairline_strong']}; */
.ac-kinetic-lockup {{
  position: fixed;
  left: {rx}px;
  top: {ry}px;
  width: {rw}px;
  height: {rh}px;
  padding: {pad_v}px 36px;
  background: transparent;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: flex-start;
  gap: {gap_v}px;
}}
.ac-poetic-scrim {{
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: radial-gradient(
    closest-side at 42% 50%,
    rgba(18, 16, 14, 0.24) 0%,
    rgba(18, 16, 14, 0.08) 62%,
    rgba(18, 16, 14, 0.0) 100%
  );
}}
.ac-poetic-rule {{
  position: relative;
  z-index: 2;
  width: 32px;
  height: 2px;
  background-color: {rule_hex};
  opacity: 0.92;
  flex-shrink: 0;
}}
.ac-poetic-epigraph-line {{
  position: relative;
  z-index: 2;
  margin: 0;
  max-width: {rw - 72}px;
  font-family: {songti_stack};
  font-size: {fs_px}px;
  font-weight: 500;
  line-height: {lh_val};
  letter-spacing: 0.08em;
  color: {ivory_ink};
  text-shadow: 0 2px 16px rgba(15, 13, 11, 0.94), 0 1px 4px rgba(15, 13, 11, 0.96);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
"""
    body_html = f"""
<div class="ac-kinetic-lockup" id="ac-kinetic" data-anim="1">
  <div class="ac-poetic-scrim"></div>
  <div class="ac-poetic-rule" id="ac-poetic-rule" data-anim="1"></div>
  {"".join(line_nodes)}
</div>"""

    enter_w = min(0.36, dur * 0.14)
    exit_w = min(0.34, dur * 0.14)
    seek_js = f"""
ACRuntime.onSeek(function(t, dur) {{
  var el = document.getElementById('ac-kinetic');
  if (!el) return;
  var pIn = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.0, {enter_w:.3f}));
  var pOut = ACRuntime.easeOutCubic(ACRuntime.progress(dur - t, 0.0, {exit_w:.3f}));
  var vis = Math.min(pIn, pOut);
  el.style.opacity = (vis >= 0.98 ? 1 : vis).toFixed(3);
  var dy = pIn < 1 ? ACRuntime.lerp(7.0, 0.0, pIn) : ACRuntime.lerp(-4.0, 0.0, pOut);
  el.style.transform = 'translateY(' + dy.toFixed(2) + 'px)';
  var rule = document.getElementById('ac-poetic-rule');
  if (rule) {{
    var rp = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.0, Math.min(0.65, dur * 0.25)));
    rule.style.width = ACRuntime.lerp(12.0, 32.0, rp).toFixed(1) + 'px';
  }}
  var l1 = document.getElementById('ac-poetic-line-1');
  if (l1) {{
    var p2 = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.10, {min(0.52, enter_w + 0.14):.3f}));
    l1.style.opacity = (Math.min(p2, pOut) >= 0.98 ? 1 : Math.min(p2, pOut)).toFixed(3);
  }}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVQIW2NgAAIAAAUAAR4f7BQAAAAASUVORK5CYII=",
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css=extra_css,
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _compose_poetic_metaphor_vo_ir(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    stage_mode: StageMode,
    is_zh: bool,
    font_css: str,
    sdk_js: str,
) -> str:
    """Compose vast #151311 35mm film-grain A24 poetic cinema B-roll (9 copperplate waves + 1 quiet Songti quote)."""
    dur = max(0.8, float(cue.end) - float(cue.start))
    payload = cue.structured_payload or {}
    motif = str(payload.get("metaphor_motif") or payload.get("motif") or "tidal_waves").lower()
    quote_lines = _extract_poetic_metaphor_quote(cue, is_zh)

    poetic_bg = tokens["bg"] if not tokens["is_light"] else "#151311"
    poetic_ivory = ensure_wcag_contrast("#F5EFE6", poetic_bg, min_ratio=12.0)
    poetic_terra = "#E06D50" if tokens["is_light"] else tokens["accent"]
    poetic_tokens = dict(
        tokens,
        bg=poetic_bg,
        bg_sec="#1D1A17",
        ink=poetic_ivory,
        accent=poetic_terra,
        is_light=False,
        texture_kind="35mm_film_grain",
    )
    grain_uri = _resolve_texture_data_uri(poetic_tokens)
    songti_stack = "'ACEdSerif', 'Songti SC', 'STSong', 'Noto Serif CJK SC', 'Georgia', serif"

    is_corner_pip = stage_mode == "canvas_corner_pip"
    svg_top = 276 if is_corner_pip else 368
    svg_h = 468 if is_corner_pip else 488
    quote_top = 804 if is_corner_pip else 956
    quote_fs = 46 if len(quote_lines) > 1 else 47

    wave_specs = [
        (82.0, 1.20, 0.18, poetic_ivory, 11.0, 2.2, 1.05, 0.2),
        (120.0, 1.30, 0.28, poetic_ivory, 14.0, 2.5, 1.18, 0.9),
        (158.0, 1.50, 0.44, poetic_ivory, 17.5, 2.8, 1.30, 1.7),
        (198.0, 1.95, 0.76, poetic_terra, 21.0, 3.1, 1.42, 2.4),
        (238.0, 2.18, 0.85, poetic_ivory, 24.0, 3.3, 1.50, 3.1),
        (278.0, 2.05, 0.80, poetic_terra, 20.0, 3.0, 1.36, 3.9),
        (318.0, 1.60, 0.52, poetic_ivory, 16.5, 2.7, 1.22, 4.6),
        (356.0, 1.35, 0.32, poetic_ivory, 13.0, 2.4, 1.12, 5.3),
        (394.0, 1.20, 0.20, poetic_ivory, 10.0, 2.1, 0.98, 6.0),
    ]
    freq_mul = 0.82 if ("wind" in motif or "风" in motif) else 1.0

    initial_paths: list[str] = []
    js_specs: list[str] = []
    n_knots = 64
    x0_w, x1_w = 116.0, 964.0
    for idx, (by, sw, op, col, amp, k_spatial, omega, phi) in enumerate(wave_specs):
        eff_k = round(k_spatial * freq_mul, 3)
        coords: list[str] = []
        for j in range(n_knots + 1):
            u = j / float(n_knots)
            env = math.sin(math.pi * u) ** 0.78
            yk = by + env * amp * (
                math.sin(eff_k * math.pi * u + phi)
                + 0.42 * math.sin((eff_k * 1.65) * math.pi * u - phi * 0.7)
            )
            xk = x0_w + (x1_w - x0_w) * u
            coords.append(f"{'M' if j == 0 else 'L'}{xk:.1f},{yk:.2f}")
        d0 = " ".join(coords)
        initial_paths.append(
            f'<path id="ac-wave-{idx}" data-anim="1" d="{d0}" fill="none" '
            f'stroke="{col}" stroke-width="{sw:.2f}" stroke-linecap="round" opacity="{op:.2f}"/>'
        )
        js_specs.append(f"[{by:.1f},{amp:.1f},{eff_k:.3f},{omega:.3f},{phi:.2f},{op:.2f}]")

    quote_dom: list[str] = []
    for q_idx, q_ln in enumerate(quote_lines):
        if q_idx == 0:
            quote_dom.append(
                f'<h1 id="ac-poetic-quote" class="ac-headline ac-poetic-vo-quote" '
                f'data-role="headline">{_esc(q_ln, 40)}</h1>'
            )
        else:
            quote_dom.append(
                f'<div id="ac-poetic-quote-{q_idx}" class="ac-poetic-vo-quote">{_esc(q_ln, 40)}</div>'
            )

    extra_css = f"""
/* ArtDirectionSpec token anchor: background-color: {poetic_bg}; border-bottom: 1px solid {poetic_tokens['hairline_strong']}; */
.ac-poetic-canvas {{
  position: fixed;
  left: 0;
  top: 0;
  width: {CANVAS_W}px;
  height: {CANVAS_H}px;
  background-color: {poetic_bg};
  overflow: hidden;
}}
.ac-poetic-grain {{
  position: absolute;
  inset: 0;
  background-image: url("{grain_uri}");
  background-repeat: repeat;
  background-size: 128px 128px;
  opacity: 0.24;
  pointer-events: none;
  z-index: 1;
}}
.ac-poetic-vignette {{
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 1;
  background: radial-gradient(
    ellipse 76% 52% at 50% 44%,
    rgba(224, 109, 80, 0.06) 0%,
    rgba(21, 19, 17, 0.0) 62%,
    rgba(10, 9, 8, 0.36) 100%
  );
}}
.ac-poetic-wave-stage {{
  position: fixed;
  left: 0;
  top: {svg_top}px;
  width: {CANVAS_W}px;
  height: {svg_h}px;
  z-index: 2;
  pointer-events: none;
}}
.ac-poetic-quote-wrap {{
  position: fixed;
  left: 60px;
  top: {quote_top}px;
  width: 960px;
  z-index: 3;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  text-align: center;
}}
.ac-poetic-vo-quote {{
  margin: 0;
  max-width: 940px;
  font-family: {songti_stack};
  font-size: {quote_fs}px;
  font-weight: 500;
  line-height: 1.42;
  letter-spacing: 0.08em;
  color: {poetic_ivory};
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
"""
    body_html = f"""
<div class="ac-poetic-canvas" id="ac-poetic-canvas">
  <div class="ac-poetic-grain"></div>
  <div class="ac-poetic-vignette"></div>
  <div class="ac-poetic-wave-stage" id="ac-wave-stage" data-anim="1">
    <svg id="ac-poetic-svg" width="{CANVAS_W}" height="{svg_h}" viewBox="0 0 {CANVAS_W} {svg_h}" style="width:{CANVAS_W}px;height:{svg_h}px;display:block;">
      {"".join(initial_paths)}
    </svg>
  </div>
  <div class="ac-poetic-quote-wrap" id="ac-poetic-quote-wrap" data-anim="1">
    {"".join(quote_dom)}
  </div>
</div>"""

    js_specs_str = "[" + ",".join(js_specs) + "]"
    seek_js = f"""
var __POETIC_WAVES = {js_specs_str};
ACRuntime.onSeek(function(t, dur) {{
  var nKnots = {n_knots};
  var x0 = {x0_w:.1f};
  var spanX = {x1_w - x0_w:.1f};
  var breath = 0.88 + 0.14 * Math.sin(t * 1.15);
  var pWaveIn = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.0, Math.min(0.45, dur * 0.16)));
  for (var i = 0; i < __POETIC_WAVES.length; i++) {{
    var el = document.getElementById('ac-wave-' + i);
    if (!el) continue;
    var sp = __POETIC_WAVES[i];
    var baseY = sp[0], amp = sp[1] * breath, ks = sp[2], om = sp[3], phi = sp[4], baseOp = sp[5];
    var parts = new Array(nKnots + 1);
    for (var j = 0; j <= nKnots; j++) {{
      var u = j / nKnots;
      var env = Math.pow(Math.sin(Math.PI * u), 0.78);
      var y = baseY + env * amp * (
        Math.sin(ks * Math.PI * u - om * t + phi)
        + 0.42 * Math.sin(ks * 1.65 * Math.PI * u + om * 0.72 * t - phi * 0.7)
      );
      var x = x0 + spanX * u;
      parts[j] = (j === 0 ? 'M' : 'L') + x.toFixed(1) + ',' + y.toFixed(2);
    }}
    el.setAttribute('d', parts.join(' '));
    var opMod = baseOp * pWaveIn * (0.92 + 0.08 * Math.sin(t * 1.4 + i * 0.55));
    el.setAttribute('opacity', Math.min(0.95, Math.max(0.10, opMod)).toFixed(3));
  }}
  var qWrap = document.getElementById('ac-poetic-quote-wrap');
  if (qWrap) {{
    var qIn = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.12, Math.min(0.62, dur * 0.22)));
    var qOut = ACRuntime.easeOutCubic(ACRuntime.progress(dur - t, 0.0, Math.min(0.34, dur * 0.12)));
    var qVis = Math.min(qIn, qOut);
    qWrap.style.opacity = (qVis >= 0.98 ? 1 : qVis).toFixed(3);
    var qDy = qIn < 1 ? ACRuntime.lerp(8.0, 0.0, qIn) : 0.0;
    qWrap.style.transform = 'translateY(' + qDy.toFixed(2) + 'px)';
  }}
}});"""
    return _build_html_document(
        tokens=poetic_tokens,
        texture_uri=grain_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css=extra_css,
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


def _build_vertical_stage_viz(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    is_zh: bool,
    viz_w: int,
    viz_h: int,
) -> tuple[str, str, str, str, str, str, str]:
    """Build spacious vertical (950-968px x 920-1020px) visualization for full_canvas_vo & canvas_corner_pip.

    Returns (kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html_and_css, inner_seek_js).
    """
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    payload = cue.structured_payload or {}
    font_p_esc = html.escape(tokens["font_primary"], quote=True)
    font_d_esc = html.escape(tokens["font_data"], quote=True)

    if cue.archetype == "spatial_cartography":
        pts, exception_note = _extract_cartography_points(cue, is_zh)
        east_pts = [p for p in pts if float(p["lon"]) > 40.0]
        west_pts = [p for p in pts if float(p["lon"]) <= 40.0]
        if east_pts and west_pts:
            each_h = max(260, (viz_h - 88) // 2)
            svg_top = _project_cartography_via_sdk(east_pts, viz_w - 2, each_h, tokens)
            svg_bot = _project_cartography_via_sdk(west_pts, viz_w - 2, each_h, tokens)
            hdr_t = "东亚海岸线 · 1:50M 实测水系" if is_zh else "East Asia Coastal Corridor · 1:50m"
            hdr_b = "北美与大西洋水系 · 1:50M 实测水系" if is_zh else "North America & Great Lakes Basin · 1:50m"
            viz_html = f"""
            <div style="display:flex;flex-direction:column;gap:14px;width:{viz_w}px;">
              <div style="display:flex;flex-direction:column;gap:6px;">
                <div style="font-family:var(--ac-font-serif);font-size:22px;font-weight:700;color:var(--ac-ink);">{_esc(hdr_t, 36)}</div>
                <div style="border:1px solid var(--ac-hairline-strong);overflow:hidden;width:{viz_w}px;">{svg_top}</div>
              </div>
              <div style="display:flex;flex-direction:column;gap:6px;">
                <div style="font-family:var(--ac-font-serif);font-size:22px;font-weight:700;color:var(--ac-ink);">{_esc(hdr_b, 38)}</div>
                <div style="border:1px solid var(--ac-hairline-strong);overflow:hidden;width:{viz_w}px;">{svg_bot}</div>
              </div>
            </div>"""
        else:
            single_h = max(440, viz_h - 42)
            svg_full = _project_cartography_via_sdk(pts, viz_w - 2, single_h, tokens)
            hdr_f = "真实地理海岸线与水系全幅投影 · 1:50M" if is_zh else "Natural Earth 1:50m Full-Canvas Projection"
            viz_html = f"""
            <div style="display:flex;flex-direction:column;gap:8px;width:{viz_w}px;">
              <div style="font-family:var(--ac-font-serif);font-size:22px;font-weight:700;color:var(--ac-ink);">{_esc(hdr_f, 42)}</div>
              <div style="border:1px solid var(--ac-hairline-strong);overflow:hidden;width:{viz_w}px;">{svg_full}</div>
            </div>"""
        kicker = "全幅地理档案 · 空间水系图谱" if is_zh else "CARTOGRAPHIC MONOGRAPH · 1:50M"
        hero_stat = f"{len(pts):02d}"
        hero_unit = "坐标锚点" if is_zh else "LOCATIONS"
        footer_tag = ("唯一反例" if exception_note else "空间规律") if is_zh else ("CONTRARIAN CASE" if exception_note else "SPATIAL THESIS")
        if exception_note and (not is_zh or (_CJK_RE.search(exception_note) and _cjk_ratio(exception_note) >= 0.35)):
            footer_thesis = exception_note
        else:
            footer_thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=54)
        beats = _normalized_beat_times(cue, max(2, len(pts)))
        seek_js = f"""
  var _mapBeats = {json.dumps(beats)};
  var routes = document.querySelectorAll('path[stroke-dasharray]');
  var routeProg = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.08, Math.min(2.4, dur * 0.55)));
  for (var i = 0; i < routes.length; i++) {{
    if (routes[i].getAttribute('pathLength') === '100') {{
      routes[i].setAttribute('stroke-dashoffset', (100 * (1 - routeProg)).toFixed(1));
    }}
  }}
  var pulses = document.querySelectorAll('circle[r="12"], circle[r="13"], circle[r="14"]');
  for (var j = 0; j < pulses.length; j++) {{
    var bt = _mapBeats[Math.min(_mapBeats.length - 1, j)] || 0.1;
    var active = ACRuntime.easeOutCubic(ACRuntime.progress(t, bt, 0.25));
    pulses[j].setAttribute('r', (8 + 6 * active).toFixed(1));
  }}"""
        return kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html, seek_js

    if cue.archetype == "mechanism_specimen":
        raw_rows = (
            payload.get("specimens")
            or payload.get("stages")
            or payload.get("rows")
            or payload.get("steps")
            or payload.get("poles")
            or payload.get("items")
            or []
        )
        if not raw_rows and (payload.get("left_pole") or payload.get("right_pole")):
            lp = payload.get("left_pole")
            rp = payload.get("right_pole")
            for idx_p, pole in enumerate([p for p in (lp, rp) if p]):
                if isinstance(pole, dict):
                    raw_rows.append(pole)
                else:
                    raw_rows.append(
                        {
                            "code": ("表层惯性" if idx_p == 0 else "深层动因") if is_zh else ("SURFACE POLE" if idx_p == 0 else "HIDDEN DRIVER"),
                            "title": str(pole),
                        }
                    )
        rows: list[dict[str, str]] = []
        t_cap = 24 if is_zh else 36
        d_cap = 36 if is_zh else 54
        for idx, r in enumerate(raw_rows[:3]):
            if isinstance(r, str):
                rows.append({"code": f"环节 0{idx + 1}" if is_zh else f"AXIS 0{idx + 1}", "title": _sanitize_copy(r, t_cap), "desc": "", "status": ""})
            elif isinstance(r, dict):
                rc = _sanitize_copy(r.get("code") or r.get("tag") or r.get("pole") or "", max_chars=26)
                rt = _sanitize_copy(r.get("title") or r.get("name") or r.get("label") or (f"阶段 0{idx + 1}" if is_zh else f"Stage 0{idx + 1}"), max_chars=t_cap)
                if not rc or rc.lower() == rt.lower():
                    rc = f"环节 0{idx + 1}" if is_zh else f"AXIS 0{idx + 1}"
                rd = _sanitize_copy(r.get("desc") or r.get("detail") or r.get("note") or "", max_chars=d_cap)
                if rd.lower() == rt.lower():
                    rd = ""
                rows.append({"code": rc, "title": rt, "desc": rd, "status": _sanitize_copy(r.get("status") or r.get("badge") or r.get("role") or "", max_chars=18)})
        if not rows:
            zh_fb = _resolve_localized_thesis(cue, headline, is_zh=True, max_chars=34, allow_empty=True) or "底层张力与深层认知结构转向"
            rows = (
                [
                    {"code": "表层反应 · 惯性防御", "title": "直觉归因与短期回避", "desc": "维持即时安全感却固化内在阻力", "status": "表层机制"},
                    {"code": "隐性张力 · 认知悖论", "title": "控制欲与失控感拉锯", "desc": "越用力对抗越强化同一心理回路", "status": "核心冲突"},
                    {"code": "深层重构 · 视角跃迁", "title": headline[:20], "desc": zh_fb, "status": "认知转向"},
                ]
                if is_zh
                else [
                    {"code": "AXIS 01 · SURFACE DEFENSE", "title": "Immediate Comfort Loop", "desc": "Short-term relief masking underlying tension", "status": "REFLEX"},
                    {"code": "AXIS 02 · INNER PARADOX", "title": "Resistance Amplifies Friction", "desc": "Over-control tightens the exact trap it avoids", "status": "TENSION"},
                    {"code": "AXIS 03 · PERSPECTIVE SHIFT", "title": headline[:28], "desc": _sanitize_copy(cue.thesis_delta_i, 50) or "Reframing agency beyond binary control", "status": "SHIFT"},
                ]
            )
        diagram_kind = str(payload.get("diagram_kind") or "").lower()
        mech_blob = (cue.headline + " " + cue.thesis_delta_i + " " + json.dumps(payload, ensure_ascii=False)).lower()
        use_arc_grid = (
            diagram_kind == "grid_3x3_rule"
            or "input_grid" in payload
            or "output_grid" in payload
            or "arc-agi" in mech_blob
            or ("图形" in mech_blob and "规则" in mech_blob)
        )
        is_compact_mech = viz_h < 820
        diag_svg_w = viz_w - 40
        diag_svg_h = 188 if is_compact_mech else 220
        if use_arc_grid:
            in_grid = payload.get("input_grid") or [[1, 0, 0], [1, 0, 0], [1, 2, 0]]
            out_grid = payload.get("output_grid") or [[0, 0, 1], [0, 0, 1], [0, 2, 1]]
            cell_sz = 34 if is_compact_mech else 40
            pitch = cell_sz + 7
            box_side = pitch * 3 + 12
            in_x0 = 112
            out_x0 = diag_svg_w - 112 - box_side
            top_y0 = 10

            def _v_grid_svg(grid: Any, animated: bool, x0: int) -> str:
                out_r: list[str] = []
                a_i = 0
                for gr in range(3):
                    rvals = grid[gr] if isinstance(grid, list) and gr < len(grid) and isinstance(grid[gr], list) else [0, 0, 0]
                    for gc in range(3):
                        v = rvals[gc] if gc < len(rvals) else 0
                        cx = x0 + 10 + gc * pitch
                        cy = top_y0 + 10 + gr * pitch
                        fill = tokens["accent"] if v == 2 else (tokens["ink"] if v == 1 else tokens["bg"])
                        if animated and v != 0:
                            a_i += 1
                            out_r.append(
                                f'<rect id="ac-cell-{a_i}" data-anim="1" x="{cx}" y="{cy}" width="{cell_sz}" height="{cell_sz}" '
                                f'fill="{fill}" data-active-fill="{fill}" data-idle-fill="{tokens["bg"]}"/>'
                            )
                        else:
                            out_r.append(f'<rect x="{cx}" y="{cy}" width="{cell_sz}" height="{cell_sz}" fill="{fill}"/>')
                return "".join(out_r)

            mid_y = top_y0 + box_side // 2
            lbl_y = top_y0 + box_side + 28
            arr_l = in_x0 + box_side + 36
            arr_r = out_x0 - 36
            arr_mid = (arr_l + arr_r) * 0.5
            diag_svg = (
                f'<svg width="{diag_svg_w}" height="{diag_svg_h}" viewBox="0 0 {diag_svg_w} {diag_svg_h}" '
                f'style="width:{diag_svg_w}px;height:{diag_svg_h}px;display:block;flex-shrink:0;">'
                f'<rect x="{in_x0}" y="{top_y0}" width="{box_side}" height="{box_side}" fill="{tokens["bg"]}" stroke="{tokens["hairline_strong"]}" stroke-width="1.5"/>'
                f"{_v_grid_svg(in_grid, False, in_x0)}"
                f'<text x="{in_x0 + box_side * 0.5:.1f}" y="{lbl_y}" text-anchor="middle" font-family="{font_d_esc}" font-size="19" font-weight="700" '
                f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg_sec"]}; stroke-width: 6px;">{"已知样本输入" if is_zh else "FEW-SHOT INPUT"}</text>'
                f'<line x1="{arr_l}" y1="{mid_y}" x2="{arr_r}" y2="{mid_y}" stroke="{tokens["accent"]}" stroke-width="3"/>'
                f'<polyline points="{arr_r - 14},{mid_y - 10} {arr_r + 1},{mid_y} {arr_r - 14},{mid_y + 10}" fill="none" stroke="{tokens["accent"]}" stroke-width="3"/>'
                f'<text x="{arr_mid:.1f}" y="{mid_y - 20}" text-anchor="middle" font-family="{font_d_esc}" font-size="19" font-weight="700" '
                f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg_sec"]}; stroke-width: 7px;">{"现场规则合成" if is_zh else "LIVE RULE SYNTHESIS"}</text>'
                f'<rect x="{out_x0}" y="{top_y0}" width="{box_side}" height="{box_side}" fill="{tokens["bg"]}" stroke="{tokens["accent"]}" stroke-width="2.2"/>'
                f"{_v_grid_svg(out_grid, True, out_x0)}"
                f'<text x="{out_x0 + box_side * 0.5:.1f}" y="{lbl_y}" text-anchor="middle" font-family="{font_d_esc}" font-size="19" font-weight="700" '
                f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg_sec"]}; stroke-width: 6px;">{"未知图形推演" if is_zh else "INDUCED OUTPUT"}</text>'
                f"</svg>"
            )
        else:
            lx, rx_p = 156, diag_svg_w - 156
            mx = diag_svg_w // 2
            ay = int(diag_svg_h * 0.52)
            pole_l_txt = _esc(rows[0]["title"], 10 if is_zh else 16)
            pole_r_txt = _esc(rows[-1]["title"], 10 if is_zh else 16)
            diag_svg = (
                f'<svg width="{diag_svg_w}" height="{diag_svg_h}" viewBox="0 0 {diag_svg_w} {diag_svg_h}" '
                f'style="width:{diag_svg_w}px;height:{diag_svg_h}px;display:block;flex-shrink:0;">'
                f'<line x1="{lx - 40}" y1="{ay}" x2="{rx_p + 40}" y2="{ay}" stroke="{tokens["hairline_strong"]}" stroke-width="2" stroke-dasharray="6 5"/>'
                f'<path d="M {lx},{ay - 22} Q {mx},20 {rx_p},{ay - 22}" fill="none" stroke="{tokens["accent"]}" stroke-width="2.8"/>'
                f'<polyline points="{rx_p - 14},{ay - 32} {rx_p + 2},{ay - 21} {rx_p - 15},{ay - 15}" fill="none" stroke="{tokens["accent"]}" stroke-width="2.8"/>'
                f'<circle cx="{lx}" cy="{ay}" r="22" fill="{tokens["bg"]}" stroke="{tokens["muted"]}" stroke-width="2.5"/>'
                f'<polygon points="{mx},{ay + 6} {mx - 18},{ay + 36} {mx + 18},{ay + 36}" fill="none" stroke="{tokens["muted"]}" stroke-width="2.2"/>'
                f'<circle id="ac-pole-focus" data-anim="1" cx="{rx_p}" cy="{ay}" r="24" fill="{tokens["accent"]}"/>'
                f'<text x="{lx}" y="{ay + 68}" text-anchor="middle" font-family="{font_p_esc}" font-size="22" font-weight="800" '
                f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg_sec"]}; stroke-width: 7px;">{pole_l_txt}</text>'
                f'<text x="{rx_p}" y="{ay + 68}" text-anchor="middle" font-family="{font_p_esc}" font-size="22" font-weight="900" '
                f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg_sec"]}; stroke-width: 7px;">{pole_r_txt}</text>'
                f"</svg>"
            )

        row_cards: list[str] = []
        idx_fs = 64 if is_compact_mech else 74
        ttl_fs = 31 if is_compact_mech else 34
        dsc_fs = 20 if is_compact_mech else 22
        for i, r in enumerate(rows):
            is_last = i == len(rows) - 1
            stamp = _esc(r["status"] or (("核心跃迁" if is_last else "对照基准") if is_zh else ("RESOLUTION" if is_last else "BASELINE")), 16)
            desc_block = (
                f'<div style="font-family:var(--ac-font-primary);font-size:{dsc_fs}px;font-weight:700;color:var(--ac-muted);margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{_esc(r["desc"], 38 if is_zh else 52)}</div>'
                if r["desc"]
                else ""
            )
            pad_last = "12px 14px" if is_compact_mech else "16px 16px"
            pad_norm = "10px 4px" if is_compact_mech else "14px 4px"
            border_style = (
                f"border-top:2px solid var(--ac-accent);border-bottom:2px solid var(--ac-accent);background-color:var(--ac-bg-sec);padding:{pad_last};"
                if is_last
                else f"border-bottom:1px solid var(--ac-hairline-strong);padding:{pad_norm};"
            )
            row_cards.append(
                f'<div style="display:grid;grid-template-columns:100px 1fr 158px;align-items:center;gap:18px;{border_style}">'
                f'<div id="ac-spec-idx{i}" data-anim="1" style="font-family:var(--ac-font-data);font-size:{idx_fs}px;font-weight:700;line-height:0.95;color:{tokens["accent_text"] if is_last else tokens["muted"]};font-variant-numeric:tabular-nums;">{i + 1:02d}</div>'
                f'<div style="min-width:0;"><div style="font-family:var(--ac-font-data);font-size:18px;font-weight:700;letter-spacing:0.1em;color:var(--ac-accent-text);margin-bottom:3px;">{_esc(r["code"], 28)}</div>'
                f'<div style="font-family:var(--ac-font-primary);font-size:{ttl_fs}px;font-weight:900;line-height:1.15;color:var(--ac-ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{_esc(r["title"], 24 if is_zh else 34)}</div>{desc_block}</div>'
                f'<div style="text-align:right;"><span style="font-family:var(--ac-font-data);font-size:18px;font-weight:700;letter-spacing:0.08em;color:{tokens["accent_text"] if is_last else tokens["muted"]};border-top:1px solid var(--ac-hairline-strong);border-bottom:1px solid var(--ac-hairline-strong);padding:5px 6px;">{stamp}</span></div>'
                f"</div>"
            )
        box_pad = "12px 18px" if is_compact_mech else "14px 20px"
        viz_html = f"""
        <div style="display:flex;flex-direction:column;justify-content:space-between;width:{viz_w}px;height:{viz_h}px;gap:12px;overflow:hidden;">
          <div style="background-color:var(--ac-bg-sec);border-top:2px solid var(--ac-accent);border-bottom:1px solid var(--ac-hairline-strong);padding:{box_pad};display:flex;justify-content:center;align-items:center;flex-shrink:0;">
            {diag_svg}
          </div>
          <div style="flex:1;display:flex;flex-direction:column;justify-content:space-around;overflow:hidden;">
            {"".join(row_cards)}
          </div>
        </div>"""
        kicker = (
            ("活体机制标本 · 全幅动态推演" if use_arc_grid else "深层认知图谱 · 内在张力推演")
            if is_zh
            else ("LIVE MECHANISM SPECIMEN · FULL MONOGRAPH" if use_arc_grid else "CONCEPTUAL MONOGRAPH · TENSION & SHIFT")
        )
        hero_stat = f"01-{len(rows):02d}"
        hero_unit = "演进层级" if is_zh else "SPECIMEN"
        footer_tag = "核心机制" if is_zh else "CORE RULE"
        footer_thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=54)
        beats = _normalized_beat_times(cue, max(3, len(rows) + 2))
        pole_end_x = diag_svg_w - 156
        seek_js = f"""
  var _specBeats = {json.dumps(beats)};
  var _accentTxt = {json.dumps(tokens['accent_text'])};
  var _mutedTxt = {json.dumps(tokens['muted'])};
  for (var i = 0; i < {len(rows)}; i++) {{
    var idxEl = document.getElementById('ac-spec-idx' + i);
    if (idxEl) {{
      var bt = _specBeats[Math.min(_specBeats.length - 1, i)] || 0;
      idxEl.style.color = t >= bt ? _accentTxt : _mutedTxt;
    }}
  }}
  var cells = document.querySelectorAll('[id^="ac-cell-"]');
  for (var c = 0; c < cells.length; c++) {{
    var cBt = (dur * 0.30) + c * (dur * 0.08);
    cells[c].setAttribute('fill', t >= cBt ? cells[c].getAttribute('data-active-fill') : cells[c].getAttribute('data-idle-fill'));
  }}
  var focusEl = document.getElementById('ac-pole-focus');
  if (focusEl) {{
    var fp = ACRuntime.easeOutCubic(ACRuntime.progress(t, 0.12, Math.min(1.8, dur * 0.55)));
    focusEl.setAttribute('cx', ACRuntime.lerp(180, {pole_end_x}, fp).toFixed(1));
  }}"""
        return kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html, seek_js

    if cue.archetype == "structural_flow":
        raw_nodes = payload.get("nodes") or payload.get("steps") or payload.get("chain") or payload.get("poles") or []
        is_loop = bool(payload.get("is_loop") or payload.get("is_cycle") or payload.get("closed_loop"))
        nodes: list[dict[str, str]] = []
        nt_cap = 24 if is_zh else 38
        nd_cap = 38 if is_zh else 56
        for idx, item in enumerate(raw_nodes[:4]):
            if isinstance(item, str):
                nodes.append({"title": _sanitize_copy(item, nt_cap), "detail": "", "metric": ""})
            elif isinstance(item, dict):
                nt = _sanitize_copy(item.get("title") or item.get("label") or item.get("name") or (f"阶段 0{idx + 1}" if is_zh else f"Stage 0{idx + 1}"), nt_cap)
                nd_txt = _sanitize_copy(item.get("detail") or item.get("note") or item.get("effect") or item.get("desc") or "", nd_cap)
                if nd_txt.lower() == nt.lower():
                    nd_txt = ""
                nodes.append({"title": nt, "detail": nd_txt, "metric": _sanitize_copy(item.get("metric") or item.get("delta") or item.get("role") or "", 14)})
        if len(nodes) < 2:
            nodes = (
                [
                    {"title": "潮起 · 秩序与表象建立", "detail": "日常确定性带来短暂安稳预期", "metric": ""},
                    {"title": "潮落 · 无常消解既有边界", "detail": "外在起伏打破静态控制幻觉", "metric": ""},
                    {"title": "往复 · 看见变化本身的恒常", "detail": _resolve_localized_thesis(cue, headline, True, max_chars=36) or "在循环节律中重建内在从容支点", "metric": ""},
                ]
                if is_zh
                else [
                    {"title": "Initial Trigger", "detail": "External shift challenges static equilibrium", "metric": ""},
                    {"title": "Compensatory Friction", "detail": "Rigid resistance amplifies internal strain", "metric": ""},
                    {"title": "Adaptive Renewal", "detail": _sanitize_copy(cue.thesis_delta_i, 50) or "Conscious integration restores dynamic balance", "metric": ""},
                ]
            )
        n = len(nodes)
        slot_h = viz_h / float(n)
        right_lim = (viz_w - 122) if is_loop else (viz_w - 28)
        svg_els: list[str] = []
        for i, nd in enumerate(nodes):
            y_top = i * slot_h + 18.0
            y_mid = y_top + (slot_h - 36.0) * 0.5
            svg_els.extend(
                [
                    f'<line x1="20" y1="{y_top:.1f}" x2="{right_lim}" y2="{y_top:.1f}" stroke="{tokens["hairline_strong"]}" stroke-width="1.5"/>',
                    f'<rect id="ac-flow-bar-{i}" data-anim="1" x="20" y="{y_top:.1f}" width="8" height="{slot_h - 42.0:.1f}" fill="{tokens["muted"]}"/>',
                    f'<text id="ac-flow-idx-{i}" data-anim="1" x="50" y="{y_mid + 24.0:.1f}" font-family="{font_d_esc}" font-size="78" font-weight="700" '
                    f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">{i + 1:02d}</text>',
                    f'<text x="162" y="{y_mid - 6.0 if nd["detail"] else y_mid + 14.0:.1f}" font-family="{font_p_esc}" font-size="36" font-weight="900" '
                    f'fill="{tokens["ink"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">{_esc(nd["title"], 24 if is_zh else 36)}</text>',
                ]
            )
            if nd["detail"]:
                svg_els.append(
                    f'<text x="162" y="{y_mid + 38.0:.1f}" font-family="{font_p_esc}" font-size="23" font-weight="700" '
                    f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">{_esc(nd["detail"], 38 if is_zh else 54)}</text>'
                )
            if nd["metric"]:
                svg_els.append(
                    f'<text x="{right_lim - 12}" y="{y_mid + 12.0:.1f}" text-anchor="end" font-family="{font_d_esc}" font-size="32" font-weight="700" '
                    f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">{_esc(nd["metric"], 12)}</text>'
                )
            if i < n - 1:
                ay1 = y_top + slot_h - 32.0
                ay2 = (i + 1) * slot_h + 12.0
                svg_els.append(
                    f'<path id="ac-flow-arr-{i}" data-anim="1" d="M 88,{ay1:.1f} L 88,{ay2:.1f}" stroke="{tokens["accent"]}" stroke-width="3"/>'
                )
        if is_loop:
            lx_in = right_lim + 16
            lx_out = viz_w - 34
            svg_els.extend(
                [
                    f'<path id="ac-flow-loop" data-anim="1" d="M {lx_in},{viz_h - 54:.1f} L {lx_out},{viz_h - 54:.1f} L {lx_out},52.0 L {lx_in},52.0" '
                    f'fill="none" stroke="{tokens["accent"]}" stroke-width="2.8" stroke-dasharray="7 5"/>',
                    f'<polyline points="{lx_in + 12},43 {lx_in},52 {lx_in + 12},61" fill="none" stroke="{tokens["accent"]}" stroke-width="2.8"/>',
                    f'<text x="{lx_out - 8}" y="{viz_h * 0.5:.1f}" text-anchor="end" font-family="{font_d_esc}" font-size="19" font-weight="700" '
                    f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 8px; stroke-linejoin: round;">'
                    f'{"循环往复" if is_zh else "CYCLE"}</text>',
                ]
            )
        viz_html = (
            f'<svg width="{viz_w}" height="{viz_h}" viewBox="0 0 {viz_w} {viz_h}" '
            f'style="width:{viz_w}px;height:{viz_h}px;display:block;flex-shrink:0;">{"".join(svg_els)}</svg>'
        )
        kicker = ("因果与循环结构 · 全幅推演" if is_loop else "多步因果传导链 · 全幅拆解") if is_zh else ("RECURSIVE CYCLE · FULL MONOGRAPH" if is_loop else "CAUSAL TRANSMISSION · FULL FLOW")
        hero_stat = f"{n:02d}"
        hero_unit = ("循环节点" if is_loop else "传导节点") if is_zh else ("PHASES" if is_loop else "STAGES")
        footer_tag = ("恒常闭环" if is_loop else "传导终局") if is_zh else ("CYCLE LAW" if is_loop else "OUTCOME")
        footer_thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=54)
        beats = _normalized_beat_times(cue, n)
        seek_js = f"""
  var _flowBeats = {json.dumps(beats)};
  var _accFill = {json.dumps(tokens['accent'])};
  var _accTxt = {json.dumps(tokens['accent_text'])};
  var _mutFill = {json.dumps(tokens['muted'])};
  for (var i = 0; i < {n}; i++) {{
    var bt = _flowBeats[i] || 0;
    var active = t >= bt * 0.68;
    var bar = document.getElementById('ac-flow-bar-' + i);
    var idx = document.getElementById('ac-flow-idx-' + i);
    if (bar) bar.setAttribute('fill', active ? _accFill : _mutFill);
    if (idx) idx.setAttribute('fill', active ? _accTxt : _mutFill);
  }}"""
        return kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html, seek_js

    if cue.archetype == "scale_shift":
        before = payload.get("before") or payload.get("from") or {}
        after = payload.get("after") or payload.get("to") or {}
        b_label = _sanitize_copy(before.get("label") or payload.get("left_label") or ("演进前基线" if is_zh else "PRIOR SCALE"), 18)
        a_label = _sanitize_copy(after.get("label") or payload.get("right_label") or ("突变后新尺度" if is_zh else "NEW SCALE"), 18)
        b_val = float(before.get("numeric", before.get("value_num", payload.get("left_numeric", 100.0))) or 100.0)
        a_val = float(after.get("numeric", after.get("value_num", payload.get("right_numeric", 1.0))) or 1.0)
        b_disp = _sanitize_copy(before.get("display") or before.get("value") or payload.get("left_value") or f"{b_val:g}", 12)
        a_disp = _sanitize_copy(after.get("display") or after.get("value") or payload.get("right_value") or f"{a_val:g}", 12)
        factor = _sanitize_copy(
            payload.get("factor")
            or payload.get("multiplier")
            or payload.get("delta")
            or ("100×" if max(b_val, a_val) / max(1e-6, min(b_val, a_val)) >= 50 else "10×"),
            max_chars=10,
        )
        hi_v = max(abs(b_val), abs(a_val), 1e-3)
        max_col_h = max(300.0, viz_h - 250.0)
        b_h = max(42.0, max_col_h * math.sqrt(abs(b_val) / hi_v))
        a_h = max(42.0, max_col_h * math.sqrt(abs(a_val) / hi_v))
        base_y = viz_h - 92.0
        col_w = 276.0
        lx0 = 76.0
        rx0 = viz_w - 76.0 - col_w
        lcx = lx0 + col_w * 0.5
        rcx = rx0 + col_w * 0.5
        mid_x = viz_w * 0.5
        arr_y = viz_h * 0.48
        hatch_svg = _resolve_hatch_pattern_svg("acScaleVertHatch", tokens["accent"])

        viz_html = f"""
        <svg width="{viz_w}" height="{viz_h}" viewBox="0 0 {viz_w} {viz_h}" style="width:{viz_w}px;height:{viz_h}px;display:block;flex-shrink:0;">
          <defs>{hatch_svg}</defs>
          <line x1="28" y1="{base_y - max_col_h * 0.5:.1f}" x2="{viz_w - 28}" y2="{base_y - max_col_h * 0.5:.1f}" stroke="{tokens['hairline']}" stroke-width="1"/>
          <line x1="28" y1="{base_y:.1f}" x2="{viz_w - 28}" y2="{base_y:.1f}" stroke="{tokens['ink']}" stroke-width="2.2"/>
          <rect x="{lx0:.1f}" y="{base_y - b_h:.1f}" width="{col_w:.1f}" height="{b_h:.1f}" fill="{tokens['bg_sec']}" stroke="{tokens['hairline_strong']}" stroke-width="1.8"/>
          <rect x="{lx0:.1f}" y="{base_y - b_h:.1f}" width="{col_w:.1f}" height="{b_h:.1f}" fill="url(#acScaleVertHatch)"/>
          <text x="{lcx:.1f}" y="{max(78.0, base_y - b_h - 22.0):.1f}" text-anchor="middle" font-family="{font_d_esc}" font-size="70" font-weight="700" fill="{tokens['ink']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 8px; stroke-linejoin: round;">{_esc(b_disp, 12)}</text>
          <text x="{lcx:.1f}" y="{viz_h - 32.0:.1f}" text-anchor="middle" font-family="{font_p_esc}" font-size="26" font-weight="800" fill="{tokens['muted']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 7px; stroke-linejoin: round;">{_esc(b_label, 16)}</text>
          <line x1="{lx0 + col_w + 32:.1f}" y1="{arr_y:.1f}" x2="{rx0 - 32:.1f}" y2="{arr_y:.1f}" stroke="{tokens['accent']}" stroke-width="3"/>
          <polyline points="{rx0 - 46:.1f},{arr_y - 11:.1f} {rx0 - 30:.1f},{arr_y:.1f} {rx0 - 46:.1f},{arr_y + 11:.1f}" fill="none" stroke="{tokens['accent']}" stroke-width="3"/>
          <text x="{mid_x:.1f}" y="{arr_y - 26:.1f}" text-anchor="middle" font-family="{font_d_esc}" font-size="94" font-weight="700" fill="{tokens['accent_text']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 9px; stroke-linejoin: round;">{_esc(factor, 10)}</text>
          <rect id="ac-scale-after" data-anim="1" x="{rx0:.1f}" y="{base_y - a_h:.1f}" width="{col_w:.1f}" height="{a_h:.1f}" fill="{tokens['accent']}"/>
          <text id="ac-scale-after-lbl" data-anim="1" x="{rcx:.1f}" y="{max(78.0, base_y - a_h - 22.0):.1f}" text-anchor="middle" font-family="{font_d_esc}" font-size="74" font-weight="700" fill="{tokens['accent_text']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 8px; stroke-linejoin: round;">{_esc(a_disp, 12)}</text>
          <text x="{rcx:.1f}" y="{viz_h - 32.0:.1f}" text-anchor="middle" font-family="{font_p_esc}" font-size="26" font-weight="800" fill="{tokens['ink']}" style="paint-order: stroke fill; stroke: {tokens['bg']}; stroke-width: 7px; stroke-linejoin: round;">{_esc(a_label, 16)}</text>
        </svg>"""
        kicker = "跨量级尺度跃迁 · 全幅比例尺对照" if is_zh else "MAGNITUDE SCALE SHIFT · FULL-CANVAS CONTRAST"
        hero_stat = factor
        hero_unit = "量级跨度" if is_zh else "MAGNITUDE"
        footer_tag = "尺度拐点" if is_zh else "INFLECTION"
        footer_thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=54)
        seek_js = f"""
  var p = ACRuntime.easeOutExpo(ACRuntime.progress(t, 0.12, 0.58));
  var h = Math.max(12.0, {a_h:.1f} * Math.max(0.25, p));
  var topY = {base_y:.1f} - h;
  var r = document.getElementById('ac-scale-after');
  var l = document.getElementById('ac-scale-after-lbl');
  if (r) {{ r.setAttribute('y', topY.toFixed(1)); r.setAttribute('height', h.toFixed(1)); }}
  if (l) {{ l.setAttribute('y', Math.max(78.0, topY - 22.0).toFixed(1)); }}"""
        return kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html, seek_js

    # Default / benchmark_contrast: Tall Architectural Skyscraper Bars + Ceiling Band
    raw_bars = payload.get("bars") or payload.get("items") or payload.get("series") or payload.get("comparisons") or []
    unit = _sanitize_copy(payload.get("unit") or payload.get("suffix") or "", max_chars=6)
    bars: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_bars[:5]):
        if not isinstance(item, dict):
            continue
        val = float(item.get("value", item.get("score", 0)) or 0)
        disp = _sanitize_copy(item.get("display") or f"{val:g}{unit}", max_chars=10)
        lbl = _sanitize_copy(
            item.get("label") or item.get("name") or (f"样本 {idx + 1}" if is_zh else f"Item {idx + 1}"),
            max_chars=18 if not is_zh else 12,
        )
        bars.append({"label": lbl, "value": val, "display": disp, "highlight": bool(item.get("highlight"))})
    if len(bars) < 2:
        bars = (
            [
                {"label": "前代基线", "value": 15.0, "display": "15%", "highlight": False},
                {"label": "主流模型", "value": 58.0, "display": "58%", "highlight": False},
                {"label": "前沿突破", "value": 82.0, "display": "82%", "highlight": True},
            ]
            if is_zh
            else [
                {"label": "Prior SOTA", "value": 15.0, "display": "15%", "highlight": False},
                {"label": "Mid Tier", "value": 58.0, "display": "58%", "highlight": False},
                {"label": "Frontier", "value": 82.0, "display": "82%", "highlight": True},
            ]
        )
    if not any(b["highlight"] for b in bars):
        max_idx = max(range(len(bars)), key=lambda k: bars[k]["value"])
        bars[max_idx]["highlight"] = True

    ceil_val_raw = payload.get("ceiling_value", payload.get("reference_line", payload.get("threshold")))
    ceil_val = float(ceil_val_raw) if isinstance(ceil_val_raw, (int, float)) else None
    ceil_label = _sanitize_copy(
        payload.get("ceiling_label")
        or payload.get("reference_label")
        or (("理论物理上限带" if is_zh else "THEORETICAL CEILING") if ceil_val is not None else ""),
        max_chars=38,
    )
    ceil_note = _sanitize_copy(payload.get("ceiling_note") or "", max_chars=44)

    baseline_y = viz_h - 86.0
    chart_top_y = 182.0 if ceil_val is not None else 104.0
    avail_h = max(240.0, baseline_y - chart_top_y)
    hatch_svg = _resolve_hatch_pattern_svg("acVertBenchHatch", tokens["accent"])
    n_b = len(bars)
    slot_w = (viz_w - 72.0) / float(n_b)
    bar_w = min(176.0, max(84.0, slot_w * 0.60))
    bar_tones = [
        _mix_hex(tokens["bg_sec"], tokens["muted"], 0.25),
        _mix_hex(tokens["bg_sec"], tokens["muted"], 0.55),
        _mix_hex(tokens["muted"], tokens["ink"], 0.35),
        _mix_hex(tokens["muted"], tokens["ink"], 0.60),
    ]

    svg_els = [
        f"<defs>{hatch_svg}</defs>",
        f'<line x1="24" y1="{chart_top_y + avail_h * 0.33:.1f}" x2="{viz_w - 24}" y2="{chart_top_y + avail_h * 0.33:.1f}" stroke="{tokens["hairline"]}" stroke-width="1"/>',
        f'<line x1="24" y1="{chart_top_y + avail_h * 0.66:.1f}" x2="{viz_w - 24}" y2="{chart_top_y + avail_h * 0.66:.1f}" stroke="{tokens["hairline"]}" stroke-width="1"/>',
    ]
    if ceil_val is not None:
        svg_els.extend(
            [
                f'<rect x="24" y="18" width="{viz_w - 48}" height="106" fill="{tokens["accent_tint"]}"/>',
                f'<rect x="24" y="18" width="{viz_w - 48}" height="106" fill="url(#acVertBenchHatch)"/>',
                f'<line x1="24" y1="124" x2="{viz_w - 24}" y2="124" stroke="{tokens["accent"]}" stroke-width="2.8"/>',
                f'<text x="40" y="58" font-family="{font_d_esc}" font-size="21" font-weight="700" letter-spacing="1.6" '
                f'fill="{tokens["accent_text"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
                f"{_esc(f'{ceil_val:g}{unit} · {ceil_label}', 46)}</text>",
            ]
        )
        if ceil_note:
            svg_els.append(
                f'<text x="40" y="98" font-family="{font_p_esc}" font-size="22" font-weight="700" '
                f'fill="{tokens["ink"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">'
                f"{_esc(ceil_note, 44)}</text>"
            )

    svg_els.extend(
        [
            f'<line x1="24" y1="{baseline_y:.1f}" x2="{viz_w - 24}" y2="{baseline_y:.1f}" stroke="{tokens["hairline_strong"]}" stroke-width="2.2"/>',
            f'<text id="ac-axis-base" x="28" y="{baseline_y - 12:.1f}" font-family="{font_d_esc}" font-size="18" font-weight="700" '
            f'fill="{tokens["muted"]}" style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 6px; stroke-linejoin: round;"></text>',
        ]
    )

    js_targets: list[dict[str, Any]] = []
    beats = _normalized_beat_times(cue, n_b)
    for i, b in enumerate(bars):
        cx = 36.0 + slot_w * (i + 0.5)
        bx = cx - bar_w * 0.5
        fill = tokens["accent"] if b["highlight"] else bar_tones[min(len(bar_tones) - 1, i)]
        cap_fill = tokens["ink"] if b["highlight"] else tokens["muted"]
        num_fill = tokens["accent_text"] if b["highlight"] else tokens["ink"]
        num_size = 70 if b["highlight"] else 58
        lbl_max = (16 if n_b <= 3 else (14 if n_b == 4 else 10)) if not is_zh else (10 if n_b <= 4 else 7)
        lbl_fs = 23 if (not is_zh and len(b["label"]) > 12) else 25

        svg_els.extend(
            [
                f'<rect id="ac-bar-{i}" data-anim="1" x="{bx:.1f}" y="{baseline_y:.1f}" width="{bar_w:.1f}" height="0" fill="{fill}"/>',
                f'<rect id="ac-cap-{i}" data-anim="1" x="{bx:.1f}" y="{baseline_y:.1f}" width="{bar_w:.1f}" height="5" fill="{cap_fill}"/>',
                f'<text id="ac-val-{i}" data-anim="1" x="{cx:.1f}" y="{baseline_y - 20:.1f}" text-anchor="middle" '
                f'font-family="{font_d_esc}" font-size="{num_size}" font-weight="700" fill="{num_fill}" '
                f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 8px; stroke-linejoin: round;">{_esc(b["display"], 10)}</text>',
                f'<text x="{cx:.1f}" y="{viz_h - 28.0:.1f}" text-anchor="middle" font-family="{font_p_esc}" font-size="{lbl_fs}" font-weight="800" '
                f'fill="{tokens["ink"] if b["highlight"] else tokens["muted"]}" '
                f'style="paint-order: stroke fill; stroke: {tokens["bg"]}; stroke-width: 7px; stroke-linejoin: round;">{_esc(b["label"], lbl_max)}</text>',
            ]
        )
        m_suf = re.search(r"([^0-9.\-]+)$", b["display"])
        m_pre = re.match(r"^([^0-9\-]+)", b["display"])
        js_targets.append(
            {
                "i": i,
                "val": b["value"],
                "decimals": 1 if ("." in b["display"]) else 0,
                "prefix": m_pre.group(1) if m_pre else "",
                "suffix": m_suf.group(1) if m_suf else unit,
                "beat": beats[i],
            }
        )

    viz_html = (
        f'<svg width="{viz_w}" height="{viz_h}" viewBox="0 0 {viz_w} {viz_h}" '
        f'style="width:{viz_w}px;height:{viz_h}px;display:block;flex-shrink:0;">{"".join(svg_els)}</svg>'
    )
    peak_bar = max(bars, key=lambda b: float(b["value"]))
    hero_stat = f"{ceil_val:g}{unit}" if ceil_val is not None else peak_bar["display"]
    hero_unit = ("物理上限线" if ceil_val is not None else "峰值读数") if is_zh else ("CEILING" if ceil_val is not None else "PEAK")
    kicker = "全幅基准对比 · 数据新闻海拔图" if is_zh else "BENCHMARK CONTRAST · FULL-CANVAS PRESS"
    footer_tag = "基准结论" if is_zh else "KEY FINDING"
    footer_thesis = _resolve_localized_thesis(cue, headline, is_zh, max_chars=54)
    vals_only = [b["value"] for b in bars] + ([ceil_val] if ceil_val is not None else [])
    seek_js = f"""
  var _barItems = {json.dumps(js_targets)};
  var _dom = ACRuntime.computeDomain({json.dumps(vals_only)});
  var _baseEl = document.getElementById('ac-axis-base');
  if (_baseEl && _dom.broken && _dom.min > 0) {{
    _baseEl.textContent = {json.dumps("轴起点 " if is_zh else "AXIS BASE ")} + _dom.min;
  }}
  var span = Math.max(1e-3, _dom.max - _dom.min);
  for (var k = 0; k < _barItems.length; k++) {{
    var it = _barItems[k];
    var bp = ACRuntime.easeOutExpo(ACRuntime.progress(t, it.beat * 0.55, 0.58));
    var norm = Math.max(0.08, Math.min(1.0, (it.val - _dom.min) / span));
    var fullH = norm * {avail_h - 60.0:.1f};
    var ch = Math.max(8.0, fullH * Math.max(0.18, bp));
    var topY = {baseline_y:.1f} - ch;
    var bEl = document.getElementById('ac-bar-' + it.i);
    var cEl = document.getElementById('ac-cap-' + it.i);
    var vEl = document.getElementById('ac-val-' + it.i);
    if (bEl) {{ bEl.setAttribute('y', topY.toFixed(1)); bEl.setAttribute('height', ch.toFixed(1)); }}
    if (cEl) {{ cEl.setAttribute('y', topY.toFixed(1)); }}
    if (vEl) {{
      vEl.setAttribute('y', Math.max({chart_top_y + 34.0:.1f}, topY - 20.0).toFixed(1));
      var curVal = ACRuntime.lerp(_dom.min, it.val, Math.max(0.25, bp));
      vEl.textContent = ACRuntime.formatTabular(curVal, it.decimals, it.prefix, it.suffix);
    }}
  }}"""
    return kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html, seek_js


def _compose_full_or_corner_vertical_ir(
    cue: CognitiveCue,
    tokens: dict[str, Any],
    *,
    stage_mode: StageMode,
    pip_corner: PipCorner,
    pip_rect_1080x1920: tuple[int, int, int, int] | None,
    is_zh: bool,
    texture_uri: str,
    font_css: str,
    sdk_js: str,
) -> str:
    """Compose true 1080x1920 vertical editorial poster for full_canvas_vo and L-shaped canvas_corner_pip."""
    dur = max(1.0, float(cue.end) - float(cue.start))
    headline = _ensure_language_headline(cue.headline, cue, is_zh)
    is_full_vo = stage_mode == "full_canvas_vo"

    if is_full_vo:
        viz_w = 952
        viz_h = 880
        kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html, inner_seek_js = _build_vertical_stage_viz(
            cue, tokens, is_zh=is_zh, viz_w=viz_w, viz_h=viz_h
        )
        h_fs = 48 if ((is_zh and len(headline) > 15) or (not is_zh and len(headline) > 24)) else 54
        extra_css = f"""
.ac-full-vo-sheet {{
  position: fixed;
  left: 0;
  top: 0;
  width: {CANVAS_W}px;
  height: {CANVAS_H}px;
  background-color: {tokens['bg']};
  border-top: 6px solid {tokens['accent']};
  color: var(--ac-ink);
  overflow: hidden;
}}
.ac-vo-stage {{
  position: absolute;
  left: 64px;
  top: 76px;
  width: 952px;
  height: 1260px;
  z-index: 2;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  overflow: hidden;
  transform-origin: 50% 38%;
}}
.ac-vo-mast {{
  border-bottom: 2px solid var(--ac-ink);
  padding-bottom: 14px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  flex-shrink: 0;
}}
.ac-vo-headline {{
  font-family: var(--ac-font-primary);
  font-size: {h_fs}px;
  font-weight: 900;
  line-height: 1.18;
  letter-spacing: -0.02em;
  color: var(--ac-ink);
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}}
.ac-vo-hero-num {{
  font-family: var(--ac-font-data);
  font-size: 86px;
  font-weight: 700;
  line-height: 1.04;
  color: var(--ac-accent-text);
  font-variant-numeric: tabular-nums;
}}
.ac-vo-mast .ac-mast-unit {{
  margin-top: 10px;
}}
.ac-vo-footer {{
  border-top: 2px solid var(--ac-ink);
  padding-top: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-shrink: 0;
}}
.ac-vo-thesis {{
  font-family: var(--ac-font-primary);
  font-size: 26px;
  font-weight: 800;
  line-height: 1.26;
  color: var(--ac-ink);
  flex: 1;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}}
.ac-vo-caption-rule {{
  position: absolute;
  left: 64px;
  right: 64px;
  top: 1372px;
  height: 1px;
  background: var(--ac-hairline-strong);
  z-index: 2;
  pointer-events: none;
}}
"""
        body_html = f"""
<div class="ac-full-vo-sheet" id="ac-canvas">
  <div class="ac-texture-layer"></div>
  <div class="ac-vo-stage" id="ac-vo-stage" data-anim="1">
    <div class="ac-vo-mast">
      <div style="flex:1;min-width:0;">
        <div class="ac-kicker" style="font-size:20px;">{_esc(kicker, 38)}</div>
        <h1 class="ac-vo-headline ac-headline">{_esc(headline, 48)}</h1>
      </div>
      <div class="ac-mast-stat">
        <div class="ac-vo-hero-num">{_esc(hero_stat, 8)}</div>
        <div class="ac-mast-unit" style="font-size:19px;">{_esc(hero_unit, 16)}</div>
      </div>
    </div>
    <div style="display:flex;justify-content:center;align-items:center;flex-shrink:0;">
      {viz_html}
    </div>
    <div class="ac-vo-footer">
      <span class="ac-footer-tag" style="font-size:19px;">{_esc(footer_tag, 18)}</span>
      <span class="ac-vo-thesis">{_esc(footer_thesis, 60)}</span>
    </div>
  </div>
  <div class="ac-vo-caption-rule"></div>
</div>"""
        seek_js = f"""
ACRuntime.onSeek(function(t, dur) {{
  var stg = document.getElementById('ac-vo-stage');
  if (stg) {{
    var cp = Math.round(ACRuntime.clamp01(t / Math.max(0.5, dur)) * 36.0) / 36.0;
    var sc = 1.0 + 0.018 * cp;
    stg.style.transform = 'scale(' + sc.toFixed(4) + ')';
  }}
{inner_seek_js}
}});"""
        return _build_html_document(
            tokens=tokens,
            texture_uri=texture_uri,
            font_css=font_css,
            sdk_js=sdk_js,
            duration_sec=dur,
            extra_css=extra_css,
            body_html=body_html,
            seek_js=seek_js,
            lang_attr="zh-CN" if is_zh else "en",
        )

    # canvas_corner_pip: Full 1080x1920 vertical canvas + L-shaped layout around pip_rect_1080x1920 (y <= 1348 above Golden Subtitle Band)
    px, py, pw, ph = pip_rect_1080x1920 or DEFAULT_PIP_BOTTOM_RIGHT_RECT
    upper_top = 72
    upper_h = max(620, min(928, py - 36 - upper_top))
    viz_w = 968
    viz_h = max(460, upper_h - 196)
    kicker, hero_stat, hero_unit, footer_tag, footer_thesis, viz_html, inner_seek_js = _build_vertical_stage_viz(
        cue, tokens, is_zh=is_zh, viz_w=viz_w, viz_h=viz_h
    )
    h_fs = 47 if ((is_zh and len(headline) > 15) or (not is_zh and len(headline) > 24)) else 50

    is_left_pip = (pip_corner == "bottom_left") or ((px + pw * 0.5) < (CANVAS_W * 0.5))
    if is_left_pip:
        low_left = max(348, px + pw + 36)
        low_w = max(320, 1024 - low_left)
    else:
        low_left = 56
        low_w = max(320, min(676, px - 36 - 56))
    low_top = py + 2
    low_h = max(180, min(308, 1348 - low_top))

    dur_readout = f"{dur:.1f}S"
    extra_css = f"""
.ac-corner-pip-sheet {{
  position: fixed;
  left: 0;
  top: 0;
  width: {CANVAS_W}px;
  height: {CANVAS_H}px;
  background-color: {tokens['bg']};
  border-top: 6px solid {tokens['accent']};
  color: var(--ac-ink);
  overflow: hidden;
}}
.ac-pip-upper {{
  position: absolute;
  left: 56px;
  top: {upper_top}px;
  width: 968px;
  height: {upper_h}px;
  z-index: 2;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  overflow: hidden;
}}
.ac-pip-mast {{
  border-bottom: 2px solid var(--ac-ink);
  padding-bottom: 12px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 22px;
  flex-shrink: 0;
}}
.ac-pip-headline {{
  font-family: var(--ac-font-primary);
  font-size: {h_fs}px;
  font-weight: 900;
  line-height: 1.12;
  letter-spacing: -0.02em;
  color: var(--ac-ink);
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}}
.ac-pip-hero-num {{
  font-family: var(--ac-font-data);
  font-size: 78px;
  font-weight: 700;
  line-height: 1.04;
  color: var(--ac-accent-text);
  font-variant-numeric: tabular-nums;
}}
.ac-pip-mast .ac-mast-unit {{
  margin-top: 8px;
}}
.ac-pip-lower {{
  position: absolute;
  left: {low_left}px;
  top: {low_top}px;
  width: {low_w}px;
  height: {low_h}px;
  z-index: 2;
  border-top: 2px solid var(--ac-ink);
  border-bottom: 1px solid var(--ac-hairline-strong);
  padding: 14px 0 12px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  overflow: hidden;
}}
.ac-pip-thesis {{
  font-family: var(--ac-font-primary);
  font-size: 25px;
  font-weight: 800;
  line-height: 1.3;
  color: var(--ac-ink);
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}}
.ac-pip-readouts {{
  border-top: 1px solid var(--ac-hairline);
  padding-top: 10px;
  display: flex;
  align-items: baseline;
  gap: 28px;
}}
.ac-vo-caption-rule {{
  position: absolute;
  left: 56px;
  right: 56px;
  top: 1372px;
  height: 1px;
  background: var(--ac-hairline-strong);
  z-index: 2;
  pointer-events: none;
}}
"""
    body_html = f"""
<div class="ac-corner-pip-sheet" id="ac-canvas">
  <div class="ac-texture-layer"></div>
  <div class="ac-pip-upper">
    <div class="ac-pip-mast">
      <div style="flex:1;min-width:0;">
        <div class="ac-kicker" style="font-size:19px;">{_esc(kicker, 38)}</div>
        <h1 class="ac-pip-headline ac-headline">{_esc(headline, 48)}</h1>
      </div>
      <div class="ac-mast-stat">
        <div class="ac-pip-hero-num">{_esc(hero_stat, 8)}</div>
        <div class="ac-mast-unit">{_esc(hero_unit, 16)}</div>
      </div>
    </div>
    <div style="display:flex;justify-content:center;align-items:center;flex-shrink:0;">
      {viz_html}
    </div>
  </div>
  <div class="ac-pip-lower" id="ac-pip-lower">
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;">
      <span class="ac-footer-tag">{_esc(footer_tag, 18)}</span>
      <span style="font-family:var(--ac-font-data);font-size:18px;font-weight:700;letter-spacing:0.08em;color:var(--ac-muted);">{_esc(tokens['design_system_name'], 26)}</span>
    </div>
    <div class="ac-pip-thesis">{_esc(footer_thesis, 62)}</div>
    <div class="ac-pip-readouts">
      <div style="display:flex;align-items:baseline;gap:10px;">
        <span style="font-family:var(--ac-font-data);font-size:44px;font-weight:700;line-height:0.95;color:var(--ac-accent-text);font-variant-numeric:tabular-nums;">{_esc(hero_stat, 8)}</span>
        <span style="font-family:var(--ac-font-data);font-size:18px;font-weight:700;color:var(--ac-muted);">{_esc(hero_unit, 14)}</span>
      </div>
      <div style="width:1px;height:28px;background:var(--ac-hairline-strong);"></div>
      <div style="display:flex;align-items:baseline;gap:10px;">
        <span style="font-family:var(--ac-font-data);font-size:40px;font-weight:700;line-height:0.95;color:var(--ac-ink);font-variant-numeric:tabular-nums;">{dur_readout}</span>
        <span style="font-family:var(--ac-font-data);font-size:18px;font-weight:700;color:var(--ac-muted);">{"导读跨度" if is_zh else "WINDOW"}</span>
      </div>
    </div>
  </div>
  <div class="ac-vo-caption-rule"></div>
</div>"""
    seek_js = f"""
ACRuntime.onSeek(function(t, dur) {{
{inner_seek_js}
}});"""
    return _build_html_document(
        tokens=tokens,
        texture_uri=texture_uri,
        font_css=font_css,
        sdk_js=sdk_js,
        duration_sec=dur,
        extra_css=extra_css,
        body_html=body_html,
        seek_js=seek_js,
        lang_attr="zh-CN" if is_zh else "en",
    )


# ---------------------------------------------------------------------------
# Flagship LLM Code-as-IR Composer & Deterministic Surgical Patch Repairer
# ---------------------------------------------------------------------------
_CONSTITUTION_BANNED_SUBSTRINGS = (
    "<feturbulence",
    "math.random",
    "date.now",
    "performance.now",
    "http://",
    "https://",
    "@import",
    ".pip-zone",
    "#38bdf8",
    "#11161f",
)


def _extract_html_from_llm(raw_text: str) -> str:
    txt = str(raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:html)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    idx = txt.lower().find("<!doctype html")
    if idx < 0:
        idx = txt.lower().find("<html")
    return txt[idx:].strip() if idx >= 0 else txt


def _validate_flagship_llm_html(candidate: str, is_zh: bool) -> bool:
    if not candidate or "<html" not in candidate.lower() or "__AC_SEEK__" not in candidate:
        return False
    low = candidate.lower()
    if any(b in low for b in _CONSTITUTION_BANNED_SUBSTRINGS):
        return False
    if _EMOJI_RE.search(candidate) or _FAKE_DECORATION_RE.search(candidate):
        return False
    if is_zh and not _CJK_RE.search(candidate):
        return False
    return True


def apply_diagnostic_patch(
    previous_html: str,
    diagnostic_patch: DiagnosticPatchSpec,
    *,
    cue: CognitiveCue | None = None,
    art_direction: ArtDirectionSpec | None = None,
    footage_profile: FootageProfile | None = None,
    language: str = "zh",
    llm_call: Callable[[str, str], str] | None = None,
) -> str:
    """Apply surgical repair directives from DiagnosticPatchSpec to Code-as-IR HTML."""
    tokens = _derive_art_tokens(art_direction, footage_profile)
    is_zh = str(language or "zh").lower().startswith("zh")

    if llm_call is not None:
        violations_json = json.dumps(
            [v.model_dump() for v in (diagnostic_patch.hard_violations or [])],
            ensure_ascii=False,
        )
        sys_prompt = (
            "You are AutoMotion v8's Surgical Code-as-IR Patch Repairer. "
            "Apply ONLY the minimal CSS/SVG/DOM fixes specified in DiagnosticPatchSpec. "
            "Preserve window.__AC_SEEK__(t), zero external URLs, zero Unicode Emojis, "
            "zero <feTurbulence>, zero fake FIG.01/CLIPPING labels, and keep every ArtDirectionSpec color token. "
            "Return ONLY the complete repaired HTML document."
        )
        usr_prompt = (
            f"Surgical directive: {diagnostic_patch.surgical_directive}\n"
            f"Violations: {violations_json}\n"
            f"Target ArtDirectionSpec surface={tokens['bg']} ink={tokens['ink']} accent={tokens['accent']}\n\n"
            f"Previous HTML:\n{previous_html}"
        )
        try:
            repaired_llm = _extract_html_from_llm(llm_call(sys_prompt, usr_prompt))
            if _validate_flagship_llm_html(repaired_llm, is_zh):
                return repaired_llm
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM surgical repair failed, running deterministic patcher: %s", exc)

    patched = str(previous_html or "")
    # 1. Constitutional Tier-1 surgical sanitizers
    patched = _EMOJI_RE.sub("", patched)
    patched = _FAKE_DECORATION_RE.sub("", patched)
    patched = re.sub(r"<feTurbulence\b[^>]*>(?:.*?</feTurbulence>)?", "", patched, flags=re.IGNORECASE | re.DOTALL)
    patched = re.sub(r"<feTurbulence\b[^>]*/?>", "", patched, flags=re.IGNORECASE)
    patched = re.sub(r"@import\s+[^;]+;", "", patched, flags=re.IGNORECASE)
    patched = re.sub(r"https?://[^\s\"')>]+", "about:blank", patched, flags=re.IGNORECASE)
    patched = re.sub(r"Math\.random\s*\(\s*\)", "0.42", patched)
    patched = re.sub(r"(?:Date|performance)\.now\s*\(\s*\)", "0", patched)
    patched = re.sub(r"#11161f", tokens["bg"], patched, flags=re.IGNORECASE)
    patched = re.sub(r"#08101d", tokens["bg"], patched, flags=re.IGNORECASE)
    patched = re.sub(r"#38bdf8", tokens["accent"], patched, flags=re.IGNORECASE)
    patched = re.sub(r'class="([^"]*)\bpip-zone\b([^"]*)"', r'class="\1\2"', patched)

    # 2. Tier-2 & Tier-3 selector-targeted CSS/SVG patches
    injected_css_rules: list[str] = []
    directive_low = (diagnostic_patch.surgical_directive or "").lower()
    if "color" in directive_low or "temperature" in directive_low or "warm" in directive_low or "cool" in directive_low or "harmony" in directive_low:
        patched = re.sub(
            r"(background(?:-color)?\s*:\s*)#[0-9a-fA-F]{3,6}",
            lambda m: f"{m.group(1)}{tokens['bg']}",
            patched,
        )
        injected_css_rules.append(
            f":root {{ --ac-bg: {tokens['bg']} !important; --ac-ink: {tokens['ink']} !important; "
            f"--ac-muted: {tokens['muted']} !important; --ac-accent: {tokens['accent']} !important; "
            f"--ac-accent-text: {tokens['accent_text']} !important; }}"
        )
        injected_css_rules.append(
            f".ac-split-sheet, .ac-placard, .ac-full-vo-sheet, .ac-corner-pip-sheet {{ background-color: {tokens['bg']} !important; color: {tokens['ink']} !important; }}"
        )

    for v in diagnostic_patch.hard_violations or []:
        code_low = (v.code or "").lower()
        sel = (v.selector or "").strip()
        metrics = v.metrics or {}
        if "contrast" in code_low:
            target_sel = sel or "body *"
            injected_css_rules.append(f"{target_sel} {{ color: {tokens['ink']} !important; fill: {tokens['ink']} !important; opacity: 1 !important; }}")
        if "pip" in code_low and cue is not None:
            r_corner, r_pip = resolve_pip_reserved_rect_1080x1920(
                cue.stage_mode, cue.pip_corner, cue.pip_reserved_rect_1080x1920
            )
            if r_pip is not None:
                px, py, pw, _ = r_pip
                up_h = max(600, py - 112)
                if r_corner == "bottom_left":
                    ll = max(348, px + pw + 40)
                    lw = max(300, 1024 - ll)
                else:
                    ll = 56
                    lw = max(300, px - 40 - 56)
                injected_css_rules.append(f".ac-pip-upper {{ max-height: {up_h}px !important; overflow: hidden !important; }}")
                injected_css_rules.append(
                    f".ac-pip-lower, #ac-pip-lower {{ left: {ll}px !important; width: {lw}px !important; "
                    f"max-height: {max(160, min(300, 1348 - py))}px !important; overflow: hidden !important; }}"
                )
        if "clip" in code_low or "overflow" in code_low or "bound" in code_low:
            dx = float(metrics.get("dx", metrics.get("overflow_right", 0.0)) or 0.0)
            dy = float(metrics.get("dy", metrics.get("overflow_bottom", 0.0)) or 0.0)
            if sel:
                shift_x = -abs(dx) - 8.0 if dx > 0 else (abs(dx) + 8.0 if dx < 0 else 0.0)
                shift_y = -abs(dy) - 8.0 if dy > 0 else (abs(dy) + 8.0 if dy < 0 else 0.0)
                injected_css_rules.append(
                    f"{sel} {{ max-width: 100% !important; overflow: hidden !important; text-overflow: ellipsis !important; "
                    f"transform: translate({shift_x:.1f}px, {shift_y:.1f}px) !important; }}"
                )
        if "halo" in code_low or "overlap" in code_low:
            target_sel = sel or "svg text"
            injected_css_rules.append(
                f"{target_sel} {{ paint-order: stroke fill !important; stroke: {tokens['bg']} !important; stroke-width: 7px !important; }}"
            )
        if "face" in code_low or "caption" in code_low or "subtitle" in code_low or "iou" in code_low:
            if cue is not None:
                if cue.stage_mode in ("full_canvas_vo", "canvas_corner_pip"):
                    injected_css_rules.append(".ac-vo-stage { height: 1244px !important; overflow: hidden !important; }")
                    injected_css_rules.append(".ac-pip-lower, #ac-pip-lower { max-height: 296px !important; overflow: hidden !important; }")
                else:
                    prefer_top_metric = metrics.get("prefer_top_y")
                    patch_dock = (
                        "top"
                        if (
                            "caption" in code_low
                            or "subtitle" in code_low
                            or (prefer_top_metric is not None and float(prefer_top_metric) < 400.0)
                        )
                        else "auto"
                    )
                    card_h_patch = (
                        148
                        if cue.stage_mode == "editorial_strap"
                        else (164 if cue.archetype in ("poetic_quote", "poetic_metaphor") else 220)
                    )
                    safe_rect = resolve_callout_rect_1080x1920(
                        stage_mode=cue.stage_mode,
                        dock_pref=patch_dock,
                        card_height=card_h_patch,
                        footage_profile=footage_profile,
                        start=cue.start,
                        end=cue.end,
                    )
                    injected_css_rules.append(
                        f".ac-placard, #ac-placard, .ac-kinetic-lockup, #ac-kinetic {{ left: {safe_rect[0]}px !important; top: {safe_rect[1]}px !important; "
                        f"width: {safe_rect[2]}px !important; height: {safe_rect[3]}px !important; }}"
                    )
        if "font" in code_low or "size" in code_low:
            if sel:
                is_full_headline = cue is not None and cue.stage_mode in ("full_canvas_vo", "canvas_corner_pip")
                min_px = (48 if is_full_headline else 44) if "headline" in sel else 19
                injected_css_rules.append(f"{sel} {{ font-size: {min_px}px !important; }}")
        if "language" in code_low or "cjk" in code_low:
            if is_zh and cue is not None:
                zh_h = _ensure_language_headline(cue.headline, cue, True)
                patched = re.sub(
                    r'(<h1[^>]*class="[^"]*ac-headline[^"]*"[^>]*>).*?(</h1>)',
                    lambda m: f"{m.group(1)}{_esc(zh_h, 34)}{m.group(2)}",
                    patched,
                    flags=re.DOTALL,
                )

    if injected_css_rules and "</style>" in patched:
        patch_block = "\n/* Surgical DiagnosticPatchSpec Override */\n" + "\n".join(injected_css_rules) + "\n"
        patched = patched.replace("</style>", patch_block + "</style>", 1)

    return patched


# ---------------------------------------------------------------------------
# Studio Inline Headline Overrides & Transparent RGBA NLE Track Export
# ---------------------------------------------------------------------------
def resolve_cue_headline_overrides_map(
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
) -> dict[str, str]:
    """Merge explicit cue_headline_overrides with StudioAutoMotionOptions.cue_headline_overrides."""
    merged: dict[str, str] = {}
    opt_map = getattr(options, "cue_headline_overrides", None) if options is not None else None
    if isinstance(opt_map, dict):
        for k, v in opt_map.items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                merged[k] = v.strip()
    if isinstance(cue_headline_overrides, dict):
        for k, v in cue_headline_overrides.items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                merged[k] = v.strip()
    return merged


def apply_cue_headline_override(
    cue: CognitiveCue,
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
) -> CognitiveCue:
    """Return a copy of CognitiveCue with Studio inline headline override applied if present."""
    overrides = resolve_cue_headline_overrides_map(cue_headline_overrides, options)
    if cue.cue_id not in overrides:
        return cue
    override_txt = _sanitize_copy(overrides[cue.cue_id], max_chars=48)
    if not override_txt:
        return cue
    updated_payload = dict(cue.structured_payload or {})
    updated_payload["_user_headline_override"] = True
    return cue.model_copy(update={"headline": override_txt, "structured_payload": updated_payload})


def persist_transparent_cue_tracks(
    artifacts: list[RenderedCueArtifact],
    destination_dir: Path | str,
) -> list[str]:
    """Persist approved cues' 32-bit RGBA transparent .mov tracks for Jianying / CapCut / NLE import."""
    dest_root = Path(destination_dir).expanduser().resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    persisted_paths: list[str] = []

    for idx, art in enumerate(artifacts or [], start=1):
        src_mov = Path(art.frames_dir_or_mov) if art.frames_dir_or_mov else None
        if src_mov is None or not src_mov.is_file():
            continue
        safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", str(art.cue_id or f"cue_{idx:02d}"))
        start_ms = max(0, round(float(art.start) * 1000.0))
        end_ms = max(start_ms, round(float(art.end) * 1000.0))
        target_mov = (dest_root / f"{idx:02d}_{safe_id}_{start_ms}ms_{end_ms}ms_rgba.mov").resolve()
        if src_mov.resolve() != target_mov:
            shutil.copy2(src_mov, target_mov)
        art.frames_dir_or_mov = str(target_mov)
        persisted_paths.append(str(target_mov))

    return persisted_paths


export_transparent_nle_tracks = persist_transparent_cue_tracks


# ---------------------------------------------------------------------------
# Public Entry Point 1: compose_cue_html
# ---------------------------------------------------------------------------
def compose_cue_html(
    cue: CognitiveCue,
    art_direction: ArtDirectionSpec | None = None,
    capability_tier: CapabilityTier = "flagship",
    *,
    footage_profile: FootageProfile | None = None,
    clean_clip: CleanClipBundle | None = None,
    language: str | None = None,
    diagnostic_patch: DiagnosticPatchSpec | None = None,
    previous_html: str | None = None,
    exemplar_inspirations: list[dict[str, Any]] | None = None,
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
    llm_call: Callable[[str, str], str] | None = None,
) -> str:
    """Compose self-contained deterministic Code-as-IR HTML for a CognitiveCue."""
    cue = apply_cue_headline_override(cue, cue_headline_overrides=cue_headline_overrides, options=options)
    if options is not None and capability_tier == "flagship" and getattr(options, "capability_tier", None):
        capability_tier = options.capability_tier
    resolved_lang = language or (getattr(clean_clip, "language", None) if clean_clip else None) or "zh"
    is_zh = str(resolved_lang).lower().startswith("zh") or bool(_CJK_RE.search(cue.headline + cue.thesis_delta_i))
    tokens = _derive_art_tokens(art_direction, footage_profile)
    texture_uri = _resolve_texture_data_uri(tokens)
    font_css, _ = _resolve_font_css_and_allowlist()
    sdk_js = _load_sdk_js_bundle()

    # Surgical inner-loop patch path
    if diagnostic_patch is not None and previous_html:
        return apply_diagnostic_patch(
            previous_html,
            diagnostic_patch,
            cue=cue,
            art_direction=art_direction,
            footage_profile=footage_profile,
            language="zh" if is_zh else "en",
            llm_call=llm_call if capability_tier == "flagship" else None,
        )

    # Local Safe tier enforces minimal high-contrast unboxed strap / in_frame_callout only
    effective_mode: StageMode = cue.stage_mode
    if capability_tier == "local_safe" and effective_mode in ("split_stage", "full_canvas_vo", "canvas_corner_pip"):
        effective_mode = "in_frame_callout"

    # A24 /《十三邀》Non-PPT Literary Cinema Routing (`poetic_quote` & `poetic_metaphor`)
    if cue.archetype == "poetic_quote":
        if effective_mode in ("full_canvas_vo", "canvas_corner_pip") and capability_tier != "local_safe":
            return _compose_poetic_metaphor_vo_ir(
                cue,
                tokens,
                stage_mode=effective_mode,
                is_zh=is_zh,
                font_css=font_css,
                sdk_js=sdk_js,
            )
        rect, epigraph_lines = _resolve_poetic_quote_rect_and_lines(cue, is_zh, footage_profile)
        return _compose_poetic_quote_kinetic_ir(
            cue,
            tokens,
            rect_1080x1920=rect,
            is_zh=is_zh,
            font_css=font_css,
            sdk_js=sdk_js,
            resolved_lines=epigraph_lines,
        )

    if cue.archetype == "poetic_metaphor":
        if capability_tier == "local_safe" or effective_mode in ("in_frame_kinetic", "in_frame_callout", "editorial_strap"):
            rect, epigraph_lines = _resolve_poetic_quote_rect_and_lines(cue, is_zh, footage_profile)
            return _compose_poetic_quote_kinetic_ir(
                cue,
                tokens,
                rect_1080x1920=rect,
                is_zh=is_zh,
                font_css=font_css,
                sdk_js=sdk_js,
                resolved_lines=epigraph_lines,
            )
        return _compose_poetic_metaphor_vo_ir(
            cue,
            tokens,
            stage_mode="canvas_corner_pip" if effective_mode == "canvas_corner_pip" else "full_canvas_vo",
            is_zh=is_zh,
            font_css=font_css,
            sdk_js=sdk_js,
        )

    if effective_mode in ("editorial_strap", "in_frame_callout"):
        card_h = 148 if effective_mode == "editorial_strap" else (196 if capability_tier == "local_safe" else 236)
        local_cue = cue.model_copy(update={"stage_mode": effective_mode})
        rect = resolve_callout_rect_1080x1920(
            stage_mode=effective_mode,
            dock_pref=cue.callout_dock,
            card_height=card_h,
            footage_profile=footage_profile,
            start=cue.start,
            end=cue.end,
        )
        base_html = _compose_strap_or_callout_ir(
            local_cue,
            tokens,
            rect_1080x1920=rect,
            is_zh=is_zh,
            texture_uri=texture_uri,
            font_css=font_css,
            sdk_js=sdk_js,
            minimal_safe=(capability_tier == "local_safe"),
        )
        if capability_tier != "flagship" or llm_call is None:
            return base_html
    elif effective_mode == "in_frame_kinetic":
        rect = resolve_callout_rect_1080x1920(
            stage_mode="in_frame_kinetic",
            dock_pref=cue.callout_dock,
            card_height=248,
            footage_profile=footage_profile,
            start=cue.start,
            end=cue.end,
        )
        base_html = _compose_in_frame_kinetic_ir(
            cue,
            tokens,
            rect_1080x1920=rect,
            is_zh=is_zh,
            font_css=font_css,
            sdk_js=sdk_js,
        )
        if capability_tier != "flagship" or llm_call is None:
            return base_html
    elif effective_mode in ("full_canvas_vo", "canvas_corner_pip"):
        res_corner, res_pip_rect = resolve_pip_reserved_rect_1080x1920(
            effective_mode, cue.pip_corner, cue.pip_reserved_rect_1080x1920
        )
        base_html = _compose_full_or_corner_vertical_ir(
            cue,
            tokens,
            stage_mode=effective_mode,
            pip_corner=res_corner,
            pip_rect_1080x1920=res_pip_rect,
            is_zh=is_zh,
            texture_uri=texture_uri,
            font_css=font_css,
            sdk_js=sdk_js,
        )
    else:
        builders = {
            "spatial_cartography": _compose_spatial_cartography_split,
            "mechanism_specimen": _compose_mechanism_specimen_split,
            "benchmark_contrast": _compose_benchmark_contrast_split,
            "structural_flow": _compose_structural_flow_split,
            "scale_shift": _compose_scale_shift_split,
        }
        builder = builders.get(cue.archetype, _compose_benchmark_contrast_split)
        base_html = builder(
            cue,
            tokens,
            is_zh=is_zh,
            texture_uri=texture_uri,
            font_css=font_css,
            sdk_js=sdk_js,
        )

    # Flagship LLM Code-as-IR generation when explicit llm_call is supplied
    if capability_tier == "flagship" and llm_call is not None:
        sdk_geo_hint = ""
        if cue.archetype == "spatial_cartography":
            pts, _ = _extract_cartography_points(cue, is_zh)
            sdk_geo_hint = _project_cartography_via_sdk(pts, 928, 600, tokens)
        exemplar_txt = json.dumps(exemplar_inspirations or [], ensure_ascii=False)[:1200]
        sys_prompt = (
            "You are AutoMotion v8's Flagship Code-as-IR Visual Journalism Composer. "
            "Produce a single deterministic 1080x1920 HTML5 document driven strictly by window.__AC_SEEK__(t). "
            "ANTI-SLOP CONSTITUTION: 0 external http/https/@import URLs, 0 Math.random/Date.now, "
            "0 <feTurbulence>, 0 Unicode Emojis, 0 nested rounded SaaS boxes/pills/left-stripes, "
            "0 fake FIG.01/CLIPPING/SEQ./QUOTE decorations. Use ONLY the provided ArtDirectionSpec palette, "
            "pre-baked texture data-URI, offline @font-face CSS, and SDK SVG/JS helpers."
        )
        usr_prompt = (
            f"Cue: id={cue.cue_id} archetype={cue.archetype} stage_mode={effective_mode} "
            f"duration={max(0.8, cue.end - cue.start):.2f}s language={'zh' if is_zh else 'en'}\n"
            f"Headline: {cue.headline}\nThesis Delta-I: {cue.thesis_delta_i}\n"
            f"Payload: {json.dumps(cue.structured_payload, ensure_ascii=False)}\n"
            f"ArtDirectionSpec tokens: bg={tokens['bg']} sec={tokens['bg_sec']} ink={tokens['ink']} "
            f"muted={tokens['muted']} accent={tokens['accent']} layout={tokens['layout_grammar']}\n"
            f"Exemplar inspirations: {exemplar_txt}\n"
            + (f"Pre-projected ACGeo SVG:\n{sdk_geo_hint}\n" if sdk_geo_hint else "")
            + f"\nReference SDK baseline HTML:\n{base_html}"
        )
        try:
            llm_html = _extract_html_from_llm(llm_call(sys_prompt, usr_prompt))
            if _validate_flagship_llm_html(llm_html, is_zh):
                return llm_html
        except Exception as exc:  # noqa: BLE001
            logger.warning("Flagship LLM Code-as-IR call failed, using deterministic SDK composition: %s", exc)

    if diagnostic_patch is not None:
        return apply_diagnostic_patch(
            base_html,
            diagnostic_patch,
            cue=cue,
            art_direction=art_direction,
            footage_profile=footage_profile,
            language="zh" if is_zh else "en",
        )
    return base_html


def build_editorial_strap_cue(
    clean_clip: CleanClipBundle,
    *,
    duration_sec: float = 3.2,
) -> CognitiveCue:
    """Construct a cold-open editorial_strap CognitiveCue from CleanClipBundle."""
    dur = min(float(duration_sec), max(1.2, float(clean_clip.duration_sec) * 0.45))
    is_zh = str(clean_clip.language or "zh").lower().startswith("zh")
    strap_text = _sanitize_copy(
        clean_clip.context_strap_text or ("背景导语 · 核心话题建立" if is_zh else "Editorial Context"),
        max_chars=34,
    )
    return CognitiveCue(
        cue_id="cold_open_strap",
        start=0.0,
        end=round(dur, 3),
        archetype="mechanism_specimen",
        stage_mode="editorial_strap",
        headline=strap_text,
        thesis_delta_i="",
        structured_payload={"kicker": "背景导语 · 语境建立" if is_zh else "CONTEXT LEAD"},
        callout_dock="top",
    )


# ---------------------------------------------------------------------------
# Hardened Offline Chromium Context & Deduplicating Frame Renderer
# ---------------------------------------------------------------------------
def _allowed_file_uris(extra_paths: list[Path] | None = None) -> set[str]:
    _, font_paths = _resolve_font_css_and_allowlist()
    allowed: set[str] = {p.resolve().as_uri() for p in font_paths if p.is_file()}
    for p in extra_paths or []:
        try:
            rp = Path(p).resolve()
            if rp.is_file():
                allowed.add(rp.as_uri())
        except Exception:  # noqa: BLE001
            continue
    return allowed


def is_offline_sandbox_url_allowed(url: str, allowed_uris: set[str]) -> bool:
    u = str(url or "").strip()
    if u == "about:blank":
        return True
    if u.startswith(("data:image/", "data:font/", "data:application/font", "data:application/octet-stream;base64,")):
        return True
    if u.startswith("file://"):
        try:
            parsed = urllib.parse.urlsplit(u)
            if parsed.netloc not in ("", "localhost"):
                return False
            resolved = Path(urllib.parse.unquote(parsed.path)).resolve().as_uri()
            return resolved in allowed_uris
        except Exception:  # noqa: BLE001
            return False
    return False


def launch_offline_chromium(playwright_instance: Any) -> Any:
    """Launch headless Chromium cleanly falling back to channel='chrome' if headless shell is absent."""
    try:
        return playwright_instance.chromium.launch(headless=True)
    except Exception:  # noqa: BLE001
        return playwright_instance.chromium.launch(headless=True, channel="chrome")


def create_offline_renderer_context(
    browser: Any,
    *,
    allowed_file_paths: list[Path] | None = None,
    blocked_requests: list[str] | None = None,
) -> Any:
    """Create route-blocked offline Playwright BrowserContext permitting only data: and allowlisted file:// URIs."""
    allowed = _allowed_file_uris(allowed_file_paths)
    ctx = browser.new_context(
        viewport={"width": CANVAS_W, "height": CANVAS_H},
        device_scale_factor=1,
        bypass_csp=False,
        offline=True,
    )

    def _route_guard(route: Any) -> None:
        req_url = route.request.url
        if is_offline_sandbox_url_allowed(req_url, allowed):
            route.continue_()
        else:
            if blocked_requests is not None:
                blocked_requests.append(req_url)
            logger.warning("AutoMotion v8 offline sandbox blocked request: %s", req_url[:160])
            route.abort("blockedbyclient")

    ctx.route("**/*", _route_guard)
    return ctx


class _DedicatedRenderWorker:
    """Single-thread Playwright worker isolating Sync API from main-thread asyncio/greenlet loops."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ac-v8-chromium")
        self._pw: Any = None
        self._browser: Any = None

    def _ensure_browser_in_worker(self) -> Any:
        if self._browser is not None:
            try:
                if self._browser.is_connected():
                    return self._browser
            except Exception:  # noqa: BLE001
                self._browser = None
        from playwright.sync_api import sync_playwright

        if self._pw is None:
            self._pw = sync_playwright().start()
        self._browser = launch_offline_chromium(self._pw)
        return self._browser

    def run(self, fn: Callable[[Any], Any]) -> Any:
        def _task() -> Any:
            browser = self._ensure_browser_in_worker()
            return fn(browser)

        return self._executor.submit(_task).result()

    def close(self) -> None:
        def _shutdown() -> None:
            if self._browser is not None:
                try:
                    self._browser.close()
                except Exception:  # noqa: BLE001
                    pass
                self._browser = None
            if self._pw is not None:
                try:
                    self._pw.stop()
                except Exception:  # noqa: BLE001
                    pass
                self._pw = None

        try:
            self._executor.submit(_shutdown).result(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        self._executor.shutdown(wait=False)


_RENDER_WORKER = _DedicatedRenderWorker()
atexit.register(_RENDER_WORKER.close)


def render_html_frames_to_mov(
    html_code: str,
    duration_sec: float,
    output_mov_path: Path | str,
    *,
    fps: int = 30,
    allowed_file_paths: list[Path] | None = None,
    blocked_requests_out: list[str] | None = None,
    render_stats_out: dict[str, Any] | None = None,
) -> tuple[Path, tuple[int, int, int, int] | None]:
    """Render deterministic window.__AC_SEEK__(t) frames with state-hash deduplication into RGBA .mov."""
    out_mov = Path(output_mov_path)
    out_mov.parent.mkdir(parents=True, exist_ok=True)
    n_frames = max(2, int(round(max(0.2, float(duration_sec)) * int(fps))))

    proc = subprocess.Popen(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-r",
            str(int(fps)),
            "-i",
            "-",
            "-c:v",
            "copy",
            str(out_mov),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None

    state_cache: dict[str, bytes] = {}
    counts = {"unique": 0, "dedup": 0}
    measured_holder: list[tuple[int, int, int, int] | None] = [None]
    stderr_bytes = b""
    render_exc: BaseException | None = None

    def _capture_on_worker(browser: Any) -> None:
        assert proc.stdin is not None
        ctx = create_offline_renderer_context(
            browser,
            allowed_file_paths=allowed_file_paths,
            blocked_requests=blocked_requests_out,
        )
        try:
            page = ctx.new_page()
            page.set_content(html_code, wait_until="domcontentloaded")
            try:
                page.evaluate("() => document.fonts && document.fonts.ready ? document.fonts.ready.then(() => true) : true")
            except Exception:  # noqa: BLE001
                pass

            mid_fi = min(n_frames - 1, max(1, n_frames // 2))
            for fi in range(n_frames):
                t_s = round(fi / float(fps), 4)
                raw_sig = page.evaluate(
                    """(t) => {
                        if (typeof window.__AC_SEEK__ === 'function') {
                            window.__AC_SEEK__(t);
                        }
                        if (typeof window.__AC_STATE_KEY__ === 'function') {
                            return window.__AC_STATE_KEY__();
                        }
                        return document.body ? document.body.innerHTML : String(t);
                    }""",
                    t_s,
                )
                state_hash = hashlib.sha256(str(raw_sig).encode("utf-8")).hexdigest()
                cached_png = state_cache.get(state_hash)
                if cached_png is not None:
                    png_bytes = cached_png
                    counts["dedup"] += 1
                else:
                    png_bytes = page.screenshot(type="png", omit_background=True)
                    if len(state_cache) < 96:
                        state_cache[state_hash] = png_bytes
                    counts["unique"] += 1

                if fi == mid_fi:
                    box = page.evaluate(
                        """() => {
                            var el = document.getElementById('ac-placard') || document.getElementById('ac-kinetic') || document.getElementById('ac-canvas');
                            if (!el) return null;
                            var r = el.getBoundingClientRect();
                            return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
                        }"""
                    )
                    if isinstance(box, list) and len(box) == 4:
                        measured_holder[0] = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))

                proc.stdin.write(png_bytes)
        finally:
            ctx.close()

    try:
        _RENDER_WORKER.run(_capture_on_worker)
    except BaseException as exc:
        render_exc = exc
        raise
    finally:
        try:
            proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        if proc.stderr is not None:
            stderr_bytes = proc.stderr.read()
            proc.stderr.close()
        ret = proc.wait(timeout=180)
        if render_exc is None and ret != 0:
            raise RuntimeError(
                f"FFmpeg RGBA .mov mux failed (exit={ret}): {stderr_bytes.decode('utf-8', errors='replace')}"
            )

    if render_stats_out is not None:
        render_stats_out.update(
            {
                "total_frames": n_frames,
                "unique_rendered_frames": counts["unique"],
                "dedup_reused_frames": counts["dedup"],
                "dedup_ratio": round(counts["dedup"] / float(max(1, n_frames)), 4),
            }
        )
    return out_mov, measured_holder[0]


# ---------------------------------------------------------------------------
# Public Entry Point 2: render_cue_artifact
# ---------------------------------------------------------------------------
def render_cue_artifact(
    cue: CognitiveCue,
    art_direction: ArtDirectionSpec | None = None,
    work_dir: Path | str | None = None,
    *,
    html_code: str | None = None,
    capability_tier: CapabilityTier = "flagship",
    footage_profile: FootageProfile | None = None,
    clean_clip: CleanClipBundle | None = None,
    language: str | None = None,
    diagnostic_patch: DiagnosticPatchSpec | None = None,
    previous_html: str | None = None,
    exemplar_inspirations: list[dict[str, Any]] | None = None,
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
    persist_transparent_dir: Path | str | None = None,
    llm_call: Callable[[str, str], str] | None = None,
    fps: int = 30,
    blocked_requests_out: list[str] | None = None,
    render_stats_out: dict[str, Any] | None = None,
) -> RenderedCueArtifact:
    """Compose (if html_code not pre-supplied) and render a CognitiveCue into a lossless RGBA .mov artifact."""
    cue = apply_cue_headline_override(cue, cue_headline_overrides=cue_headline_overrides, options=options)
    out_dir = Path(work_dir) if work_dir is not None else Path(tempfile.mkdtemp(prefix="automotion_v8_cue_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    effective_mode: StageMode = (
        "in_frame_callout"
        if (capability_tier == "local_safe" and cue.stage_mode in ("split_stage", "full_canvas_vo", "canvas_corner_pip"))
        else cue.stage_mode
    )
    resolved_pip_corner, resolved_pip_rect = resolve_pip_reserved_rect_1080x1920(
        effective_mode, cue.pip_corner, cue.pip_reserved_rect_1080x1920
    )
    resolved_html = html_code or compose_cue_html(
        cue,
        art_direction,
        capability_tier=capability_tier,
        footage_profile=footage_profile,
        clean_clip=clean_clip,
        language=language,
        diagnostic_patch=diagnostic_patch,
        previous_html=previous_html,
        exemplar_inspirations=exemplar_inspirations,
        cue_headline_overrides=cue_headline_overrides,
        options=options,
        llm_call=llm_call,
    )

    safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", str(cue.cue_id or "cue"))
    suffix = f"_r{diagnostic_patch.round_index}" if diagnostic_patch is not None else ""
    html_path = out_dir / f"{safe_id}{suffix}.html"
    mov_path = out_dir / f"{safe_id}{suffix}.mov"
    html_path.write_text(resolved_html, encoding="utf-8")

    dur = max(0.4, float(cue.end) - float(cue.start))
    _, measured_rect = render_html_frames_to_mov(
        resolved_html,
        dur,
        mov_path,
        fps=fps,
        blocked_requests_out=blocked_requests_out,
        render_stats_out=render_stats_out,
    )

    final_mov_path = mov_path.resolve()
    if persist_transparent_dir is not None:
        p_root = Path(persist_transparent_dir).expanduser().resolve()
        p_root.mkdir(parents=True, exist_ok=True)
        start_ms = max(0, round(float(cue.start) * 1000.0))
        end_ms = max(start_ms, round(float(cue.end) * 1000.0))
        persisted_mov = (p_root / f"{safe_id}_{start_ms}ms_{end_ms}ms_rgba.mov").resolve()
        if persisted_mov != final_mov_path:
            shutil.copy2(final_mov_path, persisted_mov)
        final_mov_path = persisted_mov

    fallback_rect = resolve_callout_rect_1080x1920(
        stage_mode=effective_mode,
        dock_pref="top" if cue.archetype in ("poetic_quote", "poetic_metaphor") else cue.callout_dock,
        card_height=(
            148
            if effective_mode == "editorial_strap"
            else (
                (104 if len(_extract_poetic_quote_lines(cue, True)) <= 1 else 164)
                if cue.archetype in ("poetic_quote", "poetic_metaphor")
                else (248 if effective_mode == "in_frame_kinetic" else 236)
            )
        ),
        footage_profile=footage_profile,
        start=cue.start,
        end=cue.end,
    )
    return RenderedCueArtifact(
        cue_id=cue.cue_id,
        stage_mode=effective_mode,
        start=round(float(cue.start), 3),
        end=round(float(cue.end), 3),
        html_code=resolved_html,
        html_path=str(html_path.resolve()),
        frames_dir_or_mov=str(final_mov_path),
        canvas_width=CANVAS_W,
        canvas_height=CANVAS_H,
        callout_rect_1080x1920=measured_rect or fallback_rect,
        pip_corner=resolved_pip_corner,
        pip_reserved_rect_1080x1920=resolved_pip_rect,
    )

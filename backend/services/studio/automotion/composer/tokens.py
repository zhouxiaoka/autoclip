"""Color science, WCAG contrast, ArtDirection tokens, localization, and offline asset loaders."""
from __future__ import annotations

import base64
import html
import inspect
import io
import logging
import re
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CognitiveCue,
    FootageProfile,
)

logger = logging.getLogger(__name__)

CANVAS_W = 1080
CANVAS_H = 1920
SPLIT_RECT_1080X1920 = (36, 84, 1008, 970)
CAPTION_SAFE_CEILING_Y = 1352
VO_CAPTION_SAFE_CEILING_Y = 1364
DEFAULT_PIP_BOTTOM_RIGHT_RECT = (768, 1036, 256, 312)
DEFAULT_PIP_BOTTOM_LEFT_RECT = (56, 1036, 256, 312)

REPO_ROOT = Path(__file__).resolve().parents[5]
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

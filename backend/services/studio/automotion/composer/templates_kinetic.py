"""In-frame kinetic and literary poetic-cinema Code-as-IR template builders."""
from __future__ import annotations

import html
import json
import math
import re
from typing import Any

from backend.services.studio.automotion.composer.geometry import (
    _normalized_beat_times,
    _score_rect_vs_face_boxes,
    _window_face_boxes_1080x1920_xyxy,
    resolve_callout_rect_1080x1920,
)
from backend.services.studio.automotion.composer.html_shell import _build_html_document
from backend.services.studio.automotion.composer.tokens import (
    CANVAS_H,
    CANVAS_W,
    CAPTION_SAFE_CEILING_Y,
    _CJK_RE,
    _ensure_language_headline,
    _esc,
    _extract_poetic_metaphor_quote,
    _extract_poetic_quote_lines,
    _parse_hex_rgb,
    _resolve_localized_thesis,
    _resolve_texture_data_uri,
    _sanitize_copy,
    ensure_wcag_contrast,
)
from backend.services.studio.automotion.contracts import (
    CleanClipBundle,
    CognitiveCue,
    FootageProfile,
    StageMode,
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

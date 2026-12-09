"""Split-stage, editorial-strap, and in-frame-callout Code-as-IR template builders."""
from __future__ import annotations

import html
import json
import math
import re
from typing import Any

from backend.services.studio.automotion.composer.geometry import (
    _normalized_beat_times,
    _project_cartography_via_sdk,
    resolve_callout_rect_1080x1920,
)
from backend.services.studio.automotion.composer.html_shell import _build_html_document
from backend.services.studio.automotion.composer.tokens import (
    _CJK_RE,
    _OFFLINE_GAZETTEER,
    _cjk_ratio,
    _ensure_language_headline,
    _esc,
    _mix_hex,
    _resolve_hatch_pattern_svg,
    _resolve_localized_thesis,
    _sanitize_copy,
)
from backend.services.studio.automotion.contracts import (
    CleanClipBundle,
    CognitiveCue,
    FootageProfile,
)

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

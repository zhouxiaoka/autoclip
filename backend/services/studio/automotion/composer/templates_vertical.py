"""Full-canvas voiceover and corner-PiP vertical-stage Code-as-IR template builders."""
from __future__ import annotations

import html
import json
import math
import re
from typing import Any

from backend.services.studio.automotion.composer.geometry import (
    _normalized_beat_times,
    _project_cartography_via_sdk,
    resolve_pip_reserved_rect_1080x1920,
)
from backend.services.studio.automotion.composer.html_shell import _build_html_document
from backend.services.studio.automotion.composer.templates_split import (
    _extract_cartography_points,
)
from backend.services.studio.automotion.composer.tokens import (
    CANVAS_H,
    CANVAS_W,
    DEFAULT_PIP_BOTTOM_RIGHT_RECT,
    VO_CAPTION_SAFE_CEILING_Y,
    _CJK_RE,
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
    PipCorner,
    StageMode,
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

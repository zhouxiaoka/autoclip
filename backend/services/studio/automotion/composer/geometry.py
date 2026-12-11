"""Cartography projection, face-safe callout/PiP geometry, and beat timing helpers."""
from __future__ import annotations

import html
import inspect
import logging
import math
import re
from typing import Any

import numpy as np

from backend.services.studio.automotion.composer.tokens import (
    CANVAS_H,
    CANVAS_W,
    CAPTION_SAFE_CEILING_Y,
    DEFAULT_PIP_BOTTOM_LEFT_RECT,
    DEFAULT_PIP_BOTTOM_RIGHT_RECT,
    SPLIT_RECT_1080X1920,
    VO_CAPTION_SAFE_CEILING_Y,
    _esc,
    _sanitize_copy,
)
from backend.services.studio.automotion.contracts import (
    CleanClipBundle,
    CognitiveCue,
    FootageProfile,
    PipCorner,
    StageMode,
)

logger = logging.getLogger(__name__)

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

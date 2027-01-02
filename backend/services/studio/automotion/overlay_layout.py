"""Deterministic Mode 2 (in-frame transparent overlay) layout solver & V3 style token extractor.

Pure geometry + local template metadata parsing. Never calls an LLM or network.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from . import ink_render

_HEX6_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_HEX8_RE = re.compile(r"^#([0-9a-fA-F]{6})[0-9a-fA-F]{2}$")
_HEX3_RE = re.compile(r"^#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])$")
_FFMPEG_HEX_RE = re.compile(r"^0x([0-9a-fA-F]{6})(?:@[0-9.]+)?$", re.IGNORECASE)
_CSS_VAR_RE = re.compile(r"--([a-zA-Z0-9_-]+)\s*:\s*([^;}{\r\n]+)")
_CSS_COLOR_RE = re.compile(r"(?<![a-zA-Z0-9-])color\s*:\s*(#[0-9a-fA-F]{3,8})\b", re.IGNORECASE)
_CSS_BG_RE = re.compile(r"background(?:-color)?\s*:\s*(#[0-9a-fA-F]{3,8})\b", re.IGNORECASE)
_CSS_FONT_RE = re.compile(r"font-family\s*:\s*([^;}{\r\n]+)", re.IGNORECASE)
_OPENING_HOOK_RE = re.compile(r"\bt\s*<\s*([0-9]+(?:\.[0-9]+)?)")


@dataclass(frozen=True)
class NormRect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    def intersects(self, other: NormRect, *, margin: float = 0.0) -> bool:
        return not (
            self.right + margin <= other.x
            or other.right + margin <= self.x
            or self.bottom + margin <= other.y
            or other.bottom + margin <= self.y
        )


@dataclass(frozen=True)
class OverlayBox:
    x: float
    y: float
    w: float
    h: float
    placement: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "w": round(self.w, 4),
            "h": round(self.h, 4),
            "placement": self.placement,
        }

    def to_rect(self) -> NormRect:
        return NormRect(self.x, self.y, self.w, self.h)


def _coerce_rect(item: Any) -> NormRect | None:
    if item is None:
        return None
    if isinstance(item, NormRect):
        return item if item.w > 0 and item.h > 0 else None
    if isinstance(item, dict):
        if isinstance(item.get("bounds"), dict):
            return _coerce_rect(item["bounds"])
        try:
            if "left" in item or "right" in item or "top" in item or "bottom" in item:
                left = float(item.get("left", item.get("x", 0.0)))
                top = float(item.get("top", item.get("y", 0.0)))
                right = float(item.get("right", left + float(item.get("w", 0.0))))
                bottom = float(item.get("bottom", top + float(item.get("h", 0.0))))
                x, y, w, h = left, top, right - left, bottom - top
            else:
                x = float(item.get("x", 0.0))
                y = float(item.get("y", 0.0))
                w = float(item.get("w", 0.0))
                h = float(item.get("h", 0.0))
        except (TypeError, ValueError):
            return None
        if w <= 0 or h <= 0:
            return None
        x0 = max(0.0, min(1.0, x))
        y0 = max(0.0, min(1.0, y))
        return NormRect(x0, y0, min(1.0 - x0, w), min(1.0 - y0, h))
    # Pydantic Rect or object with x, y, w, h attributes
    try:
        x = float(getattr(item, "x"))
        y = float(getattr(item, "y"))
        w = float(getattr(item, "w"))
        h = float(getattr(item, "h"))
    except (AttributeError, TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    x0 = max(0.0, min(1.0, x))
    y0 = max(0.0, min(1.0, y))
    return NormRect(x0, y0, min(1.0 - x0, w), min(1.0 - y0, h))


def project_source_rect_to_canvas(
    rect: NormRect,
    *,
    layout: str,
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    crop_x: float = 0.5,
    zoom: float = 1.0,
    zoom_center_x: float = 0.5,
) -> NormRect | None:
    """Project a normalized `[0,1]x[0,1]` source-frame rect into the final rendered canvas.

    Matches the exact FFmpeg geometry used by Studio HTML renders (`packaging_render.picture_only`):
    - ``blur`` / ``fit`` / ``window``: optional horizontal duo-wide zoom crop followed by
      `force_original_aspect_ratio=decrease` centered on canvas.
    - ``crop``: `force_original_aspect_ratio=increase` cropped at `x=(iw-ow)*crop_x`.
    - Matching aspect ratios (e.g. 16:9 -> 16:9 landscape): 1:1 identity.
    """
    if src_w <= 0 or src_h <= 0 or out_w <= 0 or out_h <= 0:
        return rect
    src_ar = float(src_w) / float(src_h)
    out_ar = float(out_w) / float(out_h)
    if abs(src_ar - out_ar) <= 0.02:
        return rect

    norm_layout = str(layout or "crop").strip().lower()
    if norm_layout in ("blur", "fit", "window"):
        if src_ar > out_ar:
            safe_zoom = float(zoom or 1.0)
            if safe_zoom > 1.001:
                crop_w_px = min(float(src_w), max(float(src_w) / safe_zoom, float(src_h) * float(out_w) / float(out_h)))
                crop_frac = max(1e-4, crop_w_px / float(src_w))
                cx = max(0.0, min(1.0, float(zoom_center_x if zoom_center_x is not None else 0.5)))
                win_x0 = max(0.0, min(1.0 - crop_frac, cx - crop_frac * 0.5))
                win_x1 = win_x0 + crop_frac
                ix0 = max(rect.x, win_x0)
                ix1 = min(rect.right, win_x1)
                if ix1 <= ix0 + 1e-5:
                    return None
                x0 = max(0.0, min(1.0, (ix0 - win_x0) / crop_frac))
                x1 = max(x0, min(1.0, (ix1 - win_x0) / crop_frac))
                eff_src_ar = crop_w_px / float(src_h)
                h_band = min(1.0, out_ar / max(1e-6, eff_src_ar))
            else:
                x0 = max(0.0, min(1.0, rect.x))
                x1 = max(x0, min(1.0, rect.right))
                h_band = out_ar / src_ar
            y_off = (1.0 - h_band) * 0.5
            y0 = max(0.0, min(1.0, y_off + rect.y * h_band))
            y1 = max(y0, min(1.0, y_off + rect.bottom * h_band))
        else:
            if norm_layout == "blur" and float(zoom or 1.0) <= 1.001:
                # `publish_export._layout_filters("blur")` without zoom uses `scale={w}:-2`
                # centered vertically, which fills width and crops top/bottom on taller sources.
                frac = src_ar / out_ar
                win_y0 = (1.0 - frac) * 0.5
                win_y1 = win_y0 + frac
                iy0 = max(rect.y, win_y0)
                iy1 = min(rect.bottom, win_y1)
                if iy1 <= iy0 + 1e-5:
                    return None
                x0 = max(0.0, min(1.0, rect.x))
                x1 = max(x0, min(1.0, rect.right))
                y0 = max(0.0, min(1.0, (iy0 - win_y0) / frac))
                y1 = max(y0, min(1.0, (iy1 - win_y0) / frac))
            else:
                w_band = src_ar / out_ar
                x_off = (1.0 - w_band) * 0.5
                x0 = max(0.0, min(1.0, x_off + rect.x * w_band))
                x1 = max(x0, min(1.0, x_off + rect.right * w_band))
                y0 = max(0.0, min(1.0, rect.y))
                y1 = max(y0, min(1.0, rect.bottom))
        return NormRect(x0, y0, x1 - x0, y1 - y0) if (x1 - x0) > 1e-4 and (y1 - y0) > 1e-4 else None

    # Cover-scale crop (`crop` / default)
    if src_ar > out_ar:
        frac = out_ar / src_ar
        cx = max(0.0, min(1.0, float(crop_x)))
        win_x0 = (1.0 - frac) * cx
        win_x1 = win_x0 + frac
        ix0 = max(rect.x, win_x0)
        ix1 = min(rect.right, win_x1)
        if ix1 <= ix0 + 1e-5:
            return None
        x0 = max(0.0, min(1.0, (ix0 - win_x0) / frac))
        x1 = max(x0, min(1.0, (ix1 - win_x0) / frac))
        y0 = max(0.0, min(1.0, rect.y))
        y1 = max(y0, min(1.0, rect.bottom))
        return NormRect(x0, y0, x1 - x0, y1 - y0) if (x1 - x0) > 1e-4 and (y1 - y0) > 1e-4 else None

    frac = src_ar / out_ar
    win_y0 = (1.0 - frac) * 0.5
    win_y1 = win_y0 + frac
    iy0 = max(rect.y, win_y0)
    iy1 = min(rect.bottom, win_y1)
    if iy1 <= iy0 + 1e-5:
        return None
    x0 = max(0.0, min(1.0, rect.x))
    x1 = max(x0, min(1.0, rect.right))
    y0 = max(0.0, min(1.0, (iy0 - win_y0) / frac))
    y1 = max(y0, min(1.0, (iy1 - win_y0) / frac))
    return NormRect(x0, y0, x1 - x0, y1 - y0) if (x1 - x0) > 1e-4 and (y1 - y0) > 1e-4 else None


def _resolve_shot_crop_and_mode(
    scene: dict[str, Any],
    shot_mid_sec: float,
    *,
    layout: str,
    default_crop_x: float,
) -> tuple[str, float]:
    norm_layout = str(layout or "crop").strip().lower()
    if norm_layout in ("blur", "fit", "window"):
        return norm_layout, default_crop_x
    sc_crop_x = scene.get("crop_x")
    base_cx = float(sc_crop_x) if sc_crop_x is not None else float(default_crop_x)
    track = scene.get("crop_track") or ()
    if not isinstance(track, (list, tuple)) or not track:
        return norm_layout, base_cx
    chosen_mode = norm_layout
    chosen_cx = base_cx
    for pt in track:
        if not isinstance(pt, dict):
            continue
        try:
            pt_start = float(pt.get("start", 0.0))
        except (TypeError, ValueError):
            continue
        if pt_start <= shot_mid_sec + 1e-4:
            if pt.get("mode") == "fit":
                chosen_mode = "fit"
            else:
                chosen_mode = norm_layout
            if pt.get("crop_x") is not None:
                try:
                    chosen_cx = float(pt["crop_x"])
                except (TypeError, ValueError):
                    pass
    return chosen_mode, chosen_cx


def _resolve_shot_crop_modes_in_span(
    scene: dict[str, Any],
    span_lo: float,
    span_hi: float,
    *,
    layout: str,
    default_crop_x: float,
) -> list[tuple[str, float]]:
    """Return all distinct `(eff_layout, crop_x)` states active during scene-relative `[span_lo, span_hi]`."""
    norm_layout = str(layout or "crop").strip().lower()
    if norm_layout in ("blur", "fit", "window"):
        return [(norm_layout, default_crop_x)]
    track = scene.get("crop_track") or ()
    if not isinstance(track, (list, tuple)) or not track:
        return [_resolve_shot_crop_and_mode(scene, (span_lo + span_hi) * 0.5, layout=layout, default_crop_x=default_crop_x)]
    sample_times = [span_lo]
    for pt in track:
        if not isinstance(pt, dict):
            continue
        try:
            pt_start = float(pt.get("start", 0.0))
        except (TypeError, ValueError):
            continue
        if span_lo < pt_start < span_hi - 1e-4:
            sample_times.append(pt_start + 1e-4)
    seen: list[tuple[str, float]] = []
    for t in sample_times:
        state = _resolve_shot_crop_and_mode(scene, t, layout=layout, default_crop_x=default_crop_x)
        if state not in seen:
            seen.append(state)
    return seen


def extract_framing_geometry(
    enriched_scenes: Sequence[Any],
    *,
    layout: str | None = None,
    src_size: tuple[int, int] | None = None,
    out_size: tuple[int, int] | None = None,
    default_crop_x: float = 0.5,
    window_sec: tuple[float, float] | None = None,
    preserve_full_frame: bool = False,
) -> tuple[list[NormRect], list[NormRect]]:
    """Extract normalized subject/face boxes and protected regions from `ShotFramingState.to_dict()`.

    When `src_size` and `out_size` are provided, projects source-frame boxes into the final
    rendered canvas `[0,1]x[0,1]` according to `layout` (`crop` with `crop_x`/`crop_track`,
    `blur`/`fit`/`window` letterbox including portrait duo-wide zoom, or 1:1 `landscape`).
    When `window_sec` is provided, restricts to shots overlapping that clip-timeline
    `[start_sec, end_sec]` window (falling back to all shots if none overlap).
    """
    do_project = (
        src_size is not None
        and out_size is not None
        and int(src_size[0]) > 0
        and int(src_size[1]) > 0
        and int(out_size[0]) > 0
        and int(out_size[1]) > 0
    )

    base_norm_layout = str(layout or "crop").strip().lower()

    def _scene_zoom(sc: dict[str, Any], eff_layout: str) -> tuple[float, float]:
        # Duo-wide zoom only applies on non-crop base layouts (`packaging_render.picture_only`);
        # `crop_track` `mode="fit"` spans inside a `crop` base layout stay unzoomed.
        if (
            not do_project
            or preserve_full_frame
            or base_norm_layout == "crop"
            or eff_layout not in ("blur", "fit", "window")
            or int(out_size[1]) <= int(out_size[0])
            or sc.get("has_demo_slide")
        ):
            return 1.0, 0.5
        try:
            from backend.services.studio.framing_parts.shot_solver import compute_safe_duo_wide_zoom

            z_layout = "fit" if eff_layout == "window" else eff_layout
            info = compute_safe_duo_wide_zoom(
                sc,
                layout=z_layout,
                w=int(out_size[0]),
                h=int(out_size[1]),
                src_w=int(src_size[0]),
                src_h=int(src_size[1]),
            )
            return float(info.get("zoom", 1.0)), float(info.get("center_x", 0.5))
        except Exception:  # noqa: BLE001
            return 1.0, 0.5

    def _collect(filter_window: tuple[float, float] | None) -> tuple[list[NormRect], list[NormRect], bool]:
        face_boxes: list[NormRect] = []
        protected: list[NormRect] = []
        matched_any = False
        clip_offset = 0.0
        for sc in enriched_scenes or ():
            if not isinstance(sc, dict):
                continue
            try:
                sc_dur = max(0.0, float(sc.get("end", 0.0)) - float(sc.get("start", 0.0)))
            except (TypeError, ValueError):
                sc_dur = 0.0
            zoom_cache: dict[str, tuple[float, float]] = {}
            for st_row in sc.get("shot_states") or ():
                if not isinstance(st_row, dict):
                    continue
                try:
                    raw_lo = st_row.get("shot_start") if st_row.get("shot_start") is not None else st_row.get("start", 0.0)
                    raw_hi = st_row.get("shot_end") if st_row.get("shot_end") is not None else st_row.get("end", sc_dur)
                    st_lo = float(raw_lo)
                    st_hi = float(raw_hi)
                except (TypeError, ValueError):
                    st_lo, st_hi = 0.0, sc_dur
                if filter_window is not None:
                    clip_lo = clip_offset + st_lo
                    clip_hi = clip_offset + st_hi
                    if clip_hi <= filter_window[0] + 1e-4 or clip_lo >= filter_window[1] - 1e-4:
                        continue
                    ov_lo = max(st_lo, filter_window[0] - clip_offset)
                    ov_hi = min(st_hi, filter_window[1] - clip_offset)
                else:
                    ov_lo, ov_hi = st_lo, st_hi
                matched_any = True
                active_states = _resolve_shot_crop_modes_in_span(
                    sc,
                    ov_lo,
                    ov_hi,
                    layout=str(layout or "crop"),
                    default_crop_x=default_crop_x,
                )
                for eff_layout, eff_cx in active_states:
                    if eff_layout not in zoom_cache:
                        zoom_cache[eff_layout] = _scene_zoom(sc, eff_layout)
                    eff_zoom, eff_zcx = zoom_cache[eff_layout]

                    def _proj(
                        r: NormRect | None,
                        _el: str = eff_layout,
                        _cx: float = eff_cx,
                        _ez: float = eff_zoom,
                        _ezcx: float = eff_zcx,
                    ) -> NormRect | None:
                        if r is None:
                            return None
                        if not do_project:
                            return r
                        return project_source_rect_to_canvas(
                            r,
                            layout=_el,
                            src_w=int(src_size[0]),
                            src_h=int(src_size[1]),
                            out_w=int(out_size[0]),
                            out_h=int(out_size[1]),
                            crop_x=_cx,
                            zoom=_ez,
                            zoom_center_x=_ezcx,
                        )

                    su = _proj(_coerce_rect(st_row.get("subject_union")))
                    if su is not None and su not in face_boxes:
                        face_boxes.append(su)
                    for fb in st_row.get("face_boxes") or ():
                        rect = _proj(_coerce_rect(fb))
                        if rect is not None and rect not in face_boxes:
                            face_boxes.append(rect)
                    for reg in st_row.get("protected_regions") or ():
                        rect = _proj(_coerce_rect(reg))
                        if rect is not None and rect not in protected:
                            protected.append(rect)
            clip_offset += sc_dur
        return face_boxes, protected, matched_any

    if window_sec is not None:
        faces, prot, matched = _collect(window_sec)
        if matched:
            return faces, prot
    faces, prot, _ = _collect(None)
    return faces, prot


def _opening_hook_end_seconds(raw_yaml: dict[str, Any], folder: Any) -> float | None:
    """Return the intro-only hook end time in seconds if the template hides its hook mid-clip.

    Built-in templates like `editorial` keep their hook persistent throughout the clip (`None`).
    V3 templates (`caption_layout.sdk_version >= 3`) render an opening-only title (typically
    `t < 2.75` in `template.js`), which exits before mid-clip AutoMotion windows.
    """
    cap_layout = raw_yaml.get("caption_layout")
    is_v3 = isinstance(cap_layout, dict) and int(cap_layout.get("sdk_version") or 0) >= 3
    if not is_v3:
        return None
    try:
        js_path = folder / "template.js"
        if js_path.is_file():
            js_text = js_path.read_text(encoding="utf-8", errors="ignore")
            m = _OPENING_HOOK_RE.search(js_text)
            if m:
                val = float(m.group(1))
                if 0.0 < val <= 15.0:
                    return val
    except Exception:  # noqa: BLE001
        pass
    return 2.75


def extract_template_slot_blockers(
    template_id: str | None,
    aspect: Literal["portrait", "landscape"],
    *,
    window_sec: tuple[float, float] | None = None,
) -> list[NormRect]:
    """Derive conservative normalized caption/hook slot blockers from an HTML template's `template.yaml`.

    Used for both built-in and V3 templates so Mode 2 overlay placement avoids persistent
    template titles/subtitles. When `window_sec` (`(start_s, end_s)`) is provided, opening-only
    V3 hook slots (e.g. `0-2.75s`) are only included if they overlap `window_sec`.
    """
    tid = str(template_id or "").strip()
    if not tid or tid in ("classic", "none"):
        return []
    try:
        from backend.services.studio.templates import registry as template_registry

        if not template_registry.is_html_template(tid):
            return []
        folder = template_registry.resolve_dir(tid)
        yaml_path = folder / "template.yaml"
        if not yaml_path.is_file():
            return []
        import yaml

        raw_yaml = yaml.safe_load(yaml_path.read_text(encoding="utf-8", errors="ignore")) or {}
        if not isinstance(raw_yaml, dict):
            return []
        overlay_px = (raw_yaml.get("canvas") or {}).get("overlay_px") or (
            [1920, 1080] if aspect == "landscape" else [1080, 1920]
        )
        cw = max(1.0, float(overlay_px[0]))
        ch = max(1.0, float(overlay_px[1]))
        slots = (raw_yaml.get("overlay") or {}).get("slots") or {}
        if not isinstance(slots, dict):
            return []
        blockers: list[NormRect] = []
        sub = slots.get("subtitle")
        if isinstance(sub, dict) and sub.get("top") is not None:
            top_n = max(0.0, min(0.95, float(sub["top"]) / ch))
            # Reserve full-width band covering subtitle lines (conservative 16-18% height).
            h_n = min(1.0 - top_n, 0.18 if aspect == "portrait" else 0.16)
            if h_n > 0.02:
                blockers.append(NormRect(0.04, top_n, 0.92, h_n))
        hook = slots.get("hook")
        if isinstance(hook, dict) and hook.get("top") is not None:
            opening_end = _opening_hook_end_seconds(raw_yaml, folder)
            hook_active = True
            if opening_end is not None and window_sec is not None:
                # Opening-only hook is active during [0, opening_end]; skip when cutaway starts after.
                hook_active = float(window_sec[0]) < opening_end - 1e-4
            if hook_active:
                top_n = max(0.0, min(0.95, float(hook["top"]) / ch))
                h_n = min(1.0 - top_n, 0.16 if aspect == "portrait" else 0.14)
                if h_n > 0.02:
                    blockers.append(NormRect(0.04, top_n, 0.92, h_n))
        if window_sec is None:
            for g in slots.get("gloss") or ():
                if isinstance(g, dict) and g.get("top") is not None:
                    top_n = max(0.0, min(0.95, float(g["top"]) / ch))
                    left_n = max(0.0, min(0.95, float(g.get("left", 0.0)) / cw))
                    w_n = max(0.10, min(1.0 - left_n, float(g.get("width", cw * 0.4)) / cw))
                    h_n = min(1.0 - top_n, 0.10)
                    if h_n > 0.02:
                        blockers.append(NormRect(left_n, top_n, w_n, h_n))
        return blockers
    except Exception:  # noqa: BLE001 - unreadable template metadata must not crash Mode 2
        return []


def solve_safe_overlay_box(
    *,
    aspect: Literal["portrait", "landscape"],
    face_boxes: Sequence[Any] = (),
    caption_safe_rect: Any = None,
    occupied_rects: Sequence[Any] = (),
    has_framing_state: bool = True,
    margin: float = 0.02,
) -> OverlayBox | None:
    """Solve a non-overlapping normalized box for Mode 2 transparent in-frame overlay.

    Guardrails:
    - Portrait (`9:16`):
      - With `ShotFramingState`: prefers top headroom band `y in [0.06, 0.34]`, then falls
        back to a chest/shoulder compact capsule `y in [0.56, 0.72]` strictly satisfying
        `top >= max(face.bottom) + 0.04` and `bottom <= caption_top - 0.03`.
      - Without `ShotFramingState`: only allows conservative top mini-card `y in [0.06, 0.24]`.
    - Landscape (`16:9`):
      - With `ShotFramingState`: prefers side opposite the speaker, then top-right / top-left
        compact corner cards (`w <= 0.36, h <= 0.26`).
      - Without `ShotFramingState`: only allows conservative top-right / top-left corner
        mini-cards (`w <= 0.36, h <= 0.26`).
    - Every candidate strictly avoids `face_boxes`, `caption_safe_rect`, and `occupied_rects`.
    - Returns `None` if no safe zone exists (caller falls back to Mode 1 cutaway).
    """
    faces = [r for r in (_coerce_rect(f) for f in face_boxes) if r is not None]
    caption = _coerce_rect(caption_safe_rect)
    occupied = [r for r in (_coerce_rect(o) for o in occupied_rects) if r is not None]
    blockers = [*faces, *occupied]
    if caption is not None:
        blockers.append(caption)

    caption_top = caption.y if caption is not None else (0.76 if aspect == "portrait" else 0.84)

    min_box_h = 0.10 if aspect == "portrait" else 0.12

    def _is_clear(box: OverlayBox, *, extra_face_margin: float = 0.0) -> bool:
        rect = box.to_rect()
        if rect.x < 0.03 or rect.y < 0.03 or rect.right > 0.97 or rect.bottom > 0.97:
            return False
        if rect.w < 0.24 or rect.h < min_box_h:
            return False
        for f in faces:
            if rect.intersects(f, margin=max(margin, extra_face_margin)):
                return False
        for o in occupied:
            if rect.intersects(o, margin=margin):
                return False
        if caption is not None and rect.intersects(caption, margin=margin):
            return False
        return True

    candidates: list[OverlayBox] = []
    if aspect == "portrait":
        if has_framing_state:
            # 1) Priority 1: Upper headroom band y in [0.06, 0.28] (best gesture avoidance:
            #    stays cleanly above the speaker's head & raised hands, >= 0.04 above face.top).
            top_y = 0.06
            max_bottom = min(0.28, caption_top - 0.03)
            if faces:
                min_face_top = min(f.y for f in faces)
                if min_face_top > top_y + 0.14:
                    max_bottom = min(max_bottom, min_face_top - 0.04)
                else:
                    max_bottom = 0.0
            top_h = max_bottom - top_y
            if top_h >= 0.12:
                candidates.append(OverlayBox(0.06, top_y, 0.88, min(0.22, top_h), "portrait_top"))

            # 1b) Compact upper strip (y=0.05, h=0.11) when headroom above speaker's head is tighter
            #     (e.g. cropped 9:16 talkers where face.top ≈ 0.19-0.21).
            compact_top_bottom = min(0.16, caption_top - 0.03)
            if faces:
                compact_top_bottom = min(compact_top_bottom, min(f.y for f in faces) - 0.03)
            if compact_top_bottom - 0.05 >= 0.10:
                candidates.append(
                    OverlayBox(0.06, 0.05, 0.88, min(0.11, compact_top_bottom - 0.05), "portrait_top_compact")
                )

            # 2) Priority 2: Compact, slimmer chest / shoulder capsule y in [0.58, 0.71]
            #    (strictly top >= face_box.bottom + 0.04 and bottom <= caption_safe_rect.top - 0.03,
            #    narrower width/height to minimize overlap with raised hand gestures).
            min_chest_top = 0.58
            if faces:
                min_chest_top = max(min_chest_top, max(f.bottom for f in faces) + 0.04)
            max_chest_bottom = min(0.71, caption_top - 0.03)
            chest_h = max_chest_bottom - min_chest_top
            if chest_h >= 0.12:
                candidates.append(
                    OverlayBox(0.10, min_chest_top, 0.80, min(0.13, chest_h), "portrait_chest_capsule")
                )

            # 3) Priority 3: Compact narrow strip (h=0.10-0.12) in a clean vertical gap around
            #    persistent lower-middle template titles (either between persistent title and
            #    bottom subtitles, or between speaker face and persistent title).
            mid_occ = [o for o in occupied if 0.45 <= o.y < caption_top - 0.05]
            if mid_occ:
                # 3a) Below persistent title, above bottom subtitle band
                below_title_top = max(o.bottom for o in mid_occ) + margin
                if faces:
                    below_title_top = max(below_title_top, max(f.bottom for f in faces) + 0.03)
                below_title_bottom = caption_top - margin
                if below_title_bottom - below_title_top >= 0.10:
                    candidates.append(
                        OverlayBox(
                            0.08,
                            below_title_top,
                            0.84,
                            min(0.12, below_title_bottom - below_title_top),
                            "portrait_gap_strip",
                        )
                    )
                # 3b) Above persistent title, below speaker face
                above_title_top = (max(f.bottom for f in faces) + 0.03) if faces else 0.46
                above_title_bottom = min(o.y for o in mid_occ) - margin
                if above_title_bottom - above_title_top >= 0.10:
                    candidates.append(
                        OverlayBox(
                            0.08,
                            above_title_top,
                            0.84,
                            min(0.12, above_title_bottom - above_title_top),
                            "portrait_mid_strip",
                        )
                    )
        else:
            # Conservative no-ShotFramingState fallback: top mini-card y in [0.06, 0.24]
            max_bottom = min(0.24, caption_top - 0.03)
            if max_bottom - 0.06 >= 0.14:
                candidates.append(
                    OverlayBox(0.08, 0.06, 0.84, min(0.18, max_bottom - 0.06), "portrait_top_conservative")
                )
    else:
        # 16:9 landscape
        if has_framing_state and faces:
            avg_cx = sum(f.cx for f in faces) / len(faces)
            side_h = min(0.56, max(0.24, caption_top - 0.13))
            if avg_cx <= 0.50:
                candidates.append(OverlayBox(0.56, 0.10, 0.39, side_h, "landscape_side_right"))
                candidates.append(OverlayBox(0.05, 0.10, 0.39, side_h, "landscape_side_left"))
            else:
                candidates.append(OverlayBox(0.05, 0.10, 0.39, side_h, "landscape_side_left"))
                candidates.append(OverlayBox(0.56, 0.10, 0.39, side_h, "landscape_side_right"))
        # Corner mini-cards (both primary fallback and conservative no-ShotFramingState fallback):
        # strictly w <= 0.36, h <= 0.26
        corner_h = min(0.26, max(0.16, caption_top - 0.10))
        candidates.append(OverlayBox(0.59, 0.07, 0.36, corner_h, "landscape_corner_top_right"))
        candidates.append(OverlayBox(0.05, 0.07, 0.36, corner_h, "landscape_corner_top_left"))
        # Compact top-center band for multi-speaker / roundtable 16:9 shots where left & right
        # corners overlap speakers' heads: x=0.32, y=0.05, w=0.36, h=0.14.
        candidates.append(OverlayBox(0.32, 0.05, 0.36, 0.14, "landscape_top_center_compact"))

    for cand in candidates:
        if _is_clear(cand):
            return cand
    return None


def _normalize_hex(raw: str | None) -> str | None:
    if not raw:
        return None
    text = str(raw).strip().strip("'\"")
    if _HEX6_RE.match(text):
        return text.upper()
    m8 = _HEX8_RE.match(text)
    if m8:
        return ("#" + m8.group(1)).upper()
    m3 = _HEX3_RE.match(text)
    if m3:
        return ("#" + "".join(ch * 2 for ch in m3.groups())).upper()
    mff = _FFMPEG_HEX_RE.match(text)
    if mff:
        return ("#" + mff.group(1)).upper()
    return None


def _is_neutral_white_or_black(hex_color: str) -> bool:
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    if r >= 0xE8 and g >= 0xE8 and b >= 0xE8:
        return True
    if r <= 0x18 and g <= 0x18 and b <= 0x18:
        return True
    return False


def _luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i : i + 2], 16) / 255.0 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722))) + 0.05


def _pick_high_contrast(bg: str, preferred: tuple[str, ...], min_ratio: float) -> str:
    """Return the first candidate achieving `>= min_ratio` contrast against `bg`, else the best contrast."""
    for cand in preferred:
        if _contrast(bg, cand) >= min_ratio:
            return cand
    return max(preferred, key=lambda c: _contrast(bg, c))


def _contrast(a: str, b: str) -> float:
    ratio = _luminance(a) / _luminance(b)
    return max(ratio, 1.0 / ratio)


def _map_installed_font(raw_css: str | None, fallback: str) -> str:
    text = str(raw_css or "").lower()
    if "anton" in text or "bebas" in text or "impact" in text or "oswald" in text:
        return "Anton"
    if "serif" in text and "sans-serif" not in text.split(",")[0]:
        return "Instrument Serif"
    if "inter" in text or "sans" in text:
        return "Inter Tight"
    return fallback


def extract_template_style_tokens(template_id: str | None, aspect: Literal["portrait", "landscape"]) -> dict[str, Any]:
    """Extract real palette & font tokens for built-in and V3 user-installed templates.

    Inspects the actual template folder (`template.yaml` + `style.css`) before falling back
    to `editorial` / `editorial_landscape`, so V3 templates inherit their own accent/ink/font.
    """
    tid = str(template_id or "").strip()
    fallback_id = "editorial_landscape" if aspect == "landscape" else "editorial"
    base_ink, base_paper, base_foil, base_display = ink_render.THEMES.get(
        tid,
        ink_render.THEMES[fallback_id],
    )
    if tid in ink_render.THEMES:
        return {
            "ink": base_ink,
            "paper": base_paper,
            "foil": base_foil,
            "display": base_display,
            "body": "Inter Tight",
            "source_template": tid,
        }

    ink = base_ink
    paper = base_paper
    foil = base_foil
    display = base_display
    body = "Inter Tight"
    source_template = fallback_id

    if tid and tid not in ("classic", "none"):
        try:
            from backend.services.studio.templates import registry as template_registry

            if template_registry.is_html_template(tid):
                folder = template_registry.resolve_dir(tid)
                source_template = tid
                # 1) Parse template.yaml scrim / progress_bar colors (lowest priority fallback)
                yaml_bar_col: str | None = None
                yaml_path = folder / "template.yaml"
                if yaml_path.is_file():
                    import yaml

                    raw_yaml = yaml.safe_load(yaml_path.read_text(encoding="utf-8", errors="ignore")) or {}
                    base_cfg = raw_yaml.get("base") if isinstance(raw_yaml, dict) else {}
                    if isinstance(base_cfg, dict):
                        scrim_col = _normalize_hex((base_cfg.get("scrim") or {}).get("color"))
                        if scrim_col:
                            ink = scrim_col
                        yaml_bar_col = _normalize_hex((base_cfg.get("progress_bar") or {}).get("color"))

                # 2) Parse style.css custom properties & primary colors/fonts (authoritative)
                css_foil_found = False
                css_ink_found = False
                css_path = folder / "style.css"
                if css_path.is_file():
                    css_text = css_path.read_text(encoding="utf-8", errors="ignore")
                    css_vars = {k.lower(): v.strip() for k, v in _CSS_VAR_RE.findall(css_text)}
                    for var_key, var_val in css_vars.items():
                        hx = _normalize_hex(var_val)
                        if not hx:
                            continue
                        if any(tok in var_key for tok in ("accent", "highlight", "brand", "foil", "primary")):
                            foil = hx
                            css_foil_found = True
                        elif any(tok in var_key for tok in ("bg", "surface", "panel", "card", "ink")):
                            ink = hx
                            css_ink_found = True
                        elif any(tok in var_key for tok in ("text", "fg", "paper", "foreground")):
                            paper = hx

                    # Fallback to direct CSS color / background rules if vars didn't override
                    if not css_foil_found:
                        if yaml_bar_col and not _is_neutral_white_or_black(yaml_bar_col):
                            foil = yaml_bar_col
                        else:
                            for col_raw in _CSS_COLOR_RE.findall(css_text):
                                hx = _normalize_hex(col_raw)
                                if hx and not _is_neutral_white_or_black(hx) and _contrast(ink, hx) >= 3.0:
                                    foil = hx
                                    break
                    if not css_ink_found and ink == base_ink:
                        for bg_raw in _CSS_BG_RE.findall(css_text):
                            hx = _normalize_hex(bg_raw)
                            if hx and _luminance(hx) < 0.35:
                                ink = hx
                                break
                    font_matches = _CSS_FONT_RE.findall(css_text)
                    if font_matches:
                        display = _map_installed_font(font_matches[0], base_display)
                elif yaml_bar_col and not _is_neutral_white_or_black(yaml_bar_col):
                    foil = yaml_bar_col
        except Exception:  # noqa: BLE001 - unreadable user template falls back safely
            pass

    # Guarantee readable high-contrast overlay card colors (even on midtone ink like #888888)
    if _contrast(ink, paper) < 4.5:
        paper = _pick_high_contrast(
            ink,
            ("#F7F4EC", "#141418", "#FFFFFF", "#000000") if _luminance(ink) < 0.3 else ("#141418", "#F7F4EC", "#000000", "#FFFFFF"),
            4.5,
        )
    if _contrast(ink, foil) < 3.0:
        foil = _pick_high_contrast(
            ink,
            ("#F2D98C", "#B45309", paper, "#FFFFFF", "#000000") if _luminance(ink) < 0.3 else ("#B45309", "#F2D98C", paper, "#000000", "#FFFFFF"),
            3.0,
        )

    return {
        "ink": ink,
        "paper": paper,
        "foil": foil,
        "display": display,
        "body": body,
        "source_template": source_template,
    }


def build_signed_design_tokens(
    plan_template_id: str,
    style_tokens: dict[str, Any],
    aspect: Literal["portrait", "landscape"],
) -> dict[str, Any]:
    """Build a signed v1.0 `design_tokens` payload for `prepare_ink_cutaways` from extracted V3 tokens.

    Ensures `prepare_receipt.tokens_digest` uniquely reflects the real V3 template's palette and
    typography instead of reusing built-in `editorial` / `editorial_landscape` defaults.
    """
    base = ink_render.default_design_tokens(plan_template_id)
    ink = _normalize_hex(style_tokens.get("ink")) or base["palette"]["bg_primary"]
    paper = _normalize_hex(style_tokens.get("paper")) or base["palette"]["text_primary"]
    foil = _normalize_hex(style_tokens.get("foil")) or base["palette"]["accent"]
    if _contrast(ink, paper) < 3.0:
        paper = _pick_high_contrast(
            ink,
            ("#F7F4EC", "#141418", "#FFFFFF", "#000000") if _luminance(ink) < 0.3 else ("#141418", "#F7F4EC", "#000000", "#FFFFFF"),
            3.0,
        )
    if _contrast(ink, foil) < 3.0:
        foil = _pick_high_contrast(
            ink,
            ("#F2D98C", "#B45309", paper, "#FFFFFF", "#000000") if _luminance(ink) < 0.3 else ("#B45309", "#F2D98C", paper, "#000000", "#FFFFFF"),
            3.0,
        )

    allowed_fonts = ("Instrument Serif", "Inter Tight", "Anton")
    display = style_tokens.get("display") if style_tokens.get("display") in allowed_fonts else base["typography"]["display_font"]
    body = style_tokens.get("body") if style_tokens.get("body") in allowed_fonts else base["typography"]["body_font"]

    data: dict[str, Any] = {
        "template_id": plan_template_id,
        "tokens_version": "1.0",
        "palette": {
            "bg_primary": ink,
            "text_primary": paper,
            "accent": foil,
        },
        "typography": {
            "display_font": display,
            "body_font": body,
            "cjk_fallback": "Noto Sans SC",
        },
        "safe_margins": dict(base["safe_margins"]),
    }
    source_tpl = str(style_tokens.get("source_template") or "").strip()
    if source_tpl and source_tpl != plan_template_id:
        # Include the V3 template identity in the signed payload so even two V3 templates with
        # identical fallback colors produce distinct `tokens_digest` values from built-in editorial.
        data["source_template"] = source_tpl
    data["tokens_digest"] = hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return data

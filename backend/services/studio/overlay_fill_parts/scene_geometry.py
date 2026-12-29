"""Layer 2 V3 Standardized `scene_geometry` Builder.

Translates Studio scene `shot_states`, `crop_track`, and `protected_regions` onto the
concatenated edit clock with normalized `[0.0, 1.0]` coordinates matching the locked
V3 JSON contract consumed by `[SLIM]`'s `ac-layout-solver.js`:

    {
      "canvas": [W, H],
      "timeline": [
        {
          "t0": 0.0,
          "t1": 5.2,
          "faces": [{"x": 0.32, "y": 0.14, "w": 0.28, "h": 0.24}],
          "protected_regions": [{"kind": "name_strap", "x": 0.05, "y": 0.78, "w": 0.42, "h": 0.09}],
          "letterbox_bars": {"top": 0.0, "bottom": 0.0, "left": 0.0, "right": 0.0}
        }
      ]
    }
"""
from __future__ import annotations

import math
from typing import Any


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return num if math.isfinite(num) else default

_V3_REGION_KIND_MAP = {
    'nameplate_lower_third': 'name_strap',
    'name_strap': 'name_strap',
    'lower_third': 'name_strap',
    'pip_speaker': 'pip_speaker',
    'pip': 'pip_speaker',
    'burned_caption': 'burned_caption',
    'subtitle': 'burned_caption',
    'title_burnin': 'title_burnin',
    'slide_or_demo': 'ui_focus',
    'ui_focus': 'ui_focus',
    'demo_slide': 'ui_focus',
    'screen_recording': 'ui_focus',
}


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def _norm_box(raw: Any) -> dict[str, float] | None:
    if not isinstance(raw, dict):
        return None
    try:
        if 'left' in raw and 'right' in raw:
            left = float(raw['left'])
            top = float(raw.get('top', 0.0))
            right = float(raw['right'])
            bottom = float(raw.get('bottom', top))
            if not all(math.isfinite(v) for v in (left, top, right, bottom)):
                return None
            x = _clamp01(left)
            y = _clamp01(top)
            w = _clamp01(right - x)
            h = _clamp01(bottom - y)
        else:
            rx = float(raw.get('x', 0.0))
            ry = float(raw.get('y', 0.0))
            rw = float(raw.get('w', 0.0))
            rh = float(raw.get('h', 0.0))
            if not all(math.isfinite(v) for v in (rx, ry, rw, rh)):
                return None
            x = _clamp01(rx)
            y = _clamp01(ry)
            w = _clamp01(rw)
            h = _clamp01(rh)
    except (TypeError, ValueError, OverflowError):
        return None
    if w <= 1e-4 or h <= 1e-4:
        return None
    return {'x': round(x, 4), 'y': round(y, 4), 'w': round(min(w, 1.0 - x), 4), 'h': round(min(h, 1.0 - y), 4)}


def _is_corner_pip_face(box: dict[str, float]) -> bool:
    """Detect small corner picture-in-picture speaker box (e.g. Loom/Cursor bottom-right circle)."""
    w, h = box['w'], box['h']
    cx = box['x'] + w * 0.5
    cy = box['y'] + h * 0.5
    return w <= 0.28 and h <= 0.30 and (cx >= 0.68 or cx <= 0.32) and (cy >= 0.62 or cy <= 0.30)


def _normalize_protected(raw_regions: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for reg in raw_regions or []:
        if not isinstance(reg, dict):
            continue
        box = _norm_box(reg)
        if box is None:
            continue
        raw_kind = str(reg.get('kind') or '').strip().lower()
        kind = _V3_REGION_KIND_MAP.get(raw_kind)
        if kind is None:
            if raw_kind == 'face':
                continue
            kind = 'ui_focus'
        out.append({'kind': kind, **box})
    return out


def _normalize_faces(state: Any, crop_band: list[float] | None = None) -> tuple[list[dict[str, float]], list[dict[str, Any]]]:
    """Extract normalized face boxes and detect corner `pip_speaker` protected regions."""
    faces: list[dict[str, float]] = []
    pip_regions: list[dict[str, Any]] = []

    raw_faces = _get(state, 'faces', None)
    if isinstance(raw_faces, list):
        for f in raw_faces:
            box = _norm_box(f)
            if box is not None:
                faces.append(box)
                if _is_corner_pip_face(box):
                    pip_regions.append({'kind': 'pip_speaker', **box})

    if not faces:
        union = _get(state, 'subject_union', None)
        box = _norm_box(union)
        if box is not None:
            faces.append(box)
            if _is_corner_pip_face(box):
                pip_regions.append({'kind': 'pip_speaker', **box})

    if not faces and crop_band and len(crop_band) == 2:
        try:
            top, bottom = _clamp01(float(crop_band[0])), _clamp01(float(crop_band[1]))
            if bottom > top + 0.02:
                faces.append({'x': 0.25, 'y': round(top, 4), 'w': 0.5, 'h': round(bottom - top, 4)})
        except (TypeError, ValueError):
            pass

    return faces, pip_regions


def build_scene_geometry(
    scenes: Any,
    *,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
    duration: float = 0.0,
) -> dict[str, Any]:
    """Build the standardized V3 `scene_geometry` dict on the concatenated edit clock."""
    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    is_portrait = canvas_h > canvas_w

    from backend.services.studio.audio import scene_duration as _scene_duration

    for scene in scenes or []:
        s_start = _safe_float(_get(scene, 'start', 0.0), 0.0)
        s_end = _safe_float(_get(scene, 'end', 0.0), 0.0)
        if s_end <= s_start + 1e-4:
            continue
        # Match renderer's frame-aligned duration (max(1, round((end-start)*30))/30) to prevent drift.
        length = float(_scene_duration(scene)) if hasattr(scene, 'start') else (max(1, round((s_end - s_start) * 30)) / 30.0)
        if length <= 1e-4:
            continue

        scene_regions = _normalize_protected(_get(scene, 'protected_regions', None))
        track = _get(scene, 'crop_track', None) or []
        shot_states = _get(scene, 'shot_states', None) or []

        # Default letterbox estimate when portrait renders a 16:9 video in `fit` mode.
        def _letterbox_for_mode(mode: str) -> dict[str, float]:
            if mode == 'fit' and is_portrait:
                return {'top': 0.34, 'bottom': 0.34, 'left': 0.0, 'right': 0.0}
            return {'top': 0.0, 'bottom': 0.0, 'left': 0.0, 'right': 0.0}

        if shot_states:
            for st in shot_states:
                st_lo = max(0.0, _safe_float(_get(st, 'shot_start', 0.0), 0.0))
                st_hi = min(length, _safe_float(_get(st, 'shot_end', length), length))
                if st_hi <= st_lo + 1e-4:
                    continue
                # Find matching crop_track point for face_band & fit mode
                band = None
                mode = 'crop'
                for pt in track:
                    pt_t = _safe_float(_get(pt, 'start', 0.0), 0.0)
                    if pt_t <= st_lo + 0.05:
                        band = _get(pt, 'face_band', None)
                        mode = str(_get(pt, 'mode', 'crop') or 'crop')
                faces, pip_regions = _normalize_faces(st, crop_band=band)
                regions = list(scene_regions) + _normalize_protected(_get(st, 'protected_regions', None)) + pip_regions
                timeline.append({
                    't0': round(cursor + st_lo, 4),
                    't1': round(cursor + st_hi, 4),
                    'faces': faces,
                    'protected_regions': regions,
                    'letterbox_bars': _letterbox_for_mode(mode),
                })
        elif track:
            for i, pt in enumerate(track):
                pt_lo = max(0.0, _safe_float(_get(pt, 'start', 0.0), 0.0))
                pt_hi = (
                    min(length, _safe_float(_get(track[i + 1], 'start', length), length))
                    if i + 1 < len(track)
                    else length
                )
                if pt_hi <= pt_lo + 1e-4:
                    continue
                band = _get(pt, 'face_band', None)
                mode = str(_get(pt, 'mode', 'crop') or 'crop')
                faces, pip_regions = _normalize_faces({}, crop_band=band)
                timeline.append({
                    't0': round(cursor + pt_lo, 4),
                    't1': round(cursor + pt_hi, 4),
                    'faces': faces,
                    'protected_regions': list(scene_regions) + pip_regions,
                    'letterbox_bars': _letterbox_for_mode(mode),
                })
        else:
            timeline.append({
                't0': round(cursor, 4),
                't1': round(cursor + length, 4),
                'faces': [],
                'protected_regions': list(scene_regions),
                'letterbox_bars': {'top': 0.0, 'bottom': 0.0, 'left': 0.0, 'right': 0.0},
            })
        cursor += length

    if not timeline and duration > 0:
        timeline.append({
            't0': 0.0,
            't1': round(float(duration), 4),
            'faces': [],
            'protected_regions': [],
            'letterbox_bars': {'top': 0.0, 'bottom': 0.0, 'left': 0.0, 'right': 0.0},
        })

    return {
        'canvas': [int(canvas_w), int(canvas_h)],
        'timeline': timeline,
    }

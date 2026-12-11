"""Deterministic offline capability SDKs (ACGeo, ACTexture, ACType, ACBeat & ACChart) for AutoMotion v8."""
from __future__ import annotations

import math
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.services.studio.automotion.sdk.ac_geo import (
    GEO_ASSETS_DIR,
    NE_50M_LAKES_GZ,
    NE_50M_LAND_GZ,
    CartographyLayout,
    CoverViewport,
    GeoPoint,
    ProjectedPoint,
    SolvedLabelPlacement,
    build_cover_viewport,
    compute_cartography_layout,
    ensure_offline_geo_assets,
    load_lakes_geojson,
    load_land_geojson,
    project_cartography_svg,
    project_geojson_paths,
    solve_label_placements,
)
from backend.services.studio.automotion.sdk.ac_texture import (
    ALL_TEXTURE_KINDS,
    TEXTURE_TILE_SIZE,
    build_diagonal_hatch_pattern_svg,
    build_texture_overlay_css,
    generate_texture_data_uri,
    generate_texture_rgba_array,
    make_grain_data_uri,
)
from backend.services.studio.automotion.sdk.ac_type import (
    FONTS_DIR,
    MACOS_SUPPLEMENTAL_FONTS_DIR,
    MACOS_SYSTEM_FONTS_DIR,
    FontFaceBinding,
    allowed_font_directories,
    allowed_font_file_uris,
    build_font_face_css,
    discover_font_bindings,
    is_sandbox_uri_allowed,
    resolve_typography_stacks,
    resolved_font_files,
)

ROOT = Path(__file__).resolve().parents[5]
SDK_JS_DIR = ROOT / "backend" / "assets" / "automotion_sdk"
AC_BEAT_JS_PATH = SDK_JS_DIR / "ac_beat.js"
AC_CHART_JS_PATH = SDK_JS_DIR / "ac_chart.js"


@lru_cache(maxsize=2)
def load_ac_beat_js() -> str:
    """Return offline deterministic ACBeat JS source code."""
    return AC_BEAT_JS_PATH.read_text(encoding="utf-8")


@lru_cache(maxsize=2)
def load_ac_chart_js() -> str:
    """Return offline deterministic ACChart JS source code."""
    return AC_CHART_JS_PATH.read_text(encoding="utf-8")


def load_combined_sdk_js() -> str:
    """Return concatenated ACBeat + ACChart offline JS bundle for inline <script> injection."""
    return load_ac_beat_js() + "\n" + load_ac_chart_js()


def _nice_step(raw_span: float, target_ticks: int = 4) -> float:
    span = max(1e-6, abs(float(raw_span)))
    rough = span / max(2, int(target_ticks))
    exp = math.floor(math.log10(rough))
    base = 10.0 ** exp
    frac = rough / base
    if frac <= 1.0:
        nice_frac = 1.0
    elif frac <= 2.0:
        nice_frac = 2.0
    elif frac <= 2.5:
        nice_frac = 2.5
    elif frac <= 5.0:
        nice_frac = 5.0
    else:
        nice_frac = 10.0
    return nice_frac * base


def compute_axis_domain(
    values: Sequence[float | int],
    *,
    baseline_break_ratio: float = 1.18,
    force_zero: bool = False,
    tick_count: int = 4,
    unit: str = "",
) -> dict[str, Any]:
    """Python mirror of ACChart.computeAxisDomain for narrow-spread baseline-break charts."""
    nums = [float(v) for v in (values or ()) if isinstance(v, (int, float)) and math.isfinite(float(v))]
    if not nums:
        return {
            "min": 0.0,
            "max": 100.0,
            "dataMin": 0.0,
            "dataMax": 100.0,
            "ratio": 1.0,
            "brokenBaseline": False,
            "isBaselineBroken": False,
            "baselineValue": 0.0,
            "baselineLabel": f"0{unit}",
            "ticks": [0.0, 25.0, 50.0, 75.0, 100.0],
        }

    v_min = min(nums)
    v_max = max(nums)
    ratio = (v_max / v_min) if v_min > 0 else float("inf")
    should_break = (not force_zero) and v_min > 0 and ratio < float(baseline_break_ratio)

    if should_break:
        spread = max(v_max - v_min, abs(v_max) * 0.04, 1e-4)
        raw_min = max(v_min * 0.25, v_min - spread * 0.9)
        raw_max = v_max + spread * 0.45
        step = _nice_step(raw_max - raw_min, tick_count)
        d_min = round(math.floor(raw_min / step) * step, 10)
        if d_min <= 0:
            d_min = round(max(step * 0.5, v_min * 0.75), 10)
        if d_min >= v_min:
            d_min = round(max(v_min * 0.5, v_min - step), 10)
        d_max = round(math.ceil(raw_max / step) * step, 10)
        if d_max <= v_max:
            d_max = round(d_max + step, 10)
    elif v_min >= 0:
        d_min = 0.0
        padded_max = v_max * 1.12 if v_max > 0 else 10.0
        step = _nice_step(padded_max, tick_count)
        d_max = round(math.ceil(padded_max / step) * step, 10)
        if d_max <= v_max:
            d_max = round(d_max + step, 10)
    else:
        lo = v_min * 1.1
        hi = max(0.0, v_max * 1.1)
        step = _nice_step(hi - lo, tick_count)
        d_min = round(math.floor(lo / step) * step, 10)
        d_max = round(math.ceil(hi / step) * step, 10)

    ticks: list[float] = []
    cur = d_min
    guard = 0
    while cur <= d_max + step * 1e-4 and guard < 16:
        ticks.append(round(cur, 10))
        cur += step
        guard += 1
    if len(ticks) < 2:
        ticks = [d_min, d_max]

    if abs(d_min - round(d_min)) < 1e-6:
        base_str = f"{round(d_min)}{unit}"
    elif abs(d_min) >= 10:
        base_str = f"{d_min:.1f}{unit}"
    else:
        base_str = f"{d_min:.2f}{unit}"

    return {
        "min": d_min,
        "max": d_max,
        "dataMin": v_min,
        "dataMax": v_max,
        "ratio": round(ratio, 4) if math.isfinite(ratio) else None,
        "brokenBaseline": should_break,
        "isBaselineBroken": should_break,
        "baselineValue": d_min,
        "baselineLabel": base_str,
        "ticks": ticks,
    }


__all__ = [
    "AC_BEAT_JS_PATH",
    "AC_CHART_JS_PATH",
    "ALL_TEXTURE_KINDS",
    "FONTS_DIR",
    "GEO_ASSETS_DIR",
    "MACOS_SUPPLEMENTAL_FONTS_DIR",
    "MACOS_SYSTEM_FONTS_DIR",
    "NE_50M_LAKES_GZ",
    "NE_50M_LAND_GZ",
    "SDK_JS_DIR",
    "TEXTURE_TILE_SIZE",
    "CartographyLayout",
    "CoverViewport",
    "FontFaceBinding",
    "GeoPoint",
    "ProjectedPoint",
    "SolvedLabelPlacement",
    "allowed_font_directories",
    "allowed_font_file_uris",
    "build_cover_viewport",
    "build_diagonal_hatch_pattern_svg",
    "build_font_face_css",
    "build_texture_overlay_css",
    "compute_axis_domain",
    "compute_cartography_layout",
    "discover_font_bindings",
    "ensure_offline_geo_assets",
    "generate_texture_data_uri",
    "generate_texture_rgba_array",
    "is_sandbox_uri_allowed",
    "load_ac_beat_js",
    "load_ac_chart_js",
    "load_combined_sdk_js",
    "load_lakes_geojson",
    "load_land_geojson",
    "make_grain_data_uri",
    "project_cartography_svg",
    "project_geojson_paths",
    "resolve_typography_stacks",
    "resolved_font_files",
    "solve_label_placements",
]

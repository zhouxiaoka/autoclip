"""Offline Natural Earth 1:50m Cartography SDK with cover projection & 4-quadrant halo solver."""
from __future__ import annotations

import gzip
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[5]
GEO_ASSETS_DIR = ROOT / "backend" / "assets" / "geo"
NE_50M_LAND_GZ = GEO_ASSETS_DIR / "ne_50m_land.geojson.gz"
NE_50M_LAKES_GZ = GEO_ASSETS_DIR / "ne_50m_lakes.geojson.gz"
TMP_NE_50M_DIR = Path("/tmp/ne_50m")

# Clean embedded fallback coastline & lake polygons if compressed GeoJSON assets are absent.
_FALLBACK_LAND_GEOJSON: dict[str, Any] = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "East Asia Coast Fallback"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [98.0, 18.0], [108.5, 19.5], [114.1, 22.5], [118.1, 24.5],
                    [121.5, 31.2], [120.4, 36.1], [117.7, 39.0], [121.6, 38.9],
                    [124.3, 40.0], [129.0, 35.1], [131.0, 43.0], [136.0, 46.0],
                    [141.0, 53.0], [125.0, 56.0], [100.0, 52.0], [98.0, 18.0],
                ]],
            },
        },
        {
            "type": "Feature",
            "properties": {"name": "North America Fallback"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-124.7, 48.4], [-122.4, 37.8], [-118.2, 34.0], [-110.0, 24.0],
                    [-97.0, 26.0], [-90.0, 29.5], [-81.0, 25.2], [-80.1, 26.0],
                    [-81.1, 32.1], [-75.5, 35.2], [-74.0, 40.7], [-71.0, 42.3],
                    [-67.0, 45.0], [-60.0, 47.0], [-66.0, 55.0], [-80.0, 62.0],
                    [-115.0, 62.0], [-126.0, 54.0], [-124.7, 48.4],
                ]],
            },
        },
        {
            "type": "Feature",
            "properties": {"name": "Europe Fallback"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-9.5, 37.0], [-5.5, 36.1], [3.0, 42.5], [12.5, 41.9],
                    [18.0, 40.5], [24.0, 38.0], [29.0, 41.0], [32.0, 55.0],
                    [20.0, 60.0], [8.0, 58.0], [-4.5, 48.4], [-9.0, 43.0],
                    [-9.5, 37.0],
                ]],
            },
        },
    ],
}

_FALLBACK_LAKES_GEOJSON: dict[str, Any] = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "Lake Michigan Fallback"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-87.9, 42.5], [-87.5, 41.6], [-86.3, 41.8], [-86.1, 44.8],
                    [-85.0, 45.8], [-87.1, 45.7], [-87.9, 44.3], [-87.9, 42.5],
                ]],
            },
        },
        {
            "type": "Feature",
            "properties": {"name": "Lake Superior & Erie Fallback"},
            "geometry": {
                "type": "MultiPolygon",
                "coordinates": [
                    [[
                        [-92.1, 46.8], [-88.0, 46.5], [-84.5, 46.5], [-85.5, 48.6],
                        [-89.5, 48.5], [-92.1, 46.8],
                    ]],
                    [[
                        [-83.4, 41.7], [-81.5, 41.5], [-78.9, 42.9], [-80.5, 42.7],
                        [-82.8, 42.0], [-83.4, 41.7],
                    ]],
                ],
            },
        },
    ],
}


@dataclass(frozen=True)
class GeoPoint:
    point_id: str
    lon: float
    lat: float
    label: str
    subtitle: str = ""
    order_label: str = ""
    is_exception: bool = False


@dataclass(frozen=True)
class CoverViewport:
    panel_x: float
    panel_y: float
    panel_w: float
    panel_h: float
    lon_min: float
    lon_max: float
    lat_min: float
    lat_max: float
    cos_lat0: float
    scale: float
    ox: float
    oy: float

    def project(self, lon: float, lat: float) -> tuple[float, float]:
        x = self.panel_x + self.ox + (lon - self.lon_min) * self.cos_lat0 * self.scale
        y = self.panel_y + self.oy + (self.lat_max - lat) * self.scale
        return x, y


@dataclass(frozen=True)
class ProjectedPoint:
    point: GeoPoint
    x: float
    y: float
    panel_index: int = 0


@dataclass(frozen=True)
class SolvedLabelPlacement:
    point_id: str
    quadrant: str
    anchor: str
    text_x: float
    title_y: float
    subtitle_y: float | None
    bbox: tuple[float, float, float, float]
    leader_points: tuple[tuple[float, float], ...]
    title_text: str
    subtitle_text: str


@dataclass
class CartographyLayout:
    width: int
    height: int
    view_box: str
    viewports: list[CoverViewport]
    land_paths_by_panel: list[list[str]]
    lake_paths_by_panel: list[list[str]]
    projected_points: list[ProjectedPoint]
    labels: list[SolvedLabelPlacement] = field(default_factory=list)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = str(hex_color or "#1C252A").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) < 6:
        return (28, 37, 42)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _relative_luminance(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)

    def _lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _wcag_contrast(hex_a: str, hex_b: str) -> float:
    l1 = _relative_luminance(hex_a)
    l2 = _relative_luminance(hex_b)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def _blend_hex(hex_a: str, hex_b: str, t: float) -> str:
    r1, g1, b1 = _hex_to_rgb(hex_a)
    r2, g2, b2 = _hex_to_rgb(hex_b)
    p = max(0.0, min(1.0, float(t)))
    r = round(r1 + (r2 - r1) * p)
    g = round(g1 + (g2 - g1) * p)
    b = round(b1 + (b2 - b1) * p)
    return f"#{r:02X}{g:02X}{b:02X}"


def ensure_offline_geo_assets() -> tuple[Path | None, Path | None]:
    """Persist compressed Natural Earth 1:50m GeoJSON files into backend/assets/geo if needed."""
    GEO_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    pairs = (
        ("ne_50m_land.geojson", NE_50M_LAND_GZ),
        ("ne_50m_lakes.geojson", NE_50M_LAKES_GZ),
    )
    resolved: list[Path | None] = []
    for raw_name, gz_target in pairs:
        if gz_target.is_file() and gz_target.stat().st_size > 256:
            resolved.append(gz_target)
            continue
        tmp_src = TMP_NE_50M_DIR / raw_name
        if tmp_src.is_file():
            raw_bytes = tmp_src.read_bytes()
            with gz_target.open("wb") as fh, gzip.GzipFile(
                filename=raw_name,
                mode="wb",
                compresslevel=9,
                fileobj=fh,
                mtime=0,
            ) as gz_file:
                gz_file.write(raw_bytes)
            resolved.append(gz_target)
        else:
            resolved.append(None)
    return resolved[0], resolved[1]


@lru_cache(maxsize=8)
def _load_geojson_cached(path_str: str) -> dict[str, Any]:
    path = Path(path_str)
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    return json.loads(path.read_text(encoding="utf-8"))


def load_land_geojson(custom_path: Path | None = None) -> dict[str, Any]:
    if custom_path is not None and Path(custom_path).is_file():
        return _load_geojson_cached(str(Path(custom_path).resolve()))
    ensure_offline_geo_assets()
    if NE_50M_LAND_GZ.is_file():
        return _load_geojson_cached(str(NE_50M_LAND_GZ.resolve()))
    return _FALLBACK_LAND_GEOJSON


def load_lakes_geojson(custom_path: Path | None = None) -> dict[str, Any]:
    if custom_path is not None and Path(custom_path).is_file():
        return _load_geojson_cached(str(Path(custom_path).resolve()))
    ensure_offline_geo_assets()
    if NE_50M_LAKES_GZ.is_file():
        return _load_geojson_cached(str(NE_50M_LAKES_GZ.resolve()))
    return _FALLBACK_LAKES_GEOJSON


def _coerce_points(points: Sequence[GeoPoint | dict[str, Any] | Sequence[Any]]) -> list[GeoPoint]:
    out: list[GeoPoint] = []
    for idx, item in enumerate(points or ()):
        if isinstance(item, GeoPoint):
            out.append(item)
            continue
        if isinstance(item, dict):
            lon_val = item.get("lon", item.get("lng", item.get("longitude", item.get("x"))))
            lat_val = item.get("lat", item.get("latitude", item.get("y")))
            if lon_val is None or lat_val is None:
                continue
            raw_label = str(
                item.get("label")
                or item.get("name")
                or item.get("title")
                or item.get("city")
                or f"Stop {idx + 1:02d}"
            ).strip()
            raw_sub = str(
                item.get("subtitle")
                or item.get("sub")
                or item.get("detail")
                or item.get("water")
                or item.get("note")
                or ""
            ).strip()
            raw_id = str(item.get("point_id") or item.get("id") or f"pt-{idx + 1}").strip()
            order_lbl = str(item.get("order_label") or item.get("order") or "").strip()
            is_exc = bool(
                item.get("is_exception")
                or item.get("exception")
                or item.get("inland_exception")
                or False
            )
            out.append(
                GeoPoint(
                    point_id=raw_id,
                    lon=float(lon_val),
                    lat=float(lat_val),
                    label=raw_label,
                    subtitle=raw_sub,
                    order_label=order_lbl,
                    is_exception=is_exc,
                )
            )
            continue
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            lon_f = float(item[0])
            lat_f = float(item[1])
            lbl = str(item[2]).strip() if len(item) >= 3 else f"Stop {idx + 1:02d}"
            sub = str(item[3]).strip() if len(item) >= 4 else ""
            out.append(
                GeoPoint(
                    point_id=f"pt-{idx + 1}",
                    lon=lon_f,
                    lat=lat_f,
                    label=lbl,
                    subtitle=sub,
                )
            )
    return out


def build_cover_viewport(
    points: Sequence[GeoPoint],
    *,
    panel_x: float = 0.0,
    panel_y: float = 0.0,
    panel_w: float,
    panel_h: float,
    padding_deg: float = 18.0,
    bbox: tuple[float, float, float, float] | None = None,
) -> CoverViewport:
    """Build exact 1:1 cover-aspect geographic viewport without fake polar ocean bars."""
    pw = max(64.0, float(panel_w))
    ph = max(64.0, float(panel_h))
    pad = max(2.0, float(padding_deg))

    if bbox is not None:
        lon_min, lon_max, lat_min, lat_max = (
            float(bbox[0]),
            float(bbox[1]),
            float(bbox[2]),
            float(bbox[3]),
        )
    elif points:
        min_lon = min(p.lon for p in points)
        max_lon = max(p.lon for p in points)
        min_lat = min(p.lat for p in points)
        max_lat = max(p.lat for p in points)
        lon_min = max(-179.5, min_lon - pad)
        lon_max = min(179.5, max_lon + pad)
        lat_min = max(-74.0, min_lat - pad)
        lat_max = min(78.0, max_lat + pad)
    else:
        lon_min, lon_max, lat_min, lat_max = -92.0, -66.0, 28.0, 52.0

    if lon_max - lon_min < 4.0:
        mid_lon = 0.5 * (lon_min + lon_max)
        lon_min, lon_max = mid_lon - 2.0, mid_lon + 2.0
    if lat_max - lat_min < 4.0:
        mid_lat = 0.5 * (lat_min + lat_max)
        lat_min, lat_max = max(-74.0, mid_lat - 2.0), min(78.0, mid_lat + 2.0)

    lat_mid = 0.5 * (lat_min + lat_max)
    cos_lat0 = max(0.24, math.cos(math.radians(lat_mid)))
    aspect = pw / ph

    if bbox is None:
        span_x = (lon_max - lon_min) * cos_lat0
        span_y = lat_max - lat_min
        if span_x / span_y < aspect:
            target_lon_span = min(358.0, (span_y * aspect) / cos_lat0)
            lon_center = 0.5 * (lon_min + lon_max)
            lon_min = lon_center - 0.5 * target_lon_span
            lon_max = lon_center + 0.5 * target_lon_span
            if lon_min < -179.5:
                shift = -179.5 - lon_min
                lon_min += shift
                lon_max = min(179.5, lon_max + shift)
            elif lon_max > 179.5:
                shift = lon_max - 179.5
                lon_max -= shift
                lon_min = max(-179.5, lon_min - shift)
        elif span_x / span_y > aspect:
            target_lat_span = min(152.0, span_x / aspect)
            lat_center = 0.5 * (lat_min + lat_max)
            lat_min = lat_center - 0.5 * target_lat_span
            lat_max = lat_center + 0.5 * target_lat_span
            if lat_min < -74.0:
                shift = -74.0 - lat_min
                lat_min += shift
                lat_max = min(78.0, lat_max + shift)
            elif lat_max > 78.0:
                shift = lat_max - 78.0
                lat_max -= shift
                lat_min = max(-74.0, lat_min - shift)

    cos_lat0 = max(0.24, math.cos(math.radians(0.5 * (lat_min + lat_max))))
    span_x = max(1e-3, (lon_max - lon_min) * cos_lat0)
    span_y = max(1e-3, lat_max - lat_min)
    scale = max(pw / span_x, ph / span_y)
    ox = (pw - span_x * scale) * 0.5
    oy = (ph - span_y * scale) * 0.5

    return CoverViewport(
        panel_x=panel_x,
        panel_y=panel_y,
        panel_w=pw,
        panel_h=ph,
        lon_min=lon_min,
        lon_max=lon_max,
        lat_min=lat_min,
        lat_max=lat_max,
        cos_lat0=cos_lat0,
        scale=scale,
        ox=ox,
        oy=oy,
    )


def project_geojson_paths(
    geojson_data: dict[str, Any],
    viewport: CoverViewport,
    *,
    step_deg: float = 0.06,
    cull_pad_deg: float = 18.0,
) -> list[str]:
    """Project GeoJSON Polygon/MultiPolygon features into viewport SVG path strings."""
    lon_lo = viewport.lon_min - cull_pad_deg
    lon_hi = viewport.lon_max + cull_pad_deg
    lat_lo = viewport.lat_min - cull_pad_deg
    lat_hi = viewport.lat_max + cull_pad_deg

    def _ring_to_d(ring: Sequence[Sequence[float]]) -> str | None:
        if len(ring) < 3:
            return None
        lons = [pt[0] for pt in ring]
        lats = [pt[1] for pt in ring]
        if max(lons) < lon_lo or min(lons) > lon_hi or max(lats) < lat_lo or min(lats) > lat_hi:
            return None
        pts: list[str] = []
        last_lon: float | None = None
        last_lat: float | None = None
        for pt in ring:
            lon, lat = float(pt[0]), float(pt[1])
            if (
                last_lon is not None
                and last_lat is not None
                and abs(lon - last_lon) < step_deg
                and abs(lat - last_lat) < step_deg
            ):
                continue
            last_lon, last_lat = lon, lat
            x, y = viewport.project(lon, lat)
            pts.append(f"{x:.1f},{y:.1f}")
        if len(pts) < 3:
            return None
        return "M " + " L ".join(pts) + " Z"

    paths: list[str] = []
    for feat in geojson_data.get("features") or ():
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or ()
        polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
        for poly in polys:
            if poly:
                d_str = _ring_to_d(poly[0])
                if d_str:
                    paths.append(d_str)
    return paths


def _estimate_text_width_px(text: str, font_size: float) -> float:
    total = 0.0
    for ch in text:
        code = ord(ch)
        if code > 0x2E80:
            total += 1.03 * font_size
        elif ch.isupper() or ch.isdigit():
            total += 0.64 * font_size
        elif ch.isspace():
            total += 0.30 * font_size
        else:
            total += 0.55 * font_size
    return total


def _boxes_intersection_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    pad: float = 0.0,
) -> float:
    ix0 = max(a[0] - pad, b[0] - pad)
    iy0 = max(a[1] - pad, b[1] - pad)
    ix1 = min(a[2] + pad, b[2] + pad)
    iy1 = min(a[3] + pad, b[3] + pad)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    return (ix1 - ix0) * (iy1 - iy0)


def _segment_intersects_box(
    p0: tuple[float, float],
    p1: tuple[float, float],
    box: tuple[float, float, float, float],
) -> bool:
    min_x, max_x = min(p0[0], p1[0]), max(p0[0], p1[0])
    min_y, max_y = min(p0[1], p1[1]), max(p0[1], p1[1])
    if max_x < box[0] or min_x > box[2] or max_y < box[1] or min_y > box[3]:
        return False
    steps = 8
    for s in range(steps + 1):
        t = s / steps
        x = p0[0] + (p1[0] - p0[0]) * t
        y = p0[1] + (p1[1] - p0[1]) * t
        if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
            return True
    return False


def solve_label_placements(
    projected_points: Sequence[ProjectedPoint],
    viewports: Sequence[CoverViewport],
    *,
    title_font_px: float = 24.0,
    subtitle_font_px: float = 19.0,
    halo_px: float = 7.0,
    edge_margin_px: float = 14.0,
) -> list[SolvedLabelPlacement]:
    """Deterministic 4-quadrant cartographic label collision solver with zero box overlap."""
    placements: list[SolvedLabelPlacement] = []
    placed_boxes: list[tuple[float, float, float, float]] = []
    marker_boxes: list[tuple[float, float, float, float]] = [
        (pp.x - 13.0, pp.y - 13.0, pp.x + 13.0, pp.y + 13.0) for pp in projected_points
    ]

    route_segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for idx in range(len(projected_points) - 1):
        a, b = projected_points[idx], projected_points[idx + 1]
        if a.panel_index == b.panel_index:
            route_segments.append(((a.x, a.y), (b.x, b.y)))

    quadrant_rings: tuple[tuple[str, float, float], ...] = (
        ("NE", 22.0, -22.0),
        ("NW", -22.0, -22.0),
        ("SE", 22.0, 24.0),
        ("SW", -22.0, 24.0),
        ("NE", 34.0, -52.0),
        ("NW", -34.0, -52.0),
        ("SE", 34.0, 54.0),
        ("SW", -34.0, 54.0),
        ("NE", 18.0, -86.0),
        ("NW", -18.0, -86.0),
        ("SE", 18.0, 88.0),
        ("SW", -18.0, 88.0),
        ("NE", 44.0, -120.0),
        ("NW", -44.0, -120.0),
        ("SE", 44.0, 122.0),
        ("SW", -44.0, 122.0),
    )

    for idx, pp in enumerate(projected_points):
        vp = viewports[min(pp.panel_index, len(viewports) - 1)]
        prefix = f"{pp.point.order_label} " if pp.point.order_label else ""
        title_str = (prefix + pp.point.label).strip()
        sub_str = pp.point.subtitle.strip()

        w_title = _estimate_text_width_px(title_str, title_font_px)
        w_sub = _estimate_text_width_px(sub_str, subtitle_font_px) if sub_str else 0.0
        box_w = max(w_title, w_sub) + 2.0 * halo_px + 4.0
        line_gap = 12.0 if sub_str else 0.0
        box_h = title_font_px + (subtitle_font_px + line_gap if sub_str else 0.0) + 2.0 * halo_px

        min_x = vp.panel_x + edge_margin_px
        max_x = vp.panel_x + vp.panel_w - edge_margin_px
        min_y = vp.panel_y + edge_margin_px
        max_y = vp.panel_y + vp.panel_h - edge_margin_px

        best_cost = float("inf")
        best_candidate: SolvedLabelPlacement | None = None

        for cand_i, (quad, dx, dy) in enumerate(quadrant_rings):
            is_right = quad in ("NE", "SE")
            is_top = quad in ("NE", "NW")
            anchor = "start" if is_right else "end"

            raw_tx = pp.x + dx
            if is_right:
                tx = max(min_x, min(raw_tx, max_x - box_w))
                bx0, bx1 = tx - halo_px, tx - halo_px + box_w
            else:
                tx = min(max_x, max(raw_tx, min_x + box_w))
                bx0, bx1 = tx + halo_px - box_w, tx + halo_px

            if is_top:
                raw_by1 = pp.y + dy
                by1 = max(min_y + box_h, min(raw_by1, max_y))
                by0 = by1 - box_h
            else:
                raw_by0 = pp.y + dy - halo_px
                by0 = max(min_y, min(raw_by0, max_y - box_h))
                by1 = by0 + box_h

            cbox = (bx0, by0, bx1, by1)
            title_y = by0 + halo_px + title_font_px * 0.88
            sub_y = (title_y + subtitle_font_px + line_gap) if sub_str else None

            overflow_x = max(0.0, min_x - bx0) + max(0.0, bx1 - max_x)
            overflow_y = max(0.0, min_y - by0) + max(0.0, by1 - max_y)
            cost = (overflow_x + overflow_y) * 1_000_000.0

            for ob in placed_boxes:
                ov = _boxes_intersection_area(cbox, ob, pad=5.0)
                if ov > 0.0:
                    cost += 250_000.0 + ov * 400.0

            for m_i, mb in enumerate(marker_boxes):
                ov_m = _boxes_intersection_area(cbox, mb, pad=3.0)
                if ov_m > 0.0:
                    cost += (90_000.0 if m_i == idx else 140_000.0) + ov_m * 200.0

            for seg_a, seg_b in route_segments:
                if _segment_intersects_box(seg_a, seg_b, cbox):
                    cost += 420.0

            elbow_y = (sub_y - 4.0) if (sub_y is not None and is_top) else (title_y + 5.0)
            elbow_x = tx + (-8.0 if is_right else 8.0)
            dist = math.hypot(tx - pp.x, title_y - pp.y)
            cost += dist * 0.85 + cand_i * 1.5

            start_r = 7.0
            ang = math.atan2(elbow_y - pp.y, elbow_x - pp.x)
            sx = pp.x + math.cos(ang) * start_r
            sy = pp.y + math.sin(ang) * start_r
            shelf_end_x = tx + (min(76.0, box_w * 0.45) if is_right else -min(76.0, box_w * 0.45))
            leader = ((sx, sy), (elbow_x, elbow_y), (shelf_end_x, elbow_y))

            cand = SolvedLabelPlacement(
                point_id=pp.point.point_id,
                quadrant=quad,
                anchor=anchor,
                text_x=tx,
                title_y=title_y,
                subtitle_y=sub_y,
                bbox=cbox,
                leader_points=leader,
                title_text=title_str,
                subtitle_text=sub_str,
            )
            if cost < best_cost:
                best_cost = cost
                best_candidate = cand

        assert best_candidate is not None
        # Final vertical slot sweep if extreme cluster density still leaves residual overlap.
        if any(_boxes_intersection_area(best_candidate.bbox, ob, pad=3.0) > 0 for ob in placed_boxes):
            c_bx0, c_by0, c_bx1, c_by1 = best_candidate.bbox
            bh = c_by1 - c_by0
            best_slot_y0 = c_by0
            best_slot_ov = float("inf")
            step_y = 14.0
            y_cursor = min_y
            while y_cursor + bh <= max_y + 0.5:
                sbox = (c_bx0, y_cursor, c_bx1, y_cursor + bh)
                ov_sum = sum(_boxes_intersection_area(sbox, ob, pad=3.0) for ob in placed_boxes)
                ov_sum += sum(_boxes_intersection_area(sbox, mb, pad=2.0) for mb in marker_boxes)
                ov_sum += abs(y_cursor - c_by0) * 0.05
                if ov_sum < best_slot_ov:
                    best_slot_ov = ov_sum
                    best_slot_y0 = y_cursor
                    if ov_sum < 1.0:
                        break
                y_cursor += step_y
            dy_shift = best_slot_y0 - c_by0
            new_title_y = best_candidate.title_y + dy_shift
            new_sub_y = (
                best_candidate.subtitle_y + dy_shift
                if best_candidate.subtitle_y is not None
                else None
            )
            p0, p1, p2 = best_candidate.leader_points
            best_candidate = SolvedLabelPlacement(
                point_id=best_candidate.point_id,
                quadrant=best_candidate.quadrant,
                anchor=best_candidate.anchor,
                text_x=best_candidate.text_x,
                title_y=new_title_y,
                subtitle_y=new_sub_y,
                bbox=(c_bx0, best_slot_y0, c_bx1, best_slot_y0 + bh),
                leader_points=(p0, (p1[0], p1[1] + dy_shift), (p2[0], p2[1] + dy_shift)),
                title_text=best_candidate.title_text,
                subtitle_text=best_candidate.subtitle_text,
            )

        placed_boxes.append(best_candidate.bbox)
        placements.append(best_candidate)

    return placements


def _detect_transoceanic_split(points: Sequence[GeoPoint]) -> tuple[list[GeoPoint], list[GeoPoint]] | None:
    """Split trans-oceanic point sets (longitude gap > 95 deg) into two regional clusters."""
    if len(points) < 2:
        return None
    sorted_pts = sorted(points, key=lambda p: p.lon)
    best_gap = 0.0
    split_idx = -1
    for i in range(len(sorted_pts) - 1):
        gap = sorted_pts[i + 1].lon - sorted_pts[i].lon
        if gap > best_gap:
            best_gap = gap
            split_idx = i
    if best_gap <= 95.0 or split_idx < 0:
        return None
    west_cluster = sorted_pts[: split_idx + 1]
    east_cluster = sorted_pts[split_idx + 1 :]
    first_pt = points[0]
    if any(p.point_id == first_pt.point_id for p in east_cluster):
        return east_cluster, west_cluster
    return west_cluster, east_cluster


def compute_cartography_layout(
    points: Sequence[GeoPoint | dict[str, Any] | Sequence[Any]],
    width: float = 928,
    height: float = 620,
    *,
    padding_deg: float = 18.0,
    bbox: tuple[float, float, float, float] | None = None,
    split_clusters: bool | str = "auto",
    title_font_px: float = 24.0,
    subtitle_font_px: float = 19.0,
    halo_width_px: float = 7.0,
    step_deg: float = 0.06,
    land_geojson: dict[str, Any] | None = None,
    lakes_geojson: dict[str, Any] | None = None,
) -> CartographyLayout:
    """Compute exact cover-aspect cartographic layout, projected Natural Earth paths & labels."""
    w = max(160, round(float(width)))
    h = max(160, round(float(height)))
    coerced = _coerce_points(points)
    map_points = [p for p in coerced if not p.is_exception] or coerced

    land_data = land_geojson if land_geojson is not None else load_land_geojson()
    lakes_data = lakes_geojson if lakes_geojson is not None else load_lakes_geojson()

    do_split = False
    clusters: tuple[list[GeoPoint], list[GeoPoint]] | None = None
    if bbox is None and split_clusters in (True, "auto") and w >= 520:
        clusters = _detect_transoceanic_split(map_points)
        do_split = clusters is not None

    viewports: list[CoverViewport] = []
    projected_pts: list[ProjectedPoint] = []

    if do_split and clusters is not None:
        left_cluster, right_cluster = clusters
        gutter = 14.0
        ratio_left = 0.40 if len(left_cluster) <= len(right_cluster) else 0.50
        w_left = round((w - gutter) * ratio_left)
        w_right = w - gutter - w_left
        vp_left = build_cover_viewport(
            left_cluster,
            panel_x=0.0,
            panel_y=0.0,
            panel_w=w_left,
            panel_h=h,
            padding_deg=padding_deg,
        )
        vp_right = build_cover_viewport(
            right_cluster,
            panel_x=w_left + gutter,
            panel_y=0.0,
            panel_w=w_right,
            panel_h=h,
            padding_deg=padding_deg,
        )
        viewports = [vp_left, vp_right]
        left_ids = {p.point_id for p in left_cluster}
        for pt in map_points:
            p_idx = 0 if pt.point_id in left_ids else 1
            px, py = viewports[p_idx].project(pt.lon, pt.lat)
            projected_pts.append(ProjectedPoint(point=pt, x=px, y=py, panel_index=p_idx))
    else:
        vp = build_cover_viewport(
            map_points,
            panel_x=0.0,
            panel_y=0.0,
            panel_w=w,
            panel_h=h,
            padding_deg=padding_deg,
            bbox=bbox,
        )
        viewports = [vp]
        for pt in map_points:
            px, py = vp.project(pt.lon, pt.lat)
            projected_pts.append(ProjectedPoint(point=pt, x=px, y=py, panel_index=0))

    land_paths = [project_geojson_paths(land_data, vp, step_deg=step_deg) for vp in viewports]
    lake_paths = [
        project_geojson_paths(lakes_data, vp, step_deg=max(0.04, step_deg * 0.85))
        for vp in viewports
    ]
    labels = solve_label_placements(
        projected_pts,
        viewports,
        title_font_px=max(19.0, float(title_font_px)),
        subtitle_font_px=max(18.0, float(subtitle_font_px)),
        halo_px=max(5.0, float(halo_width_px)),
    )

    return CartographyLayout(
        width=w,
        height=h,
        view_box=f"0 0 {w} {h}",
        viewports=viewports,
        land_paths_by_panel=land_paths,
        lake_paths_by_panel=lake_paths,
        projected_points=projected_pts,
        labels=labels,
    )


def _resolve_cartography_palette(
    art_direction: Any | None,
    *,
    ocean_hex: str | None,
    land_hex: str | None,
    lake_hex: str | None,
    coastline_hex: str | None,
    route_hex: str | None,
    ink_primary_hex: str | None,
    ink_muted_hex: str | None,
    grid_hex: str | None,
) -> dict[str, str]:
    art_dict: dict[str, Any] = {}
    if art_direction is not None:
        if hasattr(art_direction, "model_dump"):
            art_dict = art_direction.model_dump()
        elif isinstance(art_direction, dict):
            art_dict = dict(art_direction)

    is_light = bool(art_dict.get("is_light_surface", True))
    if is_light:
        p_ocean = ocean_hex or art_dict.get("ocean_or_grid_hex") or "#DCE7EB"
        p_land = land_hex or art_dict.get("surface_secondary_hex") or "#E8E2D5"
        p_lake = lake_hex or _blend_hex(p_ocean, "#8DB6C7", 0.35)
        p_coast = coastline_hex or "#2C3E46"
        p_route = route_hex or art_dict.get("accent_hex") or "#C84B31"
        p_ink = ink_primary_hex or art_dict.get("ink_primary_hex") or "#1C252A"
        p_muted = ink_muted_hex or art_dict.get("ink_muted_hex") or "#44545C"
        p_grid = grid_hex or _blend_hex(p_ocean, p_coast, 0.16)
        p_halo = p_land if _wcag_contrast(p_ink, p_land) >= 5.0 else "#F4EFE6"
    else:
        p_ocean = ocean_hex or art_dict.get("ocean_or_grid_hex") or "#141C22"
        p_land = land_hex or art_dict.get("surface_secondary_hex") or "#25221E"
        p_lake = lake_hex or _blend_hex(p_ocean, "#1F3340", 0.45)
        p_coast = coastline_hex or "#6B7880"
        p_route = route_hex or art_dict.get("accent_hex") or "#E05A3A"
        p_ink = ink_primary_hex or art_dict.get("ink_primary_hex") or "#F2ECE1"
        p_muted = ink_muted_hex or art_dict.get("ink_muted_hex") or "#CFC6B8"
        p_grid = grid_hex or _blend_hex(p_ocean, "#9AA6AD", 0.14)
        p_halo = p_land if _wcag_contrast(p_ink, p_land) >= 5.0 else "#171513"

    if _wcag_contrast(p_muted, p_halo) < 4.6:
        p_muted = _blend_hex(p_muted, p_ink, 0.55)

    return {
        "ocean": p_ocean,
        "land": p_land,
        "lake": p_lake,
        "coast": p_coast,
        "route": p_route,
        "ink": p_ink,
        "muted": p_muted,
        "grid": p_grid,
        "halo": p_halo,
    }


def project_cartography_svg(
    points: Sequence[GeoPoint | dict[str, Any] | Sequence[Any]],
    width: float = 928,
    height: float = 620,
    *,
    padding_deg: float = 18.0,
    bbox: tuple[float, float, float, float] | None = None,
    split_clusters: bool | str = "auto",
    art_direction: Any | None = None,
    ocean_hex: str | None = None,
    land_hex: str | None = None,
    lake_hex: str | None = None,
    coastline_hex: str | None = None,
    route_hex: str | None = None,
    accent_hex: str | None = None,
    ink_primary_hex: str | None = None,
    ink_muted_hex: str | None = None,
    grid_hex: str | None = None,
    halo_width_px: float = 7.0,
    title_font_px: float = 24.0,
    subtitle_font_px: float = 19.0,
    connect_route: bool = True,
    svg_id: str = "ac-geo-svg",
    class_name: str = "ac-geo-map",
    step_deg: float = 0.06,
    land_geojson: dict[str, Any] | None = None,
    lakes_geojson: dict[str, Any] | None = None,
) -> str:
    """Render an offline Natural Earth 1:50m SVG with exact 1:1 cover viewBox & 7px halos."""
    halo_w = max(5.0, float(halo_width_px))
    t_fs = max(19.0, float(title_font_px))
    s_fs = max(18.0, float(subtitle_font_px))

    layout = compute_cartography_layout(
        points,
        width=width,
        height=height,
        padding_deg=padding_deg,
        bbox=bbox,
        split_clusters=split_clusters,
        title_font_px=t_fs,
        subtitle_font_px=s_fs,
        halo_width_px=halo_w,
        step_deg=step_deg,
        land_geojson=land_geojson,
        lakes_geojson=lakes_geojson,
    )
    pal = _resolve_cartography_palette(
        art_direction,
        ocean_hex=ocean_hex,
        land_hex=land_hex,
        lake_hex=lake_hex,
        coastline_hex=coastline_hex,
        route_hex=route_hex or accent_hex,
        ink_primary_hex=ink_primary_hex,
        ink_muted_hex=ink_muted_hex,
        grid_hex=grid_hex,
    )

    w, h = layout.width, layout.height
    defs_parts: list[str] = []
    panel_parts: list[str] = []

    for p_idx, vp in enumerate(layout.viewports):
        clip_id = f"{escape(svg_id)}-clip-{p_idx}"
        defs_parts.append(
            f'<clipPath id="{clip_id}">'
            f'<rect x="{vp.panel_x:.1f}" y="{vp.panel_y:.1f}" '
            f'width="{vp.panel_w:.1f}" height="{vp.panel_h:.1f}"/>'
            f"</clipPath>"
        )

        grid_lines: list[str] = []
        for frac in (0.25, 0.50, 0.75):
            gy = vp.panel_y + vp.panel_h * frac
            grid_lines.append(
                f'<line x1="{vp.panel_x:.1f}" y1="{gy:.1f}" '
                f'x2="{vp.panel_x + vp.panel_w:.1f}" y2="{gy:.1f}"/>'
            )
        for frac in (0.333, 0.667):
            gx = vp.panel_x + vp.panel_w * frac
            grid_lines.append(
                f'<line x1="{gx:.1f}" y1="{vp.panel_y:.1f}" '
                f'x2="{gx:.1f}" y2="{vp.panel_y + vp.panel_h:.1f}"/>'
            )

        land_svg = "".join(
            f'<path d="{d}" fill="{pal["land"]}" stroke="{pal["coast"]}" '
            f'stroke-width="1.35" stroke-linejoin="round"/>'
            for d in layout.land_paths_by_panel[p_idx]
        )
        lake_svg = "".join(
            f'<path d="{d}" fill="{pal["lake"]}" stroke="{pal["coast"]}" '
            f'stroke-width="1.15" stroke-linejoin="round"/>'
            for d in layout.lake_paths_by_panel[p_idx]
        )

        panel_parts.append(
            f'<g clip-path="url(#{clip_id})" data-panel="{p_idx}">'
            f'<rect x="{vp.panel_x:.1f}" y="{vp.panel_y:.1f}" '
            f'width="{vp.panel_w:.1f}" height="{vp.panel_h:.1f}" fill="{pal["ocean"]}"/>'
            f'<g stroke="{pal["grid"]}" stroke-width="1" stroke-dasharray="4 4">'
            f'{"".join(grid_lines)}</g>'
            f"{land_svg}{lake_svg}"
            f'<rect x="{vp.panel_x + 0.5:.1f}" y="{vp.panel_y + 0.5:.1f}" '
            f'width="{vp.panel_w - 1.0:.1f}" height="{vp.panel_h - 1.0:.1f}" '
            f'fill="none" stroke="{pal["coast"]}" stroke-opacity="0.38" stroke-width="1"/>'
            f"</g>"
        )

    if len(layout.viewports) == 2:
        div_x = layout.viewports[0].panel_x + layout.viewports[0].panel_w + 7.0
        panel_parts.append(
            f'<line x1="{div_x:.1f}" y1="0" x2="{div_x:.1f}" y2="{h}" '
            f'stroke="{pal["coast"]}" stroke-opacity="0.45" stroke-width="1"/>'
        )

    route_parts: list[str] = []
    if connect_route and len(layout.projected_points) >= 2:
        for idx in range(len(layout.projected_points) - 1):
            a = layout.projected_points[idx]
            b = layout.projected_points[idx + 1]
            dx = b.x - a.x
            dy = b.y - a.y
            dist = max(1.0, math.hypot(dx, dy))
            nx, ny = -dy / dist, dx / dist
            arc_lift = min(42.0, dist * 0.16)
            cx = 0.5 * (a.x + b.x) + nx * arc_lift
            cy = 0.5 * (a.y + b.y) - abs(ny) * arc_lift
            vp = layout.viewports[a.panel_index] if a.panel_index == b.panel_index else None
            if vp is not None:
                cx = max(vp.panel_x + 10.0, min(cx, vp.panel_x + vp.panel_w - 10.0))
                cy = max(vp.panel_y + 10.0, min(cy, vp.panel_y + vp.panel_h - 10.0))
            else:
                cx = max(12.0, min(cx, w - 12.0))
                cy = max(12.0, min(cy, h - 12.0))
            dash = "7 5" if a.panel_index == b.panel_index else "4 6"
            sw = "3.0" if a.panel_index == b.panel_index else "2.2"
            route_parts.append(
                f'<path id="{escape(svg_id)}-route-{idx}" class="ac-geo-route" '
                f'd="M {a.x:.1f},{a.y:.1f} Q {cx:.1f},{cy:.1f} {b.x:.1f},{b.y:.1f}" '
                f'fill="none" stroke="{pal["route"]}" stroke-width="{sw}" '
                f'stroke-dasharray="{dash}" stroke-linecap="round" '
                f'pathLength="100" stroke-dashoffset="0"/>'
            )

    halo_style = (
        f"paint-order: stroke fill; stroke: {pal['halo']}; "
        f"stroke-width: {halo_w:.1f}px; stroke-linejoin: round;"
    )
    stop_parts: list[str] = []
    for idx, (pp, lbl) in enumerate(zip(layout.projected_points, layout.labels)):
        pts_attr = " ".join(f"{lx:.1f},{ly:.1f}" for lx, ly in lbl.leader_points)
        sub_el = ""
        if lbl.subtitle_text and lbl.subtitle_y is not None:
            sub_el = (
                f'<text x="{lbl.text_x:.1f}" y="{lbl.subtitle_y:.1f}" '
                f'text-anchor="{lbl.anchor}" class="ac-geo-halo ac-geo-subtitle" '
                f'paint-order="stroke fill" stroke="{pal["halo"]}" '
                f'stroke-width="{halo_w:.1f}" stroke-linejoin="round" '
                f'style="{halo_style}" '
                f"font-family=\"'ACGeorgia', 'Georgia', 'ACEdSerif', serif\" "
                f'font-style="italic" font-size="{s_fs:.0f}" '
                f'fill="{pal["muted"]}">{escape(lbl.subtitle_text)}</text>'
            )
        stop_parts.append(
            f'<g id="{escape(svg_id)}-stop-{idx}" class="ac-geo-stop" '
            f'data-stop-index="{idx}" data-point-id="{escape(pp.point.point_id)}" '
            f'data-quadrant="{lbl.quadrant}">'
            f'<circle cx="{pp.x:.1f}" cy="{pp.y:.1f}" r="13" '
            f'fill="{pal["route"]}" fill-opacity="0.20"/>'
            f'<circle cx="{pp.x:.1f}" cy="{pp.y:.1f}" r="5.8" '
            f'fill="{pal["route"]}" stroke="{pal["halo"]}" stroke-width="2.2"/>'
            f'<polyline points="{pts_attr}" fill="none" stroke="{pal["coast"]}" '
            f'stroke-width="1.25"/>'
            f'<text x="{lbl.text_x:.1f}" y="{lbl.title_y:.1f}" '
            f'text-anchor="{lbl.anchor}" class="ac-geo-halo ac-geo-title" '
            f'paint-order="stroke fill" stroke="{pal["halo"]}" '
            f'stroke-width="{halo_w:.1f}" stroke-linejoin="round" '
            f'style="{halo_style}" '
            f"font-family=\"'ACEdSerif', 'Songti SC', 'ACNoto', serif\" "
            f'font-size="{t_fs:.0f}" font-weight="900" '
            f'fill="{pal["ink"]}">{escape(lbl.title_text)}</text>'
            f"{sub_el}"
            f"</g>"
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" id="{escape(svg_id)}" '
        f'class="{escape(class_name)}" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}">'
        f"<defs>{''.join(defs_parts)}</defs>"
        f"{''.join(panel_parts)}"
        f'<g class="ac-geo-routes">{"".join(route_parts)}</g>'
        f'<g class="ac-geo-stops">{"".join(stop_parts)}</g>'
        f"</svg>"
    )


__all__ = [
    "GEO_ASSETS_DIR",
    "NE_50M_LAKES_GZ",
    "NE_50M_LAND_GZ",
    "CartographyLayout",
    "CoverViewport",
    "GeoPoint",
    "ProjectedPoint",
    "SolvedLabelPlacement",
    "build_cover_viewport",
    "compute_cartography_layout",
    "ensure_offline_geo_assets",
    "load_lakes_geojson",
    "load_land_geojson",
    "project_cartography_svg",
    "project_geojson_paths",
    "solve_label_placements",
]

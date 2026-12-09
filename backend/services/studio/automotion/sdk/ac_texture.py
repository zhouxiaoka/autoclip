"""Pre-baked 128x128 seamless RGBA PNG texture data-URI & SVG hatch generators."""
from __future__ import annotations

import base64
import io
from functools import lru_cache
from html import escape
from typing import Literal

import numpy as np
from PIL import Image

from backend.services.studio.automotion.contracts import TextureKind

TEXTURE_TILE_SIZE = 128

ALL_TEXTURE_KINDS: tuple[TextureKind, ...] = (
    "35mm_film_grain",
    "archival_cotton_paper",
    "swiss_hairline_grid",
    "technical_cross_tick",
)


def _parse_hex_rgb(hex_color: str | None, default: tuple[int, int, int]) -> tuple[int, int, int]:
    if not hex_color:
        return default
    h = str(hex_color).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) < 6:
        return default
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def generate_texture_rgba_array(
    texture_kind: TextureKind | Literal[
        "35mm_film_grain",
        "archival_cotton_paper",
        "swiss_hairline_grid",
        "technical_cross_tick",
    ] = "35mm_film_grain",
    *,
    is_light_surface: bool = False,
    tint_hex: str | None = None,
    alpha: int | None = None,
    seed: int = 42,
) -> np.ndarray:
    """Synthesize a deterministic 128x128 seamless tileable RGBA uint8 texture array."""
    if texture_kind not in ALL_TEXTURE_KINDS:
        raise ValueError(f"Unsupported texture_kind: {texture_kind!r}")

    n = TEXTURE_TILE_SIZE
    rng = np.random.default_rng(int(seed))
    rgba = np.zeros((n, n, 4), dtype=np.uint8)

    default_ink = (36, 33, 29) if is_light_surface else (242, 236, 225)
    tr, tg, tb = _parse_hex_rgb(tint_hex, default_ink)

    if texture_kind == "35mm_film_grain":
        base_alpha = 16 if alpha is None else max(1, min(255, int(alpha)))
        noise = rng.normal(loc=128.0, scale=46.0, size=(n, n))
        # Periodic wrap-around silver-halide clumping so 128x128 tiles seamlessly.
        clumped = (
            0.56 * noise
            + 0.11 * np.roll(noise, 1, axis=0)
            + 0.11 * np.roll(noise, -1, axis=0)
            + 0.11 * np.roll(noise, 1, axis=1)
            + 0.11 * np.roll(noise, -1, axis=1)
        )
        lum = np.clip(clumped, 0.0, 255.0).astype(np.uint8)
        if tint_hex:
            mix = lum.astype(np.float32) / 255.0
            rgba[..., 0] = np.clip(mix * tr + (1.0 - mix) * (tr * 0.35), 0, 255).astype(np.uint8)
            rgba[..., 1] = np.clip(mix * tg + (1.0 - mix) * (tg * 0.35), 0, 255).astype(np.uint8)
            rgba[..., 2] = np.clip(mix * tb + (1.0 - mix) * (tb * 0.35), 0, 255).astype(np.uint8)
        else:
            rgba[..., 0] = lum
            rgba[..., 1] = lum
            rgba[..., 2] = lum
        rgba[..., 3] = base_alpha
        return rgba

    if texture_kind == "archival_cotton_paper":
        base_alpha = 18 if alpha is None else max(1, min(255, int(alpha)))
        h_raw = rng.normal(0.0, 1.0, size=(n, n))
        v_raw = rng.normal(0.0, 1.0, size=(n, n))
        # Periodic directional fiber weave along warp and weft axes.
        h_fiber = sum(np.roll(h_raw, shift, axis=1) for shift in range(-3, 4)) / 7.0
        v_fiber = sum(np.roll(v_raw, shift, axis=0) for shift in range(-2, 3)) / 5.0
        flecks = (rng.random((n, n)) > 0.985).astype(np.float64) * 42.0
        weave = np.clip(128.0 + 34.0 * h_fiber + 24.0 * v_fiber - flecks, 0.0, 255.0)
        paper_rgb = (138, 124, 104) if is_light_surface else (232, 223, 208)
        pr, pg, pb = _parse_hex_rgb(tint_hex, paper_rgb)
        norm = weave / 255.0
        rgba[..., 0] = np.clip(pr * (0.65 + 0.55 * norm), 0, 255).astype(np.uint8)
        rgba[..., 1] = np.clip(pg * (0.65 + 0.55 * norm), 0, 255).astype(np.uint8)
        rgba[..., 2] = np.clip(pb * (0.65 + 0.55 * norm), 0, 255).astype(np.uint8)
        mod_alpha = np.clip(base_alpha * (0.65 + 0.70 * np.abs(norm - 0.5) * 2.0), 3, 255)
        rgba[..., 3] = mod_alpha.astype(np.uint8)
        return rgba

    if texture_kind == "swiss_hairline_grid":
        peak_alpha = 26 if alpha is None else max(1, min(255, int(alpha)))
        sub_alpha = max(4, round(peak_alpha * 0.45))
        micro_alpha = max(2, round(peak_alpha * 0.16))

        rgba[..., 0] = tr
        rgba[..., 1] = tg
        rgba[..., 2] = tb

        a_map = np.zeros((n, n), dtype=np.uint8)
        dust = (rng.random((n, n)) > 0.72).astype(np.uint8) * micro_alpha
        a_map = np.maximum(a_map, dust)
        for coord in (32, 96):
            a_map[coord, :] = np.maximum(a_map[coord, :], sub_alpha)
            a_map[:, coord] = np.maximum(a_map[:, coord], sub_alpha)
        for coord in (0, 64):
            a_map[coord, :] = peak_alpha
            a_map[:, coord] = peak_alpha
        rgba[..., 3] = a_map
        return rgba

    # technical_cross_tick: seamless fiducial blueprint crosshairs every 32px/64px.
    peak_alpha = 34 if alpha is None else max(1, min(255, int(alpha)))
    dot_alpha = max(6, round(peak_alpha * 0.36))

    rgba[..., 0] = tr
    rgba[..., 1] = tg
    rgba[..., 2] = tb

    a_map = np.zeros((n, n), dtype=np.uint8)
    for y in range(0, n, 16):
        for x in range(0, n, 16):
            a_map[y, x] = dot_alpha

    arm = 4
    for cy in (16, 48, 80, 112):
        for cx in (16, 48, 80, 112):
            is_major = ((cx - 16) % 64 == 0) and ((cy - 16) % 64 == 0)
            tick_a = peak_alpha if is_major else max(10, round(peak_alpha * 0.62))
            cur_arm = arm if is_major else 3
            for d in range(-cur_arm, cur_arm + 1):
                a_map[cy, (cx + d) % n] = tick_a
                a_map[(cy + d) % n, cx] = tick_a
    rgba[..., 3] = a_map
    return rgba


@lru_cache(maxsize=64)
def generate_texture_data_uri(
    texture_kind: TextureKind = "35mm_film_grain",
    *,
    is_light_surface: bool = False,
    tint_hex: str | None = None,
    ink_hex: str | None = None,
    alpha: int | None = None,
    seed: int = 42,
) -> str:
    """Encode a deterministic 128x128 RGBA texture tile as a PNG data-URI."""
    rgba = generate_texture_rgba_array(
        texture_kind,
        is_light_surface=is_light_surface,
        tint_hex=tint_hex or ink_hex,
        alpha=alpha,
        seed=seed,
    )
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG", optimize=False)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def make_grain_data_uri(alpha: int = 16, *, seed: int = 42) -> str:
    """Convenience wrapper for classic 35mm monochrome silver-halide film grain."""
    return generate_texture_data_uri("35mm_film_grain", alpha=alpha, seed=seed)


def build_texture_overlay_css(
    texture_kind: TextureKind = "35mm_film_grain",
    *,
    is_light_surface: bool = False,
    tint_hex: str | None = None,
    alpha: int | None = None,
    opacity: float = 0.72,
    seed: int = 42,
    selector: str = ".ac-texture-layer",
) -> str:
    """Build ready-to-embed CSS rule for a zero-cost pre-baked 128x128 texture overlay."""
    uri = generate_texture_data_uri(
        texture_kind,
        is_light_surface=is_light_surface,
        tint_hex=tint_hex,
        alpha=alpha,
        seed=seed,
    )
    op = max(0.0, min(1.0, float(opacity)))
    return (
        f"{selector} {{ position: absolute; inset: 0; pointer-events: none; "
        f"background-image: url('{uri}'); background-repeat: repeat; "
        f"background-size: {TEXTURE_TILE_SIZE}px {TEXTURE_TILE_SIZE}px; "
        f"opacity: {op:.3f}; }}"
    )


def build_diagonal_hatch_pattern_svg(
    pattern_id: str = "acHatch",
    *,
    stroke_hex: str = "#E05A3A",
    stroke_opacity: float = 0.34,
    spacing: int = 12,
    stroke_width: float = 2.2,
    angle_deg: float = 45.0,
) -> str:
    """Build an editorial SVG diagonal hatch <pattern> definition for ceiling/threshold bands."""
    pid = escape(str(pattern_id or "acHatch").strip())
    s_hex = escape(str(stroke_hex or "#E05A3A").strip())
    step = max(4, int(spacing))
    op = max(0.02, min(1.0, float(stroke_opacity)))
    sw = max(0.5, float(stroke_width))
    ang = float(angle_deg)
    return (
        f'<pattern id="{pid}" width="{step}" height="{step}" '
        f'patternTransform="rotate({ang:.1f} 0 0)" patternUnits="userSpaceOnUse">'
        f'<line x1="0" y1="0" x2="0" y2="{step}" stroke="{s_hex}" '
        f'stroke-opacity="{op:.3f}" stroke-width="{sw:.2f}"/>'
        f"</pattern>"
    )


build_diagonal_hatch_pattern = build_diagonal_hatch_pattern_svg
diagonal_hatch_pattern_svg = build_diagonal_hatch_pattern_svg


__all__ = [
    "ALL_TEXTURE_KINDS",
    "TEXTURE_TILE_SIZE",
    "build_diagonal_hatch_pattern",
    "build_diagonal_hatch_pattern_svg",
    "build_texture_overlay_css",
    "diagonal_hatch_pattern_svg",
    "generate_texture_data_uri",
    "generate_texture_rgba_array",
    "make_grain_data_uri",
]

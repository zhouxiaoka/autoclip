"""OKLab/OKLCH color math, media probing, frame decoding, and photometry classification for Stage 1."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Literal

import numpy as np


def _s1():
    from backend.services.studio.automotion import stage1_profiler as m
    return m


# ---------------------------------------------------------------------------
# Exact Björn Ottosson sRGB <-> OKLab <-> OKLCH Color Mathematics
# ---------------------------------------------------------------------------
def _srgb_channel_to_linear(c: float) -> float:
    c = max(0.0, min(1.0, float(c)))
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_channel_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, float(c)))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def linear_srgb_to_oklab(r_lin: float, g_lin: float, b_lin: float) -> tuple[float, float, float]:
    """Convert linear sRGB [0..1] to Björn Ottosson OKLab (L, a, b)."""
    l_lms = 0.4122214708 * r_lin + 0.5363325363 * g_lin + 0.0514459929 * b_lin
    m_lms = 0.2119034982 * r_lin + 0.6806995451 * g_lin + 0.1073969566 * b_lin
    s_lms = 0.0883024619 * r_lin + 0.2817188376 * g_lin + 0.6299787005 * b_lin

    l_c = math.copysign(abs(l_lms) ** (1.0 / 3.0), l_lms)
    m_c = math.copysign(abs(m_lms) ** (1.0 / 3.0), m_lms)
    s_c = math.copysign(abs(s_lms) ** (1.0 / 3.0), s_lms)

    L = 0.2104542553 * l_c + 0.7936177850 * m_c - 0.0040720468 * s_c
    a = 1.9779984951 * l_c - 2.4285922050 * m_c + 0.4505937099 * s_c
    b = 0.0259040371 * l_c + 0.7827717662 * m_c - 0.8086757660 * s_c
    return L, a, b


def oklab_to_linear_srgb(L: float, a: float, b: float) -> tuple[float, float, float]:
    """Convert OKLab (L, a, b) to linear sRGB (unclamped so gamut checks remain exact)."""
    l_c = L + 0.3963377774 * a + 0.2158037573 * b
    m_c = L - 0.1055613458 * a - 0.0638541728 * b
    s_c = L - 0.0894841775 * a - 1.2914855480 * b

    l_lms = l_c * l_c * l_c
    m_lms = m_c * m_c * m_c
    s_lms = s_c * s_c * s_c

    r_lin = +4.0767416621 * l_lms - 3.3077115913 * m_lms + 0.2309699292 * s_lms
    g_lin = -1.2684380046 * l_lms + 2.6097574011 * m_lms - 0.3413193965 * s_lms
    b_lin = -0.0041960863 * l_lms - 0.7034186147 * m_lms + 1.7076147010 * s_lms
    return r_lin, g_lin, b_lin


def srgb_to_oklch(r: float | int, g: float | int, b: float | int) -> tuple[float, float, float]:
    """Convert sRGB (either ``0.0..1.0`` floats or ``0..255`` ints) to OKLCH ``(L, C, H_deg)``."""
    s1 = _s1()
    if any(isinstance(v, int) and not isinstance(v, bool) for v in (r, g, b)) and max(r, g, b) > 1:
        rf, gf, bf = float(r) / 255.0, float(g) / 255.0, float(b) / 255.0
    elif max(float(r), float(g), float(b)) > 1.0:
        rf, gf, bf = float(r) / 255.0, float(g) / 255.0, float(b) / 255.0
    else:
        rf, gf, bf = float(r), float(g), float(b)

    L, a, b_ok = s1.linear_srgb_to_oklab(
        s1._srgb_channel_to_linear(rf),
        s1._srgb_channel_to_linear(gf),
        s1._srgb_channel_to_linear(bf),
    )
    C = math.hypot(a, b_ok)
    H = (math.degrees(math.atan2(b_ok, a)) + 360.0) % 360.0 if C > 1e-6 else 0.0
    return round(max(0.0, min(1.0, L)), 5), round(max(0.0, C), 5), round(H, 3)


def hex_to_oklch(hex_color: str) -> tuple[float, float, float]:
    """Convert ``#RRGGBB`` hex color string to OKLCH ``(L, C, H_deg)``."""
    s1 = _s1()
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    return s1.srgb_to_oklch(r, g, b)


def oklch_to_hex(L: float, C: float, H: float, *, forbid_extremes: bool = True) -> str:
    """Convert OKLCH ``(L, C, H_deg)`` to ``#RRGGBB`` with gamut-preserving chroma search.

    When ``forbid_extremes=True`` (AutoMotion v8 Design Law 1), pure ``#000000`` and pure
    ``#FFFFFF`` are strictly prevented by clamping ``L`` into ``[0.08, 0.985]``.
    """
    s1 = _s1()
    L_clamped = max(0.08, min(0.985, float(L))) if forbid_extremes else max(0.0, min(1.0, float(L)))
    target_c = max(0.0, float(C))
    rad = math.radians(float(H) % 360.0)
    cos_h, sin_h = math.cos(rad), math.sin(rad)

    def _in_gamut(c_val: float) -> bool:
        rl, gl, bl = s1.oklab_to_linear_srgb(L_clamped, c_val * cos_h, c_val * sin_h)
        return -1e-5 <= rl <= 1.0 + 1e-5 and -1e-5 <= gl <= 1.0 + 1e-5 and -1e-5 <= bl <= 1.0 + 1e-5

    use_c = target_c
    if not _in_gamut(use_c):
        lo, hi = 0.0, use_c
        for _ in range(18):
            mid = 0.5 * (lo + hi)
            if _in_gamut(mid):
                lo = mid
            else:
                hi = mid
        use_c = lo

    rl, gl, bl = s1.oklab_to_linear_srgb(L_clamped, use_c * cos_h, use_c * sin_h)
    r8 = int(round(s1._linear_channel_to_srgb(rl) * 255.0))
    g8 = int(round(s1._linear_channel_to_srgb(gl) * 255.0))
    b8 = int(round(s1._linear_channel_to_srgb(bl) * 255.0))
    if forbid_extremes:
        if r8 == 0 and g8 == 0 and b8 == 0:
            r8, g8, b8 = 16, 16, 18
        elif r8 == 255 and g8 == 255 and b8 == 255:
            r8, g8, b8 = 247, 246, 242
    return f"#{r8:02X}{g8:02X}{b8:02X}"


def _rgb_frames_to_oklab(frames_rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized sRGB uint8 array ``(..., 3)`` -> OKLab ``(L, a, b)`` float32 arrays."""
    srgb = frames_rgb.astype(np.float32) / 255.0
    lin = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]

    l_lms = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m_lms = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s_lms = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b

    l_c = np.cbrt(l_lms)
    m_c = np.cbrt(m_lms)
    s_c = np.cbrt(s_lms)

    L = 0.2104542553 * l_c + 0.7936177850 * m_c - 0.0040720468 * s_c
    a = 1.9779984951 * l_c - 2.4285922050 * m_c + 0.4505937099 * s_c
    b_ok = 0.0259040371 * l_c + 0.7827717662 * m_c - 0.8086757660 * s_c
    return L, a, b_ok


# ---------------------------------------------------------------------------
# Media Probing & Fast Sequential RGB Sampling
# ---------------------------------------------------------------------------
def _probe_video(video_path: Path) -> tuple[int, int, float]:
    s1 = _s1()
    cmd = [
        s1.get_ffprobe_path(),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    out = s1.subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace", timeout=30)
    info = json.loads(out)
    st = (info.get("streams") or [{}])[0]
    w = int(st.get("width") or 1920)
    h = int(st.get("height") or 1080)
    dur = float((info.get("format") or {}).get("duration") or st.get("duration") or 1.0)
    return w, h, round(max(0.2, dur), 3)


def classify_aspect_source(width: int, height: int) -> Literal["native_9_16", "wide_16_9", "square_1_1"]:
    ratio = float(width) / float(max(1, height))
    if ratio < 0.78:
        return "native_9_16"
    if ratio > 1.22:
        return "wide_16_9"
    return "square_1_1"


def _decode_sampled_frames(
    video_path: Path,
    *,
    src_w: int,
    src_h: int,
    duration_sec: float,
    cadence_sec: float = 0.2,
    sample_w: int = 480,
) -> tuple[np.ndarray, list[float]]:
    """Decode entire clip at ``1/cadence_sec`` fps into an ``(N, H_s, W_s, 3)`` RGB uint8 tensor in one pass."""
    s1 = _s1()
    fps = round(1.0 / max(0.05, cadence_sec), 3)
    scale_h = max(64, int(round(src_h * (sample_w / float(max(1, src_w))) / 2.0)) * 2)
    cmd = [
        s1.get_ffmpeg_path(),
        "-hide_banner",
        "-loglevel",
        "error",
        *s1.render_limits.input_args(),
        "-i",
        str(video_path),
        "-vf",
        f"fps={fps},scale={sample_w}:{scale_h}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    res = s1.subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    frame_bytes = sample_w * scale_h * 3
    raw = res.stdout or b""
    n_frames = len(raw) // frame_bytes if frame_bytes > 0 else 0
    if n_frames <= 0:
        # Ultra-short clip fallback: grab single first frame
        cmd_one = [
            s1.get_ffmpeg_path(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={sample_w}:{scale_h}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
        res_one = s1.subprocess.run(cmd_one, capture_output=True, timeout=30, check=False)
        raw_one = res_one.stdout or b""
        if len(raw_one) >= frame_bytes:
            arr = np.frombuffer(raw_one[:frame_bytes], dtype=np.uint8).reshape((1, scale_h, sample_w, 3)).copy()
            return arr, [0.0]
        arr = np.full((1, scale_h, sample_w, 3), 36, dtype=np.uint8)
        return arr, [0.0]

    usable = n_frames * frame_bytes
    arr = np.frombuffer(raw[:usable], dtype=np.uint8).reshape((n_frames, scale_h, sample_w, 3)).copy()
    times = [round(min(duration_sec, i * cadence_sec), 3) for i in range(n_frames)]
    return arr, times


# ---------------------------------------------------------------------------
# Color Temperature & Noise / Texture Classification
# ---------------------------------------------------------------------------
def classify_photometry(
    frames_rgb: np.ndarray,
    *,
    sample_limit: int = 12,
) -> tuple[
    tuple[float, float, float],
    Literal["warm_tungsten", "neutral_studio", "cool_daylight", "high_contrast_stage"],
    Literal["clean_digital", "film_soft", "screen_capture", "outdoor_natural"],
]:
    """Compute ``(dominant_oklch, color_temperature, noise_and_texture)`` from sampled RGB frames."""
    s1 = _s1()
    n = len(frames_rgb)
    idxs = np.linspace(0, max(0, n - 1), num=min(max(1, sample_limit), n), dtype=int)
    sub = frames_rgb[idxs]

    L, a, b_ok = s1._rgb_frames_to_oklab(sub)
    c_map = np.hypot(a, b_ok)

    l_med = float(np.median(L))
    l_std = float(np.std(L))
    l_p05 = float(np.percentile(L, 5))
    l_p95 = float(np.percentile(L, 95))
    dark_frac = float(np.mean(L < 0.22))
    bright_frac = float(np.mean(L > 0.74))

    # Weight chromaticity gently toward mid-lightness ambient pixels so pure black/white clipping doesn't zero hue
    valid_mask = (L > 0.06) & (L < 0.96)
    if np.any(valid_mask):
        weights = np.clip(c_map[valid_mask] + 0.015, 0.015, 0.35)
        a_dom = float(np.average(a[valid_mask], weights=weights))
        b_dom = float(np.average(b_ok[valid_mask], weights=weights))
    else:
        a_dom = float(np.mean(a))
        b_dom = float(np.mean(b_ok))

    c_dom = math.hypot(a_dom, b_dom)
    h_dom = (math.degrees(math.atan2(b_dom, a_dom)) + 360.0) % 360.0 if c_dom > 1e-6 else 0.0
    dominant_oklch = (
        round(max(0.0, min(1.0, l_med)), 4),
        round(max(0.0, c_dom), 4),
        round(h_dom, 2),
    )

    # Color temperature classification
    is_high_contrast = (l_p95 - l_p05 >= 0.58 and l_std >= 0.20) or (dark_frac >= 0.44 and bright_frac >= 0.11)
    if is_high_contrast:
        color_temp: Literal["warm_tungsten", "neutral_studio", "cool_daylight", "high_contrast_stage"] = (
            "high_contrast_stage"
        )
    elif c_dom < 0.018:
        color_temp = "neutral_studio"
    elif (10.0 <= h_dom <= 118.0 or h_dom >= 338.0) and (b_dom >= -0.004 or a_dom >= 0.008):
        color_temp = "warm_tungsten"
    elif 168.0 <= h_dom <= 300.0 and b_dom <= 0.006:
        color_temp = "cool_daylight"
    elif b_dom > 0.012:
        color_temp = "warm_tungsten"
    elif b_dom < -0.012:
        color_temp = "cool_daylight"
    else:
        color_temp = "neutral_studio"

    # Noise & texture classification
    lum = L * 255.0
    dx = np.abs(np.diff(lum, axis=2))
    dy = np.abs(np.diff(lum, axis=1))
    flat_frac = float(np.mean(dx < 0.6) * 0.5 + np.mean(dy < 0.6) * 0.5)
    sharp_step_frac = float(np.mean(dx > 28.0) + np.mean(dy > 28.0))
    # High-frequency Laplacian residual for film grain estimation
    lap = (
        lum[:, 1:-1, 1:-1] * 4.0
        - lum[:, :-2, 1:-1]
        - lum[:, 2:, 1:-1]
        - lum[:, 1:-1, :-2]
        - lum[:, 1:-1, 2:]
    )
    grain_sigma = float(np.median(np.abs(lap))) / 4.0 if lap.size else 0.0
    green_sky_frac = float(
        np.mean((c_map > 0.055) & (((a < -0.02) & (b_ok > 0.02)) | ((b_ok < -0.035) & (L > 0.55))))
    )

    if flat_frac >= 0.68 and sharp_step_frac >= 0.025:
        texture: Literal["clean_digital", "film_soft", "screen_capture", "outdoor_natural"] = "screen_capture"
    elif green_sky_frac >= 0.28 and l_med >= 0.42:
        texture = "outdoor_natural"
    elif grain_sigma >= 2.2:
        texture = "film_soft"
    else:
        texture = "clean_digital"

    return dominant_oklch, color_temp, texture

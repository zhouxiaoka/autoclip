"""Stage 1 — Multimodal Footage & Spatial Profiler for AutoMotion v8.

Analyzes CleanClip footage deterministically offline to produce ``FootageProfile``:
1. Exact linear-sRGB -> OKLab -> OKLCH photometry, ``color_temperature`` & ``noise_and_texture``.
2. Source aspect classification (``native_9_16``, ``wide_16_9``, ``square_1_1``).
3. ``0.2s`` cadence ``FaceTrackSample`` extraction (YuNet ONNX -> OpenCV Haar -> deterministic
   temporal/foreground fallback so ``crown_y``, ``chin_y``, ``area_ratio`` always populate).
4. ``no_overlay_zones`` detection for native charts / text-dense slides / B-roll cutaways.
5. ``speaker_turns`` inference separating ``main_speaker`` from ``interviewer_question``.
"""
from __future__ import annotations

import json
import logging
import math
import re
import statistics
import subprocess
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal

import numpy as np

from backend.services import render_limits
from backend.services.studio import burned_subtitles, framing
from backend.services.studio.automotion.contracts import (
    CaptionCue,
    CleanClipBundle,
    FaceTrackSample,
    FootageProfile,
    SpeakerTurn,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

logger = logging.getLogger(__name__)

_HOST_PREFIX_RE = re.compile(
    r"^(?:>>+\s*|(?:主持人|记者|提问|问|Host|Interviewer|Moderator|Q)\s*[：:]\s*)",
    re.IGNORECASE,
)
_QUESTION_END_RE = re.compile(r"(?:\?|？|(?:吗|呢|对不对|是不是|怎么看|如何看)[”\"」』]?\s*$)")
_INTERVIEW_PROMPT_RE = re.compile(
    r"(?:你觉得|您觉得|你怎么看|您怎么看|你能聊聊|为什么当时|那你当时|what do you think|how did you|why did you|can you explain)",
    re.IGNORECASE,
)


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
    if any(isinstance(v, int) and not isinstance(v, bool) for v in (r, g, b)) and max(r, g, b) > 1:
        rf, gf, bf = float(r) / 255.0, float(g) / 255.0, float(b) / 255.0
    elif max(float(r), float(g), float(b)) > 1.0:
        rf, gf, bf = float(r) / 255.0, float(g) / 255.0, float(b) / 255.0
    else:
        rf, gf, bf = float(r), float(g), float(b)

    L, a, b_ok = linear_srgb_to_oklab(
        _srgb_channel_to_linear(rf),
        _srgb_channel_to_linear(gf),
        _srgb_channel_to_linear(bf),
    )
    C = math.hypot(a, b_ok)
    H = (math.degrees(math.atan2(b_ok, a)) + 360.0) % 360.0 if C > 1e-6 else 0.0
    return round(max(0.0, min(1.0, L)), 5), round(max(0.0, C), 5), round(H, 3)


def hex_to_oklch(hex_color: str) -> tuple[float, float, float]:
    """Convert ``#RRGGBB`` hex color string to OKLCH ``(L, C, H_deg)``."""
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    return srgb_to_oklch(r, g, b)


def oklch_to_hex(L: float, C: float, H: float, *, forbid_extremes: bool = True) -> str:
    """Convert OKLCH ``(L, C, H_deg)`` to ``#RRGGBB`` with gamut-preserving chroma search.

    When ``forbid_extremes=True`` (AutoMotion v8 Design Law 1), pure ``#000000`` and pure
    ``#FFFFFF`` are strictly prevented by clamping ``L`` into ``[0.08, 0.985]``.
    """
    L_clamped = max(0.08, min(0.985, float(L))) if forbid_extremes else max(0.0, min(1.0, float(L)))
    target_c = max(0.0, float(C))
    rad = math.radians(float(H) % 360.0)
    cos_h, sin_h = math.cos(rad), math.sin(rad)

    def _in_gamut(c_val: float) -> bool:
        rl, gl, bl = oklab_to_linear_srgb(L_clamped, c_val * cos_h, c_val * sin_h)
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

    rl, gl, bl = oklab_to_linear_srgb(L_clamped, use_c * cos_h, use_c * sin_h)
    r8 = int(round(_linear_channel_to_srgb(rl) * 255.0))
    g8 = int(round(_linear_channel_to_srgb(gl) * 255.0))
    b8 = int(round(_linear_channel_to_srgb(bl) * 255.0))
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
    cmd = [
        get_ffprobe_path(),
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
    out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace", timeout=30)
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
    fps = round(1.0 / max(0.05, cadence_sec), 3)
    scale_h = max(64, int(round(src_h * (sample_w / float(max(1, src_w))) / 2.0)) * 2)
    cmd = [
        get_ffmpeg_path(),
        "-hide_banner",
        "-loglevel",
        "error",
        *render_limits.input_args(),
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
    res = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    frame_bytes = sample_w * scale_h * 3
    raw = res.stdout or b""
    n_frames = len(raw) // frame_bytes if frame_bytes > 0 else 0
    if n_frames <= 0:
        # Ultra-short clip fallback: grab single first frame
        cmd_one = [
            get_ffmpeg_path(),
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
        res_one = subprocess.run(cmd_one, capture_output=True, timeout=30, check=False)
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
    n = len(frames_rgb)
    idxs = np.linspace(0, max(0, n - 1), num=min(max(1, sample_limit), n), dtype=int)
    sub = frames_rgb[idxs]

    L, a, b_ok = _rgb_frames_to_oklab(sub)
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


# ---------------------------------------------------------------------------
# 0.2s Face Tracking (YuNet -> Haar -> Skin/Foreground -> Temporal Smoothing)
# ---------------------------------------------------------------------------
def _scan_raw_faces_and_busyness(
    frames_rgb: np.ndarray,
) -> tuple[
    list[tuple[float, float, float, float] | None],
    list[bool],
    list[float],
    list[list[tuple[float, float, float]]],
]:
    """Scan ``0.2s`` frames once, returning ``(raw_boxes, real_face_flags, busyness_scores, confident_faces_per_frame)``."""
    n_frames, fh, fw, _ = frames_rgb.shape
    cv2 = framing.load_cv2()
    if cv2 is None:
        try:
            import cv2 as _host_cv2  # type: ignore[no-redef]

            cv2 = _host_cv2
        except Exception:  # noqa: BLE001
            cv2 = None

    yunet_det: Any = None
    haar_det: Any = None
    if cv2 is not None:
        if framing.MODEL.is_file():
            try:
                yunet_det = framing.create_detector(cv2, fw, fh, score=0.52)
            except Exception:  # noqa: BLE001
                yunet_det = None
        try:
            cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            if cascade_path.is_file():
                haar_det = cv2.CascadeClassifier(str(cascade_path))
        except Exception:  # noqa: BLE001
            haar_det = None

    raw_boxes: list[tuple[float, float, float, float] | None] = []
    real_face_flags: list[bool] = []
    busyness_scores: list[float] = []
    confident_faces_per_frame: list[list[tuple[float, float, float]]] = []

    for idx in range(n_frames):
        rgb = frames_rgb[idx]
        gray_f = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
        gx = np.abs(np.diff(gray_f, axis=1))
        gy = np.abs(np.diff(gray_f, axis=0))
        edge_density = float(np.mean(gx > 22.0) * 0.5 + np.mean(gy > 22.0) * 0.5)
        flat_bg = float(np.mean(gx < 1.2))
        busyness_scores.append(round(edge_density * (1.25 if flat_bg > 0.55 else 1.0), 4))

        detected_box: tuple[float, float, float, float] | None = None
        real_hit = False
        frame_conf_faces: list[tuple[float, float, float]] = []

        if cv2 is not None:
            bgr = rgb[..., ::-1].copy()
            if yunet_det is not None:
                try:
                    _, faces = yunet_det.detect(bgr)
                    if faces is not None and len(faces) > 0:
                        for f_row in faces:
                            fx, fw_box = float(f_row[0]), float(f_row[2])
                            fh_box = float(f_row[3])
                            fsc = float(f_row[14]) if len(f_row) > 14 else 1.0
                            if fsc >= 0.70 and fw_box >= fw * 0.036 and fh_box >= fh * 0.036 and fw_box <= fw * 0.75:
                                x0_n = max(0.0, min(1.0, fx / fw))
                                x1_n = max(x0_n + 0.03, min(1.0, (fx + fw_box) / fw))
                                frame_conf_faces.append((x0_n, x1_n, fsc))
                        best = max(
                            faces,
                            key=lambda f: float(f[2]) * float(f[3]) * (float(f[14]) if len(f) > 14 else 1.0),
                        )
                        bx, by, bw, bh = float(best[0]), float(best[1]), float(best[2]), float(best[3])
                        if bw >= fw * 0.03 and bh >= fh * 0.03 and bw <= fw * 0.75:
                            nx = max(0.0, min(0.96, bx / fw))
                            ny = max(0.0, min(0.96, by / fh))
                            nw = max(0.03, min(1.0 - nx, bw / fw))
                            nh = max(0.04, min(1.0 - ny, bh / fh))
                            crown = max(0.0, ny - 0.15 * nh)
                            chin = min(1.0, ny + 1.03 * nh)
                            detected_box = (nx, crown, nw, max(0.04, chin - crown))
                            real_hit = True
                except Exception:  # noqa: BLE001
                    pass

            if detected_box is None and haar_det is not None:
                try:
                    gray_u8 = gray_f.astype(np.uint8)
                    rects = haar_det.detectMultiScale(
                        gray_u8,
                        scaleFactor=1.12,
                        minNeighbors=4,
                        minSize=(max(14, fw // 22), max(14, fh // 22)),
                    )
                    if rects is not None and len(rects) > 0:
                        bx, by, bw, bh = max(rects, key=lambda r: int(r[2]) * int(r[3]))
                        nx = max(0.0, min(0.96, float(bx) / fw))
                        ny = max(0.0, min(0.96, float(by) / fh))
                        nw = max(0.03, min(1.0 - nx, float(bw) / fw))
                        nh = max(0.04, min(1.0 - ny, float(bh) / fh))
                        crown = max(0.0, ny - 0.12 * nh)
                        chin = min(1.0, ny + 1.02 * nh)
                        detected_box = (nx, crown, nw, max(0.04, chin - crown))
                        real_hit = True
                except Exception:  # noqa: BLE001
                    pass

        if detected_box is None:
            detected_box = _detect_skin_or_foreground_head_box(rgb)

        raw_boxes.append(detected_box)
        real_face_flags.append(real_hit)
        confident_faces_per_frame.append(frame_conf_faces)

    return raw_boxes, real_face_flags, busyness_scores, confident_faces_per_frame


def _build_face_track_samples(
    raw_boxes: list[tuple[float, float, float, float] | None],
    times: list[float],
    *,
    framing_crop_track: list[dict[str, Any]] | None = None,
    src_w: int = 1920,
    src_h: int = 1080,
) -> list[FaceTrackSample]:
    """Build shot-segmented ``FaceTrackSample`` list from ``raw_boxes`` and sanitized ``framing_crop_track``."""
    filled_boxes = _interpolate_boxes_within_shots(
        raw_boxes,
        times=times,
        framing_crop_track=framing_crop_track,
        src_w=src_w,
        src_h=src_h,
    )
    samples: list[FaceTrackSample] = []
    for t_val, (bx, by, bw, bh) in zip(times, filled_boxes):
        crown_y = round(max(0.0, min(0.95, by)), 4)
        chin_y = round(max(crown_y + 0.04, min(1.0, by + bh)), 4)
        eff_h = round(chin_y - crown_y, 4)
        eff_w = round(max(0.03, min(1.0 - bx, bw)), 4)
        eff_x = round(max(0.0, min(1.0 - eff_w, bx)), 4)
        area_ratio = round(max(0.001, min(1.0, eff_w * eff_h)), 4)
        samples.append(
            FaceTrackSample(
                t=t_val,
                bbox=(eff_x, crown_y, eff_w, eff_h),
                crown_y=crown_y,
                chin_y=chin_y,
                area_ratio=area_ratio,
            )
        )
    return samples


def _detect_faces_and_busyness(
    frames_rgb: np.ndarray,
    times: list[float],
    *,
    framing_crop_track: list[dict[str, Any]] | None = None,
    src_w: int = 1920,
    src_h: int = 1080,
) -> tuple[list[FaceTrackSample], list[bool], list[float]]:
    """Return ``(face_tracks, raw_face_present_flags, busyness_scores)`` at ``0.2s`` cadence."""
    raw_boxes, real_face_flags, busyness_scores, _ = _scan_raw_faces_and_busyness(frames_rgb)
    samples = _build_face_track_samples(
        raw_boxes,
        times,
        framing_crop_track=framing_crop_track,
        src_w=src_w,
        src_h=src_h,
    )
    return samples, real_face_flags, busyness_scores


def _detect_skin_or_foreground_head_box(rgb: np.ndarray) -> tuple[float, float, float, float] | None:
    """Lightweight deterministic YCbCr skin/foreground blob locator in upper-75% frame."""
    fh, fw, _ = rgb.shape
    roi = rgb[: max(8, int(fh * 0.78)), :, :].astype(np.float32)
    r, g, b = roi[..., 0], roi[..., 1], roi[..., 2]
    cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
    skin = (cr >= 135.0) & (cr <= 178.0) & (cb >= 80.0) & (cb <= 126.0) & (r > 55.0)
    frac = float(np.mean(skin))
    if 0.012 <= frac <= 0.36:
        ys, xs = np.nonzero(skin)
        if len(xs) >= 16:
            x0, x1 = float(np.percentile(xs, 10)) / fw, float(np.percentile(xs, 90)) / fw
            y0, y1 = float(np.percentile(ys, 8)) * (roi.shape[0] / fh) / roi.shape[0], float(np.percentile(ys, 92)) * (roi.shape[0] / fh) / roi.shape[0]
            bw = max(0.08, min(0.45, x1 - x0))
            bh = max(0.12, min(0.50, y1 - y0))
            bx = max(0.0, min(1.0 - bw, (x0 + x1) * 0.5 - bw * 0.5))
            by = max(0.0, min(1.0 - bh, y0))
            return (bx, by, bw, bh)
    return None


def _interpolate_or_default_boxes(
    boxes: list[tuple[float, float, float, float] | None],
) -> list[tuple[float, float, float, float]]:
    default_box = (0.36, 0.18, 0.28, 0.30)
    known = [(i, b) for i, b in enumerate(boxes) if b is not None]
    if not known:
        return [default_box for _ in boxes]

    out: list[tuple[float, float, float, float]] = []
    for i, b in enumerate(boxes):
        if b is not None:
            out.append(b)
            continue
        prev_hits = [( idx, kb) for idx, kb in known if idx < i]
        next_hits = [(idx, kb) for idx, kb in known if idx > i]
        if prev_hits and next_hits:
            i0, b0 = prev_hits[-1]
            i1, b1 = next_hits[0]
            alpha = (i - i0) / float(max(1, i1 - i0))
            out.append(tuple(b0[k] * (1.0 - alpha) + b1[k] * alpha for k in range(4)))  # type: ignore[arg-type]
        elif prev_hits:
            out.append(prev_hits[-1][1])
        else:
            out.append(next_hits[0][1])
    return out


def _active_framing_point(
    t_val: float,
    framing_crop_track: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not framing_crop_track:
        return None
    chosen = framing_crop_track[0]
    for pt in framing_crop_track:
        if float(pt.get("start", 0.0)) <= t_val + 1e-4:
            chosen = pt
        else:
            break
    return chosen


def _interpolate_boxes_within_shots(
    boxes: list[tuple[float, float, float, float] | None],
    *,
    times: list[float],
    framing_crop_track: list[dict[str, Any]] | None = None,
    src_w: int = 1920,
    src_h: int = 1080,
) -> list[tuple[float, float, float, float]]:
    """Fill missing face boxes strictly inside each shot boundary and align to ``framing.auto_frame``."""
    if not boxes:
        return []
    track = list(framing_crop_track or [])
    if not track or not times:
        return _interpolate_or_default_boxes(boxes)

    # Extract hard shot-cut timestamps (ease == 0.0) so x/y NEVER linearly drift across camera cuts
    hard_cuts = sorted(
        float(pt.get("start", 0.0))
        for pt in track
        if float(pt.get("start", 0.0)) > 0.02 and float(pt.get("ease", 0.0) or 0.0) <= 1e-4
    )
    crop_w_frac = min(1.0, (9.0 / 16.0) / max(0.35, float(src_w) / float(max(1, src_h))))

    # Partition sample indices by hard shot cuts
    shot_ranges: list[tuple[int, int]] = []
    seg_start_idx = 0
    cut_ptr = 0
    for idx, t_val in enumerate(times):
        while cut_ptr < len(hard_cuts) and t_val >= hard_cuts[cut_ptr] - 1e-4:
            if idx > seg_start_idx:
                shot_ranges.append((seg_start_idx, idx))
                seg_start_idx = idx
            cut_ptr += 1
    if seg_start_idx < len(times):
        shot_ranges.append((seg_start_idx, len(times)))

    out: list[tuple[float, float, float, float]] = [
        (0.36, 0.18, 0.28, 0.30) for _ in range(len(boxes))
    ]
    for i_lo, i_hi in shot_ranges:
        sub_boxes = boxes[i_lo:i_hi]
        sub_filled = _interpolate_or_default_boxes(sub_boxes)
        had_local_detection = any(b is not None for b in sub_boxes)
        for offset, (bx, by, bw, bh) in enumerate(sub_filled):
            g_idx = i_lo + offset
            pt = _active_framing_point(times[g_idx], track)
            if pt is None:
                out[g_idx] = (bx, by, bw, bh)
                continue
            mode = str(pt.get("mode") or "crop")
            if mode == "fit":
                # In portrait fit mode, the uncropped 16:9 frame occupies the middle vertical band (~0.34..0.65)
                out[g_idx] = (0.36, 0.34, 0.28, 0.31)
                continue
            seg_crop_x = float(pt.get("crop_x", 0.5))
            win_cx = (1.0 - crop_w_frac) * seg_crop_x + 0.5 * crop_w_frac
            raw_b = boxes[g_idx]
            # Snap horizontal center to framing.auto_frame's active speaker window if raw pass missed or hit listener
            if (not had_local_detection) or raw_b is None or abs((bx + 0.5 * bw) - win_cx) > 0.45 * crop_w_frac:
                eff_w = bw if had_local_detection else min(0.24, crop_w_frac * 0.72)
                eff_x = max(0.0, min(1.0 - eff_w, win_cx - 0.5 * eff_w))
                out[g_idx] = (eff_x, by, eff_w, bh)
            else:
                out[g_idx] = (bx, by, bw, bh)
    return out


def _boundary_has_hard_cut(
    t_bound: float,
    frames_rgb: np.ndarray,
    times: list[float],
    *,
    diff_threshold: float = 0.16,
) -> bool:
    """Return True if frames immediately straddling ``t_bound`` exhibit a real camera cut."""
    if len(times) < 2 or len(frames_rgb) < 2:
        return True
    before_idxs = [i for i, t in enumerate(times) if t <= t_bound - 0.03]
    after_idxs = [i for i, t in enumerate(times) if t >= t_bound + 0.03]
    if not before_idxs or not after_idxs:
        return False
    f_prev = frames_rgb[before_idxs[-1]].astype(np.float32)
    f_next = frames_rgb[after_idxs[0]].astype(np.float32)
    mean_diff = float(np.mean(np.abs(f_next - f_prev)) / 255.0)
    return mean_diff >= diff_threshold


def _sanitize_framing_crop_track(
    crop_x: float | None,
    crop_track: list[dict[str, Any]],
    *,
    frames_rgb: np.ndarray | None,
    times: list[float],
    confident_faces_per_frame: list[list[tuple[float, float, float]]],
    width: int,
    height: int,
    duration_sec: float,
    raw_boxes: list[tuple[float, float, float, float] | None] | None = None,
    burned_subtitle_band: tuple[float, float] | None = None,
) -> tuple[float | None, list[dict[str, Any]]]:
    """Eliminate leading/isolated empty-table ``crop`` micro-stubs and edge-sliced ``crop`` boxes.

    When ``burned_subtitle_band`` triggers Stage 4 upper-frame pre-crop (``crop=iw:safe_h:0:0``),
    validates and re-centers ``crop_x`` against the narrowed rendered ``eff_crop_w_frac`` window
    (mapping back via exact inverse ``crop_x`` bijection) so zero faces are sliced after pre-crop zoom.
    """
    if not crop_track or duration_sec <= 0.0:
        return crop_x, crop_track

    track = [dict(pt) for pt in crop_track]
    orig_crop_w_frac = min(1.0, (9.0 / 16.0) / max(0.35, float(width) / float(max(1, height))))
    max_left = max(1e-6, 1.0 - orig_crop_w_frac)

    eff_crop_w_frac = orig_crop_w_frac
    has_precrop_zoom = False
    if burned_subtitle_band is not None and len(burned_subtitle_band) == 2 and width > height and height >= 200:
        band_top = max(0.65, min(0.96, float(burned_subtitle_band[0])))
        safe_top_frac = max(0.75, min(0.86, band_top - 0.018))
        safe_h = max(120, (int(height * safe_top_frac) // 2) * 2)
        chins = [
            float(b[1] + b[3])
            for b in (raw_boxes or [])
            if b is not None and float(b[1] + b[3]) > 0.05
        ]
        rep_chin = float(np.percentile(chins, 95)) if len(chins) >= 4 else (max(chins) if chins else 0.62)
        if rep_chin <= safe_top_frac + 0.02 and safe_h < height:
            eff_crop_w_frac = min(1.0, (9.0 / 16.0) / max(0.35, float(width) / float(max(1, safe_h))))
            has_precrop_zoom = eff_crop_w_frac < orig_crop_w_frac - 1e-6

    def _rendered_bounds(cand_cx: float) -> tuple[float, float]:
        c_clamped = max(0.0, min(1.0, float(cand_cx)))
        if has_precrop_zoom:
            subj_cx = c_clamped * (1.0 - orig_crop_w_frac) + 0.5 * orig_crop_w_frac
            eff_cx = max(
                0.0,
                min(1.0, (subj_cx - 0.5 * eff_crop_w_frac) / max(1e-6, 1.0 - eff_crop_w_frac)),
            )
            cl = (1.0 - eff_crop_w_frac) * eff_cx
            return cl, cl + eff_crop_w_frac
        cl = max_left * c_clamped
        return cl, cl + orig_crop_w_frac

    def _orig_cx_for_eff_left(eff_left: float) -> float:
        if has_precrop_zoom:
            eff_l = max(0.0, min(1.0 - eff_crop_w_frac, float(eff_left)))
            desired_subj_cx = eff_l + 0.5 * eff_crop_w_frac
            return round(
                max(0.0, min(1.0, (desired_subj_cx - 0.5 * orig_crop_w_frac) / max_left)),
                4,
            )
        return round(max(0.0, min(1.0, float(eff_left) / max_left)), 4)

    # Align 25fps hard-cut timestamps (-21ms) so 25fps -> 30fps PTS rounding at (k - 0.5)/25 never bleeds 1 frame
    for idx in range(1, len(track)):
        s_val = float(track[idx].get("start", 0.0))
        ease_val = float(track[idx].get("ease", 0.0) or 0.0)
        prev_s = float(track[idx - 1].get("start", 0.0))
        if (
            ease_val <= 1e-4
            and s_val > prev_s + 0.08
            and abs(round(s_val * 25.0) - s_val * 25.0) < 1e-3
            and abs(round(s_val * 30.0) - s_val * 30.0) > 1e-3
        ):
            track[idx]["start"] = round(max(prev_s + 0.04, s_val - 0.021), 4)

    def _seg_bounds(i: int) -> tuple[float, float]:
        s_lo = float(track[i].get("start", 0.0))
        s_hi = (
            float(track[i + 1].get("start", duration_sec))
            if i + 1 < len(track)
            else max(s_lo, float(duration_sec))
        )
        return s_lo, s_hi

    req_pad = 0.014 if has_precrop_zoom else 0.008

    def _eval_segment_crop(f_idxs: list[int], cand_cx: float, edge_pad: float = req_pad) -> tuple[int, int]:
        cl, cr = _rendered_bounds(cand_cx)
        lost = 0
        sliced = 0
        for fi in f_idxs:
            f_list = confident_faces_per_frame[fi]
            if not f_list:
                continue
            intact_cnt = 0
            sliced_cnt = 0
            has_strong_src = False
            for fx0, fx1, fsc in f_list:
                if fsc >= 0.74 and (fx1 - fx0) >= 0.04:
                    has_strong_src = True
                is_intact = (fx0 >= cl + edge_pad or fx0 < 0.015) and (fx1 <= cr - edge_pad or fx1 > 0.985)
                if is_intact:
                    intact_cnt += 1
                elif fx1 > cl + 0.004 and fx0 < cr - 0.004:
                    sliced_cnt += 1
            if has_strong_src and intact_cnt == 0:
                lost += 1
            if sliced_cnt > 0:
                sliced += 1
        return lost, sliced

    # Pass A: Absorb short (< 0.90s) leading / isolated 'crop' micro-stubs adjacent to 'fit' with no real cut or 0 intact faces
    for idx in range(len(track)):
        if str(track[idx].get("mode") or "crop") != "crop":
            continue
        s_lo, s_hi = _seg_bounds(idx)
        seg_dur = s_hi - s_lo
        if seg_dur >= 0.90:
            continue
        next_is_fit = idx + 1 < len(track) and str(track[idx + 1].get("mode") or "crop") == "fit"
        prev_is_fit = idx > 0 and str(track[idx - 1].get("mode") or "crop") == "fit"
        if not (next_is_fit or prev_is_fit):
            continue

        f_idxs = [i for i, t in enumerate(times) if s_lo - 0.02 <= t <= s_hi + 0.02]
        lost_stub, _ = _eval_segment_crop(f_idxs, float(track[idx].get("crop_x", 0.5))) if f_idxs else (0, 0)
        no_cut_right = (
            next_is_fit
            and frames_rgb is not None
            and not _boundary_has_hard_cut(s_hi, frames_rgb, times)
        )
        no_cut_left = (
            prev_is_fit
            and frames_rgb is not None
            and not _boundary_has_hard_cut(s_lo, frames_rgb, times)
        )
        if lost_stub > 0 or no_cut_right or no_cut_left:
            track[idx] = {"start": s_lo, "crop_x": 0.5, "mode": "fit"}

    # Pass B: Clamp edge-sliced 'crop' windows or flip impossible multi-face / empty-table 'crop' windows to 'fit'
    for idx in range(len(track)):
        if str(track[idx].get("mode") or "crop") != "crop":
            continue
        s_lo, s_hi = _seg_bounds(idx)
        margin = 0.06 if (s_hi - s_lo) > 0.45 else 0.0
        f_idxs = [
            i
            for i, t in enumerate(times)
            if s_lo + margin <= t <= s_hi - margin and bool(confident_faces_per_frame[i])
        ]
        if not f_idxs:
            continue
        orig_cx = float(track[idx].get("crop_x", 0.5))
        lost0, sliced0 = _eval_segment_crop(f_idxs, orig_cx, edge_pad=req_pad)
        if lost0 == 0 and sliced0 == 0:
            continue

        # Build candidate crop_x positions (fine grid + exact face-centering / margin-clearing anchors in eff_crop_w_frac space)
        cands: list[float] = [round(k / 80.0, 4) for k in range(81)]
        face_centers: list[float] = []
        for fi in f_idxs:
            for fx0, fx1, _ in confident_faces_per_frame[fi]:
                fc = (fx0 + fx1) * 0.5
                face_centers.append(fc)
                mid_left = fc - 0.5 * eff_crop_w_frac
                clear_left = fx0 - (0.018 if has_precrop_zoom else 0.014)
                clear_right = fx1 + (0.018 if has_precrop_zoom else 0.014) - eff_crop_w_frac
                for cl_cand in (mid_left, clear_left, clear_right):
                    cands.append(_orig_cx_for_eff_left(cl_cand))

        uniq_cands = list(set(cands))
        clean_cands = [
            c_val for c_val in uniq_cands if _eval_segment_crop(f_idxs, c_val, edge_pad=req_pad) == (0, 0)
        ]
        if not clean_cands and has_precrop_zoom:
            clean_cands = [
                c_val for c_val in uniq_cands if _eval_segment_crop(f_idxs, c_val, edge_pad=0.008) == (0, 0)
            ]
        if clean_cands:
            if has_precrop_zoom and face_centers:
                med_fc = float(statistics.median(face_centers))
                ideal_cx = _orig_cx_for_eff_left(med_fc - 0.5 * eff_crop_w_frac)
                best_cx = min(clean_cands, key=lambda c_val: abs(c_val - ideal_cx) + 0.15 * abs(c_val - orig_cx))
            else:
                best_cx = min(clean_cands, key=lambda c_val: abs(c_val - orig_cx))
            track[idx]["crop_x"] = round(best_cx, 4)
        elif (
            (has_precrop_zoom and (lost0 >= 1 or sliced0 >= 1))
            or lost0 >= max(1, int(len(f_idxs) * 0.30))
            or sliced0 >= max(1, int(len(f_idxs) * 0.25))
        ):
            track[idx] = {"start": s_lo, "crop_x": 0.5, "mode": "fit"}

    # Pass B2: Absorb short (<= 2.2s) wall-pinned 'crop' islands sandwiched between two 'fit' neighbors
    wall_pin_margin = max(0.3164, orig_crop_w_frac, eff_crop_w_frac) * 0.60
    for idx in range(1, len(track) - 1):
        if str(track[idx].get("mode") or "crop") != "crop":
            continue
        prev_is_fit = str(track[idx - 1].get("mode") or "crop") == "fit"
        next_is_fit = str(track[idx + 1].get("mode") or "crop") == "fit"
        if not (prev_is_fit and next_is_fit):
            continue
        s_lo, s_hi = _seg_bounds(idx)
        seg_dur = s_hi - s_lo
        seg_cx = float(track[idx].get("crop_x", 0.5))
        if seg_dur <= 2.2 + 1e-6 and (seg_cx <= wall_pin_margin or seg_cx >= 1.0 - wall_pin_margin):
            track[idx] = {"start": s_lo, "crop_x": 0.5, "mode": "fit"}

    # Pass C: Coalesce consecutive identical segments
    merged: list[dict[str, Any]] = []
    for pt in track:
        p_mode = str(pt.get("mode") or "crop")
        p_cx = float(pt.get("crop_x", 0.5))
        if merged:
            prev_mode = str(merged[-1].get("mode") or "crop")
            prev_cx = float(merged[-1].get("crop_x", 0.5))
            if (p_mode == "fit" and prev_mode == "fit") or (
                p_mode == "crop" and prev_mode == "crop" and abs(p_cx - prev_cx) < 0.005
            ):
                continue
        merged.append(pt)

    if merged:
        merged[0]["start"] = 0.0
        merged[0].pop("ease", None)
        final_cx = round(float(merged[0].get("crop_x", 0.5)), 4)
        return final_cx, merged
    return crop_x, track


def _run_production_auto_frame(
    video_path: Path,
    *,
    width: int,
    height: int,
    duration_sec: float,
    aspect_source: str,
) -> tuple[float | None, list[dict[str, Any]]]:
    """Run AutoClip's production ``framing.auto_frame`` on non-portrait clips for shot-aware ``crop``/``fit`` tracks."""
    if aspect_source == "native_9_16" or duration_sec < 0.2:
        return None, []
    try:
        from backend.services.studio.models import Draft, Scene

        draft = Draft(
            id="am_v8",
            title="am_v8",
            aspect="portrait",
            layout="crop",
            scenes=[Scene(id="s0", start=0.0, end=max(0.2, round(duration_sec, 3)))],
        )
        res = framing.auto_frame(video_path, draft, width, height)
        scenes = res.get("scenes") or []
        if not scenes:
            return None, []
        sc0 = scenes[0]
        raw_cx = sc0.get("crop_x")
        raw_track = sc0.get("crop_track")
        crop_x = round(float(raw_cx), 4) if raw_cx is not None else None
        crop_track = [dict(pt) for pt in (raw_track or []) if isinstance(pt, dict)]
        return crop_x, crop_track
    except Exception:  # noqa: BLE001
        return None, []


def _merge_time_zones(
    zones: list[tuple[float, float]],
    *,
    duration_sec: float,
    merge_gap_sec: float = 0.35,
) -> list[tuple[float, float]]:
    cleaned = [
        (round(max(0.0, float(s)), 3), round(min(duration_sec, float(e)), 3))
        for s, e in zones
        if float(e) > float(s) + 0.05
    ]
    if not cleaned:
        return []
    cleaned.sort()
    merged: list[tuple[float, float]] = [cleaned[0]]
    for st, ed in cleaned[1:]:
        if st <= merged[-1][1] + merge_gap_sec:
            merged[-1] = (merged[-1][0], round(max(merged[-1][1], ed), 3))
        else:
            merged.append((st, ed))
    return merged


def detect_native_burned_subtitles(
    video_path: str | Path | None = None,
    *,
    frames_rgb: np.ndarray | None = None,
    duration_sec: float = 0.0,
) -> tuple[bool, tuple[float, float] | None]:
    """Detect native burned-in source subtitles and localize ``(top_frac, bottom_frac)`` cleanly.

    Combines ``backend.services.studio.burned_subtitles.detect`` with a bottom-``22%``
    (``y in [0.78, 0.985]``, centered ``x in [0.15, 0.85]``) 2D dynamic outlined-glyph check on
    ``frames_rgb`` so Bilibili/新世相 ``16:9`` hard-subs return ``(True, ~(0.84, 0.96))`` immune
    to stray mid-frame intro graphics, while pure-raw clips return ``(False, None)``.
    """
    bs_found = False
    bs_band: tuple[float, float] | None = None
    if video_path is not None:
        vpath = Path(video_path).expanduser().resolve()
        if vpath.is_file() and duration_sec > 0.0:
            try:
                bs_found, bs_band = burned_subtitles.detect(vpath, duration_sec)
            except Exception:  # noqa: BLE001
                bs_found, bs_band = False, None

    frames_found = False
    row_spans: list[tuple[float, float]] = []
    if frames_rgb is not None and len(frames_rgb) >= 4:
        n_total, sh, sw, _ = frames_rgb.shape
        y0 = max(0, min(sh - 8, int(round(sh * 0.78))))
        y1 = max(y0 + 6, min(sh, int(round(sh * 0.985))))
        x0 = max(0, min(sw - 16, int(round(sw * 0.15))))
        x1 = max(x0 + 16, min(sw, int(round(sw * 0.85))))
        sub_h = y1 - y0
        sub_w = x1 - x0

        lo_idx = int(round(n_total * 0.05))
        hi_idx = max(lo_idx + 1, min(n_total, int(round(n_total * 0.95))))
        span_n = hi_idx - lo_idx
        n_samples = min(20, span_n)
        if n_samples >= 4 and sub_h >= 6 and sub_w >= 24:
            sample_indices = [
                min(n_total - 1, lo_idx + int((i + 0.5) * span_n / n_samples))
                for i in range(n_samples)
            ]
            reach = max(2, min(4, int(round(sw / 210.0))))
            min_row_px = max(6, int(round(sub_w * 0.022)))
            min_frame_px = max(18, int(round(sub_w * sub_h * 0.0036)))
            texty_masks: list[set[int]] = []

            for f_idx in sample_indices:
                patch = frames_rgb[f_idx, y0:y1, x0:x1, :].astype(np.float32)
                gray = 0.299 * patch[..., 0] + 0.587 * patch[..., 1] + 0.114 * patch[..., 2]

                # Outlined glyph strokes: bright pixel adjacent to dark outline/shadow horizontally OR vertically,
                # paired with dense horizontal stroke transitions (>=8) AND compact vertical line height (<=14.5% sh)
                h_pad = np.pad(gray, ((0, 0), (reach, reach)), mode="edge")
                h_min = np.minimum.reduce([h_pad[:, k : k + sub_w] for k in range(2 * reach + 1)])
                v_pad = np.pad(gray, ((reach, reach), (0, 0)), mode="edge")
                v_min = np.minimum.reduce([v_pad[k : k + sub_h, :] for k in range(2 * reach + 1)])

                h_glyph = (gray >= 196.0) & (h_min < 96.0)
                v_glyph = (gray >= 196.0) & (v_min < 96.0)
                glyph = h_glyph | v_glyph
                row_counts = h_glyph.sum(axis=1)
                row_trans = np.count_nonzero(h_glyph[:, 1:] != h_glyph[:, :-1], axis=1)
                hit_rows = np.where((row_counts >= min_row_px) & (row_trans >= 8))[0]

                total_px = int(glyph.sum())
                v_edge_px = int(v_glyph.sum())
                if len(hit_rows) >= 2 and total_px >= min_frame_px and v_edge_px >= min_row_px:
                    r_span_frac = float(hit_rows[-1] - hit_rows[0] + 1) / float(max(1, sh))
                    if r_span_frac <= 0.145:
                        top_f = float(y0 + int(hit_rows[0])) / float(sh)
                        bot_f = float(y0 + int(hit_rows[-1]) + 1) / float(sh)
                        row_spans.append((top_f, bot_f))
                        flat_idx = np.flatnonzero(h_glyph)
                        texty_masks.append(set(int(v) for v in flat_idx))

            if len(texty_masks) >= max(3, int(math.ceil(0.50 * len(sample_indices)))):
                # Collapse consecutive frames holding the same subtitle cue (Jaccard >= 0.72),
                # then require >= 3 distinct changing subtitle states with low cross-cue overlap (< 0.48)
                distinct_cues: list[set[int]] = [texty_masks[0]]
                for m_cur in texty_masks[1:]:
                    same_hold = len(distinct_cues[-1] & m_cur) / max(1, len(distinct_cues[-1] | m_cur))
                    if same_hold < 0.72:
                        distinct_cues.append(m_cur)
                if len(distinct_cues) >= 3:
                    overlaps = [len(a & b) / max(1, len(a | b)) for a, b in pairwise(distinct_cues)]
                    if overlaps and statistics.median(overlaps) < 0.48:
                        frames_found = True

    has_burned = bool(bs_found or frames_found)
    if not has_burned:
        return False, None

    if len(row_spans) >= 3:
        tops = sorted(sp[0] for sp in row_spans)
        bots = sorted(sp[1] for sp in row_spans)
        q20_top = tops[max(0, int(len(tops) * 0.20))]
        q85_bot = bots[min(len(bots) - 1, int(len(bots) * 0.85))]
        band_top = round(max(0.76, min(0.93, q20_top - 0.022)), 4)
        band_bot = round(max(band_top + 0.045, min(0.995, q85_bot + 0.024)), 4)
        return True, (band_top, band_bot)

    if bs_band is not None:
        band_top = round(max(0.76, min(0.93, float(bs_band[0]))), 4)
        band_bot = round(max(band_top + 0.045, min(1.0, float(bs_band[1]))), 4)
        return True, (band_top, band_bot)

    return True, (0.84, 0.96)


def detect_native_wide_graphic_zones(
    video_or_frames: str | Path | np.ndarray,
    *,
    times: list[float] | None = None,
    face_tracks: list[FaceTrackSample] | None = None,
    width: int = 1920,
    height: int = 1080,
    duration_sec: float | None = None,
    cadence_sec: float = 0.25,
    pad_sec: float = 0.30,
) -> list[tuple[float, float]]:
    """Detect ``wide_16_9`` intervals where native banners/lower-thirds/slides cross the ``9:16`` crop margins.

    Inspects the left & right peripheral strips outside the face-centered ``9:16`` crop box
    (``x < crop_left + 0.04`` and ``x > crop_right - 0.04``) for:
    1. High-contrast glyph stroke clusters (dense horizontal gradient spikes with bimodal luminance contrast).
    2. Crisp horizontal graphic banner bars crossing the ``9:16`` crop boundary.
    3. Full-width slide / screen-capture frames extending across peripheral margins.
    """
    if isinstance(video_or_frames, (str, Path)):
        vpath = Path(video_or_frames).expanduser().resolve()
        if not vpath.is_file():
            return []
        width, height, dur = _probe_video(vpath)
        duration_sec = dur if duration_sec is None else duration_sec
        if classify_aspect_source(width, height) != "wide_16_9":
            return []
        frames_rgb, times = _decode_sampled_frames(
            vpath,
            src_w=width,
            src_h=height,
            duration_sec=duration_sec,
            cadence_sec=cadence_sec,
            sample_w=480,
        )
    else:
        frames_rgb = video_or_frames
        if classify_aspect_source(width, height) != "wide_16_9":
            return []
        if duration_sec is None:
            duration_sec = round((len(frames_rgb) * cadence_sec), 3)
        if times is None:
            times = [round(min(duration_sec, i * cadence_sec), 3) for i in range(len(frames_rgb))]

    n_frames = len(frames_rgb)
    if n_frames == 0 or not times:
        return []

    _, sh, sw, _ = frames_rgb.shape
    src_aspect = float(width) / float(max(1, height))
    crop_w_frac = min(1.0, (9.0 / 16.0) / max(0.5, src_aspect))
    band_h = max(4, min(10, int(round(sh * 0.03))))
    kernel = np.ones(band_h, dtype=np.float32) / float(band_h)

    # Stabilize portrait crop center across the clip so two-shot head turns don't sweep peripheral strips over center props
    if face_tracks:
        cxs = sorted(ft.bbox[0] + ft.bbox[2] * 0.5 for ft in face_tracks)
        med_cx = max(0.38, min(0.62, cxs[len(cxs) // 2]))
    else:
        med_cx = 0.5
    crop_left = max(0.0, min(1.0 - crop_w_frac, med_cx - crop_w_frac * 0.5))
    crop_right = min(1.0, crop_left + crop_w_frac)
    # Inspect outer peripheral wings strictly outside the 9:16 portrait crop so centered podcast subtitles do not misfire
    cl_px = max(16, min(sw // 3, int(round(max(0.18, crop_left - 0.05) * sw))))
    cr_px = max(sw - sw // 3, min(sw - 16, int(round(min(0.82, crop_right + 0.05) * sw))))

    l_scores: list[float] = []
    r_scores: list[float] = []
    bar_flags: list[bool] = []
    flat_scores: list[float] = []
    # Exclude top 10% strip so static corner channel bugs/watermarks do not trigger full-clip wide graphic locks
    y0 = min(sh - 12, max(0, int(round(sh * 0.10))))

    for idx in range(n_frames):
        f = frames_rgb[idx, y0:, :, :].astype(np.float32)
        gray = 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]
        left = gray[:, :cl_px]
        right = gray[:, cr_px:]

        # 1. 2D high-contrast glyph stroke energy: requires BOTH horizontal (|dx|) AND vertical (|dy|) stroke
        # transitions inside high-dynamic-range text rows so 1D vertical wooden wall slats (||||||) or mic arms do not fire
        l_rng = (np.percentile(left, 95, axis=1) - np.percentile(left, 5, axis=1)) > 115.0
        r_rng = (np.percentile(right, 95, axis=1) - np.percentile(right, 5, axis=1)) > 115.0
        l_dx = np.mean(np.abs(np.diff(left, axis=1)) > 60.0, axis=1) * l_rng
        r_dx = np.mean(np.abs(np.diff(right, axis=1)) > 60.0, axis=1) * r_rng
        l_dy_pad = np.vstack([np.abs(np.diff(left, axis=0)), np.zeros((1, left.shape[1]), dtype=np.float32)])
        r_dy_pad = np.vstack([np.abs(np.diff(right, axis=0)), np.zeros((1, right.shape[1]), dtype=np.float32)])
        l_dy = np.mean(l_dy_pad > 42.0, axis=1) * l_rng
        r_dy = np.mean(r_dy_pad > 42.0, axis=1) * r_rng
        if len(l_dx) >= band_h:
            lb = float(
                np.max(
                    np.minimum(
                        np.convolve(l_dx, kernel, mode="valid"),
                        np.convolve(l_dy, kernel, mode="valid") * 1.25,
                    )
                )
            )
            rb = float(
                np.max(
                    np.minimum(
                        np.convolve(r_dx, kernel, mode="valid"),
                        np.convolve(r_dy, kernel, mode="valid") * 1.25,
                    )
                )
            )
        else:
            lb = float(np.max(np.minimum(l_dx, l_dy * 1.25)))
            rb = float(np.max(np.minimum(r_dx, r_dy * 1.25)))

        # 2. Digital solid-fill horizontal banner bar crossing both peripheral edges (pixel-flat interior, not wooden tables)
        l_dy_bar = float(np.max(np.mean(np.abs(np.diff(left, axis=0)) > 55.0, axis=1))) if left.shape[0] > 2 else 0.0
        r_dy_bar = float(np.max(np.mean(np.abs(np.diff(right, axis=0)) > 55.0, axis=1))) if right.shape[0] > 2 else 0.0
        l_dig_flat = float(np.max(np.mean(np.abs(np.diff(left, axis=1)) < 0.25, axis=1)))
        r_dig_flat = float(np.max(np.mean(np.abs(np.diff(right, axis=1)) < 0.25, axis=1)))
        has_horiz_bar = (l_dy_bar >= 0.78 and r_dy_bar >= 0.78 and min(l_dig_flat, r_dig_flat) >= 0.78)

        flat_full = float(np.mean(np.abs(np.diff(gray, axis=1)) < 0.8))
        l_scores.append(lb)
        r_scores.append(rb)
        bar_flags.append(has_horiz_bar)
        flat_scores.append(flat_full)

    l_base = float(np.percentile(l_scores, 35))
    r_base = float(np.percentile(r_scores, 35))
    fl_base = float(np.percentile(flat_scores, 25))
    has_bar_jump = sum(bar_flags) < int(n_frames * 0.58)

    frame_hits: list[bool] = []
    for lb, rb, has_bar, fl in zip(l_scores, r_scores, bar_flags, flat_scores):
        max_delta = max(lb - l_base, rb - r_base)
        # Never let static full-clip set props (max_delta < 0.085) trigger superimposed lower-third banners
        is_superimposed_banner = max(lb, rb) >= 0.145 and max_delta >= 0.085
        is_wide_slide = (
            fl >= 0.58
            and max(lb, rb) >= 0.135
            and (max_delta >= 0.075 or (fl - fl_base >= 0.08 and max(lb, rb) >= 0.125) or min(lb, rb) >= 0.145)
        )
        frame_hits.append(bool(is_superimposed_banner or is_wide_slide or (has_bar and has_bar_jump)))

    # Bridge 1-frame micro-flickers before extracting contiguous intervals
    smoothed_hits = list(frame_hits)
    for i in range(1, len(smoothed_hits) - 1):
        if not smoothed_hits[i] and smoothed_hits[i - 1] and smoothed_hits[i + 1]:
            smoothed_hits[i] = True

    step_dt = (times[1] - times[0]) if len(times) >= 2 else cadence_sec
    raw_zones: list[tuple[float, float]] = []
    run_start: float | None = None
    for idx, hit in enumerate(smoothed_hits):
        t_val = times[idx]
        if hit:
            if run_start is None:
                run_start = t_val
        elif run_start is not None:
            end_t = times[idx]
            if end_t - run_start >= max(0.38, step_dt * 1.8):
                raw_zones.append(
                    (
                        max(0.0, run_start - pad_sec),
                        min(duration_sec, end_t + pad_sec),
                    )
                )
            run_start = None

    if run_start is not None:
        end_t = duration_sec
        if end_t - run_start >= max(0.38, step_dt * 1.5):
            raw_zones.append((max(0.0, run_start - pad_sec), duration_sec))

    merged_zones = _merge_time_zones(raw_zones, duration_sec=duration_sec, merge_gap_sec=0.45)
    # Snap near-boundary wide graphics cleanly to 0.0 / duration_sec so final-second charts never flicker back to 9:16
    snapped_zones = [
        (
            0.0 if z0 <= 0.55 else z0,
            round(float(duration_sec), 3) if (float(duration_sec) - z1) <= 0.90 else z1,
        )
        for z0, z1 in merged_zones
    ]
    return _merge_time_zones(snapped_zones, duration_sec=duration_sec, merge_gap_sec=0.45)


def _extract_no_overlay_zones(
    times: list[float],
    real_face_flags: list[bool],
    busyness_scores: list[float],
    *,
    cadence_sec: float,
    duration_sec: float,
    busy_threshold: float = 0.155,
    min_zone_sec: float = 1.0,
) -> list[tuple[float, float]]:
    """Identify contiguous intervals where native charts / slides / text-dense B-roll already occupy the frame."""
    zones: list[tuple[float, float]] = []
    run_start: float | None = None
    had_any_real_face = any(real_face_flags)

    for idx, (t_val, has_face, busy) in enumerate(zip(times, real_face_flags, busyness_scores)):
        # Busy chart/slide cutaway: very high text/edge density AND either no speaker face or ultra-dense screen UI
        is_busy_cutaway = (busy >= busy_threshold and (not has_face if had_any_real_face else busy >= 0.21))
        if is_busy_cutaway:
            if run_start is None:
                run_start = t_val
        else:
            if run_start is not None:
                end_t = round(min(duration_sec, times[idx]), 3)
                if end_t - run_start >= min_zone_sec:
                    zones.append((round(run_start, 3), end_t))
                run_start = None

    if run_start is not None:
        end_t = round(duration_sec, 3)
        if end_t - run_start >= min_zone_sec:
            zones.append((round(run_start, 3), end_t))

    return zones


# ---------------------------------------------------------------------------
# Speaker Turn Inference (main_speaker vs interviewer_question)
# ---------------------------------------------------------------------------
def infer_speaker_turns(
    captions: list[CaptionCue] | None,
    *,
    duration_sec: float,
    face_tracks: list[FaceTrackSample] | None = None,
) -> list[SpeakerTurn]:
    """Infer ``SpeakerTurn`` segments separating ``main_speaker`` from ``interviewer_question``."""
    if not captions:
        return [SpeakerTurn(start=0.0, end=round(duration_sec, 3), role="main_speaker")]

    # Compute median speaker horizontal center to detect two-camera interviewer cuts
    med_cx = 0.5
    if face_tracks:
        cxs = sorted(ft.bbox[0] + ft.bbox[2] * 0.5 for ft in face_tracks)
        med_cx = cxs[len(cxs) // 2]

    raw_turns: list[SpeakerTurn] = []
    in_host_question = False
    for idx, cue in enumerate(captions):
        txt = str(cue.text or "").strip()
        st = round(max(0.0, float(cue.start)), 3)
        ed = round(min(duration_sec, max(st + 0.1, float(cue.end))), 3)

        explicit_host = bool(_HOST_PREFIX_RE.search(txt))
        is_question = bool(_QUESTION_END_RE.search(txt))
        lookback_parts: list[str] = [txt]
        lookback_count = 0
        cur_lb = idx
        while cur_lb > 0 and lookback_count < 3:
            prev_c = captions[cur_lb - 1]
            if (
                float(captions[cur_lb].start) - float(prev_c.end) <= 0.12
                and not _QUESTION_END_RE.search(str(prev_c.text or "").strip())
                and not str(prev_c.text or "").rstrip().endswith(("。", "！", "？", ".", "!", "?"))
            ):
                lookback_parts.insert(0, str(prev_c.text or "").strip())
                lookback_count += 1
                cur_lb -= 1
            else:
                break
        prev_same_sentence = lookback_count > 0
        probe_q_txt = " ".join(lookback_parts)
        has_prompt_phrasing = bool(
            _INTERVIEW_PROMPT_RE.search(probe_q_txt)
            or re.search(r"是你对|你会怎么|你怎么看|会有一种.*感觉吗", probe_q_txt)
        )

        # Check if camera jumped horizontally away from main speaker during this cue
        cue_faces = [ft for ft in (face_tracks or []) if st - 0.1 <= ft.t <= ed + 0.1]
        camera_shifted = False
        if cue_faces:
            cue_cx = sum(ft.bbox[0] + ft.bbox[2] * 0.5 for ft in cue_faces) / len(cue_faces)
            camera_shifted = abs(cue_cx - med_cx) >= 0.20

        cue_dur = ed - st
        next_gap = (float(captions[idx + 1].start) - ed) if idx + 1 < len(captions) else 0.6

        role: Literal["main_speaker", "interviewer_question"] = "main_speaker"
        if explicit_host:
            role = "interviewer_question"
            in_host_question = not is_question and cue_dur <= 4.5
        elif in_host_question and cue_dur <= 4.5:
            role = "interviewer_question"
            if is_question or next_gap >= 0.25:
                in_host_question = False
        elif is_question and (
            has_prompt_phrasing
            or camera_shifted
            or (st <= 6.0 and cue_dur <= 5.5)
            or (cue_dur <= 4.2 and next_gap >= 0.22 and len(txt) <= 24)
        ):
            role = "interviewer_question"
            in_host_question = False
            if prev_same_sentence and raw_turns and raw_turns[-1].role == "main_speaker" and (ed - raw_turns[-1].start) <= 8.5:
                raw_turns[-1] = SpeakerTurn(
                    start=raw_turns[-1].start,
                    end=raw_turns[-1].end,
                    role="interviewer_question",
                )
        else:
            in_host_question = False

        if raw_turns and raw_turns[-1].role == role and st - raw_turns[-1].end <= 0.85:
            raw_turns[-1] = SpeakerTurn(
                start=raw_turns[-1].start,
                end=ed,
                role=role,
            )
        else:
            raw_turns.append(SpeakerTurn(start=st, end=ed, role=role))

    if not raw_turns:
        return [SpeakerTurn(start=0.0, end=round(duration_sec, 3), role="main_speaker")]
    return raw_turns


def run_stage1_profiler(
    clip_or_video: CleanClipBundle | str | Path,
    *,
    captions: list[CaptionCue] | None = None,
    work_dir: str | Path | None = None,
    face_cadence_sec: float = 0.2,
    color_sample_count: int = 12,
) -> FootageProfile:
    """Profile clean footage for OKLCH tone, aspect, ``0.2s`` face safety boxes, busy zones & speaker turns."""
    _ = work_dir  # API compatibility for pipeline callers passing a scratch directory
    if isinstance(clip_or_video, CleanClipBundle):
        video_path = Path(clip_or_video.clean_video_path).expanduser().resolve()
        use_captions = captions if captions is not None else clip_or_video.captions
    else:
        video_path = Path(clip_or_video).expanduser().resolve()
        use_captions = captions

    if not video_path.is_file():
        raise FileNotFoundError(f"Video to profile does not exist: {video_path}")

    width, height, duration_sec = _probe_video(video_path)
    aspect_source = classify_aspect_source(width, height)

    frames_rgb, times = _decode_sampled_frames(
        video_path,
        src_w=width,
        src_h=height,
        duration_sec=duration_sec,
        cadence_sec=face_cadence_sec,
    )
    dominant_oklch, color_temperature, noise_and_texture = classify_photometry(
        frames_rgb,
        sample_limit=color_sample_count,
    )
    raw_crop_x, raw_crop_track = _run_production_auto_frame(
        video_path,
        width=width,
        height=height,
        duration_sec=duration_sec,
        aspect_source=aspect_source,
    )
    raw_boxes, real_face_flags, busyness_scores, confident_faces_per_frame = _scan_raw_faces_and_busyness(
        frames_rgb
    )
    source_has_burned_subtitles, burned_subtitle_band = detect_native_burned_subtitles(
        video_path,
        frames_rgb=frames_rgb,
        duration_sec=duration_sec,
    )
    framing_crop_x, framing_crop_track = _sanitize_framing_crop_track(
        raw_crop_x,
        raw_crop_track,
        frames_rgb=frames_rgb,
        times=times,
        confident_faces_per_frame=confident_faces_per_frame,
        width=width,
        height=height,
        duration_sec=duration_sec,
        raw_boxes=raw_boxes,
        burned_subtitle_band=burned_subtitle_band if source_has_burned_subtitles else None,
    )
    face_tracks = _build_face_track_samples(
        raw_boxes,
        times,
        framing_crop_track=framing_crop_track,
        src_w=width,
        src_h=height,
    )
    wide_graphic_zones = (
        detect_native_wide_graphic_zones(
            frames_rgb,
            times=times,
            face_tracks=face_tracks,
            width=width,
            height=height,
            duration_sec=duration_sec,
            cadence_sec=face_cadence_sec,
        )
        if aspect_source == "wide_16_9"
        else []
    )
    busy_no_overlay = _extract_no_overlay_zones(
        times,
        real_face_flags,
        busyness_scores,
        cadence_sec=face_cadence_sec,
        duration_sec=duration_sec,
    )
    no_overlay_zones = _merge_time_zones(
        busy_no_overlay + wide_graphic_zones,
        duration_sec=duration_sec,
        merge_gap_sec=0.35,
    )
    speaker_turns = infer_speaker_turns(
        use_captions,
        duration_sec=duration_sec,
        face_tracks=face_tracks,
    )

    return FootageProfile(
        width=width,
        height=height,
        duration_sec=duration_sec,
        aspect_source=aspect_source,
        dominant_oklch=dominant_oklch,
        color_temperature=color_temperature,
        noise_and_texture=noise_and_texture,
        face_tracks=face_tracks,
        speaker_turns=speaker_turns,
        no_overlay_zones=no_overlay_zones,
        wide_graphic_zones=wide_graphic_zones,
        framing_crop_x=framing_crop_x,
        framing_crop_track=framing_crop_track,
        source_has_burned_subtitles=source_has_burned_subtitles,
        burned_subtitle_band=burned_subtitle_band,
    )

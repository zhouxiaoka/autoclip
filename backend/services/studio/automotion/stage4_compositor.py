"""Stage 4 Viewer-First Single-Pass Atomic FFmpeg Stage Compositor.

Implements the P_stage(VisualIR, CleanClip) operator for AutoMotion v8:
- Zero pure #000000 letterbox bars: full-bleed 1080x1920 (9:16) face-centered portrait
  auto-reframing from 16:9 / 1:1 / 9:16 sources using FootageProfile.face_tracks, with
  subtle 1.00x -> 1.04x breathing push-in on unbroken talking stretches > 8.0s.
- All 6 Authentic Creator Stage Modes in a Single Atomic Filtergraph:
  1. editorial_strap (0.0-3.2s top masthead avoiding face box, 220ms alpha fade);
  2. in_frame_callout (full-screen speaker preserved, callout docked at top or bottom
     chest zone y <= 1540px so IoU(callout, face_box) == 0);
  3. in_frame_kinetic (full-screen speaker preserved + gentle background contrast vignette
     + frameless negative-space kinetic typography so IoU(kinetic, face_box) == 0);
  4. canvas_corner_pip (full 1080x1920 vertical editorial canvas + shrunk anti-aliased
     rounded live speaker anchor in bottom_right/bottom_left with 3px surface-matched
     border & soft shadow, switching on the exact atomic frame -> 0 double-head frames);
  5. full_canvas_vo (100% full-screen 1080x1920 animation takeover with 180ms crisp fade
     while speaker audio narrates as pure voiceover);
  6. split_stage (specialist mode: Top 1008x970 canvas + Lower 1008x568 native 16:9 window).
- Continuous unbroken bottom short-caption stream (0.0s -> end, y > 1690px) that auto-adapts
  ink/halo contrast on light archival paper full_canvas_vo / canvas_corner_pip stages,
  plus subtle -18dB tactile transition micro-SFX mixed cleanly without clipping speech.
"""
from __future__ import annotations

import functools
import io
import json
import logging
import math
import re
import statistics
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.services import video_encoder
from backend.services.studio import audio, framing
from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CaptionCue,
    CleanClipBundle,
    FootageProfile,
    RenderedCueArtifact,
)
from backend.services.studio.automotion.stage4_composer import (
    CANVAS_H,
    CANVAS_W,
    FONTS_DIR,
    build_editorial_strap_cue,
    render_cue_artifact,
    resolve_pip_reserved_rect_1080x1920,
)
from backend.services.studio.models import CropPoint, Scene
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

logger = logging.getLogger(__name__)

# Exact split_stage geometry in 1080x1920 Viewer-First coordinates
SPLIT_TOP_X = 36
SPLIT_TOP_Y = 84
SPLIT_TOP_W = 1008
SPLIT_TOP_H = 970

SPLIT_SPEAKER_X = 36
SPLIT_SPEAKER_Y = 1084
SPLIT_SPEAKER_W = 1008
SPLIT_SPEAKER_H = 568

# Editorial Cinema 16:9 uncropped safeguard geometry for wide_graphic_zones
WIDE_CINEMA_X = 36
WIDE_CINEMA_Y = 640
WIDE_CINEMA_W = 1008
WIDE_CINEMA_H = 567
_WIDE_CINEMA_STREAM_H = 568  # 567px visible 16:9 + 1px transparent bottom row for 4:2:0 safety


def probe_video_stream(video_path: Path | str) -> tuple[int, int, float]:
    """Return (width, height, duration_sec) of a video file via ffprobe."""
    out = subprocess.check_output(
        [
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
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    info = json.loads(out)
    streams = info.get("streams") or []
    if not streams:
        raise RuntimeError(f"No video stream found in {video_path}")
    st = streams[0]
    dur_raw = (info.get("format") or {}).get("duration") or st.get("duration") or 0.0
    return int(st["width"]), int(st["height"]), max(0.1, round(float(dur_raw), 3))


@functools.lru_cache(maxsize=1)
def _ffmpeg_supports_ass_filter() -> bool:
    try:
        proc = subprocess.run(
            [get_ffmpeg_path(), "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        txt = proc.stdout or ""
        return bool(re.search(r"\bass\b", txt) or re.search(r"\bsubtitles\b", txt))
    except Exception as exc:  # noqa: BLE001
        logger.debug("ffmpeg subtitle filter probe failed (%s)", type(exc).__name__)
        return False


def _extract_face_center_x_frac(sample: Any, src_w: int, src_h: int) -> float:
    b0, b1, b2, b3 = [float(v) for v in sample.bbox]
    is_norm = max(abs(b0), abs(b1), abs(b2), abs(b3)) <= 1.5
    ar = float(getattr(sample, "area_ratio", 0.0) or 0.0)
    if is_norm:
        area_wh = max(0.0, b2) * max(0.0, b3)
        area_xy = max(0.0, b2 - b0) * max(0.0, b3 - b1)
        if ar > 0 and abs(area_xy - ar) + 1e-4 < abs(area_wh - ar) and b2 > b0:
            cx = (b0 + b2) * 0.5
        else:
            cx = b0 + b2 * 0.5
    else:
        if b2 > b0 and ar > 0:
            area_wh = (b2 / src_w) * (b3 / max(1, src_h))
            area_xy = ((b2 - b0) / src_w) * ((b3 - b1) / max(1, src_h))
            if abs(area_xy - ar) + 1e-4 < abs(area_wh - ar):
                cx = ((b0 + b2) * 0.5) / src_w
            else:
                cx = (b0 + b2 * 0.5) / src_w
        else:
            cx = (b0 + b2 * 0.5) / src_w
    return max(0.08, min(0.92, float(cx)))


def _extract_face_center_y_frac(
    footage_profile: FootageProfile | None,
    src_h: int,
    *,
    eff_src_h: int | None = None,
) -> float:
    active_h = max(1, int(eff_src_h or src_h))
    scale_y = float(max(1, src_h)) / float(active_h)
    if footage_profile is None or not footage_profile.face_tracks:
        return max(0.18, min(0.75, 0.36 * scale_y))
    ys: list[float] = []
    for s in footage_profile.face_tracks:
        crown = float(getattr(s, "crown_y", 0.25) or 0.25)
        chin = float(getattr(s, "chin_y", 0.50) or 0.50)
        c_n = crown if crown <= 1.5 else crown / max(1, src_h)
        h_n = chin if chin <= 1.5 else chin / max(1, src_h)
        ys.append(((c_n + h_n) * 0.5) * scale_y)
    return max(0.18, min(0.75, float(statistics.median(ys)))) if ys else max(0.18, min(0.75, 0.36 * scale_y))


def _resolve_burned_subtitle_treatment(
    src_w: int,
    src_h: int,
    footage_profile: FootageProfile | None,
) -> tuple[str, int, int | None]:
    """Determine clean pre-crop (`crop=iw:safe_h:0:0`) or feathered blur mask when 16:9 source carries burned subtitles."""
    if footage_profile is None or not bool(getattr(footage_profile, "source_has_burned_subtitles", False)):
        return ("none", src_h, None)
    is_wide = (src_w > src_h) or getattr(footage_profile, "aspect_source", "") == "wide_16_9"
    if not is_wide or src_h < 200:
        return ("none", src_h, None)

    raw_band = getattr(footage_profile, "burned_subtitle_band", None)
    if raw_band is not None and len(raw_band) == 2:
        band_top = float(raw_band[0])
    else:
        band_top = 0.84

    if band_top > 1.5:
        band_top = band_top / float(max(1, src_h))
    band_top = max(0.65, min(0.96, band_top))
    safe_top_frac = max(0.75, min(0.86, band_top - 0.018))
    safe_h = max(120, (int(src_h * safe_top_frac) // 2) * 2)

    chins: list[float] = []
    for s in list(getattr(footage_profile, "face_tracks", None) or []):
        cr = float(getattr(s, "crown_y", 0.0) or 0.0)
        ch = float(getattr(s, "chin_y", 0.0) or 0.0)
        cr_n = cr if cr <= 1.5 else cr / float(max(1, src_h))
        ch_n = ch if ch <= 1.5 else ch / float(max(1, src_h))
        # Ignore synthetic portrait-fit band placeholders (0.34..0.65)
        if abs(cr_n - 0.34) < 0.015 and abs(ch_n - 0.65) < 0.015:
            continue
        if ch_n > 0.05:
            chins.append(ch_n)

    rep_chin = float(np.percentile(chins, 95)) if len(chins) >= 4 else (max(chins) if chins else 0.62)
    if rep_chin <= safe_top_frac + 0.02 and safe_h < src_h:
        return ("precrop", safe_h, None)

    mask_top_frac = max(0.70, min(0.94, band_top - 0.015))
    mask_y = max(0, min(src_h - 16, (int(src_h * mask_top_frac) // 2) * 2))
    return ("blur_mask", src_h, mask_y)


def _remap_crop_x_for_precrop_height(
    crop_x: float,
    *,
    src_w: int,
    orig_src_h: int,
    eff_src_h: int,
) -> float:
    """Remap horizontal `crop_x` when source height is pre-cropped so speaker face center stays 0.0px invariant."""
    if eff_src_h >= orig_src_h or src_w <= 0 or orig_src_h <= 0 or eff_src_h <= 0:
        return max(0.0, min(1.0, round(float(crop_x), 4)))
    orig_frac = framing.window_fraction(src_w, orig_src_h, CANVAS_W, CANVAS_H)
    eff_frac = framing.window_fraction(src_w, eff_src_h, CANVAS_W, CANVAS_H)
    subj_cx = float(crop_x) * (1.0 - orig_frac) + orig_frac * 0.5
    return round(framing.crop_x_for_center(subj_cx, eff_frac), 4)


def _refine_dark_studio_cut_points(
    base_video: Path | None,
    pts: list[CropPoint],
    duration_sec: float,
    target_fps: int,
) -> list[CropPoint]:
    """Snap `ease > 0` speaker-switch points to exact hard-cut frames when dark studio curtains hid the cut from whole-frame `scene > 0.3`."""
    if base_video is None or not base_video.is_file() or len(pts) <= 1:
        return pts

    refined = list(pts)
    thumb_w, thumb_h = 160, 90
    frame_bytes = thumb_w * thumb_h

    for idx in range(1, len(refined)):
        prev_pt = refined[idx - 1]
        cur_pt = refined[idx]
        if cur_pt.ease <= 0.0 or abs(cur_pt.crop_x - prev_pt.crop_x) < 0.12:
            continue
        t0 = max(prev_pt.start + 0.20, cur_pt.start - 1.25)
        t1 = min(duration_sec, cur_pt.start + 0.08)
        if t1 - t0 < 0.25:
            continue
        try:
            raw = subprocess.check_output(
                [
                    get_ffmpeg_path(),
                    "-v",
                    "error",
                    "-ss",
                    f"{t0:.3f}",
                    "-t",
                    f"{t1 - t0:.3f}",
                    "-i",
                    str(base_video),
                    "-an",
                    "-vf",
                    f"fps={target_fps},scale={thumb_w}:{thumb_h}",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "pipe:1",
                ],
                timeout=15,
            )
        except Exception:  # noqa: BLE001
            continue
        n_f = len(raw) // frame_bytes
        if n_f < 4:
            continue
        frames = np.frombuffer(raw[: n_f * frame_bytes], dtype=np.uint8).reshape((n_f, thumb_h, thumb_w)).astype(np.int16)
        diffs = np.abs(frames[1:] - frames[:-1])
        p90 = [float(np.percentile(diffs[i], 90)) for i in range(n_f - 1)]
        med = max(1.0, float(statistics.median(p90)))
        peak_i = int(np.argmax(p90))
        peak_val = p90[peak_i]
        if peak_val >= 48.0 and (peak_val / med) >= 5.5:
            cut_ts = max(prev_pt.start + 0.04, min(duration_sec - 0.01, round(t0 + (peak_i + 1) / float(target_fps), 3)))
            refined[idx] = cur_pt.model_copy(update={"start": cut_ts, "ease": 0.0})
    return refined


def _build_portrait_framing_scene(
    src_w: int,
    src_h: int,
    duration_sec: float,
    footage_profile: FootageProfile | None,
    *,
    eff_src_h: int | None = None,
    base_video: Path | None = None,
    target_fps: int = 30,
) -> tuple[Scene, float]:
    """Build shot-segmented Studio Scene (with on_cut_frames) from FootageProfile.framing_crop_track.

    Never runs continuous cross-cut EMA smoothing: jumps instantaneously at hard camera cuts
    and defaults wide 16:9 clips with empty framing_crop_track (0 faces) to `mode='fit'`.
    """
    active_h = max(1, int(eff_src_h or src_h))
    sc_end = max(0.2, round(float(duration_sec), 3))
    target_ar = CANVAS_W / float(CANVAS_H)
    src_ar = src_w / float(active_h)

    if src_ar <= target_ar + 0.01:
        return (
            Scene(
                id="s0",
                start=0.0,
                end=sc_end,
                crop_x=0.5,
                crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", ease=0.0)],
            ),
            0.5,
        )

    raw_track = list(getattr(footage_profile, "framing_crop_track", None) or []) if footage_profile is not None else []
    raw_cx = getattr(footage_profile, "framing_crop_x", None) if footage_profile is not None else None

    if raw_track:
        by_start: dict[float, CropPoint] = {}
        for item in raw_track:
            if isinstance(item, dict):
                st_raw = float(item.get("start", 0.0) or 0.0)
                cx_raw = item.get("crop_x", 0.5)
                mode_raw = str(item.get("mode", "crop") or "crop")
                ease_raw = float(item.get("ease", 0.0) or 0.0)
            else:
                st_raw = float(getattr(item, "start", 0.0) or 0.0)
                cx_raw = getattr(item, "crop_x", 0.5)
                mode_raw = str(getattr(item, "mode", "crop") or "crop")
                ease_raw = float(getattr(item, "ease", 0.0) or 0.0)
            st = max(0.0, min(sc_end - 0.001, round(st_raw, 3)))
            cx = max(0.0, min(1.0, round(float(0.5 if cx_raw is None else cx_raw), 4)))
            mode_lit = "fit" if mode_raw == "fit" else "crop"
            ease = max(0.0, min(2.0, round(ease_raw, 3)))
            by_start[st] = CropPoint(start=st, crop_x=cx, mode=mode_lit, ease=ease)

        pts = [by_start[k] for k in sorted(by_start)]
        if pts[0].start > 0.0:
            pts.insert(0, CropPoint(start=0.0, crop_x=pts[0].crop_x, mode=pts[0].mode, ease=0.0))
        else:
            pts[0] = pts[0].model_copy(update={"ease": 0.0})
        pts = _refine_dark_studio_cut_points(base_video, pts, sc_end, target_fps)
        if active_h < src_h:
            pts = [
                pt.model_copy(
                    update={
                        "crop_x": _remap_crop_x_for_precrop_height(
                            pt.crop_x,
                            src_w=src_w,
                            orig_src_h=src_h,
                            eff_src_h=active_h,
                        )
                    }
                )
                if pt.mode == "crop"
                else pt
                for pt in pts
            ]
        fb_cx_orig = max(0.0, min(1.0, float(raw_cx))) if raw_cx is not None else pts[0].crop_x
        fb_cx = (
            _remap_crop_x_for_precrop_height(fb_cx_orig, src_w=src_w, orig_src_h=src_h, eff_src_h=active_h)
            if (active_h < src_h and raw_cx is not None)
            else fb_cx_orig
        )
        scene = Scene(id="s0", start=0.0, end=sc_end, crop_x=fb_cx, crop_track=pts)
        return framing.on_cut_frames(scene), fb_cx

    if raw_cx is not None:
        fb_cx = _remap_crop_x_for_precrop_height(
            max(0.0, min(1.0, float(raw_cx))),
            src_w=src_w,
            orig_src_h=src_h,
            eff_src_h=active_h,
        )
        return (
            Scene(
                id="s0",
                start=0.0,
                end=sc_end,
                crop_x=fb_cx,
                crop_track=[CropPoint(start=0.0, crop_x=fb_cx, mode="crop", ease=0.0)],
            ),
            fb_cx,
        )

    if footage_profile is not None and footage_profile.face_tracks:
        # Step-segmented fallback for synthetic unit-test FootageProfile fixtures (0 cross-cut EMA!)
        port_frac = framing.window_fraction(src_w, active_h, CANVAS_W, CANVAS_H)
        ordered = sorted(footage_profile.face_tracks, key=lambda s: float(s.t))
        cur_cx = round(framing.crop_x_for_center(_extract_face_center_x_frac(ordered[0], src_w, src_h), port_frac), 4)
        pts_fb = [CropPoint(start=0.0, crop_x=cur_cx, mode="crop", ease=0.0)]
        for s in ordered[1:]:
            cand_cx = round(framing.crop_x_for_center(_extract_face_center_x_frac(s, src_w, src_h), port_frac), 4)
            if abs(cand_cx - cur_cx) >= framing.MIN_JUMP:
                st = max(0.001, min(sc_end - 0.001, round(float(s.t), 3)))
                if st > pts_fb[-1].start + 0.01:
                    pts_fb.append(CropPoint(start=st, crop_x=cand_cx, mode="crop", ease=0.0))
                    cur_cx = cand_cx
        scene_fb = Scene(id="s0", start=0.0, end=sc_end, crop_x=pts_fb[0].crop_x, crop_track=pts_fb)
        return framing.on_cut_frames(scene_fb), pts_fb[0].crop_x

    # Wide 16:9 clip with empty framing_crop_track (0 faces in entire clip) -> safe `mode="fit"` over blurred backdrop
    return (
        Scene(
            id="s0",
            start=0.0,
            end=sc_end,
            crop_x=0.5,
            crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="fit", ease=0.0)],
        ),
        0.5,
    )


def _adapt_framing_layout_filter(
    scene: Scene,
    fallback_cx: float,
    in_label: str,
    out_label: str,
    tint_hex: str,
) -> str:
    """Invoke production `framing.layout_filter` with namespaced pads and zero-#000000 tinted `fit` backdrop."""
    raw_chain = framing.layout_filter(scene, fallback_cx, CANVAS_W, CANVAS_H)
    if not raw_chain.startswith("[0:v]") or not raw_chain.endswith("[base]"):
        raise RuntimeError(f"Unexpected framing.layout_filter structure: {raw_chain!r}")
    chain = in_label + raw_chain[len("[0:v]") : -len("[base]")] + out_label
    chain = chain.replace(
        "[bg2];",
        f",drawbox=x=0:y=0:w={CANVAS_W}:h={CANVAS_H}:color={tint_hex}@0.50:t=fill,"
        f"format=yuv420p,lutyuv=y='max(val,24)'[af_bg2];",
    )
    for src_pad, dst_pad in (
        ("[c]", "[af_c]"),
        ("[bg]", "[af_bg]"),
        ("[fg]", "[af_fg]"),
        ("[cropped]", "[af_cropped]"),
        ("[bg2]", "[af_bg2]"),
        ("[fg2]", "[af_fg2]"),
        ("[fitted]", "[af_fitted]"),
    ):
        chain = chain.replace(src_pad, dst_pad)
    return chain


def _build_corner_pip_crop_filter(
    src_w: int,
    src_h: int,
    pw: int,
    ph: int,
    portrait_scene: Scene,
    fallback_cx: float,
    footage_profile: FootageProfile | None,
    *,
    orig_src_h: int | None = None,
) -> str:
    """Build shot-segmented corner speaker crop filter jumping instantaneously on cuts (0 cross-cut EMA)."""
    if src_w >= src_h:
        pip_scale_h = max(ph + 36, int(round((ph * 1.28) / 2.0)) * 2)
        pip_scale_w = max(pw + 12, int(round((pip_scale_h * (src_w / float(max(1, src_h)))) / 2.0)) * 2)
    else:
        pip_scale_w = max(pw + 16, int(round((pw * 1.26) / 2.0)) * 2)
        pip_scale_h = max(ph + 16, int(round((pip_scale_w * (src_h / float(max(1, src_w)))) / 2.0)) * 2)

    port_frac = framing.window_fraction(src_w, src_h, CANVAS_W, CANVAS_H)
    pip_frac = min(1.0, pw / float(max(1, pip_scale_w)))

    def _port_to_pip_cx(cx_port: float) -> float:
        subj_cx = float(cx_port) * (1.0 - port_frac) + port_frac * 0.5
        return round(framing.crop_x_for_center(subj_cx, pip_frac), 4)

    raw_pts = list(portrait_scene.crop_track or [])
    crop_anchors = [(idx, pt.crop_x) for idx, pt in enumerate(raw_pts) if pt.mode == "crop"]
    pip_pts: list[CropPoint] = []
    for idx, pt in enumerate(raw_pts):
        if pt.mode == "crop" or not crop_anchors:
            eff_cx = pt.crop_x
            eff_ease = pt.ease
        else:
            _, eff_cx = min(crop_anchors, key=lambda pair: abs(pair[0] - idx))
            eff_ease = 0.0
        pip_pts.append(
            CropPoint(
                start=pt.start,
                crop_x=_port_to_pip_cx(eff_cx),
                mode="crop",
                ease=eff_ease,
            )
        )

    fb_pip = _port_to_pip_cx(crop_anchors[0][1] if crop_anchors else fallback_cx)
    pip_scene = Scene(
        id="spip",
        start=portrait_scene.start,
        end=portrait_scene.end,
        crop_x=fb_pip,
        crop_track=pip_pts or None,
    )
    pip_x_expr = framing.crop_expression(pip_scene, fb_pip)
    cy_frac = _extract_face_center_y_frac(footage_profile, int(orig_src_h or src_h), eff_src_h=src_h)
    pip_crop_y = max(0, min(pip_scale_h - ph, int(round(cy_frac * pip_scale_h - ph * 0.42))))
    return f"scale={pip_scale_w}:{pip_scale_h},crop={pw}:{ph}:x='(iw-ow)*{pip_x_expr}':y={pip_crop_y},setsar=1,format=rgba"


def _compute_unbroken_portrait_stretches(
    duration_sec: float,
    split_windows: list[tuple[float, float]],
    *,
    min_stretch_sec: float = 8.0,
) -> list[tuple[float, float]]:
    """Return full-screen portrait stretches [a, b] longer than min_stretch_sec (> 8.0s)."""
    merged: list[list[float]] = []
    for s, e in sorted(split_windows):
        cs, ce = max(0.0, float(s)), min(duration_sec, float(e))
        if ce <= cs:
            continue
        if merged and cs <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], ce)
        else:
            merged.append([cs, ce])

    stretches: list[tuple[float, float]] = []
    cursor = 0.0
    for cs, ce in merged:
        if cs - cursor > min_stretch_sec:
            stretches.append((round(cursor, 3), round(cs, 3)))
        cursor = max(cursor, ce)
    if duration_sec - cursor > min_stretch_sec:
        stretches.append((round(cursor, 3), round(duration_sec, 3)))
    return stretches


def _resolve_wide_graphic_windows(
    raw_zones: list[tuple[float, float]],
    split_windows: list[tuple[float, float]],
    duration_sec: float,
    *,
    min_dur_sec: float = 0.10,
) -> list[tuple[float, float]]:
    """Merge wide_graphic_zones and subtract split_stage windows so wide 16:9 safeguard activates cleanly outside split_stage."""
    merged_wg: list[list[float]] = []
    for raw_pair in sorted(raw_zones, key=lambda z: float(z[0])):
        if len(raw_pair) < 2:
            continue
        ws = max(0.0, float(raw_pair[0]))
        we = min(duration_sec, float(raw_pair[1]))
        if we <= ws + min_dur_sec:
            continue
        if merged_wg and ws <= merged_wg[-1][1] + 0.08:
            merged_wg[-1][1] = max(merged_wg[-1][1], we)
        else:
            merged_wg.append([ws, we])

    if not merged_wg:
        return []

    remaining = [(pair[0], pair[1]) for pair in merged_wg]
    for ss, se in sorted(split_windows):
        next_rem: list[tuple[float, float]] = []
        for ws, we in remaining:
            if se <= ws or ss >= we:
                next_rem.append((ws, we))
                continue
            if ss - ws >= min_dur_sec:
                next_rem.append((ws, ss))
            if we - se >= min_dur_sec:
                next_rem.append((se, we))
        remaining = next_rem
    return [(round(ws, 3), round(we, 3)) for ws, we in remaining if we - ws >= min_dur_sec]


def _oklch_to_srgb_bytes(l_val: float, c_val: float, h_deg: float) -> tuple[int, int, int]:
    """Convert OKLCH (L in 0..1, C >= 0, H in degrees) to clamped 8-bit sRGB tuple."""
    rad = math.radians(float(h_deg))
    a = float(c_val) * math.cos(rad)
    b = float(c_val) * math.sin(rad)

    l_ = float(l_val) + 0.3963377774 * a + 0.2158037573 * b
    m_ = float(l_val) - 0.1055613458 * a - 0.0638541728 * b
    s_ = float(l_val) - 0.0894841775 * a - 1.2914855480 * b

    l3, m3, s3 = l_ * l_ * l_, m_ * m_ * m_, s_ * s_ * s_
    r_lin = +4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3
    g_lin = -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3
    b_lin = -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3

    def _encode(x: float) -> int:
        xc = max(0.0, min(1.0, x))
        srgb = 12.92 * xc if xc <= 0.0031308 else 1.055 * (xc ** (1.0 / 2.4)) - 0.055
        return max(24, min(72, round(srgb * 255.0)))

    return (_encode(r_lin), _encode(g_lin), _encode(b_lin))
def _build_breathing_zoom_filter(stretches: list[tuple[float, float]]) -> str:
    """Build subtle 1.00x -> 1.04x breathing push-in on unbroken talking stretches > 8.0s."""
    if not stretches:
        return "null"
    expr = "1.0"
    for a, b in reversed(stretches):
        span = max(0.5, b - a)
        seg = f"(1.0+0.04*(0.5-0.5*cos(PI*(t-{a:.3f})/{span:.3f})))"
        expr = f"if(between(t,{a:.3f},{b:.3f}),{seg},{expr})"
    return (
        f"scale=w='trunc({CANVAS_W}*{expr}/2)*2':h='trunc({CANVAS_H}*{expr}/2)*2':eval=frame,"
        f"crop={CANVAS_W}:{CANVAS_H}:(iw-{CANVAS_W})/2:(ih-{CANVAS_H})/2,setsar=1"
    )


def _resolve_ambient_tint_hex(
    art_direction: ArtDirectionSpec | None,
    footage_profile: FootageProfile | None,
) -> str:
    """Select OKLCH color-matched editorial ambient backdrop veil hex (never pure #000000)."""
    temp = getattr(footage_profile, "color_temperature", "warm_tungsten") if footage_profile else "warm_tungsten"
    if art_direction is not None and art_direction.surface_bg_hex:
        h = art_direction.surface_bg_hex.strip().lstrip("#")
        if len(h) == 6:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            if art_direction.is_light_surface or (0.299 * r + 0.587 * g + 0.114 * b) > 95:
                return "0x202A34" if temp == "cool_daylight" else "0x2B231D"
            return f"0x{min(64, max(28, r + 10)):02X}{min(60, max(25, g + 8)):02X}{min(64, max(23, b + 7)):02X}"
    dom_oklch = getattr(footage_profile, "dominant_oklch", None) if footage_profile is not None else None
    if isinstance(dom_oklch, (tuple, list)) and len(dom_oklch) == 3:
        _, dom_c, dom_h = float(dom_oklch[0]), float(dom_oklch[1]), float(dom_oklch[2])
        if dom_c > 0.004:
            or_r, or_g, or_b = _oklch_to_srgb_bytes(0.26, min(0.045, max(0.014, dom_c)), dom_h)
            return f"0x{or_r:02X}{or_g:02X}{or_b:02X}"
    if temp == "cool_daylight":
        return "0x1F2832"
    if temp == "high_contrast_stage":
        return "0x26201C"
    return "0x2A221C"


def _write_tactile_sfx_wav(wav_path: Path, sample_rate: int = 48000) -> Path:
    """Synthesize a -18dB (peak ~0.125) warm editorial paper/film transition micro-SFX."""
    dur = 0.18
    n = int(round(dur * sample_rate))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(808)
    # Soft warm low-mid thump + subtle filtered paper rustle, strictly capped at -18.06 dBFS (0.125)
    sweep = np.sin(2.0 * np.pi * (170.0 + 190.0 * (t / dur)) * t) * np.exp(-19.0 * t)
    rustle_raw = rng.normal(0.0, 1.0, size=n)
    kernel = np.ones(7, dtype=np.float64) / 7.0
    rustle = np.convolve(rustle_raw, kernel, mode="same") * np.exp(-26.0 * t)
    env = np.sin(np.pi * np.clip(t / dur, 0.0, 1.0)) ** 0.65
    sig = (0.76 * sweep + 0.24 * rustle) * env
    peak = float(np.max(np.abs(sig))) or 1.0
    sig = (sig / peak) * 0.125  # -18.06 dBFS peak
    pcm = np.clip(np.round(sig * 32767.0), -32767, 32767).astype(np.int16)
    stereo = np.column_stack([pcm, pcm]).ravel()
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(stereo.tobytes())
    return wav_path


def _write_speaker_window_mask(mask_path: Path) -> Path:
    mk = Image.new("L", (SPLIT_SPEAKER_W, SPLIT_SPEAKER_H), 0)
    ImageDraw.Draw(mk).rounded_rectangle(
        [0, 0, SPLIT_SPEAKER_W - 1, SPLIT_SPEAKER_H - 1],
        radius=6,
        fill=255,
    )
    mk.save(mask_path)
    return mask_path


def _write_wide_cinema_mask(mask_path: Path) -> Path:
    """Write 1008x568 grayscale mask with exact 1008x567 active 16:9 rounded window + 1px transparent bottom pad."""
    mk = Image.new("L", (WIDE_CINEMA_W, _WIDE_CINEMA_STREAM_H), 0)
    ImageDraw.Draw(mk).rounded_rectangle(
        [0, 0, WIDE_CINEMA_W - 1, WIDE_CINEMA_H - 1],
        radius=6,
        fill=255,
    )
    mk.save(mask_path)
    return mask_path


_PIP_SHADOW_PAD = 14


def _hex_to_rgb_safe(hex_str: str | None, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    h = str(hex_str or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return fallback
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return fallback


def _srgb_rel_lum(rgb: tuple[int, int, int]) -> float:
    def _c(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _c(rgb[0]) + 0.7152 * _c(rgb[1]) + 0.0722 * _c(rgb[2])


def _is_artifact_light_surface(art: RenderedCueArtifact, art_direction: ArtDirectionSpec | None) -> bool:
    """Detect whether a full_canvas_vo / canvas_corner_pip artifact uses a light editorial paper surface."""
    m = re.search(
        r"\.ac-(?:full-vo|corner-pip)-sheet\s*\{[^}]*background-color\s*:\s*(#[0-9a-fA-F]{3,6})",
        art.html_code or "",
        flags=re.DOTALL,
    )
    if not m:
        m = re.search(r"--ac-bg\s*:\s*(#[0-9a-fA-F]{3,6})", art.html_code or "")
    if m:
        return _srgb_rel_lum(_hex_to_rgb_safe(m.group(1), (24, 21, 19))) > 0.42
    return bool(art_direction is not None and art_direction.is_light_surface)


def _write_corner_pip_mask_and_decor(
    tmp_dir: Path,
    pw: int,
    ph: int,
    art_direction: ArtDirectionSpec | None,
    is_light_canvas: bool,
) -> tuple[Path, Path]:
    """Write 4x anti-aliased rounded PiP alpha mask + combined outer soft shadow & 3px surface-matched border PNG."""
    tag = f"{pw}x{ph}_{'light' if is_light_canvas else 'dark'}"
    mask_path = tmp_dir / f"corner_pip_mask_{tag}.png"
    decor_path = tmp_dir / f"corner_pip_decor_{tag}.png"
    if mask_path.is_file() and decor_path.is_file():
        return mask_path, decor_path

    ss = 4
    radius = 18
    hi_mask = Image.new("L", (pw * ss, ph * ss), 0)
    ImageDraw.Draw(hi_mask).rounded_rectangle(
        [0, 0, pw * ss - 1, ph * ss - 1],
        radius=radius * ss,
        fill=255,
    )
    lo_mask = hi_mask.resize((pw, ph), Image.Resampling.LANCZOS)
    lo_mask.save(mask_path)

    pad = _PIP_SHADOW_PAD
    dw, dh = pw + pad * 2, ph + pad * 2

    # 1. Outer soft drop shadow (punched out inside speaker frame so speaker pixels stay 100% untinted)
    sh_alpha = Image.new("L", (dw, dh), 0)
    ImageDraw.Draw(sh_alpha).rounded_rectangle(
        [pad, pad + 3, pad + pw - 1, pad + ph + 2],
        radius=radius,
        fill=88 if is_light_canvas else 148,
    )
    sh_blur = sh_alpha.filter(ImageFilter.GaussianBlur(radius=5.5))
    sh_arr = np.asarray(sh_blur, dtype=np.float32)
    inner_arr = np.zeros((dh, dw), dtype=np.float32)
    inner_arr[pad : pad + ph, pad : pad + pw] = np.asarray(lo_mask, dtype=np.float32) / 255.0
    outer_only_alpha = np.clip(sh_arr * (1.0 - inner_arr), 0.0, 255.0).astype(np.uint8)

    decor_rgba = np.zeros((dh, dw, 4), dtype=np.uint8)
    decor_rgba[..., 0] = 16
    decor_rgba[..., 1] = 14
    decor_rgba[..., 2] = 12
    decor_rgba[..., 3] = outer_only_alpha
    decor_img = Image.fromarray(decor_rgba, mode="RGBA")

    # 2. 4x supersampled 3px anti-aliased surface-matched editorial border + 1px accent inner rule
    if art_direction is not None:
        border_rgb = (
            _hex_to_rgb_safe(art_direction.ink_primary_hex, (28, 36, 42))
            if is_light_canvas
            else _hex_to_rgb_safe(art_direction.ink_primary_hex, (242, 236, 225))
        )
        accent_rgb = _hex_to_rgb_safe(art_direction.accent_hex, (200, 75, 49))
    else:
        border_rgb = (32, 38, 44) if is_light_canvas else (242, 236, 225)
        accent_rgb = (196, 74, 48)

    hi_border = Image.new("RGBA", (dw * ss, dh * ss), (0, 0, 0, 0))
    b_draw = ImageDraw.Draw(hi_border)
    x0, y0 = pad * ss, pad * ss
    x1, y1 = (pad + pw) * ss - 1, (pad + ph) * ss - 1
    b_draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius * ss,
        outline=(*border_rgb, 232 if is_light_canvas else 210),
        width=3 * ss,
    )
    b_draw.rounded_rectangle(
        [x0 - 2, y0 - 2, x1 + 2, y1 + 2],
        radius=radius * ss + 2,
        outline=(*accent_rgb, 180),
        width=max(2, ss),
    )
    lo_border = hi_border.resize((dw, dh), Image.Resampling.LANCZOS)
    decor_img = Image.alpha_composite(decor_img, lo_border)
    decor_img.save(decor_path)
    return mask_path, decor_path


def _parse_srt_fallback(srt_path: Path | str) -> list[CaptionCue]:
    p = Path(srt_path) if srt_path else None
    if p is None or not p.is_file():
        return []
    raw = p.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return []
    blocks = re.split(r"\r?\n\r?\n+", raw)
    cues: list[CaptionCue] = []
    ts_re = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
    )
    for idx, blk in enumerate(blocks, start=1):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = ts_re.search(lines[0])
        text_start = 1
        if m is None and len(lines) >= 2:
            m = ts_re.search(lines[1])
            text_start = 2
        if m is None:
            continue
        g = [int(x) for x in m.groups()]
        s_sec = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        e_sec = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        txt = " ".join(lines[text_start:]).strip()
        if txt and e_sec > s_sec:
            cues.append(CaptionCue(index=idx, start=round(s_sec, 3), end=round(e_sec, 3), text=txt))
    return cues


def _format_ass_ts(sec: float) -> str:
    s = max(0.0, float(sec))
    h = int(s // 3600)
    s -= h * 3600
    m = int(s // 60)
    s -= m * 60
    cs = int(round(s * 100))
    whole = cs // 100
    rem_cs = cs % 100
    if whole >= 60:
        m += 1
        whole -= 60
    return f"{h}:{m:02d}:{whole:02d}.{rem_cs:02d}"


def _rgb_to_ass_bgr(rgb: tuple[int, int, int], alpha: int = 0) -> str:
    r, g, b = [max(0, min(255, int(c))) for c in rgb]
    a = max(0, min(255, int(alpha)))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def _split_caption_span_by_light_windows(
    st: float,
    en: float,
    light_windows: list[tuple[float, float]],
) -> list[tuple[float, float, bool]]:
    """Split caption interval [st, en] into sub-spans tagged with is_light_paper."""
    if not light_windows:
        return [(st, en, False)]
    cuts = {st, en}
    for ls, le in light_windows:
        if st < ls < en:
            cuts.add(ls)
        if st < le < en:
            cuts.add(le)
    pts = sorted(cuts)
    out: list[tuple[float, float, bool]] = []
    for a, b in zip(pts, pts[1:]):
        if b - a < 0.02:
            continue
        mid = (a + b) * 0.5
        in_light = any(ls <= mid < le for ls, le in light_windows)
        if out and out[-1][2] == in_light and abs(out[-1][1] - a) < 1e-4:
            out[-1] = (out[-1][0], b, in_light)
        else:
            out.append((a, b, in_light))
    return out or [(st, en, False)]


_CJK_CAPTION_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")
GOLDEN_CAPTION_MARGIN_V = 420  # y_bottom = 1920 - 420 = 1500px (occupying y ~ 1400..1505)
GOLDEN_CAPTION_CJK_PX = 68
GOLDEN_CAPTION_EN_PX = 62
_GOLDEN_CAPTION_BAND_Y = 1340
_GOLDEN_CAPTION_BAND_H = 240


def _resolve_ass_font_family() -> str:
    try:
        from backend.services import publish_export

        f_path = publish_export.resolve_cjk_font()
        if f_path is not None:
            return publish_export.cjk_font_family(f_path)
    except Exception as exc:  # noqa: BLE001
        logger.debug("compositor CJK font lookup skipped (%s)", type(exc).__name__)
    return "PingFang SC"


def _write_viewer_first_ass(
    captions: list[CaptionCue],
    ass_path: Path,
    duration_sec: float,
    *,
    light_paper_windows: list[tuple[float, float]] | None = None,
    art_direction: ArtDirectionSpec | None = None,
) -> Path | None:
    """Write 1080x1920 Golden-Band ASS subtitles (MarginV=420, y_bottom=1500, 68px CJK / 62px EN bold)."""
    valid = [c for c in captions if str(c.text or "").strip() and float(c.end) > float(c.start)]
    if not valid:
        return None

    font_family = _resolve_ass_font_family()
    paper_ink_rgb = (16, 22, 27)  # #10161B deep obsidian print ink
    paper_halo_rgb = (250, 243, 232)
    if art_direction is not None and art_direction.is_light_surface:
        cand_ink = _hex_to_rgb_safe(art_direction.ink_primary_hex, paper_ink_rgb)
        if _srgb_rel_lum(cand_ink) < 0.06:
            paper_ink_rgb = cand_ink
        cand_bg = _hex_to_rgb_safe(art_direction.surface_bg_hex, paper_halo_rgb)
        if _srgb_rel_lum(cand_bg) > 0.45:
            paper_halo_rgb = cand_bg

    paper_primary = _rgb_to_ass_bgr(paper_ink_rgb, 0)
    paper_outline = _rgb_to_ass_bgr(paper_halo_rgb, 0)
    mv = GOLDEN_CAPTION_MARGIN_V

    # PlayResX=1080, PlayResY=1920, Alignment=2 (bottom-center), MarginV=420 -> y_bottom=1500 (y ~ 1400..1505)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ViewerShort,{font_family},{GOLDEN_CAPTION_CJK_PX},&H00FFFFFF,&H00FFFFFF,&H00151311,&HFF000000,-1,0,0,0,100,100,0.6,0,1,4.2,0.0,2,56,56,{mv},1
Style: ViewerShortEn,{font_family},{GOLDEN_CAPTION_EN_PX},&H00FFFFFF,&H00FFFFFF,&H00151311,&HFF000000,-1,0,0,0,100,100,0.4,0,1,4.2,0.0,2,56,56,{mv},1
Style: ViewerPaperInk,{font_family},{GOLDEN_CAPTION_CJK_PX},{paper_primary},{paper_primary},{paper_outline},&HFF000000,-1,0,0,0,100,100,0.6,0,1,5.2,0.0,2,56,56,{mv},1
Style: ViewerPaperInkEn,{font_family},{GOLDEN_CAPTION_EN_PX},{paper_primary},{paper_primary},{paper_outline},&HFF000000,-1,0,0,0,100,100,0.4,0,1,5.0,0.0,2,56,56,{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    sorted_cues = sorted(valid, key=lambda c: float(c.start))
    lw = list(light_paper_windows or [])
    for i, c in enumerate(sorted_cues):
        st = max(0.0, float(c.start))
        en = min(duration_sec, float(c.end))
        # Bridge micro-gaps (< 0.22s) between consecutive spoken short lines so caption stream feels unbroken
        if i + 1 < len(sorted_cues):
            nxt_st = float(sorted_cues[i + 1].start)
            if 0.0 < (nxt_st - en) <= 0.22:
                en = nxt_st
        if en <= st + 0.02:
            continue
        safe_txt = (
            str(c.text)
            .replace("\\", "")
            .replace("{", "(")
            .replace("}", ")")
            .replace("\r\n", "\\N")
            .replace("\n", "\\N")
            .strip()
        )
        is_cjk_line = bool(_CJK_CAPTION_RE.search(safe_txt))
        for sub_s, sub_e, is_light_seg in _split_caption_span_by_light_windows(st, en, lw):
            if is_light_seg:
                style_name = "ViewerPaperInk" if is_cjk_line else "ViewerPaperInkEn"
            else:
                style_name = "ViewerShort" if is_cjk_line else "ViewerShortEn"
            events.append(
                f"Dialogue: 0,{_format_ass_ts(sub_s)},{_format_ass_ts(sub_e)},{style_name},,0,0,0,,{safe_txt}"
            )

    if not events:
        return None
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_path


def _render_pillow_caption_mov_fallback(
    captions: list[CaptionCue],
    duration_sec: float,
    fps: int,
    out_mov: Path,
    *,
    light_paper_windows: list[tuple[float, float]] | None = None,
    art_direction: ArtDirectionSpec | None = None,
) -> Path | None:
    """Fallback burned caption RGBA .mov positioned at Golden Band (y_bottom = 1500, 68px/62px bold)."""
    valid = [c for c in captions if str(c.text or "").strip() and float(c.end) > float(c.start)]
    if not valid:
        return None
    noto_path = next(
        (
            (FONTS_DIR / fname).resolve()
            for fname in ("NotoSansSC-Bold.ttf", "NotoSansSC-Medium.ttf", "NotoSansSC.ttf")
            if (FONTS_DIR / fname).is_file()
        ),
        None,
    )
    font_cjk = ImageFont.truetype(str(noto_path), GOLDEN_CAPTION_CJK_PX) if noto_path is not None else ImageFont.load_default()
    font_en = ImageFont.truetype(str(noto_path), GOLDEN_CAPTION_EN_PX) if noto_path is not None else ImageFont.load_default()
    n_frames = max(2, int(round(duration_sec * fps)))
    lw = list(light_paper_windows or [])

    paper_ink = (16, 22, 27)
    paper_halo = (250, 243, 232)
    if art_direction is not None and art_direction.is_light_surface:
        cand_bg = _hex_to_rgb_safe(art_direction.surface_bg_hex, paper_halo)
        if _srgb_rel_lum(cand_bg) > 0.45:
            paper_halo = cand_bg

    band_h = _GOLDEN_CAPTION_BAND_H  # Overlaid at y = _GOLDEN_CAPTION_BAND_Y (1340..1580), y_bottom = 1500 -> local y_bot = 160
    cache: dict[tuple[str, bool], bytes] = {}
    empty_buf = io.BytesIO()
    Image.new("RGBA", (CANVAS_W, band_h), (0, 0, 0, 0)).save(empty_buf, format="PNG")
    cache[("", False)] = empty_buf.getvalue()
    cache[("", True)] = empty_buf.getvalue()

    proc = subprocess.Popen(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-r",
            str(fps),
            "-i",
            "-",
            "-c:v",
            "copy",
            str(out_mov),
        ],
        stdin=subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        for fi in range(n_frames):
            t_s = fi / float(fps)
            active_txt = ""
            for c in valid:
                if float(c.start) <= t_s < float(c.end):
                    active_txt = str(c.text).strip()
                    break
            in_light = any(ls <= t_s < le for ls, le in lw)
            ckey = (active_txt, in_light)
            if ckey not in cache:
                band = Image.new("RGBA", (CANVAS_W, band_h), (0, 0, 0, 0))
                dr = ImageDraw.Draw(band)
                use_font = font_cjk if _CJK_CAPTION_RE.search(active_txt) else font_en
                bbox = dr.textbbox((0, 0), active_txt, font=use_font, stroke_width=4)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                tx = max(48, (CANVAS_W - tw) // 2)
                ty = max(18, 160 - th)
                fill_rgba = (*paper_ink, 255) if in_light else (255, 255, 255, 255)
                stroke_rgba = (*paper_halo, 252) if in_light else (17, 19, 21, 255)
                dr.text(
                    (tx, ty),
                    active_txt,
                    font=use_font,
                    fill=fill_rgba,
                    stroke_width=4,
                    stroke_fill=stroke_rgba,
                )
                b_io = io.BytesIO()
                band.save(b_io, format="PNG")
                cache[ckey] = b_io.getvalue()
            proc.stdin.write(cache[ckey])
    finally:
        proc.stdin.close()
        proc.wait(timeout=120)
    return out_mov


def _escape_ffmpeg_filter_path(path: Path) -> str:
    return (
        str(path.resolve())
        .replace("\\", r"\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("[", r"\[")
        .replace("]", r"\]")
    )


def composite_viewer_first_film(
    clean_clip: CleanClipBundle,
    footage_profile: FootageProfile | None,
    artifacts: list[RenderedCueArtifact],
    output_mp4_path: Path | str,
    *,
    art_direction: ArtDirectionSpec | None = None,
    work_dir: Path | str | None = None,
    enable_sfx: bool = True,
    burn_captions: bool = True,
    auto_materialize_strap: bool = False,
    fps: int = 30,
) -> str:
    """Single-pass atomic Viewer-First FFmpeg stage compositor producing 1080x1920 MP4."""
    dest_mp4 = Path(output_mp4_path)
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(work_dir) if work_dir is not None else Path(tempfile.mkdtemp(prefix="automotion_v8_stage_"))
    tmp_dir.mkdir(parents=True, exist_ok=True)

    base_video = Path(clean_clip.clean_video_path or clean_clip.source_video_path)
    if not base_video.is_file():
        raise FileNotFoundError(f"Clean clip video does not exist: {base_video}")

    src_w, src_h, probed_dur = probe_video_stream(base_video)
    duration_sec = min(probed_dur, float(clean_clip.duration_sec)) if clean_clip.duration_sec > 0 else probed_dur
    target_fps = max(24, min(60, int(fps or 30)))

    all_artifacts = list(artifacts or [])
    # Optional convenience auto-materialization when caller invokes compositor standalone without pipeline strap cue
    if (
        auto_materialize_strap
        and clean_clip.requires_context_strap
        and clean_clip.context_strap_text
        and not any(a.stage_mode == "editorial_strap" for a in all_artifacts)
    ):
        strap_cue = build_editorial_strap_cue(clean_clip, duration_sec=min(3.2, duration_sec * 0.45))
        strap_art = render_cue_artifact(
            strap_cue,
            art_direction,
            tmp_dir / "auto_strap",
            footage_profile=footage_profile,
            clean_clip=clean_clip,
            fps=target_fps,
        )
        all_artifacts.insert(0, strap_art)

    # Filter to existing .mov overlay files and snap start/end to exact frame boundaries
    _mode_z_rank = {
        "split_stage": 0,
        "canvas_corner_pip": 1,
        "full_canvas_vo": 2,
        "in_frame_callout": 3,
        "in_frame_kinetic": 4,
        "editorial_strap": 5,
    }
    staged_items: list[dict[str, Any]] = []
    total_frames = max(2, int(round(duration_sec * target_fps)))
    for art in sorted(all_artifacts, key=lambda a: (float(a.start), _mode_z_rank.get(a.stage_mode, 9))):
        mov_p = Path(art.frames_dir_or_mov)
        if not mov_p.is_file():
            logger.warning("Skipping missing cue overlay file: %s", mov_p)
            continue
        s_frame = max(0, min(total_frames - 2, int(round(float(art.start) * target_fps))))
        e_frame = max(s_frame + 1, min(total_frames, int(round(float(art.end) * target_fps))))
        s_exact = s_frame / float(target_fps)
        e_exact = e_frame / float(target_fps)
        # Half-frame offset gate eliminates floating-point boundary race across all synchronized layers!
        half_dt = 0.35 / float(target_fps)
        s_gate = max(0.0, s_exact - half_dt) if s_frame > 0 else -0.01
        e_gate = e_exact - half_dt

        pip_rect_even: tuple[int, int, int, int] | None = None
        is_light_canvas = False
        if art.stage_mode in ("full_canvas_vo", "canvas_corner_pip"):
            is_light_canvas = _is_artifact_light_surface(art, art_direction)
        if art.stage_mode == "canvas_corner_pip":
            _, raw_pip_r = resolve_pip_reserved_rect_1080x1920(
                "canvas_corner_pip",
                getattr(art, "pip_corner", "none"),
                getattr(art, "pip_reserved_rect_1080x1920", None),
            )
            assert raw_pip_r is not None
            px, py, pw, ph = raw_pip_r
            pw_e = max(180, (int(pw) // 2) * 2)
            ph_e = max(180, (int(ph) // 2) * 2)
            pip_rect_even = (int(px), int(py), pw_e, ph_e)

        staged_items.append(
            {
                "artifact": art,
                "mov": mov_p,
                "mode": art.stage_mode,
                "s_frame": s_frame,
                "e_frame": e_frame,
                "s_exact": s_exact,
                "e_exact": e_exact,
                "s_gate": s_gate,
                "e_gate": e_gate,
                "dur_exact": max(1.0 / target_fps, e_exact - s_exact),
                "pip_rect": pip_rect_even,
                "is_light_canvas": is_light_canvas,
            }
        )

    split_items = [it for it in staged_items if it["mode"] == "split_stage"]
    corner_pip_items = [it for it in staged_items if it["mode"] == "canvas_corner_pip" and it["pip_rect"] is not None]
    canvas_takeover_windows = [
        (it["s_exact"], it["e_exact"])
        for it in staged_items
        if it["mode"] in ("split_stage", "canvas_corner_pip", "full_canvas_vo")
    ]
    light_paper_windows = [
        (it["s_exact"], it["e_exact"])
        for it in staged_items
        if it["mode"] in ("canvas_corner_pip", "full_canvas_vo") and it["is_light_canvas"]
    ]

    # Resolve frame-accurate Editorial Cinema 16:9 safeguard windows for wide_graphic_zones (outside canvas takeovers)
    is_wide_source = (src_w > src_h) or (
        footage_profile is not None and getattr(footage_profile, "aspect_source", "") == "wide_16_9"
    )
    raw_wg_zones = (
        list(getattr(footage_profile, "wide_graphic_zones", None) or [])
        if (footage_profile is not None and is_wide_source)
        else []
    )
    wg_windows_raw = _resolve_wide_graphic_windows(raw_wg_zones, canvas_takeover_windows, duration_sec)
    wg_items: list[dict[str, float]] = []
    half_dt_wg = 0.35 / float(target_fps)
    for ws, we in wg_windows_raw:
        ws_f = max(0, min(total_frames - 2, round(ws * target_fps)))
        we_f = max(ws_f + 1, min(total_frames, round(we * target_fps)))
        ws_ex = ws_f / float(target_fps)
        we_ex = we_f / float(target_fps)
        wg_items.append(
            {
                "s_exact": ws_ex,
                "e_exact": we_ex,
                "s_gate": max(0.0, ws_ex - half_dt_wg) if ws_f > 0 else -0.01,
                "e_gate": we_ex - half_dt_wg,
            }
        )

    burned_sub_mode, eff_src_h, burned_mask_y = _resolve_burned_subtitle_treatment(
        src_w, src_h, footage_profile
    )

    portrait_scene, fallback_cx = _build_portrait_framing_scene(
        src_w,
        src_h,
        duration_sec,
        footage_profile,
        eff_src_h=eff_src_h,
        base_video=base_video,
        target_fps=target_fps,
    )
    fit_windows = framing.fit_spans(portrait_scene)

    non_portrait_windows = (
        canvas_takeover_windows
        + [(w["s_exact"], w["e_exact"]) for w in wg_items]
        + fit_windows
    )
    portrait_stretches = _compute_unbroken_portrait_stretches(
        duration_sec, non_portrait_windows, min_stretch_sec=8.0
    )

    inputs: list[str] = ["-i", str(base_video)]
    for it in staged_items:
        inputs.extend(["-i", str(it["mov"])])
        it["input_idx"] = inputs.count("-i") - 1

    mask_input_idx: int | None = None
    if split_items:
        mask_png = _write_speaker_window_mask(tmp_dir / "split_speaker_mask.png")
        inputs.extend(["-loop", "1", "-i", str(mask_png)])
        mask_input_idx = inputs.count("-i") - 1

    wg_mask_input_idx: int | None = None
    if wg_items:
        wg_mask_png = _write_wide_cinema_mask(tmp_dir / "wide_cinema_mask.png")
        inputs.extend(["-loop", "1", "-i", str(wg_mask_png)])
        wg_mask_input_idx = inputs.count("-i") - 1

    pip_asset_indices: dict[tuple[int, int, bool], tuple[int, int]] = {}
    for it in corner_pip_items:
        _, _, pw, ph = it["pip_rect"]
        akey = (pw, ph, bool(it["is_light_canvas"]))
        if akey not in pip_asset_indices:
            m_png, d_png = _write_corner_pip_mask_and_decor(
                tmp_dir, pw, ph, art_direction, bool(it["is_light_canvas"])
            )
            inputs.extend(["-loop", "1", "-i", str(m_png)])
            m_idx = inputs.count("-i") - 1
            inputs.extend(["-loop", "1", "-i", str(d_png)])
            d_idx = inputs.count("-i") - 1
            pip_asset_indices[akey] = (m_idx, d_idx)
        it["pip_mask_idx"], it["pip_decor_idx"] = pip_asset_indices[akey]

    captions = list(clean_clip.captions or [])
    if not captions and clean_clip.srt_path:
        captions = _parse_srt_fallback(clean_clip.srt_path)

    ass_path: Path | None = None
    caption_mov_idx: int | None = None
    if burn_captions and captions:
        if _ffmpeg_supports_ass_filter():
            ass_path = _write_viewer_first_ass(
                captions,
                tmp_dir / "viewer_short_captions.ass",
                duration_sec,
                light_paper_windows=light_paper_windows,
                art_direction=art_direction,
            )
        else:
            cap_mov = _render_pillow_caption_mov_fallback(
                captions,
                duration_sec,
                target_fps,
                tmp_dir / "pillow_captions.mov",
                light_paper_windows=light_paper_windows,
                art_direction=art_direction,
            )
            if cap_mov is not None:
                inputs.extend(["-i", str(cap_mov)])
                caption_mov_idx = inputs.count("-i") - 1

    sfx_triggers_ms: list[int] = [
        max(0, int(round(it["s_exact"] * 1000.0)))
        for it in staged_items
        if enable_sfx
        and it["mode"] in ("split_stage", "canvas_corner_pip", "full_canvas_vo", "in_frame_callout", "in_frame_kinetic")
        and it["s_exact"] >= 0.15
    ]
    has_src_audio = audio.has_audio(base_video)
    sfx_input_idx: int | None = None
    if has_src_audio and sfx_triggers_ms:
        sfx_wav = _write_tactile_sfx_wav(tmp_dir / "tactile_micro_sfx.wav")
        inputs.extend(["-i", str(sfx_wav)])
        sfx_input_idx = inputs.count("-i") - 1

    # -----------------------------------------------------------------------
    # Build Single-Pass Atomic FFmpeg Filtergraph
    # -----------------------------------------------------------------------
    fc: list[str] = []
    tint_hex = _resolve_ambient_tint_hex(art_direction, footage_profile)

    # Lock source clock to deterministic frame grid (+ clean 16:9 native burned-subtitle pre-crop / mask when detected)
    src_branches = ["[vsrc_port]"]
    if split_items:
        src_branches.append("[vsrc_169]")
    if wg_items:
        src_branches.append("[vsrc_wg]")
    for idx_p in range(len(corner_pip_items)):
        src_branches.append(f"[vpip_src_{idx_p}]")

    src_pre_chain = f"[0:v]fps={target_fps},setpts=N/({target_fps}*TB)"
    if burned_sub_mode == "precrop" and eff_src_h < src_h:
        src_pre_chain = f"{src_pre_chain},crop=iw:{eff_src_h}:0:0"
    elif burned_sub_mode == "blur_mask" and burned_mask_y is not None:
        mask_h = max(16, src_h - burned_mask_y)
        fc.append(
            f"{src_pre_chain},split=2[vbs_main][vbs_band];"
            f"[vbs_band]crop=iw:{mask_h}:0:{burned_mask_y},gblur=sigma=28,eq=brightness=-0.10:contrast=0.80[vbs_blur];"
            f"[vbs_main][vbs_blur]overlay=0:{burned_mask_y}[vsrc_cleaned]"
        )
        src_pre_chain = "[vsrc_cleaned]null"

    if len(src_branches) > 1:
        fc.append(f"{src_pre_chain},split={len(src_branches)}{''.join(src_branches)}")
    else:
        fc.append(f"{src_pre_chain}[vsrc_port]")
    port_in = "[vsrc_port]"

    fc.append(_adapt_framing_layout_filter(portrait_scene, fallback_cx, port_in, "[vport_framed]", tint_hex))
    breath_flt = _build_breathing_zoom_filter(portrait_stretches)

    # lutyuv=y='max(val,18)' stays native YUV while preventing dead pure #000000 digital black bands
    if breath_flt != "null":
        fc.append(f"[vport_framed]{breath_flt},format=yuv420p,lutyuv=y='max(val,18)'[vport]")
    else:
        fc.append("[vport_framed]format=yuv420p,lutyuv=y='max(val,18)'[vport]")

    cur_v = "[vport]"

    # Shared OKLCH color-matched blurred editorial ambient backdrop for split_stage & wide_graphic_zones
    amb_windows = split_items + wg_items
    if amb_windows:
        amb_enable = "+".join(
            f"between(t,{it['s_gate']:.6f},{it['e_gate']:.6f})" for it in amb_windows
        )
        fc.append(f"{cur_v}split=2[vport_main][vport_amb]")
        fc.append(
            f"[vport_amb]gblur=sigma=28,eq=contrast=0.58:brightness=0.02:saturation=0.72,"
            f"drawbox=x=0:y=0:w={CANVAS_W}:h={CANVAS_H}:color={tint_hex}@0.62:t=fill,"
            f"format=yuv420p,lutyuv=y='max(val,24)'[vamb]"
        )
        fc.append(f"[vport_main][vamb]overlay=0:0:enable='{amb_enable}'[vstage_bg]")
        cur_v = "[vstage_bg]"

    if split_items and mask_input_idx is not None:
        split_enable = "+".join(
            f"between(t,{it['s_gate']:.6f},{it['e_gate']:.6f})" for it in split_items
        )
        # Lower 32% (1008x568 at (36, 1084)): Native 16:9 source window preserving full head, chin, shoulders & gestures!
        if src_w >= eff_src_h:
            sp_crop = (
                f"scale={SPLIT_SPEAKER_W}:{SPLIT_SPEAKER_H}:force_original_aspect_ratio=increase,"
                f"crop={SPLIT_SPEAKER_W}:{SPLIT_SPEAKER_H}:(iw-{SPLIT_SPEAKER_W})/2:(ih-{SPLIT_SPEAKER_H})/2"
            )
        else:
            cy_frac = _extract_face_center_y_frac(footage_profile, src_h, eff_src_h=eff_src_h)
            scaled_sp_h = max(SPLIT_SPEAKER_H + 2, round(SPLIT_SPEAKER_W * (eff_src_h / float(max(1, src_w))) / 2.0) * 2)
            crop_sp_y = max(0, min(scaled_sp_h - SPLIT_SPEAKER_H, round(cy_frac * scaled_sp_h - SPLIT_SPEAKER_H * 0.46)))
            sp_crop = f"scale={SPLIT_SPEAKER_W}:{scaled_sp_h},crop={SPLIT_SPEAKER_W}:{SPLIT_SPEAKER_H}:0:{crop_sp_y}"

        fc.append(
            f"[vsrc_169]{sp_crop},setsar=1,"
            f"drawbox=x=0:y=0:w={SPLIT_SPEAKER_W}:h={SPLIT_SPEAKER_H}:color=0xF2ECE1@0.22:t=2,"
            f"format=rgba[vsp_raw]"
        )
        fc.append(f"[{mask_input_idx}:v]fps={target_fps},format=gray[vsp_mask]")
        fc.append("[vsp_raw][vsp_mask]alphamerge[vsp_win]")
        fc.append(
            f"{cur_v}[vsp_win]overlay={SPLIT_SPEAKER_X}:{SPLIT_SPEAKER_Y}:"
            f"shortest=1:eof_action=pass:enable='{split_enable}'[vwith_sp]"
        )
        cur_v = "[vwith_sp]"

    if wg_items and wg_mask_input_idx is not None:
        # Editorial Cinema 16:9 Uncropped Safeguard (1008x567 at (36, 640)) preserving 100% of left..right banners/slides!
        wg_enable = "+".join(
            f"between(t,{w['s_gate']:.6f},{w['e_gate']:.6f})" for w in wg_items
        )
        fc.append(
            f"[vsrc_wg]format=rgba,"
            f"scale=w='if(gt(iw/ih,{WIDE_CINEMA_W}/{WIDE_CINEMA_H}),{WIDE_CINEMA_W},trunc({WIDE_CINEMA_H}*iw/ih))':"
            f"h='if(gt(iw/ih,{WIDE_CINEMA_W}/{WIDE_CINEMA_H}),trunc({WIDE_CINEMA_W}*ih/iw),{WIDE_CINEMA_H})',"
            f"drawbox=x=0:y=0:w=iw:h=ih:color=0xF2ECE1@0.24:t=2,"
            f"pad={WIDE_CINEMA_W}:{_WIDE_CINEMA_STREAM_H}:({WIDE_CINEMA_W}-iw)/2:trunc(({WIDE_CINEMA_H}-ih)/2):color=0x00000000,setsar=1[vwg_raw]"
        )
        fc.append(f"[{wg_mask_input_idx}:v]fps={target_fps},format=gray[vwg_mask]")
        fc.append("[vwg_raw][vwg_mask]alphamerge[vwg_win]")
        fc.append(
            f"{cur_v}[vwg_win]overlay={WIDE_CINEMA_X}:{WIDE_CINEMA_Y}:"
            f"shortest=1:eof_action=pass:enable='{wg_enable}'[vwith_wg]"
        )
        cur_v = "[vwith_wg]"

    # Overlay every rendered Code-as-IR artifact across all 6 StageModes
    pip_branch_cursor = 0
    for k, it in enumerate(staged_items):
        in_i = it["input_idx"]
        ov_lbl = f"[vov_src_{k}]"
        nxt_v = f"[vov_out_{k}]"
        gate_expr = f"between(t,{it['s_gate']:.6f},{it['e_gate']:.6f})"

        if it["mode"] == "editorial_strap" and it["dur_exact"] >= 0.6:
            fade_d = min(0.22, it["dur_exact"] * 0.22)
            fade_out_st = max(0.05, it["dur_exact"] - fade_d)
            fc.append(
                f"[{in_i}:v]fps={target_fps},format=rgba,"
                f"fade=t=in:st=0:d={fade_d:.3f}:alpha=1,"
                f"fade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f}:alpha=1,"
                f"setpts=PTS+{it['s_exact']:.6f}/TB{ov_lbl}"
            )
        elif it["mode"] == "full_canvas_vo" and it["dur_exact"] >= 0.7:
            # 180ms crisp dissolve into 100% full-canvas voiceover animation and back to live speaker
            fade_d = min(0.18, it["dur_exact"] * 0.18)
            fade_out_st = max(0.05, it["dur_exact"] - fade_d)
            fc.append(
                f"[{in_i}:v]fps={target_fps},format=rgba,"
                f"fade=t=in:st=0:d={fade_d:.3f}:alpha=1,"
                f"fade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f}:alpha=1,"
                f"setpts=PTS+{it['s_exact']:.6f}/TB{ov_lbl}"
            )
        else:
            fc.append(f"[{in_i}:v]fps={target_fps},format=rgba,setpts=PTS+{it['s_exact']:.6f}/TB{ov_lbl}")

        fc.append(
            f"{cur_v}{ov_lbl}overlay=0:0:shortest=0:eof_action=pass:"
            f"enable='{gate_expr}'{nxt_v}"
        )
        cur_v = nxt_v

        # For canvas_corner_pip: atomically composite shot-segmented rounded corner speaker + 3px border/shadow on exact same gate_expr!
        if it["mode"] == "canvas_corner_pip" and it["pip_rect"] is not None:
            px, py, pw, ph = it["pip_rect"]
            pip_src_lbl = f"[vpip_src_{pip_branch_cursor}]"
            pip_branch_cursor += 1
            pip_crop_chain = _build_corner_pip_crop_filter(
                src_w,
                eff_src_h,
                pw,
                ph,
                portrait_scene,
                fallback_cx,
                footage_profile,
                orig_src_h=src_h,
            )
            fc.append(f"{pip_src_lbl}{pip_crop_chain}[vpip_raw_{k}]")
            fc.append(f"[{it['pip_mask_idx']}:v]fps={target_fps},format=gray[vpip_msk_{k}]")
            fc.append(f"[vpip_raw_{k}][vpip_msk_{k}]alphamerge[vpip_win_{k}]")
            fc.append(
                f"{cur_v}[vpip_win_{k}]overlay={px}:{py}:shortest=1:eof_action=pass:"
                f"enable='{gate_expr}'[vpip_sp_{k}]"
            )
            fc.append(f"[{it['pip_decor_idx']}:v]fps={target_fps},format=rgba[vpip_dec_{k}]")
            fc.append(
                f"[vpip_sp_{k}][vpip_dec_{k}]overlay={px - _PIP_SHADOW_PAD}:{py - _PIP_SHADOW_PAD}:"
                f"shortest=1:eof_action=pass:enable='{gate_expr}'[vpip_done_{k}]"
            )
            cur_v = f"[vpip_done_{k}]"

    # Continuous Unbroken Burned Short Captions in Golden Mobile Reading Zone (MarginV=420, y_bottom=1500, crisp 4.2px stroke, 0 shadow cloud)
    if ass_path is not None and ass_path.is_file():
        esc_ass = _escape_ffmpeg_filter_path(ass_path)
        fc.append(f"{cur_v}ass='{esc_ass}'[vfinal]")
        cur_v = "[vfinal]"
    elif caption_mov_idx is not None:
        fc.append(f"[{caption_mov_idx}:v]fps={target_fps},format=rgba[vcap_band]")
        fc.append(f"{cur_v}[vcap_band]overlay=0:{_GOLDEN_CAPTION_BAND_Y}:shortest=1:eof_action=pass[vfinal]")
        cur_v = "[vfinal]"

    # Audio graph: preserve original speech + subtle -18dB tactile micro-SFX without ducking or clipping
    audio_map_args: list[str]
    if has_src_audio and sfx_input_idx is not None and sfx_triggers_ms:
        sfx_pads: list[str] = []
        for idx_s, delay_ms in enumerate(sfx_triggers_ms):
            lbl = f"[asfx_{idx_s}]"
            if delay_ms > 0:
                fc.append(f"[{sfx_input_idx}:a]adelay={delay_ms}|{delay_ms}{lbl}")
            else:
                fc.append(f"[{sfx_input_idx}:a]anull{lbl}")
            sfx_pads.append(lbl)
        fc.append(
            f"[0:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[amain];"
            f"[amain]{''.join(sfx_pads)}amix=inputs={len(sfx_pads) + 1}:"
            f"duration=first:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.96:level=disabled[aout]"
        )
        audio_map_args = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    elif has_src_audio:
        audio_map_args = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k"]
    else:
        audio_map_args = ["-an"]

    filter_complex = ";".join(fc)

    def _build_cmd(enc_name: str) -> list[str]:
        return [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            cur_v,
            *audio_map_args,
            *video_encoder.h264_args(CANVAS_W, CANVAS_H, enc_name, fps=target_fps),
            "-t",
            f"{duration_sec:.3f}",
            "-movflags",
            "+faststart",
            str(dest_mp4),
        ]

    def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False)

    completed = video_encoder.run_with_fallback(_build_cmd, _run_cmd)
    if completed.returncode != 0:
        raise RuntimeError(
            f"Stage 4 Viewer-First FFmpeg composition failed (exit={completed.returncode}): {completed.stderr}"
        )

    return str(dest_mp4.resolve())

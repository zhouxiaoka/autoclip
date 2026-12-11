"""Stream probing, portrait framing, burned-subtitle treatment, PiP crop, and ambient tint helpers."""
from __future__ import annotations

import functools
import json
import math
import re
import statistics
from pathlib import Path
from typing import Any

import numpy as np

from backend.services.studio.automotion.contracts import ArtDirectionSpec, FootageProfile
from backend.services.studio.models import CropPoint, Scene


def _s4():
    from backend.services.studio.automotion import stage4_compositor as m
    return m


def probe_video_stream(video_path: Path | str) -> tuple[int, int, float]:
    """Return (width, height, duration_sec) of a video file via ffprobe."""
    s4 = _s4()
    out = s4.subprocess.check_output(
        [
            s4.get_ffprobe_path(),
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
    s4 = _s4()
    try:
        proc = s4.subprocess.run(
            [s4.get_ffmpeg_path(), "-hide_banner", "-filters"],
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
        s4.logger.debug("ffmpeg subtitle filter probe failed (%s)", type(exc).__name__)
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
    s4 = _s4()
    if eff_src_h >= orig_src_h or src_w <= 0 or orig_src_h <= 0 or eff_src_h <= 0:
        return max(0.0, min(1.0, round(float(crop_x), 4)))
    orig_frac = s4.framing.window_fraction(src_w, orig_src_h, s4.CANVAS_W, s4.CANVAS_H)
    eff_frac = s4.framing.window_fraction(src_w, eff_src_h, s4.CANVAS_W, s4.CANVAS_H)
    subj_cx = float(crop_x) * (1.0 - orig_frac) + orig_frac * 0.5
    return round(s4.framing.crop_x_for_center(subj_cx, eff_frac), 4)


def _refine_dark_studio_cut_points(
    base_video: Path | None,
    pts: list[CropPoint],
    duration_sec: float,
    target_fps: int,
) -> list[CropPoint]:
    """Snap `ease > 0` speaker-switch points to exact hard-cut frames when dark studio curtains hid the cut from whole-frame `scene > 0.3`."""
    s4 = _s4()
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
            raw = s4.subprocess.check_output(
                [
                    s4.get_ffmpeg_path(),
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
    s4 = _s4()
    active_h = max(1, int(eff_src_h or src_h))
    sc_end = max(0.2, round(float(duration_sec), 3))
    target_ar = s4.CANVAS_W / float(s4.CANVAS_H)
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
        pts = s4._refine_dark_studio_cut_points(base_video, pts, sc_end, target_fps)
        if active_h < src_h:
            pts = [
                pt.model_copy(
                    update={
                        "crop_x": s4._remap_crop_x_for_precrop_height(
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
            s4._remap_crop_x_for_precrop_height(fb_cx_orig, src_w=src_w, orig_src_h=src_h, eff_src_h=active_h)
            if (active_h < src_h and raw_cx is not None)
            else fb_cx_orig
        )
        scene = Scene(id="s0", start=0.0, end=sc_end, crop_x=fb_cx, crop_track=pts)
        return s4.framing.on_cut_frames(scene), fb_cx

    if raw_cx is not None:
        fb_cx = s4._remap_crop_x_for_precrop_height(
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
        port_frac = s4.framing.window_fraction(src_w, active_h, s4.CANVAS_W, s4.CANVAS_H)
        ordered = sorted(footage_profile.face_tracks, key=lambda s: float(s.t))
        cur_cx = round(s4.framing.crop_x_for_center(s4._extract_face_center_x_frac(ordered[0], src_w, src_h), port_frac), 4)
        pts_fb = [CropPoint(start=0.0, crop_x=cur_cx, mode="crop", ease=0.0)]
        for s in ordered[1:]:
            cand_cx = round(s4.framing.crop_x_for_center(s4._extract_face_center_x_frac(s, src_w, src_h), port_frac), 4)
            if abs(cand_cx - cur_cx) >= s4.framing.MIN_JUMP:
                st = max(0.001, min(sc_end - 0.001, round(float(s.t), 3)))
                if st > pts_fb[-1].start + 0.01:
                    pts_fb.append(CropPoint(start=st, crop_x=cand_cx, mode="crop", ease=0.0))
                    cur_cx = cand_cx
        scene_fb = Scene(id="s0", start=0.0, end=sc_end, crop_x=pts_fb[0].crop_x, crop_track=pts_fb)
        return s4.framing.on_cut_frames(scene_fb), pts_fb[0].crop_x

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
    s4 = _s4()
    raw_chain = s4.framing.layout_filter(scene, fallback_cx, s4.CANVAS_W, s4.CANVAS_H)
    if not raw_chain.startswith("[0:v]") or not raw_chain.endswith("[base]"):
        raise RuntimeError(f"Unexpected framing.layout_filter structure: {raw_chain!r}")
    chain = in_label + raw_chain[len("[0:v]") : -len("[base]")] + out_label
    chain = chain.replace(
        "[bg2];",
        f",drawbox=x=0:y=0:w={s4.CANVAS_W}:h={s4.CANVAS_H}:color={tint_hex}@0.50:t=fill,"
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
    s4 = _s4()
    if src_w >= src_h:
        pip_scale_h = max(ph + 36, int(round((ph * 1.28) / 2.0)) * 2)
        pip_scale_w = max(pw + 12, int(round((pip_scale_h * (src_w / float(max(1, src_h)))) / 2.0)) * 2)
    else:
        pip_scale_w = max(pw + 16, int(round((pw * 1.26) / 2.0)) * 2)
        pip_scale_h = max(ph + 16, int(round((pip_scale_w * (src_h / float(max(1, src_w)))) / 2.0)) * 2)

    port_frac = s4.framing.window_fraction(src_w, src_h, s4.CANVAS_W, s4.CANVAS_H)
    pip_frac = min(1.0, pw / float(max(1, pip_scale_w)))

    def _port_to_pip_cx(cx_port: float) -> float:
        subj_cx = float(cx_port) * (1.0 - port_frac) + port_frac * 0.5
        return round(s4.framing.crop_x_for_center(subj_cx, pip_frac), 4)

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
    pip_x_expr = s4.framing.crop_expression(pip_scene, fb_pip)
    cy_frac = s4._extract_face_center_y_frac(footage_profile, int(orig_src_h or src_h), eff_src_h=src_h)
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
    s4 = _s4()
    if not stretches:
        return "null"
    expr = "1.0"
    for a, b in reversed(stretches):
        span = max(0.5, b - a)
        seg = f"(1.0+0.04*(0.5-0.5*cos(PI*(t-{a:.3f})/{span:.3f})))"
        expr = f"if(between(t,{a:.3f},{b:.3f}),{seg},{expr})"
    return (
        f"scale=w='trunc({s4.CANVAS_W}*{expr}/2)*2':h='trunc({s4.CANVAS_H}*{expr}/2)*2':eval=frame,"
        f"crop={s4.CANVAS_W}:{s4.CANVAS_H}:(iw-{s4.CANVAS_W})/2:(ih-{s4.CANVAS_H})/2,setsar=1"
    )


def _resolve_ambient_tint_hex(
    art_direction: ArtDirectionSpec | None,
    footage_profile: FootageProfile | None,
) -> str:
    """Select OKLCH color-matched editorial ambient backdrop veil hex (never pure #000000)."""
    s4 = _s4()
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
            or_r, or_g, or_b = s4._oklch_to_srgb_bytes(0.26, min(0.045, max(0.014, dom_c)), dom_h)
            return f"0x{or_r:02X}{or_g:02X}{or_b:02X}"
    if temp == "cool_daylight":
        return "0x1F2832"
    if temp == "high_contrast_stage":
        return "0x26201C"
    return "0x2A221C"

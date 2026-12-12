"""0.2s face tracking, shot-bounded interpolation, and framing crop-track sanitization for Stage 1."""
from __future__ import annotations

import statistics
from pathlib import Path
from typing import Any

import numpy as np

from backend.services.studio.automotion.contracts import FaceTrackSample


def _s1():
    from backend.services.studio.automotion import stage1_profiler as m
    return m


def _scan_raw_faces_and_busyness(
    frames_rgb: np.ndarray,
) -> tuple[
    list[tuple[float, float, float, float] | None],
    list[bool],
    list[float],
    list[list[tuple[float, float, float]]],
]:
    """Scan ``0.2s`` frames once, returning ``(raw_boxes, real_face_flags, busyness_scores, confident_faces_per_frame)``."""
    s1 = _s1()
    n_frames, fh, fw, _ = frames_rgb.shape
    cv2 = s1.framing.load_cv2()
    if cv2 is None:
        try:
            import cv2 as _host_cv2  # type: ignore[no-redef]

            cv2 = _host_cv2
        except Exception as exc:  # noqa: BLE001
            s1.logger.debug("stage1 cv2 import skipped (%s)", type(exc).__name__)
            cv2 = None

    yunet_det: Any = None
    haar_det: Any = None
    if cv2 is not None:
        if s1.framing.MODEL.is_file():
            try:
                yunet_det = s1.framing.create_detector(cv2, fw, fh, score=0.52)
            except Exception as exc:  # noqa: BLE001
                s1.logger.debug("stage1 YuNet detector init skipped (%s)", type(exc).__name__)
                yunet_det = None
        try:
            cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            if cascade_path.is_file():
                haar_det = cv2.CascadeClassifier(str(cascade_path))
        except Exception as exc:  # noqa: BLE001
            s1.logger.debug("stage1 Haar cascade init skipped (%s)", type(exc).__name__)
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
            detected_box = s1._detect_skin_or_foreground_head_box(rgb)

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
    s1 = _s1()
    filled_boxes = s1._interpolate_boxes_within_shots(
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
        prev_hits = [(idx, kb) for idx, kb in known if idx < i]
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
    s1 = _s1()
    if not boxes:
        return []
    track = list(framing_crop_track or [])
    if not track or not times:
        return s1._interpolate_or_default_boxes(boxes)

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
        sub_filled = s1._interpolate_or_default_boxes(sub_boxes)
        had_local_detection = any(b is not None for b in sub_boxes)
        for offset, (bx, by, bw, bh) in enumerate(sub_filled):
            g_idx = i_lo + offset
            pt = s1._active_framing_point(times[g_idx], track)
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
    s1 = _s1()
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
            and not s1._boundary_has_hard_cut(s_hi, frames_rgb, times)
        )
        no_cut_left = (
            prev_is_fit
            and frames_rgb is not None
            and not s1._boundary_has_hard_cut(s_lo, frames_rgb, times)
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
    s1 = _s1()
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
        res = s1.framing.auto_frame(video_path, draft, width, height)
        scenes = res.get("scenes") or []
        if not scenes:
            return None, []
        sc0 = scenes[0]
        raw_cx = sc0.get("crop_x")
        raw_track = sc0.get("crop_track")
        crop_x = round(float(raw_cx), 4) if raw_cx is not None else None
        crop_track = [dict(pt) for pt in (raw_track or []) if isinstance(pt, dict)]
        return crop_x, crop_track
    except Exception as exc:  # noqa: BLE001
        s1.logger.debug("stage1 framing crop track fallback (%s)", type(exc).__name__)
        return None, []

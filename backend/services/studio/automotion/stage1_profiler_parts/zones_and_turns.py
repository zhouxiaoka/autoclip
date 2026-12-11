"""Burned-subtitle detection, wide-graphic zones, speaker turns, and Stage 1 profiler entrypoint."""
from __future__ import annotations

import math
import re
import statistics
from itertools import pairwise
from pathlib import Path
from typing import Literal

import numpy as np

from backend.services.studio.automotion.contracts import (
    CaptionCue,
    CleanClipBundle,
    FaceTrackSample,
    FootageProfile,
    SpeakerTurn,
)


def _s1():
    from backend.services.studio.automotion import stage1_profiler as m
    return m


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
    s1 = _s1()
    bs_found = False
    bs_band: tuple[float, float] | None = None
    if video_path is not None:
        vpath = Path(video_path).expanduser().resolve()
        if vpath.is_file() and duration_sec > 0.0:
            try:
                bs_found, bs_band = s1.burned_subtitles.detect(vpath, duration_sec)
            except Exception as exc:  # noqa: BLE001
                s1.logger.debug("stage1 burned subtitle detection failed (%s)", type(exc).__name__)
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
    s1 = _s1()
    if isinstance(video_or_frames, (str, Path)):
        vpath = Path(video_or_frames).expanduser().resolve()
        if not vpath.is_file():
            return []
        width, height, dur = s1._probe_video(vpath)
        duration_sec = dur if duration_sec is None else duration_sec
        if s1.classify_aspect_source(width, height) != "wide_16_9":
            return []
        frames_rgb, times = s1._decode_sampled_frames(
            vpath,
            src_w=width,
            src_h=height,
            duration_sec=duration_sec,
            cadence_sec=cadence_sec,
            sample_w=480,
        )
    else:
        frames_rgb = video_or_frames
        if s1.classify_aspect_source(width, height) != "wide_16_9":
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

    merged_zones = s1._merge_time_zones(raw_zones, duration_sec=duration_sec, merge_gap_sec=0.45)
    # Snap near-boundary wide graphics cleanly to 0.0 / duration_sec so final-second charts never flicker back to 9:16
    snapped_zones = [
        (
            0.0 if z0 <= 0.55 else z0,
            round(float(duration_sec), 3) if (float(duration_sec) - z1) <= 0.90 else z1,
        )
        for z0, z1 in merged_zones
    ]
    return s1._merge_time_zones(snapped_zones, duration_sec=duration_sec, merge_gap_sec=0.45)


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
    s1 = _s1()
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

        explicit_host = bool(s1._HOST_PREFIX_RE.search(txt))
        is_question = bool(s1._QUESTION_END_RE.search(txt))
        lookback_parts: list[str] = [txt]
        lookback_count = 0
        cur_lb = idx
        while cur_lb > 0 and lookback_count < 3:
            prev_c = captions[cur_lb - 1]
            if (
                float(captions[cur_lb].start) - float(prev_c.end) <= 0.12
                and not s1._QUESTION_END_RE.search(str(prev_c.text or "").strip())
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
            s1._INTERVIEW_PROMPT_RE.search(probe_q_txt)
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
    s1 = _s1()
    _ = work_dir  # API compatibility for pipeline callers passing a scratch directory
    if isinstance(clip_or_video, CleanClipBundle):
        video_path = Path(clip_or_video.clean_video_path).expanduser().resolve()
        use_captions = captions if captions is not None else clip_or_video.captions
    else:
        video_path = Path(clip_or_video).expanduser().resolve()
        use_captions = captions

    if not video_path.is_file():
        raise FileNotFoundError(f"Video to profile does not exist: {video_path}")

    width, height, duration_sec = s1._probe_video(video_path)
    aspect_source = s1.classify_aspect_source(width, height)

    frames_rgb, times = s1._decode_sampled_frames(
        video_path,
        src_w=width,
        src_h=height,
        duration_sec=duration_sec,
        cadence_sec=face_cadence_sec,
    )
    dominant_oklch, color_temperature, noise_and_texture = s1.classify_photometry(
        frames_rgb,
        sample_limit=color_sample_count,
    )
    raw_crop_x, raw_crop_track = s1._run_production_auto_frame(
        video_path,
        width=width,
        height=height,
        duration_sec=duration_sec,
        aspect_source=aspect_source,
    )
    raw_boxes, real_face_flags, busyness_scores, confident_faces_per_frame = s1._scan_raw_faces_and_busyness(
        frames_rgb
    )
    source_has_burned_subtitles, burned_subtitle_band = s1.detect_native_burned_subtitles(
        video_path,
        frames_rgb=frames_rgb,
        duration_sec=duration_sec,
    )
    framing_crop_x, framing_crop_track = s1._sanitize_framing_crop_track(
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
    face_tracks = s1._build_face_track_samples(
        raw_boxes,
        times,
        framing_crop_track=framing_crop_track,
        src_w=width,
        src_h=height,
    )
    wide_graphic_zones = (
        s1.detect_native_wide_graphic_zones(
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
    busy_no_overlay = s1._extract_no_overlay_zones(
        times,
        real_face_flags,
        busyness_scores,
        cadence_sec=face_cadence_sec,
        duration_sec=duration_sec,
    )
    no_overlay_zones = s1._merge_time_zones(
        busy_no_overlay + wide_graphic_zones,
        duration_sec=duration_sec,
        merge_gap_sec=0.35,
    )
    speaker_turns = s1.infer_speaker_turns(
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

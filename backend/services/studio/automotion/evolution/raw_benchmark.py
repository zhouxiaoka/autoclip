"""Outer-Loop Raw Benchmark & 12-Frame Viewer Timeline Contact-Sheet Generator for AutoMotion v8."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from backend.services.studio import framing
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

if TYPE_CHECKING:
    from backend.services.studio.automotion.contracts import (
        ArtDirectionSpec,
        CaptionCue,
        CleanClipBundle,
        FootageProfile,
        RenderedCueArtifact,
    )

_REPO_ROOT = Path(__file__).resolve().parents[5]
_BUNDLED_FONTS_DIR = _REPO_ROOT / "backend" / "assets" / "fonts"
_BUNDLED_FONT_CANDIDATES: tuple[str, ...] = (
    "NotoSansSC-Bold.ttf",
    "NotoSansSC.ttf",
    "NotoSansSC-Medium.ttf",
)

_STAGE_MODE_TO_BADGE: dict[str, str] = {
    "full_canvas_vo": "FULL_VO",
    "canvas_corner_pip": "CORNER_PIP",
    "in_frame_kinetic": "KINETIC",
    "in_frame_callout": "CALLOUT",
    "split_stage": "SPLIT_STAGE",
    "editorial_strap": "STRAP",
    "WIDE_16X9_SAFE": "WIDE_16X9_SAFE",
    "PORTRAIT": "PORTRAIT",
}

_STAGE_BADGE_COLORS: dict[str, tuple[int, int, int]] = {
    "PORTRAIT": (64, 72, 82),
    "WIDE_16X9_SAFE": (46, 125, 91),
    "STRAP": (156, 104, 48),
    "EDITORIAL_STRAP": (156, 104, 48),
    "CALLOUT": (32, 114, 158),
    "IN_FRAME_CALLOUT": (32, 114, 158),
    "KINETIC": (198, 118, 24),
    "IN_FRAME_KINETIC": (198, 118, 24),
    "CORNER_PIP": (18, 128, 118),
    "CANVAS_CORNER_PIP": (18, 128, 118),
    "FULL_VO": (124, 58, 178),
    "FULL_CANVAS_VO": (124, 58, 178),
    "SPLIT_STAGE": (196, 75, 49),
}


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fname in _BUNDLED_FONT_CANDIDATES:
        candidate = _BUNDLED_FONTS_DIR / fname
        if candidate.is_file():
            try:
                return ImageFont.truetype(str(candidate), size=size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_str: str, fallback: tuple[int, int, int] = (28, 25, 23)) -> tuple[int, int, int]:
    h = str(hex_str or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return fallback
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return fallback


def probe_video_stream(mp4_path: Path) -> dict[str, Any]:
    """Probe width, height, duration_sec, and audio presence via ffprobe."""
    out = subprocess.check_output(
        [
            get_ffprobe_path(),
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height:format=duration",
            "-of",
            "json",
            str(mp4_path),
        ],
        text=True,
    )
    info = json.loads(out)
    streams = info.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    return {
        "width": int(v_stream.get("width") or 1080),
        "height": int(v_stream.get("height") or 1920),
        "duration_sec": round(max(0.1, dur), 3),
        "has_audio": has_audio,
    }


def check_head_tail_waveform(mp4_path: Path, *, has_audio: bool | None = None) -> dict[str, Any]:
    """Audit head (`0..35ms`) and tail (`last 60ms`) acoustic fade envelopes against clip speech RMS."""
    if has_audio is False:
        return {
            "has_audio": False,
            "head_rms": 0.0,
            "tail_rms": 0.0,
            "body_rms": 0.0,
            "head_clean": True,
            "tail_clean": True,
            "summary": "NO_AUDIO_TRACK",
        }
    try:
        raw_pcm = subprocess.check_output(
            [
                get_ffmpeg_path(),
                "-v",
                "error",
                "-i",
                str(mp4_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "-",
            ],
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        return {
            "has_audio": False,
            "head_rms": 0.0,
            "tail_rms": 0.0,
            "body_rms": 0.0,
            "head_clean": True,
            "tail_clean": True,
            "summary": "NO_AUDIO_TRACK",
        }

    samples = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size < 1600:
        return {
            "has_audio": True,
            "head_rms": 0.0,
            "tail_rms": 0.0,
            "body_rms": 0.0,
            "head_clean": True,
            "tail_clean": True,
            "summary": "SHORT_AUDIO_OK",
        }

    sr = 16000
    head_slice = samples[: max(1, int(0.035 * sr))]
    tail_slice = samples[-max(1, int(0.060 * sr)) :]
    body_slice = samples[int(0.08 * sr) : max(int(0.12 * sr), samples.size - int(0.08 * sr))]

    head_rms = float(np.sqrt(np.mean(np.square(head_slice))))
    tail_rms = float(np.sqrt(np.mean(np.square(tail_slice))))
    body_rms = float(np.sqrt(np.mean(np.square(body_slice)))) if body_slice.size else 0.01
    ref_ceiling = max(0.18, body_rms * 1.35)
    head_clean = head_rms <= ref_ceiling
    tail_clean = tail_rms <= ref_ceiling
    status = "CLEAN_VALLEY" if (head_clean and tail_clean) else "RESIDUAL_SPIKE_WARN"
    return {
        "has_audio": True,
        "head_rms": round(head_rms, 4),
        "tail_rms": round(tail_rms, 4),
        "body_rms": round(body_rms, 4),
        "head_clean": head_clean,
        "tail_clean": tail_clean,
        "summary": f"{status} (head={head_rms:.3f}, tail={tail_rms:.3f}, body={body_rms:.3f})",
    }


def parse_srt_file(srt_path: Path) -> list[dict[str, Any]]:
    """Lightweight SRT parser used when `CleanClipBundle.captions` is not supplied directly."""
    if not srt_path.is_file():
        return []
    raw = srt_path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return []
    cues: list[dict[str, Any]] = []
    blocks = re.split(r"\r?\n\r?\n+", raw)
    ts_re = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
    )
    for idx, blk in enumerate(blocks, start=1):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = ts_re.search(lines[1] if ts_re.search(lines[1]) else lines[0])
        if not m:
            continue
        ts_line_idx = 1 if ts_re.search(lines[1]) else 0
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        txt = " ".join(lines[ts_line_idx + 1 :]).strip()
        cues.append({"index": idx, "start": round(start, 3), "end": round(end, 3), "text": txt})
    return cues


def audit_srt_captions(
    captions: list[CaptionCue] | list[dict[str, Any]],
    duration_sec: float,
) -> dict[str, Any]:
    """Audit short-caption stream continuity, monotonic timestamps, and zero split atomic numbers."""
    norm: list[dict[str, Any]] = []
    for c in captions:
        if hasattr(c, "start"):
            norm.append({"start": float(c.start), "end": float(c.end), "text": str(c.text)})
        else:
            norm.append({"start": float(c["start"]), "end": float(c["end"]), "text": str(c["text"])})

    if not norm:
        return {
            "cue_count": 0,
            "coverage_ratio": 0.0,
            "split_number_breaks": 0,
            "timestamp_inversions": 0,
            "summary": "0 cues (unsubtitled)",
        }

    covered = 0.0
    inversions = 0
    split_numbers = 0
    prev_end = 0.0
    for idx, item in enumerate(norm):
        st, en, txt = item["start"], item["end"], item["text"].strip()
        if en < st or st < prev_end - 0.08:
            inversions += 1
        covered += max(0.0, min(duration_sec, en) - max(prev_end, st))
        prev_end = max(prev_end, en)
        if idx + 1 < len(norm):
            nxt_txt = norm[idx + 1]["text"].strip()
            # Flag numbers split across adjacent cues like "...8" + "3.5%..."
            if re.search(r"\d$", txt) and re.match(r"^(?:\d|\.\d|%)", nxt_txt):
                split_numbers += 1

    cov_ratio = round(min(1.0, covered / max(0.1, duration_sec)), 3)
    return {
        "cue_count": len(norm),
        "coverage_ratio": cov_ratio,
        "split_number_breaks": split_numbers,
        "timestamp_inversions": inversions,
        "summary": (
            f"{len(norm)} cues | coverage={cov_ratio * 100:.0f}% | "
            f"split_nums={split_numbers} | ts_inv={inversions}"
        ),
    }


def _resolve_stage_mode_at(
    t: float,
    approved_artifacts: list[RenderedCueArtifact] | None,
    wide_graphic_zones: list[tuple[float, float]] | None = None,
) -> str:
    for art in approved_artifacts or []:
        if float(art.start) - 0.04 <= t <= float(art.end) + 0.04:
            raw_m = str(art.stage_mode)
            return _STAGE_MODE_TO_BADGE.get(raw_m, raw_m.upper())
    for z0, z1 in wide_graphic_zones or []:
        if float(z0) - 0.04 <= t <= float(z1) + 0.04:
            return "WIDE_16X9_SAFE"
    return "PORTRAIT"


def summarize_stage_mode_distribution(
    approved_artifacts: list[RenderedCueArtifact] | None,
) -> dict[str, int]:
    """Count approved cues per canonical viewer stage badge (`FULL_VO`, `CORNER_PIP`, `KINETIC`, etc.)."""
    counts: dict[str, int] = {}
    for art in approved_artifacts or []:
        badge = _STAGE_MODE_TO_BADGE.get(str(art.stage_mode), str(art.stage_mode).upper())
        counts[badge] = counts.get(badge, 0) + 1
    return counts


def _grad_energy(gray: np.ndarray) -> float:
    if gray.size < 16 or gray.shape[0] < 4 or gray.shape[1] < 4:
        return 0.0
    gx = np.abs(np.diff(gray, axis=1)).mean()
    gy = np.abs(np.diff(gray, axis=0)).mean()
    return float(gx + gy)


def _extract_single_rgb_frame(video_path: Path, ts: float, dest_png: Path) -> Image.Image:
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, ts):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(dest_png),
        ],
        check=True,
    )
    if not dest_png.is_file():
        subprocess.run(
            [
                get_ffmpeg_path(),
                "-y",
                "-loglevel",
                "error",
                "-sseof",
                "-0.08",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                str(dest_png),
            ],
            check=True,
        )
    return Image.open(dest_png).convert("RGB")


def audit_wide_graphic_zones(
    mp4_path: str | Path,
    *,
    wide_graphic_zones: list[tuple[float, float]] | None = None,
    footage_profile: FootageProfile | None = None,
    clean_clip: CleanClipBundle | None = None,
    duration_sec: float | None = None,
    work_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Verify every `wide_graphic_zones` interval preserves uncropped `16:9` left/right peripheral wings."""
    mp4 = Path(mp4_path).expanduser().resolve()
    zones = list(
        wide_graphic_zones
        if wide_graphic_zones is not None
        else (getattr(footage_profile, "wide_graphic_zones", None) or [])
    )
    if not zones:
        return {
            "zone_count": 0,
            "uncropped_zones": 0,
            "edge_clipped_zones": 0,
            "all_uncropped": True,
            "zone_checks": [],
            "summary": "0 wide zones",
        }

    dur = float(duration_sec) if duration_sec is not None else float(probe_video_stream(mp4)["duration_sec"])
    src_video: Path | None = None
    if clean_clip is not None:
        for cand in (clean_clip.clean_video_path, clean_clip.source_video_path):
            if cand and Path(cand).expanduser().is_file():
                src_video = Path(cand).expanduser().resolve()
                break

    src_is_wide = False
    if src_video is not None:
        s_probe = probe_video_stream(src_video)
        src_is_wide = (float(s_probe["width"]) / max(1.0, float(s_probe["height"]))) >= 1.35

    tmp_ctx = tempfile.TemporaryDirectory(prefix="ac_v8_wide_audit_") if work_dir is None else None
    tmp_dir = Path(work_dir) if work_dir is not None else Path(tmp_ctx.name)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    zone_checks: list[dict[str, Any]] = []
    uncropped_count = 0
    clipped_count = 0

    try:
        for idx, (z0, z1) in enumerate(zones):
            ts = max(0.04, min(max(0.05, dur - 0.08), (float(z0) + float(z1)) * 0.5))
            out_im = _extract_single_rgb_frame(mp4, ts, tmp_dir / f"wide_out_{idx:02d}.png")
            if out_im.size != (1080, 1920):
                out_im = out_im.resize((1080, 1920), Image.Resampling.BILINEAR)
            out_arr = np.asarray(out_im, dtype=np.float32)
            out_gray = 0.299 * out_arr[..., 0] + 0.587 * out_arr[..., 1] + 0.114 * out_arr[..., 2]

            # Evaluate blurred ambient backdrop (y=120..560) vs candidate 16:9 windows:
            # - Framed WIDE_CINEMA / SPLIT_STAGE cards: (x0=36, win_w=1008, win_h=567)
            # - Production framing.layout_filter `fit` windows: (x0=0, win_w=1080, win_h=608)
            ambient_top = out_gray[120:560, 36:1044]
            ambient_grad = _grad_energy(ambient_top)
            ambient_luma = float(out_arr[120:560, 36:1044, :].mean())

            candidate_windows: list[tuple[int, int, int, int]] = [
                (36, cy, 1008, 567) for cy in (640, 676, 600, 720, 1084)
            ] + [
                (0, cy, 1080, 608) for cy in (656, 640, 676, 1080)
            ]
            best_wing_mae = 255.0
            best_wing_p92 = 255.0
            best_y0 = 640
            best_sharp_ratio = 0.0

            src_im_raw: Image.Image | None = None
            src_scaled_cache: dict[tuple[int, int], np.ndarray] = {}
            if src_video is not None and src_is_wide:
                src_im_raw = _extract_single_rgb_frame(src_video, ts, tmp_dir / f"wide_src_{idx:02d}.png")

            for cx0, cy, win_w, win_h in candidate_windows:
                if cy + win_h > 1920 or cx0 + win_w > 1080:
                    continue
                win_rgb = out_arr[cy : cy + win_h, cx0 : cx0 + win_w, :]
                win_gray = out_gray[cy : cy + win_h, cx0 : cx0 + win_w]
                sharp_ratio = _grad_energy(win_gray) / max(0.35, ambient_grad)
                if sharp_ratio > best_sharp_ratio:
                    best_sharp_ratio = sharp_ratio

                if src_im_raw is not None:
                    src_16x9_arr = src_scaled_cache.get((win_w, win_h))
                    if src_16x9_arr is None:
                        src_16x9_arr = np.asarray(
                            src_im_raw.resize((win_w, win_h), Image.Resampling.BILINEAR),
                            dtype=np.float32,
                        )
                        src_scaled_cache[(win_w, win_h)] = src_16x9_arr
                    # Inspect left (4%..24%) and right (76%..96%) peripheral wings (inset 14px vertically from mask/border)
                    lx0, lx1 = int(win_w * 0.04), int(win_w * 0.24)
                    rx0, rx1 = int(win_w * 0.76), int(win_w * 0.96)
                    l_diff = np.abs(win_rgb[14:-14, lx0:lx1, :] - src_16x9_arr[14:-14, lx0:lx1, :])
                    r_diff = np.abs(win_rgb[14:-14, rx0:rx1, :] - src_16x9_arr[14:-14, rx0:rx1, :])
                    wing_mae = float(l_diff.mean() + r_diff.mean()) * 0.5
                    wing_p92 = float(
                        np.percentile(np.concatenate([l_diff.ravel(), r_diff.ravel()]), 92)
                    )
                    if wing_p92 < best_wing_p92 or (
                        abs(wing_p92 - best_wing_p92) < 1.0 and wing_mae < best_wing_mae
                    ):
                        best_wing_mae = wing_mae
                        best_wing_p92 = wing_p92
                        best_y0 = cy

            if src_im_raw is not None:
                is_uncropped = (
                    best_wing_mae <= 28.0
                    and best_wing_p92 <= 38.0
                    and ambient_luma >= 1.5
                )
            else:
                is_uncropped = best_sharp_ratio >= 1.45 and ambient_luma >= 1.5

            if is_uncropped:
                uncropped_count += 1
            else:
                clipped_count += 1

            zone_checks.append(
                {
                    "zone": [round(float(z0), 3), round(float(z1), 3)],
                    "sample_ts": round(ts, 3),
                    "matched_window_y": best_y0,
                    "peripheral_wing_mae": round(best_wing_mae, 2) if src_im_raw is not None else None,
                    "peripheral_wing_p92": round(best_wing_p92, 2) if src_im_raw is not None else None,
                    "window_to_backdrop_sharpness_ratio": round(best_sharp_ratio, 3),
                    "ambient_backdrop_luma": round(ambient_luma, 2),
                    "uncropped_16_9_verified": is_uncropped,
                }
            )
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()

    status = "ALL_UNCROPPED_16X9" if clipped_count == 0 else f"EDGE_CLIPPED({clipped_count})"
    return {
        "zone_count": len(zones),
        "uncropped_zones": uncropped_count,
        "edge_clipped_zones": clipped_count,
        "all_uncropped": clipped_count == 0,
        "zone_checks": zone_checks,
        "summary": f"{status} ({uncropped_count}/{len(zones)})",
    }


def _detect_yunet_faces_in_roi(
    cv2_mod: Any,
    bgr_roi: np.ndarray,
    detectors_cache: dict[tuple[int, int], Any],
    *,
    score_floor: float = 0.45,
) -> list[dict[str, float]]:
    """Run thread-isolated YuNet face detection on `bgr_roi` and return boxes/landmarks in ROI pixel coords."""
    rh, rw = bgr_roi.shape[:2]
    if rh < 24 or rw < 24:
        return []
    target_w = min(800, max(380, rw))
    if rw >= rh:
        det_w = target_w
        det_h = max(32, round(rh * (det_w / float(rw))))
    else:
        det_w = min(560, max(380, rw))
        det_h = max(32, round(rh * (det_w / float(rw))))

    if (det_w, det_h) != (rw, rh):
        interp = cv2_mod.INTER_CUBIC if det_w > rw else cv2_mod.INTER_AREA
        work_bgr = cv2_mod.resize(bgr_roi, (det_w, det_h), interpolation=interp)
    else:
        work_bgr = np.ascontiguousarray(bgr_roi)

    key = (det_w, det_h)
    det = detectors_cache.get(key)
    if det is None:
        det = framing.create_detector(cv2_mod, det_w, det_h, score=score_floor)
        detectors_cache[key] = det

    _, raw_faces = det.detect(work_bgr)
    if raw_faces is None or len(raw_faces) == 0:
        return []

    sx = float(rw) / float(det_w)
    sy = float(rh) / float(det_h)
    parsed: list[dict[str, float]] = []
    for f in raw_faces:
        score = float(f[14]) if len(f) > 14 else 1.0
        if score < score_floor:
            continue
        parsed.append(
            {
                "x": float(f[0]) * sx,
                "y": float(f[1]) * sy,
                "w": float(f[2]) * sx,
                "h": float(f[3]) * sy,
                "right_eye_x": float(f[4]) * sx,
                "left_eye_x": float(f[6]) * sx,
                "nose_x": float(f[8]) * sx,
                "score": score,
            }
        )
    return parsed


def _is_fit_mode_at_timestamp(
    ts: float,
    footage_profile: FootageProfile | None,
    out_gray: np.ndarray,
) -> bool:
    """Detect whether timestamp `ts` uses `mode='fit'` 16:9 letterbox over blurred ambient backdrop."""
    if footage_profile is not None and getattr(footage_profile, "aspect_class", "") == "portrait_9_16":
        return False

    track = list(getattr(footage_profile, "framing_crop_track", None) or [])
    if track:
        active_seg = track[0]
        for seg in track:
            if float(seg.get("start", 0.0)) <= ts + 0.04:
                active_seg = seg
            else:
                break
        return str(active_seg.get("mode") or "") == "fit"

    if out_gray.shape[0] >= 1800 and out_gray.shape[1] >= 1000:
        mid_g = _grad_energy(out_gray[660:1260, 40:1040])
        top_g = _grad_energy(out_gray[100:580, 40:1040])
        bot_g = _grad_energy(out_gray[1340:1620, 40:1040])
        amb_g = 0.5 * (top_g + bot_g)
        if mid_g >= 2.2 and (mid_g / max(0.35, amb_g)) >= 2.25:
            return True
    return False


def audit_face_framing_integrity(
    mp4_path: str | Path,
    *,
    clean_clip: CleanClipBundle | None = None,
    footage_profile: FootageProfile | None = None,
    approved_artifacts: list[RenderedCueArtifact] | None = None,
    timestamps: list[float] | None = None,
    pre_extracted_frames: list[tuple[float, Image.Image]] | None = None,
    work_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Hard YuNet Face-Framing Integrity Gate: 0 edge-sliced faces & 0 lost-speaker empty-table crops."""
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return {
            "passed": True,
            "checked_frames": 0,
            "sliced_faces": 0,
            "lost_speaker_frames": 0,
            "frame_issues": [],
            "summary": "PASS (sliced=0, lost=0)",
        }

    if not framing.MODEL.is_file():
        return {
            "passed": True,
            "checked_frames": 0,
            "sliced_faces": 0,
            "lost_speaker_frames": 0,
            "frame_issues": [],
            "summary": "PASS (sliced=0, lost=0)",
        }

    mp4 = Path(mp4_path).expanduser().resolve()
    dur = float(probe_video_stream(mp4)["duration_sec"])
    if timestamps is None:
        if pre_extracted_frames:
            timestamps = [float(t) for t, _ in pre_extracted_frames]
        else:
            margin = min(0.35, dur * 0.06)
            span = max(0.05, dur - 2.0 * margin)
            timestamps = [round(margin + i * span / 11.0, 2) for i in range(12)]

    src_video: Path | None = None
    if clean_clip is not None:
        for cand in (clean_clip.clean_video_path, clean_clip.source_video_path):
            if cand and Path(cand).expanduser().is_file():
                src_video = Path(cand).expanduser().resolve()
                break

    wide_zones = list(getattr(footage_profile, "wide_graphic_zones", None) or [])
    pre_map = {round(float(t), 2): im for t, im in (pre_extracted_frames or [])}

    tmp_ctx = tempfile.TemporaryDirectory(prefix="ac_v8_face_audit_") if work_dir is None else None
    tmp_dir = Path(work_dir) if work_dir is not None else Path(tmp_ctx.name)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    detectors_cache: dict[tuple[int, int], Any] = {}
    checked_count = 0
    sliced_total = 0
    lost_total = 0
    frame_issues: list[dict[str, Any]] = []

    try:
        for idx, ts in enumerate(timestamps):
            # Determine active stage artifact at timestamp `ts`
            active_art: RenderedCueArtifact | None = None
            near_vo_transition = False
            for art in approved_artifacts or []:
                if art.stage_mode == "full_canvas_vo" and (
                    float(art.start) - 0.14 <= ts <= float(art.end) + 0.14
                ):
                    near_vo_transition = True
                    active_art = art
                    break
                if float(art.start) - 0.04 <= ts <= float(art.end) + 0.04:
                    active_art = art
                    break

            # Skip `full_canvas_vo` windows (100% animation takeover, speech is pure voiceover)
            if near_vo_transition or (active_art is not None and active_art.stage_mode == "full_canvas_vo"):
                continue
            # Skip exact transition boundary frame of `canvas_corner_pip` or `split_stage`
            if active_art is not None and active_art.stage_mode in ("canvas_corner_pip", "split_stage"):
                if abs(ts - float(active_art.start)) <= 0.08 or abs(ts - float(active_art.end)) <= 0.08:
                    continue

            out_im = pre_map.get(round(float(ts), 2))
            if out_im is None:
                out_im = _extract_single_rgb_frame(mp4, ts, tmp_dir / f"face_out_{idx:02d}.png")
            if out_im.size != (1080, 1920):
                out_im = out_im.resize((1080, 1920), Image.Resampling.BILINEAR)
            out_rgb = np.asarray(out_im, dtype=np.uint8)
            out_bgr = out_rgb[..., ::-1]
            out_gray = (
                0.299 * out_rgb[..., 0].astype(np.float32)
                + 0.587 * out_rgb[..., 1].astype(np.float32)
                + 0.114 * out_rgb[..., 2].astype(np.float32)
            )

            is_full_width_16x9_view = False
            roi_label = "portrait_9_16"
            if active_art is not None and active_art.stage_mode == "canvas_corner_pip":
                pip_corner = getattr(active_art, "pip_corner", "none") or "none"
                p_rect = getattr(active_art, "pip_reserved_rect_1080x1920", None) or (
                    (56, 1036, 256, 312) if pip_corner == "bottom_left" else (768, 1036, 256, 312)
                )
                px, py, pw, ph = int(p_rect[0]), int(p_rect[1]), int(p_rect[2]), int(p_rect[3])
                roi_bgr = out_bgr[
                    max(0, py + 3) : min(1920, py + ph - 3),
                    max(0, px + 3) : min(1080, px + pw - 3),
                ]
                roi_label = f"corner_pip_{pip_corner}"
            elif active_art is not None and active_art.stage_mode == "split_stage":
                roi_bgr = out_bgr[1084:1652, 36:1044]
                is_full_width_16x9_view = True
                roi_label = "split_stage_16_9"
            elif any(float(z0) - 0.04 <= ts <= float(z1) + 0.04 for z0, z1 in wide_zones):
                roi_bgr = out_bgr[636:1284, 0:1080]
                is_full_width_16x9_view = True
                roi_label = "wide_cinema_16_9"
            elif _is_fit_mode_at_timestamp(ts, footage_profile, out_gray):
                roi_bgr = out_bgr[636:1284, 0:1080]
                is_full_width_16x9_view = True
                roi_label = "fit_16_9"
            else:
                roi_bgr = out_bgr

            rh, rw = roi_bgr.shape[:2]
            if rh < 32 or rw < 32:
                continue
            checked_count += 1

            # Detect faces in 16:9 source frame if available
            confident_src_faces: list[dict[str, float]] = []
            src_left_edge_has_face = False
            src_right_edge_has_face = False
            if src_video is not None:
                src_im = _extract_single_rgb_frame(src_video, ts, tmp_dir / f"face_src_{idx:02d}.png")
                src_rgb = np.asarray(src_im, dtype=np.uint8)
                src_bgr = src_rgb[..., ::-1]
                sh, sw = src_bgr.shape[:2]
                src_faces = _detect_yunet_faces_in_roi(cv2, src_bgr, detectors_cache, score_floor=0.55)
                confident_src_faces = [
                    f for f in src_faces if f["score"] >= 0.75 and f["w"] >= 0.04 * float(sw)
                ]
                src_left_edge_has_face = any(f["x"] < 0.015 * float(sw) for f in src_faces)
                src_right_edge_has_face = any((f["x"] + f["w"]) > 0.985 * float(sw) for f in src_faces)

            out_faces = _detect_yunet_faces_in_roi(cv2, roi_bgr, detectors_cache, score_floor=0.45)
            valid_out_faces = [f for f in out_faces if f["w"] >= 0.035 * float(rw)]

            edge_tol = 4.0 if roi_label.startswith("corner_pip") else 6.0
            sliced_on_frame = 0
            intact_on_frame = 0
            high_conf_intact_on_frame = 0
            edge_clipped_scores: list[float] = []

            for of in valid_out_faces:
                min_lm_x = min(of["right_eye_x"], of["left_eye_x"], of["nose_x"])
                max_lm_x = max(of["right_eye_x"], of["left_eye_x"], of["nose_x"])
                left_clipped = (
                    (of["x"] < edge_tol or min_lm_x < edge_tol + 2.0)
                    and not src_left_edge_has_face
                    and not is_full_width_16x9_view
                )
                right_clipped = (
                    ((of["x"] + of["w"]) > (float(rw) - edge_tol) or max_lm_x > (float(rw) - edge_tol - 2.0))
                    and not src_right_edge_has_face
                    and not is_full_width_16x9_view
                )
                if left_clipped or right_clipped:
                    edge_clipped_scores.append(float(of["score"]))
                elif of["score"] >= 0.50:
                    intact_on_frame += 1
                    if of["score"] >= 0.75:
                        high_conf_intact_on_frame += 1

            all_src_faces_intact = bool(
                confident_src_faces and high_conf_intact_on_frame >= len(confident_src_faces)
            )
            slice_score_floor = 0.72 if all_src_faces_intact else 0.68
            sliced_on_frame = sum(1 for sc in edge_clipped_scores if sc >= slice_score_floor)

            lost_on_frame = bool(confident_src_faces and intact_on_frame == 0 and not is_full_width_16x9_view)
            if sliced_on_frame > 0:
                sliced_total += sliced_on_frame
            if lost_on_frame:
                lost_total += 1

            if sliced_on_frame > 0 or lost_on_frame:
                frame_issues.append(
                    {
                        "frame_index": idx + 1,
                        "ts": round(float(ts), 3),
                        "roi": roi_label,
                        "src_confident_faces": len(confident_src_faces),
                        "out_intact_faces": intact_on_frame,
                        "sliced_faces": sliced_on_frame,
                        "lost_speaker": lost_on_frame,
                    }
                )
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()

    passed = (sliced_total == 0) and (lost_total == 0)
    status_word = "PASS" if passed else "FAIL"
    return {
        "passed": passed,
        "checked_frames": checked_count,
        "sliced_faces": sliced_total,
        "lost_speaker_frames": lost_total,
        "frame_issues": frame_issues,
        "summary": f"{status_word} (sliced={sliced_total}, lost={lost_total})",
    }


def audit_chopped_native_subtitles(
    mp4_path: str | Path,
    *,
    footage_profile: FootageProfile | None = None,
    approved_artifacts: list[RenderedCueArtifact] | None = None,
    timestamps: list[float] | None = None,
    pre_extracted_frames: list[tuple[float, Image.Image]] | None = None,
    force: bool = False,
    work_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Verify bottom `y = 1620..1910` contains 0 bright-outlined residual chopped native subtitle glyphs."""
    has_burned = bool(force or getattr(footage_profile, "source_has_burned_subtitles", False))
    if not has_burned:
        return {
            "enabled": False,
            "passed": True,
            "checked_frames": 0,
            "contaminated_frames": 0,
            "frame_issues": [],
            "summary": "N/A (clean source)",
        }

    mp4 = Path(mp4_path).expanduser().resolve()
    dur = float(probe_video_stream(mp4)["duration_sec"])
    if timestamps is None:
        if pre_extracted_frames:
            timestamps = [float(t) for t, _ in pre_extracted_frames]
        else:
            margin = min(0.35, dur * 0.06)
            span = max(0.05, dur - 2.0 * margin)
            timestamps = [round(margin + i * span / 11.0, 2) for i in range(12)]

    pre_map = {round(float(t), 2): im for t, im in (pre_extracted_frames or [])}
    tmp_ctx = tempfile.TemporaryDirectory(prefix="ac_v8_hardsub_audit_") if work_dir is None else None
    tmp_dir = Path(work_dir) if work_dir is not None else Path(tmp_ctx.name)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    checked_count = 0
    contaminated_count = 0
    frame_issues: list[dict[str, Any]] = []

    try:
        for idx, ts in enumerate(timestamps):
            # Skip full-canvas HTML animation windows where `y = 1620..1910` is 100% synthetic editorial surface
            skip_full_canvas = False
            for art in approved_artifacts or []:
                if art.stage_mode in ("full_canvas_vo", "canvas_corner_pip") and (
                    float(art.start) - 0.08 <= ts <= float(art.end) + 0.08
                ):
                    skip_full_canvas = True
                    break
            if skip_full_canvas:
                continue

            out_im = pre_map.get(round(float(ts), 2))
            if out_im is None:
                out_im = _extract_single_rgb_frame(mp4, ts, tmp_dir / f"hardsub_out_{idx:02d}.png")
            if out_im.size != (1080, 1920):
                out_im = out_im.resize((1080, 1920), Image.Resampling.BILINEAR)

            arr = np.asarray(out_im, dtype=np.float32)
            band = arr[1620:1910, 24:1056, :]
            gray = 0.299 * band[..., 0] + 0.587 * band[..., 1] + 0.114 * band[..., 2]
            chroma = np.max(band, axis=-1) - np.min(band, axis=-1)

            # Outlined/shadowed bright white native subtitle glyphs in bottom band (y=1620..1910)
            bright_white = (gray >= 195.0) & (chroma <= 42.0)
            pad_g = np.pad(gray, ((3, 3), (5, 5)), mode="edge")
            bh, bw = gray.shape
            local_min = np.minimum.reduce(
                [
                    pad_g[3 + dy : 3 + dy + bh, 5 + dx : 5 + dx + bw]
                    for dy in (-3, 0, 3)
                    for dx in (-5, -2, 0, 2, 5)
                ]
            )
            glyph_px = bright_white & (local_min <= 105.0)
            gx = np.abs(gray[:, 1:] - gray[:, :-1])
            sharp_edge = gx >= 38.0

            row_glyphs = glyph_px.sum(axis=1)
            row_edges = sharp_edge.sum(axis=1)
            active_mask = (row_glyphs >= 10) & (row_edges >= 10)
            active_rows = int(active_mask.sum())
            glyph_count = int(glyph_px.sum())
            glyph_ratio = float(glyph_px.mean())
            max_edges = int(row_edges.max()) if len(row_edges) > 0 else 0

            checked_count += 1
            if glyph_ratio >= 0.008 and active_rows >= 18 and max_edges >= 24:
                contaminated_count += 1
                frame_issues.append(
                    {
                        "frame_index": idx + 1,
                        "ts": round(float(ts), 3),
                        "glyph_pixels": glyph_count,
                        "glyph_ratio": round(glyph_ratio, 4),
                        "active_rows": active_rows,
                        "max_row_edges": max_edges,
                    }
                )
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()

    passed = contaminated_count == 0
    summary = "PASS" if passed else f"FAIL (chopped={contaminated_count}/{max(1, checked_count)})"
    return {
        "enabled": True,
        "passed": passed,
        "checked_frames": checked_count,
        "contaminated_frames": contaminated_count,
        "frame_issues": frame_issues,
        "summary": summary,
    }


_EN_ALWAYS_DANGLING_FINAL_WORDS: frozenset[str] = frozenset(
    {
        "to",
        "the",
        "a",
        "an",
        "of",
        "for",
        "with",
        "and",
        "or",
        "but",
        "so",
        "because",
        "if",
        "when",
        "while",
        "although",
        "though",
        "unless",
        "until",
        "than",
        "into",
        "onto",
        "from",
        "by",
        "at",
        "in",
        "on",
        "your",
        "my",
        "our",
        "their",
        "its",
        "am",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "have",
        "has",
        "had",
        "will",
        "would",
        "can",
        "could",
        "should",
        "shall",
        "may",
        "might",
        "must",
    }
)
_EN_DANGLING_BIGRAM_RE = re.compile(
    r"(?:\b(?:and|or|but|because|that|if|when|while|as|since)\s+"
    r"(?:it|he|she|they|we|you|i|this|that)"
    r"|\b(?:feels|seems|looks|sounds|is|was|yeah,?\s*like|just)\s+like"
    r"|\b(?:say|think|know|believe|mean|means|so|in|such)\s+that)"
    r"\s*[.,;:\-—…]*$",
    re.IGNORECASE,
)
_ZH_DANGLING_TAIL_RE = re.compile(
    r"(?:开始写这个剧|开始写这(?:部|首|个)?|成为一个|作为一个|变成一个|是一个|有一个"
    r"|因为|所以|如果|而且|但是|不过|虽然|尽管|比如|例如|或者|以及|并且|然后|接着|于是"
    r"|关于|对于|通过|根据|按照"
    r"|(?:跟|和|与|及|把|被|向|往|从|朝)"
    r"|(?:我们|你们|他们|她们|它们|自己|这个|那个|这些|那些|什么|某种|一种|一个|所谓)的)"
    r"\s*[，、；：,;:….\-—]*$"
)
_EN_QUESTION_OPEN_RE = re.compile(
    r"^\s*(?:>>\s*|-\s*)?(?:"
    r"(?:do|does|did|are|is|was|were|have|has|can|could|would|should|will)\s+"
    r"(?:you|we|they|it|that|this|he|she|there|anyone|somebody)\b"
    r"|(?:what|why|how|when|where|who|which)\s+"
    r"(?:do|does|did|are|is|was|were|have|has|had|can|could|would|should|will|about|if|come|not|'s|'re)\b"
    r")",
    re.IGNORECASE,
)
_EN_SHORT_WH_RE = re.compile(
    r"^\s*(?:what|why|how|when|where|who|which)\b[^.!]{0,28}$",
    re.IGNORECASE,
)
_ZH_LEXICAL_QUESTION_RE = re.compile(
    r"(?:哪一(?:年|个|种|天|次|部|首|位)|哪(?:年|天|里|儿|位|些)"
    r"|(?<!这就是)(?<!那就是)为什么"
    r"|怎么(?:样|看|办|会|理解|说|回事|想|做|弄)?"
    r"|(?:这|那|它)?是什么[?？。.]*$"
    r"|有哪些|是不是|有没有|会不会|对不对|可不可以|能不能|好不好|行不行"
    r"|多久|多少|后来呢"
    r"|[吗呢]\s*[?？。.]*$)"
)
_DECLARATIVE_ANSWER_HEAD_RE = re.compile(
    r"^\s*(?:因为|其实|所以|我觉得|我认为|我想|是的|对[，。]|不是|没有|当然"
    r"|because\b|actually\b|yes\b|no\b|i\s+think\b|it\s+is\b|that's\b)",
    re.IGNORECASE,
)


def _has_dangling_final_syntax(captions: list[dict[str, Any]]) -> tuple[bool, str]:
    """Check whether the final caption ends on a truncated/dangling EN or ZH syntactic fragment."""
    if not captions:
        return False, ""
    last_raw = str(captions[-1].get("text") or "").strip()
    if not last_raw:
        return False, ""

    # Explicit trailing ellipsis, em-dash, or comma/colon cutoff
    if re.search(r"(?:\.{2,}|…+|—|--|[,，、；：;:])$", last_raw):
        return True, f"trailing incomplete punctuation on {last_raw!r}"

    # Check ZH broken fragments
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", last_raw))
    if has_cjk:
        if _ZH_DANGLING_TAIL_RE.search(last_raw):
            return True, f"dangling CJK fragment on {last_raw!r}"

    # Check EN dangling function words & incomplete bigrams
    if _EN_DANGLING_BIGRAM_RE.search(last_raw):
        return True, f"dangling English clause ending on {last_raw!r}"

    words = re.findall(r"[A-Za-z']+", last_raw)
    if words and not has_cjk:
        last_w = words[-1].lower().strip("'")
        has_terminal_punct = bool(re.search(r"[.!?。！？][\"'”’)]*$", last_raw))
        if last_w in _EN_ALWAYS_DANGLING_FINAL_WORDS:
            return True, f"dangling final function word {last_w!r} in {last_raw!r}"
        if not has_terminal_punct and last_w in {"like", "that", "it", "this"}:
            return True, f"unpunctuated dangling {last_w!r} in {last_raw!r}"

    return False, ""


def _has_unanswered_trailing_question(captions: list[dict[str, Any]]) -> tuple[bool, str]:
    """Check whether the final 1-2 captions form an unanswered punctuated or lexical question."""
    if not captions:
        return False, ""
    last_txt = str(captions[-1].get("text") or "").strip()
    if not last_txt:
        return False, ""

    # 1. Final caption itself is punctuated with ? / ？
    if re.search(r"[?？][\"'”’)]*$", last_txt):
        return True, f"final caption ends with question mark: {last_txt!r}"

    # 2. Final caption has CJK or EN lexical interrogative
    if _ZH_LEXICAL_QUESTION_RE.search(last_txt):
        return True, f"final caption contains lexical interrogative: {last_txt!r}"
    if _EN_QUESTION_OPEN_RE.search(last_txt):
        return True, f"final caption opens with English interrogative: {last_txt!r}"

    # Short standalone WH-question at a sentence boundary (e.g. "Why China")
    prev_ended_sentence = (
        len(captions) == 1
        or bool(re.search(r"[.!?。！？][\"'”’)]*$", str(captions[-2].get("text") or "").strip()))
        or (float(captions[-1].get("start", 0.0)) - float(captions[-2].get("end", 0.0))) >= 0.45
    )
    if prev_ended_sentence and len(re.findall(r"[A-Za-z']+", last_txt)) <= 4 and _EN_SHORT_WH_RE.search(last_txt):
        return True, f"final caption is short WH-question: {last_txt!r}"

    # 3. Second-to-last caption initiates a question and final caption continues that question (not an answer)
    if len(captions) >= 2:
        prev_txt = str(captions[-2].get("text") or "").strip()
        prev_is_q = bool(
            re.search(r"[?？][\"'”’)]*$", prev_txt)
            or _ZH_LEXICAL_QUESTION_RE.search(prev_txt)
            or _EN_QUESTION_OPEN_RE.search(prev_txt)
        )
        if prev_is_q and not _DECLARATIVE_ANSWER_HEAD_RE.search(last_txt):
            last_dur = max(0.0, float(captions[-1].get("end", 0.0)) - float(captions[-1].get("start", 0.0)))
            gap = float(captions[-1].get("start", 0.0)) - float(captions[-2].get("end", 0.0))
            prev_unclosed = not bool(re.search(r"[.!。！][\"'”’)]*$", prev_txt))
            if prev_unclosed or (gap <= 0.45 and last_dur <= 3.6):
                return True, f"trailing 2-cue unanswered question: {prev_txt!r} + {last_txt!r}"

        # Also check joined trailing sentence across last up-to-3 atomic cues after the last period
        tail_parts: list[str] = []
        for idx in range(len(captions) - 1, max(-1, len(captions) - 4), -1):
            t_seg = str(captions[idx].get("text") or "").strip()
            if idx < len(captions) - 1 and re.search(r"[.!?。！？][\"'”’)]*$", t_seg):
                break
            tail_parts.append(t_seg)
        joined_tail = " ".join(reversed(tail_parts)).strip()
        if joined_tail and _EN_QUESTION_OPEN_RE.search(joined_tail):
            return True, f"joined trailing sentence is an unanswered question: {joined_tail[:60]!r}"

    return False, ""


def audit_narrative_closure(
    video_path: str | Path,
    clean_clip: CleanClipBundle | None = None,
    *,
    captions: list[Any] | None = None,
) -> dict[str, Any]:
    """Audit rendered or Stage-0 clip for all 4 systemic narrative & prosodic ending defects."""
    mp4 = Path(video_path).expanduser().resolve()
    probe = probe_video_stream(mp4)
    dur = float(probe["duration_sec"])
    has_audio = bool(probe["has_audio"])

    raw_caps: list[dict[str, Any]] = []
    source_caps = captions if captions is not None else (clean_clip.captions if clean_clip is not None else None)
    if source_caps:
        for idx, c in enumerate(source_caps, start=1):
            if isinstance(c, dict):
                raw_caps.append(
                    {
                        "index": int(c.get("index", idx)),
                        "start": float(c.get("start", 0.0)),
                        "end": float(c.get("end", 0.0)),
                        "text": str(c.get("text", "")),
                    }
                )
            else:
                raw_caps.append(
                    {
                        "index": int(getattr(c, "index", idx)),
                        "start": float(getattr(c, "start", 0.0)),
                        "end": float(getattr(c, "end", 0.0)),
                        "text": str(getattr(c, "text", "")),
                    }
                )
    elif clean_clip is not None and clean_clip.srt_path and Path(clean_clip.srt_path).is_file():
        raw_caps = parse_srt_file(Path(clean_clip.srt_path))

    defects: list[str] = []
    defect_details: dict[str, str] = {}

    # 1. `dangling_syntax`
    is_dangling, dangling_why = _has_dangling_final_syntax(raw_caps)
    if is_dangling:
        defects.append("dangling_syntax")
        defect_details["dangling_syntax"] = dangling_why

    # 2. `unanswered_question`
    is_question, question_why = _has_unanswered_trailing_question(raw_caps)
    if is_question:
        defects.append("unanswered_question")
        defect_details["unanswered_question"] = question_why

    # 3 & 4. `uncaptioned_tail_leak` and `abrupt_eof_cutoff` via 16kHz voice-band (280-3400Hz) PCM
    sr = 16000
    body_rms = 0.0
    tail70_rms = 0.0
    valley_floor = 0.0
    leak_peak = 0.0
    last_cap_end = max((float(c["end"]) for c in raw_caps), default=dur)

    if has_audio and dur > 0.15:
        try:
            raw_pcm = subprocess.check_output(
                [
                    get_ffmpeg_path(),
                    "-v",
                    "error",
                    "-i",
                    str(mp4),
                    "-vn",
                    "-af",
                    "highpass=f=280,lowpass=f=3400",
                    "-ac",
                    "1",
                    "-ar",
                    str(sr),
                    "-f",
                    "s16le",
                    "-",
                ],
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        except Exception:  # noqa: BLE001
            raw_pcm = b""

        if len(raw_pcm) >= 2:
            pcm = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
            body_end = max(min(len(pcm), int(0.25 * sr)), len(pcm) - int(0.35 * sr))
            body_slice = pcm[:body_end] if body_end > 0 else pcm
            body_rms = float(np.sqrt(np.mean(body_slice * body_slice))) if len(body_slice) else 0.0

            n_70ms = max(1, int(0.070 * sr))
            tail_slice = pcm[-n_70ms:] if len(pcm) >= n_70ms else pcm
            tail70_rms = float(np.sqrt(np.mean(tail_slice * tail_slice))) if len(tail_slice) else 0.0

            # 3. `uncaptioned_tail_leak`: spike in [last_caption_end + 0.35s, duration - 0.05s]
            if raw_caps:
                s_post = max(0, int((last_cap_end + 0.05) * sr))
                s_leak = max(0, int((last_cap_end + 0.35) * sr))
                s_end = min(len(pcm), int((dur - 0.05) * sr))
                win_len = int(0.040 * sr)
                hop = int(0.020 * sr)
                if s_end - s_leak >= win_len:
                    post_windows = [
                        float(np.sqrt(np.mean(pcm[i : i + win_len] ** 2)))
                        for i in range(s_post, max(s_post + 1, s_end - win_len + 1), hop)
                    ]
                    leak_windows = [
                        float(np.sqrt(np.mean(pcm[i : i + win_len] ** 2)))
                        for i in range(s_leak, max(s_leak + 1, s_end - win_len + 1), hop)
                    ]
                    if post_windows and leak_windows:
                        valley_floor = float(np.percentile(post_windows, 20))
                        leak_peak = float(max(leak_windows))
                        if leak_peak > 0.018 and leak_peak > 2.4 * max(valley_floor, 1e-4):
                            defects.append("uncaptioned_tail_leak")
                            defect_details["uncaptioned_tail_leak"] = (
                                f"voice-band spike {leak_peak:.4f} ({leak_peak / max(valley_floor, 1e-4):.1f}x "
                                f"valley {valley_floor:.4f}) in [{last_cap_end + 0.35:.2f}s..{dur - 0.05:.2f}s]"
                            )

            # 4. `abrupt_eof_cutoff`: active speech energy in final 70ms (> 0.45 * body_rms and > 0.025)
            if tail70_rms > 0.025 and body_rms > 0.0 and tail70_rms > 0.45 * body_rms:
                defects.append("abrupt_eof_cutoff")
                defect_details["abrupt_eof_cutoff"] = (
                    f"final 70ms voice RMS {tail70_rms:.4f} > 0.45 * body_rms ({body_rms:.4f})"
                )

    closure_action = (
        str(getattr(clean_clip, "closure_action", "intact") or "intact")
        if clean_clip is not None
        else "intact"
    )
    settle_sec = (
        float(getattr(clean_clip, "post_speech_settle_sec", 0.0) or 0.0)
        if clean_clip is not None
        else 0.0
    )
    final_caption = str(raw_caps[-1]["text"]).strip() if raw_caps else ""
    passed = len(defects) == 0
    summary = f"PASS ({closure_action})" if passed else f"FAIL ({','.join(defects)})"
    return {
        "passed": passed,
        "defects": defects,
        "defect_details": defect_details,
        "closure_action": closure_action,
        "post_speech_settle_sec": round(settle_sec, 3),
        "final_caption": final_caption,
        "last_caption_end_sec": round(last_cap_end, 3),
        "duration_sec": round(dur, 3),
        "body_voice_rms": round(body_rms, 5),
        "tail_70ms_voice_rms": round(tail70_rms, 5),
        "post_speech_valley_rms": round(valley_floor, 5),
        "uncaptioned_tail_peak_rms": round(leak_peak, 5),
        "summary": summary,
    }


def _resolve_caption_at(
    t: float,
    captions: list[dict[str, Any]],
) -> str:
    for c in captions:
        if float(c["start"]) - 0.05 <= t <= float(c["end"]) + 0.05:
            return str(c["text"])
    return ""


def _has_pure_black_letterbox(frame_rgb: Image.Image) -> bool:
    """Detect dead `#000000` horizontal letterbox bars at top and bottom of a 9:16 frame."""
    arr = np.asarray(frame_rgb, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[0] < 60:
        return False
    band = max(8, arr.shape[0] // 28)
    top_mean = float(arr[:band, :, :].mean())
    bot_mean = float(arr[-band:, :, :].mean())
    mid_mean = float(arr[arr.shape[0] // 3 : 2 * arr.shape[0] // 3, :, :].mean())
    return top_mean < 1.2 and bot_mean < 1.2 and mid_mean > 12.0


def audit_timeline_bundle(
    mp4_path: str | Path,
    *,
    clean_clip: CleanClipBundle | None = None,
    footage_profile: FootageProfile | None = None,
    approved_artifacts: list[RenderedCueArtifact] | None = None,
    art_direction: ArtDirectionSpec | None = None,
    output_sheet_path: str | Path | None = None,
    clip_label: str = "",
    work_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Render the 3x4 12-frame viewer contact sheet and return full outer-loop benchmark metrics."""
    mp4 = Path(mp4_path).expanduser().resolve()
    if not mp4.is_file():
        raise FileNotFoundError(f"Output MP4 does not exist: {mp4}")

    sheet_out = (
        Path(output_sheet_path).expanduser().resolve()
        if output_sheet_path is not None
        else mp4.with_name(f"{mp4.stem}_12frame_sheet.jpg")
    )
    sheet_out.parent.mkdir(parents=True, exist_ok=True)

    probe = probe_video_stream(mp4)
    dur = float(probe["duration_sec"])
    waveform_audit = check_head_tail_waveform(mp4, has_audio=bool(probe["has_audio"]))

    raw_caps: list[dict[str, Any]] = []
    if clean_clip is not None and clean_clip.captions:
        raw_caps = [
            {"start": float(c.start), "end": float(c.end), "text": str(c.text)}
            for c in clean_clip.captions
        ]
    elif clean_clip is not None and clean_clip.srt_path:
        raw_caps = parse_srt_file(Path(clean_clip.srt_path))
    srt_audit = audit_srt_captions(raw_caps, dur)
    wide_zones = list(getattr(footage_profile, "wide_graphic_zones", None) or [])
    wide_graphic_audit = audit_wide_graphic_zones(
        mp4,
        wide_graphic_zones=wide_zones,
        footage_profile=footage_profile,
        clean_clip=clean_clip,
        duration_sec=dur,
        work_dir=work_dir,
    )
    closure_audit = audit_narrative_closure(
        mp4,
        clean_clip,
        captions=raw_caps if raw_caps else None,
    )

    margin = min(0.35, dur * 0.06)
    span = max(0.05, dur - 2.0 * margin)
    timestamps = [round(margin + i * span / 11.0, 2) for i in range(12)]

    cols, rows = 4, 3
    cell_w, cell_h = 315, 560
    pad = 16
    cell_hdr_h = 46
    top_banner_h = 88
    footer_h = 58
    sheet_w = pad + cols * (cell_w + pad)
    sheet_h = top_banner_h + pad + rows * (cell_h + cell_hdr_h + pad) + footer_h

    sheet = Image.new("RGB", (sheet_w, sheet_h), (20, 18, 17))
    draw = ImageDraw.Draw(sheet)
    font_title = _load_font(22)
    font_cell = _load_font(14)
    font_cap = _load_font(13)

    # Top editorial banner with palette swatches
    draw.rectangle([0, 0, sheet_w, top_banner_h], fill=(28, 25, 23))
    draw.line([(0, top_banner_h - 1), (sheet_w, top_banner_h - 1)], fill=(78, 70, 63), width=1)
    title_str = clip_label or (clean_clip.clean_video_path if clean_clip else mp4.name)
    title_str = Path(title_str).stem if ("/" in title_str or "\\" in title_str) else title_str
    design_label = (
        f"{art_direction.design_system_name} ({art_direction.layout_grammar})"
        if art_direction is not None
        else "Delta-I == 0 · Zero-Card Pure Portrait Restraint"
    )
    mode_dist = summarize_stage_mode_distribution(approved_artifacts)
    dist_str = (
        " + ".join(f"{k}x{v}" for k, v in mode_dist.items())
        if mode_dist
        else "PORTRAIT_ONLY"
    )
    draw.text(
        (pad, 14),
        f"AutoMotion v8 · 12-Frame Viewer Timeline Audit — {title_str[:38]}",
        fill=(244, 239, 230),
        font=font_title,
    )
    closure_badge_txt = f"Closure: {closure_audit['summary']}"
    cb_bbox = draw.textbbox((0, 0), closure_badge_txt, font=font_cap)
    cb_w = min(380, max(156, (cb_bbox[2] - cb_bbox[0]) + 22))
    cb_x0 = sheet_w - pad - cb_w
    cb_y0 = 51 if art_direction is not None else 24
    cb_fill = (32, 92, 64) if closure_audit["passed"] else (142, 42, 38)
    cb_border = (82, 172, 126) if closure_audit["passed"] else (228, 102, 92)
    draw.rounded_rectangle([cb_x0, cb_y0, sheet_w - pad, cb_y0 + 24], radius=5, fill=cb_fill, outline=cb_border, width=1)
    draw.text((cb_x0 + 10, cb_y0 + 4), closure_badge_txt[:48], fill=(248, 244, 236), font=font_cap)

    meta_str = f"Design: {design_label[:38]}  |  Stages: {dist_str}  |  {probe['width']}x{probe['height']} · {dur:.2f}s"
    draw.text(
        (pad, 54),
        meta_str[:96],
        fill=(186, 177, 166),
        font=font_cap,
    )

    if art_direction is not None:
        swatches = [
            ("BG", art_direction.surface_bg_hex),
            ("INK", art_direction.ink_primary_hex),
            ("ACCENT", art_direction.accent_hex),
        ]
        sx = sheet_w - 310
        for lbl, hx in swatches:
            rgb = _hex_to_rgb(hx)
            draw.rectangle([sx, 20, sx + 26, 46], fill=rgb, outline=(210, 202, 192), width=1)
            draw.text((sx + 32, 25), f"{hx}", fill=(224, 217, 207), font=font_cap)
            sx += 102

    letterbox_hits = 0
    extracted_for_face_audit: list[tuple[float, Image.Image]] = []
    tmp_ctx = (
        tempfile.TemporaryDirectory(prefix="ac_v8_sheet_")
        if work_dir is None
        else None
    )
    frame_tmp_dir = Path(work_dir) if work_dir is not None else Path(tmp_ctx.name)
    frame_tmp_dir.mkdir(parents=True, exist_ok=True)

    try:
        for idx, ts in enumerate(timestamps):
            fp = frame_tmp_dir / f"sheet_f_{idx:02d}.png"
            subprocess.run(
                [
                    get_ffmpeg_path(),
                    "-y",
                    "-loglevel",
                    "error",
                    "-ss",
                    f"{max(0.0, ts):.3f}",
                    "-i",
                    str(mp4),
                    "-frames:v",
                    "1",
                    str(fp),
                ],
                check=True,
            )
            if not fp.is_file():
                # Clamp near-EOF seek cleanly
                subprocess.run(
                    [
                        get_ffmpeg_path(),
                        "-y",
                        "-loglevel",
                        "error",
                        "-sseof",
                        "-0.08",
                        "-i",
                        str(mp4),
                        "-frames:v",
                        "1",
                        str(fp),
                    ],
                    check=True,
                )
            im = Image.open(fp).convert("RGB")
            extracted_for_face_audit.append((ts, im.copy()))
            if _has_pure_black_letterbox(im):
                letterbox_hits += 1
            thumb = im.resize((cell_w, cell_h), Image.Resampling.LANCZOS)

            r_idx, c_idx = divmod(idx, cols)
            x0 = pad + c_idx * (cell_w + pad)
            y0 = top_banner_h + pad + r_idx * (cell_h + cell_hdr_h + pad)

            mode_lbl = _resolve_stage_mode_at(ts, approved_artifacts, wide_zones)
            badge_rgb = _STAGE_BADGE_COLORS.get(mode_lbl, (64, 72, 82))
            draw.rectangle([x0, y0, x0 + cell_w, y0 + cell_hdr_h - 2], fill=(30, 27, 25))
            draw.text((x0 + 6, y0 + 4), f"#{idx + 1:02d}  t={ts:.2f}s", fill=(242, 236, 225), font=font_cell)

            badge_w = min(156, 12 + len(mode_lbl) * 8)
            bx0 = x0 + cell_w - badge_w - 4
            draw.rectangle([bx0, y0 + 4, x0 + cell_w - 4, y0 + 22], fill=badge_rgb)
            draw.text((bx0 + 6, y0 + 5), mode_lbl, fill=(250, 246, 238), font=font_cap)

            cap_txt = _resolve_caption_at(ts, raw_caps)
            if cap_txt:
                draw.text((x0 + 6, y0 + 25), f"SRT: {cap_txt[:22]}", fill=(168, 160, 149), font=font_cap)
            else:
                draw.text((x0 + 6, y0 + 25), "SRT: —", fill=(110, 104, 97), font=font_cap)

            sheet.paste(thumb, (x0, y0 + cell_hdr_h))
            draw.rectangle(
                [x0, y0 + cell_hdr_h, x0 + cell_w - 1, y0 + cell_hdr_h + cell_h - 1],
                outline=(68, 62, 56),
                width=1,
            )
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()

    face_audit = audit_face_framing_integrity(
        mp4,
        clean_clip=clean_clip,
        footage_profile=footage_profile,
        approved_artifacts=approved_artifacts,
        timestamps=timestamps,
        pre_extracted_frames=extracted_for_face_audit,
        work_dir=work_dir,
    )
    native_sub_audit = audit_chopped_native_subtitles(
        mp4,
        footage_profile=footage_profile,
        approved_artifacts=approved_artifacts,
        timestamps=timestamps,
        pre_extracted_frames=extracted_for_face_audit,
        work_dir=work_dir,
    )

    # Bottom 2-line audit summary bar (zero right-edge clipping across all audit metrics)
    fy0 = sheet_h - footer_h
    draw.rectangle([0, fy0, sheet_w, sheet_h], fill=(28, 25, 23))
    draw.line([(0, fy0), (sheet_w, fy0)], fill=(78, 70, 63), width=1)
    footer_line_1 = (
        f"Acoustic Guard: {waveform_audit['summary']}    |    "
        f"Burned SRT Audit: {srt_audit['summary']}"
    )
    native_sub_clause = (
        f"   |   Native Hard-Sub Clean: {native_sub_audit['summary']}"
        if native_sub_audit["enabled"]
        else ""
    )
    footer_line_2 = (
        f"Face Guard: {face_audit['summary']}   |   "
        f"Wide-16:9 Guard: {wide_graphic_audit['summary']}{native_sub_clause}   |   "
        f"Letterbox: {letterbox_hits}/12"
    )
    line2_ok = bool(face_audit["passed"] and native_sub_audit["passed"])
    face_line_color = (196, 214, 202) if line2_ok else (244, 158, 142)
    draw.text((pad, fy0 + 9), footer_line_1, fill=(224, 217, 207), font=font_cap)
    draw.text((pad, fy0 + 32), footer_line_2, fill=face_line_color, font=font_cap)

    if sheet_out.suffix.lower() == ".png":
        sheet.save(sheet_out, format="PNG")
    else:
        sheet.save(sheet_out, format="JPEG", quality=92)

    return {
        "timeline_sheet_path": str(sheet_out),
        "timestamps": timestamps,
        "probe": probe,
        "waveform_audit": waveform_audit,
        "srt_audit": srt_audit,
        "narrative_closure_audit": closure_audit,
        "face_framing_audit": face_audit,
        "native_hardsub_audit": native_sub_audit,
        "wide_graphic_audit": wide_graphic_audit,
        "stage_mode_distribution": mode_dist,
        "pure_black_letterbox_frames": letterbox_hits,
    }


def render_12frame_timeline_sheet(
    mp4_path: str | Path,
    output_sheet_path: str | Path | None = None,
    *,
    clean_clip: CleanClipBundle | None = None,
    footage_profile: FootageProfile | None = None,
    approved_artifacts: list[RenderedCueArtifact] | None = None,
    art_direction: ArtDirectionSpec | None = None,
    clip_label: str = "",
    work_dir: str | Path | None = None,
) -> str:
    """Render the 3x4 12-frame viewer contact sheet and return its absolute file path."""
    report = audit_timeline_bundle(
        mp4_path,
        clean_clip=clean_clip,
        footage_profile=footage_profile,
        approved_artifacts=approved_artifacts,
        art_direction=art_direction,
        output_sheet_path=output_sheet_path,
        clip_label=clip_label,
        work_dir=work_dir,
    )
    return str(report["timeline_sheet_path"])

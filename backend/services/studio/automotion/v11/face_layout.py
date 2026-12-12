"""Per-Shot Face-Side Auto-Flip for AutoMotion v11.1.

Detects where the active speaker's face sits horizontally in each shot:
- Speaker on left (`face_cx < 0.47`)   -> place overlay in `"right"` negative space.
- Speaker on right (`face_cx > 0.53`)  -> place overlay in `"left"` negative space.
- Speaker centered (`0.47..0.53`)      -> degrade full card to `"corner_micro"` pill
  so overlays NEVER cover the speaker's face or shoulders (e.g. centered host cuts).

Strict portable-Python contract: zero top-level cv2/numpy imports.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .native_graphics import FrameGraphics, inspect_frame

OverlayPlacement = Literal["left", "right", "corner_micro"]

LEFT_THRESHOLD = 0.47
RIGHT_THRESHOLD = 0.53


@dataclass(frozen=True)
class ShotFaceZone:
    """Measured speaker face horizontal position for a time slice."""

    start: float
    end: float
    face_cx: float | None  # normalized 0.0 (left edge) .. 1.0 (right edge)
    face_cy: float | None = None
    has_face: bool = True
    graphics: FrameGraphics | None = None
    caption_cut: float | None = None


def resolve_overlay_placement(
    face_cx: float | None,
    *,
    default_side: Literal["left", "right"] = "right",
) -> OverlayPlacement:
    """Map normalized face X center to safe non-overlapping overlay side."""
    if face_cx is None:
        return default_side
    if face_cx < LEFT_THRESHOLD:
        return "right"
    if face_cx > RIGHT_THRESHOLD:
        return "left"
    return "corner_micro"


def build_placement_timeline(
    zones: list[ShotFaceZone],
    *,
    default_side: Literal["left", "right"] = "right",
    min_window_sec: float = 1.5,
) -> list[dict[str, Any]]:
    """Coalesce per-sample face zones with camera-cut hysteresis (`>= 1.5s`).

    Brief reaction cuts or head-drift flickers shorter than `min_window_sec`
    are absorbed into the surrounding placement window so active HUD cards
    never shatter or flash on screen.
    """
    if not zones:
        return []

    raw_windows: list[dict[str, Any]] = []
    for z in zones:
        placement = resolve_overlay_placement(z.face_cx if z.has_face else None, default_side=default_side)
        if raw_windows and raw_windows[-1]["placement"] == placement:
            raw_windows[-1]["end"] = round(z.end, 3)
        else:
            raw_windows.append(
                {
                    "start": round(z.start, 3),
                    "end": round(z.end, 3),
                    "placement": placement,
                }
            )

    if len(raw_windows) <= 1 or min_window_sec <= 0.0:
        return raw_windows

    # Absorb transient windows shorter than min_window_sec (camera-cut hysteresis)
    smoothed: list[dict[str, Any]] = []
    for idx, win in enumerate(raw_windows):
        dur = win["end"] - win["start"]
        if dur < min_window_sec:
            if smoothed:
                smoothed[-1]["end"] = win["end"]
                continue
            if idx + 1 < len(raw_windows):
                raw_windows[idx + 1] = {
                    **raw_windows[idx + 1],
                    "start": win["start"],
                }
                continue
        if smoothed and smoothed[-1]["placement"] == win["placement"]:
            smoothed[-1]["end"] = win["end"]
        else:
            smoothed.append(dict(win))
    return smoothed


@dataclass(frozen=True)
class VerticalSplitLayout:
    """Face-safe 9:16 vertical split-screen geometry (Top Mechanism B-Roll / Bottom Speaker).

    Guarantees full head-and-shoulders visibility in the bottom pane (`face_top >= pane_top`
    and zero mouth/chin clipping by subtitles via seam-mounted or below-chin placement).
    """

    canvas_w: int
    canvas_h: int
    top_pane_h: int
    bottom_pane_y: int
    bottom_pane_h: int
    speaker_crop_y: int
    speaker_crop_h: int
    face_top_px: int
    face_bottom_px: int
    subtitle_top_px: int
    subtitle_bottom_px: int
    subtitle_anchor: Literal["split_seam", "below_chin"]


def compute_vertical_split_layout(
    *,
    canvas_w: int = 720,
    canvas_h: int = 1280,
    face_box_norm: tuple[float, float, float, float] | None = None,
    split_ratio: float = 0.52,
    subtitle_h: int = 64,
    bottom_platform_safe_px: int = 96,
) -> VerticalSplitLayout:
    """Compute guaranteed face-safe 9:16 split geometry from normalized face box `(fx, fy, fw, fh)`.

    - Top pane (`split_ratio`, default 52% = 666px @ 1280h): High-Info-Gain Mechanism B-Roll.
    - Bottom pane (`1 - split_ratio`, default 48% = 614px @ 1280h): Full head-and-shoulders speaker.
    - Subtitle mounts cleanly at the split seam (`subtitle_anchor="split_seam"`) when the bottom
      margin below chin is tight, or strictly below chin (`face_bottom_px <= subtitle_top_px`).
    """
    clamped_ratio = max(0.48, min(0.56, float(split_ratio)))
    top_h = int(round(canvas_h * clamped_ratio))
    top_h -= top_h % 2
    bot_h = canvas_h - top_h
    bot_y = top_h

    # Default face box if detector absent (upper-middle portrait speaker)
    fx, fy, fw, fh = face_box_norm or (0.30, 0.16, 0.40, 0.28)
    face_y_src = int(round(fy * canvas_h))
    face_h_src = max(80, int(round(fh * canvas_h)))

    # Give generous headroom (~38% of face height above crown) so full head + chin + shoulders fit
    headroom = max(44, int(round(face_h_src * 0.40)))
    desired_crop_y = face_y_src - headroom
    crop_y = max(0, min(canvas_h - bot_h, desired_crop_y))

    # Resulting face vertical coordinates in the final 9:16 canvas
    face_top_px = bot_y + (face_y_src - crop_y)
    face_bottom_px = face_top_px + face_h_src

    # If face crown would touch the top of the bottom pane, pull crop_y up (clamped to 0)
    if face_top_px < bot_y + 18:
        shift = (bot_y + 18) - face_top_px
        crop_y = max(0, crop_y - shift)
        face_top_px = bot_y + (face_y_src - crop_y)
        face_bottom_px = face_top_px + face_h_src

    # If face bottom would clip below the canvas edge, push crop_y down while keeping crown inside pane
    if face_bottom_px > canvas_h - 12:
        overflow = face_bottom_px - (canvas_h - 12)
        max_down = max(0, face_top_px - (bot_y + 8))
        crop_y = min(canvas_h - bot_h, crop_y + min(overflow, max_down))
        face_top_px = bot_y + (face_y_src - crop_y)
        face_bottom_px = face_top_px + face_h_src

    # Prefer below-chin subtitle ONLY if there is plenty of room above platform safe zone;
    # otherwise mount cleanly on the split seam above the speaker's head (100% zero chin occlusion!)
    below_chin_top = face_bottom_px + 28
    max_sub_bottom = canvas_h - bottom_platform_safe_px
    if below_chin_top + subtitle_h <= max_sub_bottom:
        sub_anchor: Literal["split_seam", "below_chin"] = "below_chin"
        sub_top = below_chin_top
        sub_bottom = sub_top + subtitle_h
    else:
        sub_anchor = "split_seam"
        # Mount cleanly straddling the split seam above the speaker's head
        sub_bottom = min(face_top_px - 10, bot_y + 16)
        sub_top = max(0, sub_bottom - subtitle_h)

    return VerticalSplitLayout(
        canvas_w=canvas_w,
        canvas_h=canvas_h,
        top_pane_h=top_h,
        bottom_pane_y=bot_y,
        bottom_pane_h=bot_h,
        speaker_crop_y=crop_y,
        speaker_crop_h=bot_h,
        face_top_px=face_top_px,
        face_bottom_px=face_bottom_px,
        subtitle_top_px=sub_top,
        subtitle_bottom_px=sub_bottom,
        subtitle_anchor=sub_anchor,
    )


def detect_shot_face_zones(
    video_path: Path | str,
    *,
    sample_interval_sec: float = 0.5,
    max_sec: float | None = None,
    inspect_graphics: bool = False,
) -> list[ShotFaceZone]:
    """Lazily sample video frames with OpenCV Haar cascade to locate speaker face X.

    Returns an empty list cleanly if OpenCV is unavailable in portable Python.
    """
    try:
        import cv2
    except ImportError:
        return []

    path = Path(video_path)
    if not path.is_file():
        return []

    cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    cascade = cv2.CascadeClassifier(cascade_path)
    if cascade.empty():
        return []

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        full_dur = total_frames / max(1.0, fps)
        limit_dur = min(full_dur, max_sec) if max_sec else full_dur
        step_frames = max(1, round(fps * max(0.1, sample_interval_sec)))

        zones: list[ShotFaceZone] = []
        frame_idx = 0
        while True:
            t = frame_idx / max(1.0, fps)
            if t >= limit_dur:
                break
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            h, w = frame.shape[:2]
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(48, 48))
            graphics = inspect_frame(frame, has_face=len(faces) > 0) if inspect_graphics else None
            # Captions change ink on the cut frame. Refine only intervals where
            # the sampled background switches, leaving face tracking at 2 Hz.
            caption_cut = None
            if (graphics and zones and zones[-1].graphics
                    and graphics.bright_floor != zones[-1].graphics.bright_floor):
                lo, hi = frame_idx - step_frames, frame_idx
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    cap.set(cv2.CAP_PROP_POS_FRAMES, mid)
                    ok, probe = cap.read()
                    if not ok or probe is None:
                        break
                    if inspect_frame(probe, has_face=True).bright_floor == graphics.bright_floor:
                        hi = mid
                    else:
                        lo = mid
                caption_cut = hi / fps
            t_end = min(limit_dur, t + sample_interval_sec)
            if len(faces) > 0:
                # Pick largest face (active foreground speaker)
                fx, fy, fw, fh = max(faces, key=lambda b: int(b[2]) * int(b[3]))
                cx = float((fx + fw * 0.5) / max(1, w))
                cy = float((fy + fh * 0.5) / max(1, h))
                zones.append(ShotFaceZone(start=t, end=t_end, face_cx=round(cx, 3), face_cy=round(cy, 3), has_face=True, graphics=graphics, caption_cut=caption_cut))
            else:
                zones.append(ShotFaceZone(start=t, end=t_end, face_cx=None, face_cy=None, has_face=False, graphics=graphics, caption_cut=caption_cut))
            frame_idx += step_frames
        return zones
    finally:
        cap.release()


@dataclass(frozen=True)
class PipScreencastProfile:
    """Detected corner talking-head PiP + main screen demo geometry (e.g. coding/product screencasts)."""

    corner: Literal["bottom_left", "bottom_right", "top_left", "top_right"]
    face_box_norm: tuple[float, float, float, float]
    pip_crop_norm: tuple[float, float, float, float]
    screen_crop_norm: tuple[float, float, float, float]
    confidence: float


def classify_pip_screencast_samples(
    samples: list[tuple[float, float, float, float] | None],
) -> PipScreencastProfile | None:
    """Identify a corner talking-head PiP over a screencast from normalized face boxes `(fx, fy, fw, fh)`.

    Corner PiP signature (reproduced from 02_x_poteto):
    - Small webcam face (`area <= 0.065`) anchored in a corner quadrant (`cx <= 0.34 or cx >= 0.66`,
      and `cy >= 0.52 or cy <= 0.34`) across >= 45% of sampled frames.
    - Returns generous padded head-and-shoulders `pip_crop_norm` so 9:16 framing NEVER slices half a face.
    """
    valid = [b for b in samples if b is not None and b[2] > 0.01 and b[3] > 0.01]
    if len(samples) < 3 or len(valid) < 2:
        return None
    hit_ratio = len(valid) / max(1, len(samples))
    if hit_ratio < 0.45:
        return None

    fxs = sorted(b[0] for b in valid)
    fys = sorted(b[1] for b in valid)
    fws = sorted(b[2] for b in valid)
    fhs = sorted(b[3] for b in valid)
    mid = len(valid) // 2
    fx, fy, fw, fh = fxs[mid], fys[mid], fws[mid], fhs[mid]
    cx = fx + fw * 0.5
    cy = fy + fh * 0.5
    area = fw * fh

    if area > 0.065:
        return None
    in_x_corner = cx <= 0.34 or cx >= 0.66
    in_y_corner = cy >= 0.52 or cy <= 0.34
    if not (in_x_corner and in_y_corner):
        return None

    cxs = sorted(b[0] + b[2] * 0.5 for b in valid)
    cys = sorted(b[1] + b[3] * 0.5 for b in valid)
    q1_x, q3_x = cxs[len(cxs) // 4], cxs[(3 * len(cxs)) // 4]
    q1_y, q3_y = cys[len(cys) // 4], cys[(3 * len(cys)) // 4]
    if (q3_x - q1_x) > 0.16 or (q3_y - q1_y) > 0.16:
        return None

    horiz = "left" if cx < 0.5 else "right"
    vert = "bottom" if cy >= 0.5 else "top"
    corner: Literal["bottom_left", "bottom_right", "top_left", "top_right"] = f"{vert}_{horiz}"  # type: ignore[assignment]

    # Generous head-and-shoulders PiP crop centered on speaker face (never slices half-face)
    crop_w = min(0.42, max(0.24, fw * 3.2))
    crop_h = min(0.46, max(0.28, fh * 2.8))
    px = max(0.0, min(1.0 - crop_w, cx - crop_w * 0.5))
    py = max(0.0, min(1.0 - crop_h, fy - fh * 0.45))

    # Main screen region preserves the full demo canvas cleanly
    screen_crop = (0.0, 0.0, 1.0, 1.0)
    return PipScreencastProfile(
        corner=corner,
        face_box_norm=(round(fx, 4), round(fy, 4), round(fw, 4), round(fh, 4)),
        pip_crop_norm=(round(px, 4), round(py, 4), round(crop_w, 4), round(crop_h, 4)),
        screen_crop_norm=screen_crop,
        confidence=round(min(1.0, hit_ratio), 3),
    )


def detect_pip_screencast_layout(
    video_path: Path | str,
    *,
    sample_interval_sec: float = 0.8,
    max_sec: float = 20.0,
) -> PipScreencastProfile | None:
    """Lazily sample a landscape video to detect corner talking-head PiP + screen demo layout."""
    try:
        import cv2
    except ImportError:
        return None

    path = Path(video_path)
    if not path.is_file():
        return None

    cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    cascade = cv2.CascadeClassifier(cascade_path)
    if cascade.empty():
        return None

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return None

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        full_dur = total_frames / max(1.0, fps)
        limit_dur = min(full_dur, max_sec) if max_sec else full_dur
        step_frames = max(1, round(fps * max(0.2, sample_interval_sec)))

        samples: list[tuple[float, float, float, float] | None] = []
        frame_idx = 0
        while len(samples) < 24:
            t = frame_idx / max(1.0, fps)
            if t >= limit_dur:
                break
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            h, w = frame.shape[:2]
            if h >= w:
                return None  # Already portrait/square; PiP screencast split is for landscape sources
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(
                gray,
                scaleFactor=1.12,
                minNeighbors=4,
                minSize=(max(20, w // 36), max(20, h // 36)),
            )
            if len(faces) > 0:
                fx, fy, fw, fh = max(faces, key=lambda r: int(r[2]) * int(r[3]))
                samples.append((fx / w, fy / h, fw / w, fh / h))
            else:
                samples.append(None)
            frame_idx += step_frames
        return classify_pip_screencast_samples(samples)
    finally:
        cap.release()


def build_pip_split_filter_complex(
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    pip_profile: PipScreencastProfile,
    *,
    top_ratio: float = 0.56,
) -> str:
    """Build a 9:16 vertical split-screen ffmpeg filter_complex for PiP screencasts.

    Top pane (`top_ratio` of height): full screen demo scaled to fit cleanly without clipping.
    Bottom pane (`1 - top_ratio` of height): intact head-and-shoulders speaker crop from PiP corner.
    """
    clamped_ratio = max(0.50, min(0.62, float(top_ratio)))
    top_h = int(round(out_h * clamped_ratio))
    top_h -= top_h % 2
    bot_h = out_h - top_h

    px, py, pw, ph = pip_profile.pip_crop_norm
    cw = max(32, min(src_w, (int(round(pw * src_w)) // 2) * 2))
    ch = max(32, min(src_h, (int(round(ph * src_h)) // 2) * 2))
    cx = max(0, min(src_w - cw, (int(round(px * src_w)) // 2) * 2))
    cy = max(0, min(src_h - ch, (int(round(py * src_h)) // 2) * 2))

    return (
        f"[0:v]split=2[src_screen][src_pip];"
        f"[src_screen]scale={out_w}:{top_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={out_w}:{top_h}:(ow-iw)/2:(oh-ih)/2:color=#0e1015,setsar=1[top_pane];"
        f"[src_pip]crop={cw}:{ch}:{cx}:{cy},"
        f"scale={out_w}:{bot_h}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={out_w}:{bot_h},setsar=1[bot_pane];"
        f"[top_pane][bot_pane]vstack=inputs=2[base_split]"
    )

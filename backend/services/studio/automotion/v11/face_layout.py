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


def detect_shot_face_zones(
    video_path: Path | str,
    *,
    sample_interval_sec: float = 0.5,
    max_sec: float | None = None,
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
            t_end = min(limit_dur, t + sample_interval_sec)
            if len(faces) > 0:
                # Pick largest face (active foreground speaker)
                fx, fy, fw, fh = max(faces, key=lambda b: int(b[2]) * int(b[3]))
                cx = float((fx + fw * 0.5) / max(1, w))
                cy = float((fy + fh * 0.5) / max(1, h))
                zones.append(ShotFaceZone(start=t, end=t_end, face_cx=round(cx, 3), face_cy=round(cy, 3), has_face=True))
            else:
                zones.append(ShotFaceZone(start=t, end=t_end, face_cx=None, face_cy=None, has_face=False))
            frame_idx += step_frames
        return zones
    finally:
        cap.release()

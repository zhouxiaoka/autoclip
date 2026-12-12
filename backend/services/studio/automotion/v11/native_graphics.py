"""Visual cues from the same BGR samples as face tracking. No second video decode."""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Any


@dataclass(frozen=True)
class FrameGraphics:
    slide: bool
    banner_top: float | None
    nameplate: bool
    bright_floor: bool
    left_luma: float
    top_luma: float
    top_busy: bool
    page: bool
    busy_right: bool
    top_clutter: bool = False


def dense_top_graphics(frame: Any) -> bool:
    """Measure high-contrast contours, including narrow chapter strips and corner bugs."""
    import cv2
    import numpy as np

    small = cv2.resize(frame, (480, 270), interpolation=cv2.INTER_AREA)
    band = small[:round(.28 * 270)]
    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY) if band.ndim == 3 else band
    contrast = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    edges = (cv2.Canny(gray, 90, 200) > 0) & (contrast > 60)
    corners = max(edges[:55, :130].mean(), edges[:55, -130:].mean())
    stripe = max(edges[y:y+19].mean() for y in range(0, 58, 6))
    return bool(edges.mean() > .047 or corners > .055 or stripe > .077)



def inspect_frame(frame: Any, *, has_face: bool) -> FrameGraphics:
    import cv2
    import numpy as np

    # Normalize the analysis grid, independent of output pixel density.
    small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 44, 105) > 0
    chroma = np.ptp(small, axis=2)
    canvas = gray[8:172, 10:310].astype(np.int16)
    paper = np.median(canvas)
    delta = np.abs(canvas - paper)
    # Require a flat field AND a run of contrasting glyphs. Blank fades and
    # isolated corner logos should never suppress a beat.
    glyphs = delta[20:-20, 18:-18] > 36
    slide = bool(
        not has_face and (paper > 195 or paper < 48)
        and (delta < 10).mean() > .82 and glyphs.mean() > .006
        and glyphs.any(axis=0).sum() > 40 and edges[28:152, 28:292].mean() > .002
    )

    # A desktop demo may put a dark, detailed UI above an empty white base.
    # A lower title would straddle both the dock and the change in luminance.
    floor = gray[149:176, 40:280]
    if (not has_face and floor.mean() > 205 and floor.std() < 9
            and gray[30:85].mean() < 65 and edges[35:125].mean() > .04):
        slide = True

    # Broad saturated runs with internal detail on both sides distinguish a
    # broadcast strap from clothing, a station bug or a single line of dialogue.
    rows = (chroma > 65).mean(axis=1)
    banner_top = None
    for y in range(122, 165):
        if (rows[y:y+10] > .55).sum() < 7:
            continue
        strip = edges[y:y+16, 12:308]
        if min(part.mean() for part in np.hsplit(strip, 2)) > .045:
            banner_top = y / 180
            break

    plate = chroma[105:150, 12:134] > 86
    nameplate = bool(
        (plate.mean(axis=1) > .2).sum() >= 6
        and edges[105:150, 12:134].mean() > .044
    )
    return FrameGraphics(
        top_clutter=dense_top_graphics(frame),
        slide=slide, banner_top=banner_top, nameplate=nameplate,
        bright_floor=bool(np.percentile(floor, 15) > 174),
        left_luma=float(gray[104:141, 16:86].mean() / 255),
        top_luma=float(gray[15:50, 45:275].mean() / 255),
        top_busy=bool(edges[:36, :78].mean() > .035 or edges[:22, 240:].mean() > .05),
        page=bool(paper > 190 and edges[28:142, 210:300].mean() > .08 and edges[30:132, 65:285].mean() > .11),
        busy_right=bool(edges[28:142, 210:300].mean() > .18),
    )


def persistent_banner(samples: list[FrameGraphics]) -> float | None:
    tops = [s.banner_top for s in samples if s.banner_top is not None]
    if len(tops) < max(2, len(samples) * .45):
        return None
    center = median(tops)
    stable = [t for t in tops if abs(t - center) < .04]
    return min(stable) if len(stable) >= max(2, len(samples) * .4) else None


def bright_caption_windows(zones: list[Any]) -> tuple[tuple[float, float], ...]:
    """Use measured cut times for ink changes. Do not pad into the opposite shot."""
    windows = []
    start = None
    for zone in zones:
        if not zone.graphics:
            continue
        cut = zone.caption_cut if zone.caption_cut is not None else zone.start
        if zone.graphics.bright_floor and start is None:
            start = cut
        elif not zone.graphics.bright_floor and start is not None:
            windows.append((start, cut))
            start = None
    if start is not None:
        windows.append((start, zones[-1].end))
    return tuple(windows)


def slide_windows(zones: list[Any]) -> tuple[tuple[float, float], ...]:
    """Cover the unsampled half-second before a detected cut and coalesce holds."""
    windows: list[tuple[float, float]] = []
    for zone in zones:
        if not zone.graphics or not zone.graphics.slide:
            continue
        start = max(0., zone.start - .5)
        if windows and windows[-1][1] >= start:
            start = windows.pop()[0]
        windows.append((start, zone.end))
    return tuple(windows)

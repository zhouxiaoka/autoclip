"""Rasterize bounded, declarative diagrams without executing provider code."""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_DIR = Path(__file__).resolve().parents[3] / "assets" / "fonts"
COLORS = {"mint": "#82E5C0", "amber": "#FFBD65", "white": "#F7F4EB", "muted": "#8FA5A3"}
BG = "#111918"


@lru_cache(maxsize=100)
def font(cjk, size, lettering="sans"):
    if lettering == "serif":
        return ImageFont.truetype(str(FONT_DIR / "NotoSerifSC.ttf"), size)
    if lettering == "condensed" and not cjk:
        return ImageFont.truetype(str(FONT_DIR / "BarlowCondensed-Black.ttf"), size)
    return ImageFont.truetype(
        str(FONT_DIR / ("NotoSansSC-Medium.ttf" if cjk else "Poppins-Bold.ttf")), size
    )


def label(d, x, y, text, size, width, color, *, outline=0, lettering="sans"):
    cjk = any(ord(c) > 255 for c in text)
    for q in range(max(10, int(size)), 9, -1):
        f = font(cjk, q, lettering)
        if d.textlength(text, font=f) <= width:
            break
    d.text(
        (x, y),
        text,
        font=f,
        anchor="mm",
        fill=color,
        stroke_width=outline,
        stroke_fill="#101211",
    )


def source_palette(frame):
    """Find two separated accent hues on the local plate, preserving lightness on a dark wash."""
    import colorsys

    import cv2
    import numpy as np

    hsv = cv2.cvtColor(
        cv2.resize(frame, (96, 54), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV
    )
    hue, s, v = hsv.reshape(-1, 3).astype(float).T
    weights = s * v
    if weights.mean() < 750:
        return {
            "white": "#FFFFFF",
            "amber": "#FFEDBD",
            "mint": "#B2CDFF",
            "muted": "#B9BEC3",
        }
    bins = np.bincount((hue // 10).astype(int), weights=weights, minlength=18)
    hero = int(bins.argmax())
    second = next(
        (
            int(i)
            for i in bins.argsort()[::-1]
            if bins[i] > 0.12 * bins[hero] and 4 <= abs(i - hero) <= 14
        ),
        (hero + 8) % 18,
    )

    def hexcolor(index, saturation):
        values = colorsys.hsv_to_rgb((index + 0.5) / 18, saturation, 1)
        return "#" + "".join(f"{round(x * 255):02X}" for x in values)

    return {
        "white": hexcolor(hero, 0.05),
        "amber": hexcolor(hero, 0.53),
        "mint": hexcolor(second, 0.45),
        "muted": hexcolor(second, 0.22),
    }


def diagram(panel, u, *, transparent=False, tint=(0, 0, 0), palette=None):
    im = Image.new(
        "RGBA" if transparent else "RGB",
        (1280, 600),
        (0, 0, 0, 0) if transparent else BG,
    )
    d = ImageDraw.Draw(im)
    for m in panel.marks:
        if u < m.at:
            continue
        ratio = min(1, (u - m.at) / (1 - m.at))
        ease = ratio * ratio * (3 - 2 * ratio)
        fade = min(1, (u - m.at) * 14)
        points = [
            (2 * (x + ease * m.move[0]), 2 * (y + ease * m.move[1]))
            for x, y in m.points
        ]
        x, y = points[0]
        c = tuple(
            round(a + (b - a) * fade)
            for a, b in zip(
                bytes.fromhex(BG[1:]),
                bytes.fromhex((palette or COLORS).get(m.color, m.color)[1:]),
            )
        )
        if transparent:
            base = bytes.fromhex((palette or COLORS).get(m.color, m.color)[1:])
            c = tuple(round(a * 0.80 + b * 0.20) for a, b in zip(base, tint)) + (
                round(255 * fade),
            )
        size = round(m.size * 2)
        if m.kind == "text":
            label(
                d,
                x,
                y,
                m.text,
                size,
                2 * min(x, 1280 - x),
                c,
                lettering=panel.lettering,
            )
        elif m.kind == "line":
            v = min(1, ratio * 4) * (len(points) - 1)
            k = int(v)
            path = points[: k + 1]
            if k < len(points) - 1:
                path.append(
                    tuple(
                        a + (b - a) * (v - k) for a, b in zip(points[k], points[k + 1])
                    )
                )
            d.line(path, fill=c, width=max(1, size), joint="curve")
        elif m.kind == "fill":
            d.polygon(points, fill=c)
        else:
            r = size * fade
            d.ellipse((x - r, y - r, x + r, y + r), fill=c)
    return im.resize((640, 300), Image.Resampling.LANCZOS)

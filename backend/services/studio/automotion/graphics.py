"""Rasterize bounded, declarative diagrams without executing provider code."""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_DIR = Path(__file__).resolve().parents[3] / "assets" / "fonts"
COLORS = {"mint": "#82E5C0", "amber": "#FFBD65", "white": "#F7F4EB", "muted": "#8FA5A3"}
BG = "#111918"


@lru_cache(maxsize=100)
def font(cjk, size):
    return ImageFont.truetype(
        str(FONT_DIR / ("NotoSansSC-Medium.ttf" if cjk else "Poppins-Bold.ttf")), size
    )


def label(d, x, y, text, size, width, color, *, outline=0):
    cjk = any(ord(c) > 255 for c in text)
    for q in range(max(10, int(size)), 9, -1):
        f = font(cjk, q)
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


def diagram(panel, u, *, transparent=False, tint=(0, 0, 0)):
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
            for a, b in zip(bytes.fromhex(BG[1:]), bytes.fromhex(COLORS[m.color][1:]))
        )
        if transparent:
            base = bytes.fromhex(COLORS[m.color][1:])
            c = tuple(round(a * 0.80 + b * 0.20) for a, b in zip(base, tint)) + (
                round(255 * fade),
            )
        size = round(m.size * 2)
        if m.kind == "text":
            label(d, x, y, m.text, size, 2 * min(x, 1280 - x), c)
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

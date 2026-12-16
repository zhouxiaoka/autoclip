"""Seekable clean-plate compositor. No renderer imports on Studio startup."""

from __future__ import annotations

import math
from functools import lru_cache
from math import cos, sin, tau
from pathlib import Path

from .direction import Direction, Graphic


def _ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * t * (10 + t * (-15 + t * 6))


@lru_cache(48)
def _font(name, size):
    from PIL import ImageFont

    return ImageFont.truetype(
        str(Path(__file__).resolve().parents[3] / "assets/fonts" / name), size
    )


@lru_cache(4)
def _stock(width, height):
    from ._native import np
    from PIL import Image

    # Static paper grain, independent of render order.
    y, x = np.ogrid[0:height, 0:width]
    light = 1 - ((x / width - 0.4) ** 2 + (y / height - 0.35) ** 2)
    grain = np.random.default_rng(0).normal(0, 2, (height, width))
    return Image.fromarray(
        np.clip(
            np.array([229, 226, 215]) + (light * 15 + grain)[:, :, None], 0, 255
        ).astype("uint8")
    )


_INK = "#151D21"
_MUTED = "#BDBDB2"


def _draw(canvas, graphic: Graphic, accent: str, cx, cy, size, t):
    from PIL import ImageColor, ImageDraw

    g = ImageDraw.Draw(canvas)
    a = ImageColor.getrgb(accent)
    if sum(a) > 605:
        accent = tuple(round(v * 0.72) for v in a)

    def point(x, y):
        return round(cx + x * size), round(cy + y * size)

    def line(x, y, x2, y2, color=_INK, width=0.004):
        g.line(
            [point(x, y), point(x2, y2)], fill=color, width=max(1, round(size * width))
        )

    def circle(x, y, r, color):
        g.ellipse([point(x - r, y - r), point(x + r, y + r)], fill=color)

    def text(x, y, value, h, maxw=0.86, small=False):
        name = "Poppins-Bold.ttf" if small else "BarlowCondensed-Black.ttf"
        if not value.isascii():
            name = "NotoSansSC-Medium.ttf"
        f = _font(name, round(h * size))
        if f.getlength(value) > maxw * size:
            f = _font(name, max(1, int(f.size * maxw * size / f.getlength(value))))
        x, y = point(x, y)
        l, b, r, d = f.getbbox(value)
        g.text((x - (l + r) / 2, y - (b + d) / 2), value, font=f, fill=_INK)

    progress = _ease(t / 1.25)
    labels = graphic.labels
    if graphic.kind in ("share", "duration"):
        share = graphic.kind == "share"
        count = 100 if share else int(graphic.values[0])
        n = count if 6 <= count <= 72 or share else 60
        fraction = graphic.values[0] / 100 if share else 1.0
        for i in range(n):
            theta = tau * i / n
            dx, dy = sin(theta), -cos(theta)
            k = _ease((progress * fraction - i / n) * 14)
            radius = 0.39 + (0.045 if i % 5 == 0 else 0)
            line(
                dx * 0.342,
                dy * 0.342,
                dx * (radius + 0.018 * k),
                dy * (radius + 0.018 * k),
                accent if k else _MUTED,
                min(0.021, 0.94 / n),
            )
        theta = tau * progress * fraction
        circle(0.315 * sin(theta), -0.315 * cos(theta), 0.014, _INK)
        text(0, 0 if share else -0.048, labels[0], 0.29, 0.56)
        if not share:
            text(0, 0.125, labels[1].upper(), 0.054, 0.52, True)
    elif graphic.kind == "count":
        # One mark per person. The final row contains only the remaining people.
        n = int(graphic.values[0])
        cols = math.ceil(math.sqrt(n * 1.75))
        rows = math.ceil(n / cols)
        stride = min(0.88 / cols, 0.50 / rows)
        for i in range(n):
            y, x = divmod(i, cols)
            k = _ease((t - 0.86 * (x / cols + y / rows) * 0.5) / 0.36)
            if k:
                circle(
                    (x - (cols - 1) * 0.5) * stride,
                    0.102 + (y - (rows - 1) * 0.5) * stride + 0.04 * (1 - k),
                    stride * 0.356 * k,
                    accent if k < 0.98 else _INK,
                )
        text(-0.215, -0.301, labels[0], 0.19, 0.428)
        noun, _, unit = labels[1].upper().partition(" PER ")
        text(0.235, -0.328 if unit else -0.271, noun, 0.065, 0.41, True)
        if unit:
            text(0.235, -0.25, "PER " + unit, 0.046, 0.41, True)
        line(-0.44, -0.187, 0.44, -0.187, accent, 0.008)
    elif graphic.kind == "timeline":
        # A continuous date ruler. No interpolation of measured values.
        years = graphic.values
        for i in range(41):
            x = (i / 40 - 0.5) * 0.92
            if i / 40 <= progress:
                line(
                    x,
                    0.045,
                    x,
                    0.045 + (0.077 if i % 5 == 0 else 0.036),
                    _INK if i % 5 == 0 else _MUTED,
                )
        line(-0.46, 0.045, -0.46 + 0.92 * progress, 0.045)
        if len(years) == 1:
            x = -0.46 * (1 - progress)
            circle(x, 0.045, 0.023, accent)
            text(0, -0.14, labels[0], 0.32)
        else:
            line(-0.46, 0.045, -0.46 + 0.92 * progress, 0.045, accent, 0.018)
            for i, label in enumerate(labels):
                if i == 0 or progress > 0.65:
                    circle(-0.46 + i * 0.92, 0.045, 0.024, accent)
                    text(-0.27 + i * 0.54, -0.09, label, 0.164, 0.38)
    elif graphic.kind == "change":
        for i, (label, v) in enumerate(zip(labels, graphic.values)):
            y = i * 0.38 - 0.18
            text(-0.26, y - 0.085, label, 0.152, 0.39)
            line(-0.45, y + 0.044, 0.45, y + 0.044, _MUTED, 0.006)
            value = 0.9 * v / max(graphic.values) * _ease((t - i * 0.27) / 0.9)
            if value:
                line(
                    -0.45,
                    y + 0.044,
                    -0.45 + value,
                    y + 0.044,
                    accent if i else _INK,
                    0.072,
                )
    elif graphic.kind == "fork":
        for j, label in enumerate(labels):
            sign = 2 * j - 1
            y = sign * 0.224
            path = []
            for i in range(1 + round(80 * _ease((t - 0.12 * j) / 0.82))):
                u = i / 80
                path.append(point(-0.44 + u * 0.38, y * (3 * u * u - 2 * u * u * u)))
            if len(path) > 1:
                g.line(
                    path, fill=accent if j else _INK, width=max(2, round(size * 0.013))
                )
            circle(-0.44, 0, 0.032, _INK)
            if len(path) == 81:
                circle(-0.06, y, 0.021, accent if j else _INK)
                text(0.208, y, label.upper(), 0.12, 0.465)


def _field(frame, move, dt, left):
    """Time-parametric filaments and travelling highlights in an isolated side band."""
    from PIL import Image, ImageColor, ImageDraw, ImageFilter

    w, h = frame.size
    fade = _ease(dt / 0.55) * _ease(left / 0.6)
    if not fade:
        return frame
    side = move.side == "right"
    width = round(w * 0.37)
    scale = 2
    size = width * scale, round(min(0.64 * h, 0.98 * w)) * scale
    sw, sh = size
    layer = Image.new("L", size)
    g = ImageDraw.Draw(layer)

    def point(x, y):
        return round(sw * (1 - x if side else x)), round(sh * y)

    def dot(x, y, r, v):
        x, y = point(x, y)
        r = max(1, round(sw * r))
        g.ellipse((x - r, y - r, x + r, y + r), fill=v)

    if move.action == "pulse":
        for j in range(5):
            t = (dt * 0.55 - j * 0.20) % 1
            x, y = point(0.49, 0.5)
            r = round(min(sw, sh) * 0.44 * t)
            g.ellipse(
                (x - r, y - r, x + r, y + r),
                outline=int(245 * (1 - t) ** 1.4),
                width=max(1, sw // 200),
            )
        dot(0.49, 0.5, 0.015, 250)
    elif move.action == "diverge":
        # Each generation sprouts only after its parent reaches the junction.
        def branch(x, y, theta, length, level, seed):
            u = _ease((dt - 0.18 - 0.47 * level - 0.12 * sin(seed) ** 2) / 0.59)
            if u <= 0:
                return
            angle = theta + 0.045 * sin(dt * 1.4 + seed)
            dx, dy = length * cos(angle), length * sin(angle)
            path = []
            for j in range(25):
                a = u * j / 24
                bend = 0.082 * sin(math.pi * a) * sin(seed)
                path.append(point(x + dx * a - dy * bend, y + dy * a + dx * bend))
            g.line(
                path,
                fill=230 - level * 19,
                width=max(2, round(sw * (0.009 - 0.0016 * level))),
            )
            r = (0.019 - 0.002 * level) * u
            dot(x + dx * u, y + dy * u, r * (1 + 0.22 * cos(seed + dt * 4)), 255)
            if level < 4 and u > 0.98:
                for sign in (-1, 1):
                    branch(
                        x + dx,
                        y + dy,
                        angle + sign * (0.6 - 0.06 * level),
                        length * 0.77,
                        level + 1,
                        seed * 2 + sign * 0.7,
                    )

        dot(0.09, 0.52, 0.024, 255)
        branch(0.09, 0.52, -0.05, 0.24, 0, 2.0)
    else:
        phase = _ease(dt / 3)
        for j in range(29):
            k = (j - 14) / 14

            def curve(u, k=k):
                braid = sin(math.pi * u)
                y = (
                    0.5
                    + k * 0.44 * (1 - u) ** 1.7
                    + braid
                    * (
                        0.13 * sin(5 * u + dt * 0.85 + k * 1.3)
                        + 0.045 * cos(k * 5 + dt)
                    )
                )
                x = 0.04 + 0.78 * u
                return x, y

            pts = [point(*curve(i / 90)) for i in range(91)]
            g.line(pts, fill=90 if j % 4 else 157, width=max(1, sw // 550))
            u = (j * 0.618 + dt * (0.31 + 0.04 * cos(j)) + 0.24 * phase) % 1
            for i in range(10):
                v = u + (-0.008 * i)
                if 0 < v < 1:
                    dot(*curve(v), 0.0035, 240 - 15 * i)
            dot(*curve(u), 0.007 if j % 4 else 0.011, 255)
        x = 0.82
        dot(x, 0.5, 0.023 + 0.005 * sin(dt * 5), 255)
    small = layer.resize((width, size[1] // scale), Image.Resampling.LANCZOS)
    from PIL import ImageChops

    glow = ImageChops.add(
        small, small.filter(ImageFilter.GaussianBlur(max(1, width * 0.016)))
    )
    glow = ImageChops.add(
        glow, small.filter(ImageFilter.GaussianBlur(max(1, width * 0.06)))
    )
    box = (w - width if side else 0, round(h * 0.45 - small.height / 2))
    rect = (*box, box[0] + width, box[1] + small.height)
    base = frame.crop(rect)
    light = Image.new("RGB", base.size, ImageColor.getrgb(move.color))
    halo = ImageChops.screen(
        base, Image.composite(light, Image.new("RGB", base.size), glow)
    )
    result = frame.copy()
    result.paste(Image.blend(base, halo, fade), box)
    return result


def frame_at(direction: Direction, frame, t: float):
    """Map an RGB Pillow frame at clip time to its directed frame at the same time."""
    from PIL import Image

    w, h = frame.size
    if frame.mode != "RGB" or (w < h) != direction.portrait:
        raise ValueError("Unexpected plate format")
    move = next((m for m in direction.moves if m.start <= t < m.end), None)
    if move is None:
        return frame
    dt = t - move.start
    left = move.end - t
    if move.action in ("converge", "diverge", "pulse"):
        return _field(frame, move, dt, left)
    if move.graphic is None:
        if not move.focus:
            return frame
        x, y = move.focus
        zoom = (
            0.115
            * _ease(dt / ((move.end - move.start) * 0.61))
            * _ease(left / ((move.end - move.start) * 0.39))
        )
        if move.action in ("push", "pull"):
            length = move.end - move.start
            peak = 0.72 if move.action == "push" else 0.28
            zoom = (
                0.14 * _ease(dt / (length * peak)) * _ease(left / (length * (1 - peak)))
            )
        return frame.resize(
            (w, h),
            Image.Resampling.BICUBIC,
            box=(
                w * x * zoom,
                h * y * zoom,
                w - w * (1 - x) * zoom,
                h - h * (1 - y) * zoom,
            ),
        )
    # Pull the whole shot onto the page. Retain every edge, including burned captions.
    mix = _ease(dt / 0.54) * _ease(left / 0.46)
    if not mix:
        return frame
    vertical = direction.portrait
    out = _stock(w, h).copy()
    size = min(w, h) * (0.81 if vertical else 0.765)
    gx, gy = (0.5, 0.747) if vertical else (0.75, 0.5)
    _draw(
        out,
        move.graphic,
        move.color or direction.accent,
        w * gx,
        h * gy,
        size * (0.86 + 0.14 * mix),
        max(0, dt - 0.22),
    )
    ratio = 1 - (0.535 if vertical else 0.516) * mix
    pw, ph = round(w * ratio), round(h * ratio)
    x = round((w - pw) * (0.5 if vertical else 0.083))
    y = round((h - ph) * (0.045 if vertical else 0.5))
    out.paste(frame.resize((pw, ph), Image.Resampling.BICUBIC), (x, y))
    return out

"""Fit a short line of recognized Latin text against offline font rasters."""

from __future__ import annotations

import math
from statistics import median
from pathlib import Path

from PIL import ImageFilter, Image, ImageChops, ImageDraw, ImageFont, ImageStat

ROOT = Path(__file__).resolve().parents[4] / "assets/fonts"
FACES = {
    **{f"montserrat{w}": ("Montserrat.ttf", w) for w in (500, 600, 700, 800, 900)},
    "poppins700": ("Poppins-Bold.ttf", 700),
    "poppins800": ("Poppins-ExtraBold.ttf", 800),
    "anton": ("Anton-Regular.ttf", 400),
    "barlow900": ("BarlowCondensed-Black.ttf", 900),
}


def _runs(values, gap):
    start = end = None
    for i, present in enumerate(values):
        if not present:
            continue
        if end is not None and i - end > gap:
            yield start, end
            start = None
        if start is None:
            start = i
        end = i + 1
    if start is not None:
        yield start, end


def _extract(frame, bp, entry):
    with Image.open(frame) as image:
        if not 0.49 <= image.width / image.height <= 0.65:
            return None
        image = image.convert("RGB").resize((360, 640))
    l, t, r, b = entry["box"]
    if not (0 <= l < r <= 1000 and 0 <= t < b <= 1000 and 8 <= b - t <= 120):
        return None
    x, y = round((l + r) * 0.18), round((t + b) * 0.32)
    width = (r - l) * 0.36
    if width < 30:
        return None
    band = image.crop((0, y - 58, 360, y + 58))
    if entry["angle"]:
        band = band.rotate(entry["angle"], Image.Resampling.BILINEAR, center=(x, 58))
    mask = Image.new("L", band.size)
    for color in [bp.text_color] + (
        [bp.accent_color] if bp.caption_paint == "highlight" else []
    ):
        cr, cg, cb = ImageChops.difference(
            band, Image.new("RGB", band.size, color)
        ).split()
        diff = ImageChops.lighter(ImageChops.lighter(cr, cg), cb)
        mask = ImageChops.lighter(mask, diff.point(lambda v: 255 if v < 96 else 0))
    if bp.caption_paint in ("line_box", "white_box", "black_box"):
        bg = {
            "line_box": bp.accent_color,
            "white_box": "#FFFFFF",
            "black_box": "#000000",
        }[bp.caption_paint]
        channels = ImageChops.difference(band, Image.new("RGB", band.size, bg)).split()
        bg_mask = ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2])
        # Letter interiors are surrounded by the solid plate; exclude clothing just beyond it.
        bg_mask = bg_mask.point(lambda v: 255 if v < 80 else 0)
        region = bg_mask.filter(ImageFilter.MaxFilter(15)).filter(
            ImageFilter.MinFilter(15)
        )
        mask = ImageChops.multiply(mask, region)
    # Recover ink edges from row and column projections. The vision box is only a search hint.
    left, right = max(0, int(x - width * 0.62)), min(360, int(x + width * 0.62))
    mask = mask.crop((left, 0, right, mask.height))
    vertical = mask.resize((mask.width, 1), Image.Resampling.BOX)
    keep = vertical.point(lambda v: 0 if v > 108 else 255)
    mask = ImageChops.multiply(mask, keep.resize(mask.size, Image.Resampling.NEAREST))
    profile = mask.resize((1, mask.height), Image.Resampling.BOX).tobytes()
    choices = []
    for top, bottom in _runs((v > 15 for v in profile), 1):
        h = bottom - top
        if not 7 <= h <= 48:
            continue
        row = mask.crop((0, top, mask.width, bottom))
        cols = row.resize((row.width, 1), Image.Resampling.BOX).tobytes()
        for a, z in _runs((v > 18 for v in cols), max(7, round(h * 0.75))):
            if not 0.68 * width < z - a < 1.35 * width:
                continue
            cost = (
                abs((top + bottom) / 2 - 58) / 35
                + abs((a + z) / 2 + left - x) / 32
                + abs(1 - (z - a) / width)
            )
            if cost < 1.6:
                choices.append((cost, mask.crop((a, top - 6, z, bottom + 6))))
    return min(choices, key=lambda x: x[0])[1] if choices else None


def _score(ink, text, font):
    box = font.getbbox(text)
    glyphs = Image.new("L", (box[2] - box[0] + 2, box[3] - box[1] + 2))
    ImageDraw.Draw(glyphs).text((1 - box[0], 1 - box[1]), text, font=font, fill=255)
    bounds = glyphs.getbbox()
    if not bounds:
        return None
    glyphs = glyphs.crop(bounds)
    sx = ink.width / glyphs.width
    predicted = round(glyphs.height * sx)
    height = ink.height - 12
    if predicted < 5 or predicted > 75:
        return 1.0, 0
    # Search vertical alignment independently of x-height. Dots and descenders
    # rarely survive the horizontal projection of a long line.
    best = 1.0
    for h in range(max(5, predicted - 2), min(ink.height, predicted + 2) + 1):
        shape = glyphs.resize((ink.width, h), Image.Resampling.LANCZOS)
        for y in range(0, ink.height - h + 1):
            crop = ink.crop((0, y, ink.width, y + h))
            delta = ImageStat.Stat(ImageChops.difference(shape, crop)).mean[0] / 255
            loss = (
                delta
                + 0.35 * abs(math.log(h / predicted))
                + 0.12 * abs(y + h / 2 - ink.height / 2) / height
            )
            best = min(best, loss)
    return best, font.size * 3 * sx


def match_letters(bp, frames, samples):
    if not isinstance(samples, list) or bp.font_style == "serif":
        return bp
    lines = {}
    for entry in samples[:6]:
        if not isinstance(entry, dict):
            continue
        try:
            index = entry["frame"]
            text = entry["line"].strip()
            if (
                not isinstance(index, int)
                or not 1 <= index <= min(6, len(frames))
                or index in lines
            ):
                continue
            if (
                not 4 <= len(text) <= 44
                or not text.isascii()
                or not text.isprintable()
                or not text.isalnum()
                and not any(c.isalpha() for c in text)
            ):
                continue
            angle = round(float(entry.get("angle", 0)))
            if abs(angle) > 10:
                continue
            ink = _extract(frames[index - 1], bp, dict(entry, angle=angle))
            if ink is not None:
                lines[index] = text, ink
        except (
            AttributeError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
            OSError,
        ):
            continue
    if len({t for t, _ in lines.values()}) < 2:
        return bp
    matches = []
    for face, (name, weight) in FACES.items():
        try:
            font = ImageFont.truetype(str(ROOT / name), 96)
            if name == "Montserrat.ttf":
                font.set_variation_by_axes([weight])
            results = [_score(ink, text, font) for text, ink in lines.values()]
        except (OSError, ValueError, AttributeError):
            continue
        valid = [(s, p) for s, p in results if 32 <= p <= 145] if all(results) else []
        # Trim high-residual rows (OCR errors, moving graphics, clipped word boundaries).
        trusted = sorted(valid)[: max(2, math.ceil(len(lines) * 0.6))]
        if len(trusted) >= 2:
            matches.append(
                (median(s for s, _ in trusted), face, median(p for _, p in trusted))
            )
    if not matches:
        return bp
    score, face, size = min(matches)
    if score > 0.38:
        return bp
    return bp.model_copy(
        update={
            "matched_face": face,
            "caption_px": min(120, round(size)),
            "matched_frames": len(lines),
        }
    )

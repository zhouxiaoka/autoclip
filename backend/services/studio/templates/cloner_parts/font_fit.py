"""Fit recognized Latin or CJK subtitle lines against offline OFL font rasters.

Supports both 9:16 portrait and 16:9 landscape reference frames and routes
automatically between the Latin candidate pool and CJK candidate pool.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from statistics import median
from typing import Literal

from PIL import (
    Image,
    ImageChops,
    ImageColor,
    ImageDraw,
    ImageFilter,
    ImageFont,
    ImageStat,
)

ROOT = Path(__file__).resolve().parents[4] / "assets/fonts"

LATIN_FACES: dict[str, tuple[str, int]] = {
    **{f"montserrat{w}": ("Montserrat.ttf", w) for w in (500, 600, 700, 800, 900)},
    "poppins700": ("Poppins-Bold.ttf", 700),
    "poppins800": ("Poppins-ExtraBold.ttf", 800),
    "anton": ("Anton-Regular.ttf", 400),
    "barlow900": ("BarlowCondensed-Black.ttf", 900),
}

CJK_FACES: dict[str, tuple[str, int]] = {
    "notosanssc500": ("NotoSansSC.ttf", 500),
    "notosanssc700": ("NotoSansSC.ttf", 700),
    "notosanssc900": ("NotoSansSC.ttf", 900),
    "notoserifsc500": ("NotoSerifSC.ttf", 500),
    "notoserifsc700": ("NotoSerifSC.ttf", 700),
    "notoserifsc900": ("NotoSerifSC.ttf", 900),
    "zcoolqingke400": ("ZCOOLQingKeHuangYou-Regular.ttf", 400),
}

FACES: dict[str, tuple[str, int]] = {**LATIN_FACES, **CJK_FACES}
VARIABLE_FACES = frozenset({"Montserrat.ttf", "NotoSansSC.ttf", "NotoSerifSC.ttf"})
_CJK_RE = re.compile(r"[\u3400-\u9fff]")


def detect_script(texts: list[str]) -> Literal["latin", "cjk", "mixed"]:
    """Classify sample subtitle text as latin, cjk, or mixed."""
    joined = "".join(texts)
    has_cjk = bool(_CJK_RE.search(joined))
    has_latin = any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in joined)
    if has_cjk and has_latin:
        return "mixed"
    if has_cjk:
        return "cjk"
    return "latin"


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


def _canonical_work_size(width: int, height: int) -> tuple[int, int, float] | None:
    """Map portrait (9:16) or landscape (16:9) frames to a canonical working grid."""
    if height <= 0 or width <= 0:
        return None
    ratio = width / height
    if 0.49 <= ratio <= 0.65:
        return 360, 640, 3.0  # 1080x1920 canonical
    if 1.45 <= ratio <= 2.10:
        return 640, 360, 3.0  # 1920x1080 canonical
    return None


def _extract(frame, bp, entry, *, strict=False):
    with Image.open(frame) as image:
        grid = _canonical_work_size(image.width, image.height)
        if grid is None:
            return None
        work_w, work_h, canvas_scale = grid
        image = image.convert("RGB").resize((work_w, work_h))
    raw_box = entry.get("box")
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        return None
    if not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw_box
    ):
        return None
    l, t, r, b = (float(v) for v in raw_box)
    if not (0 <= l < r <= 1000 and 0 <= t < b <= 1000 and 8 <= b - t <= 160):
        return None
    x = round((l + r) * 0.5 * work_w / 1000.0)
    y = round((t + b) * 0.5 * work_h / 1000.0)
    width = (r - l) * work_w / 1000.0
    if width < 24:
        return None
    half_band = 58
    top_crop = max(0, y - half_band)
    bot_crop = min(work_h, y + half_band)
    band = image.crop((0, top_crop, work_w, bot_crop))
    cy = y - top_crop
    if entry["angle"]:
        band = band.rotate(entry["angle"], Image.Resampling.BILINEAR, center=(x, cy))
    mask = Image.new("L", band.size)
    for color in [bp.text_color] + (
        [bp.accent_color] if bp.caption_paint == "highlight" else []
    ):
        cr, cg, cb = ImageChops.difference(
            band, Image.new("RGB", band.size, color)
        ).split()
        diff = ImageChops.lighter(ImageChops.lighter(cr, cg), cb)
        # A channel-wise RGB tolerance alone admits large areas of skin or
        # clothing behind pastel type. Require the dominant chroma direction
        # to survive compression, independent of local brightness.
        target = ImageColor.getrgb(color)
        hi = max(range(3), key=target.__getitem__)
        lo = min(range(3), key=target.__getitem__)
        chroma = target[hi] - target[lo]
        layer = diff.point(lambda v: 255 if v < 96 else 0)
        if chroma >= 48:
            contrast = ImageChops.subtract(band.getchannel(hi), band.getchannel(lo))
            layer = ImageChops.darker(
                layer,
                contrast.point(
                    lambda v, threshold=chroma * 0.45: 255 if v >= threshold else 0
                ),
            )
        mask = ImageChops.lighter(mask, layer)
    if strict:
        # Dark outlines isolate bright lettering even when the reference
        # alternates accent colors. Keep only pixels near a dark boundary.
        gray = band.convert("L")
        near_dark = gray.point(lambda v: 255 if v < 78 else 0).filter(
            ImageFilter.MaxFilter(17)
        )
        r_channel, g_channel, b_channel = band.split()
        peak = ImageChops.lighter(r_channel, ImageChops.lighter(g_channel, b_channel))
        bright = ImageChops.multiply(
            peak.point(lambda v: 255 if v > 200 else 0),
            gray.point(lambda v: 255 if v > 135 else 0),
        )
        mask = ImageChops.multiply(bright, near_dark)
        margin = max(4, round((b - t) * work_h / 1000 * 0.45))
        mask.paste(0, (0, 0, work_w, max(0, cy - margin)))
        mask.paste(0, (0, min(mask.height, cy + margin), work_w, mask.height))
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
    left, right = max(0, int(x - width * 0.62)), min(work_w, int(x + width * 0.62))
    mask = mask.crop((left, 0, right, mask.height))
    vertical = mask.resize((mask.width, 1), Image.Resampling.BOX)
    keep = vertical.point(lambda v: 0 if v > 108 else 255)
    mask = ImageChops.multiply(mask, keep.resize(mask.size, Image.Resampling.NEAREST))
    profile = mask.resize((1, mask.height), Image.Resampling.BOX).tobytes()
    choices = []
    for top, bottom in _runs((v > 15 for v in profile), 1):
        h = bottom - top
        if not 7 <= h <= 54:
            continue
        row = mask.crop((0, top, mask.width, bottom))
        cols = row.resize((row.width, 1), Image.Resampling.BOX).tobytes()
        for a, z in _runs((v > 18 for v in cols), max(7, round(h * 0.75))):
            if not 0.68 * width < z - a < 1.35 * width:
                continue
            cost = (
                abs((top + bottom) / 2 - cy) / 35
                + abs((a + z) / 2 + left - x) / 32
                + abs(1 - (z - a) / width)
            )
            if cost < 1.6:
                choices.append(
                    (
                        cost,
                        mask.crop(
                            (a, max(0, top - 6), z, min(mask.height, bottom + 6))
                        ),
                        canvas_scale,
                    )
                )
    if not choices:
        return None
    _, crop_img, scale = min(choices, key=lambda item: item[0])
    half = round(width * 0.625) + 14
    patch = band.convert("L").crop((x - half, cy - 48, x + half, cy + 48))
    return crop_img, scale, patch


def _score(ink, text, font, canvas_scale: float = 3.0):
    box = font.getbbox(text)
    glyphs = Image.new("L", (box[2] - box[0] + 2, box[3] - box[1] + 2))
    ImageDraw.Draw(glyphs).text((1 - box[0], 1 - box[1]), text, font=font, fill=255)
    bounds = glyphs.getbbox()
    if not bounds:
        return None
    glyphs = glyphs.crop(bounds)
    sx = ink.width / glyphs.width
    predicted = round(glyphs.height * sx)
    height = max(1, ink.height - 12)
    if predicted < 5 or predicted > 75:
        return 1.0, 0
    # Search vertical alignment independently of x-height. Dots and descenders
    # rarely survive the horizontal projection of a long line.
    best = 1.0
    for h in range(max(5, predicted - 2), min(ink.height, predicted + 2) + 1):
        shape = glyphs.resize((ink.width, h), Image.Resampling.LANCZOS)
        for y in range(ink.height - h + 1):
            crop = ink.crop((0, y, ink.width, y + h))
            delta = ImageStat.Stat(ImageChops.difference(shape, crop)).mean[0] / 255
            loss = (
                delta
                + 0.35 * abs(math.log(h / predicted))
                + 0.12 * abs(y + h / 2 - ink.height / 2) / height
            )
            best = min(best, loss)
    return best, font.size * canvas_scale * sx


def _valid_sample_text(text: str) -> bool:
    if not text or not text.isprintable():
        return False
    has_cjk = bool(_CJK_RE.search(text))
    if has_cjk:
        return 2 <= len(text) <= 28
    return 4 <= len(text) <= 44 and text.isascii() and any(c.isalpha() for c in text)


def match_letters(bp, frames, samples, *, strict=False):
    if not isinstance(samples, list):
        return bp
    patches = {}
    lines: dict[int, tuple[str, Image.Image, float]] = {}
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
            if not _valid_sample_text(text):
                continue
            angle = round(float(entry.get("angle", 0)))
            if abs(angle) > 10:
                continue
            extracted = _extract(
                frames[index - 1], bp, dict(entry, angle=angle), strict=strict
            )
            if extracted is not None:
                ink, canvas_scale, patch = extracted
                patches[index] = patch
                lines[index] = (text, ink, canvas_scale)
        except (
            AttributeError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
            OSError,
        ):
            continue
    if strict and len({t for t, _, _ in lines.values()}) < 3:
        return bp
    if len({t for t, _, _ in lines.values()}) < 2:
        if not strict and bp.caption_paint == "highlight" and bp.stroke_px >= 2:
            return match_letters(bp, frames, samples, strict=True)
        return bp

    script = detect_script([t for t, _, _ in lines.values()])
    if script == "latin" and bp.font_style == "serif":
        return bp
    pool = CJK_FACES if script in ("cjk", "mixed") else LATIN_FACES

    candidates = {}
    matches = []
    for face, (name, weight) in pool.items():
        font_path = ROOT / name
        if not font_path.is_file():
            continue
        try:
            font = ImageFont.truetype(str(font_path), 96)
            if name in VARIABLE_FACES:
                font.set_variation_by_axes([weight])
            results = [
                _score(ink, text, font, scale) for text, ink, scale in lines.values()
            ]
        except (OSError, ValueError, AttributeError):
            continue
        valid = [(s, p) for s, p in results if 32 <= p <= 145] if all(results) else []
        # Trim high-residual rows (OCR errors, moving graphics, clipped word boundaries).
        trusted = sorted(valid)[: max(2, math.ceil(len(lines) * 0.6))]
        if len(trusted) >= 2:
            candidates[face] = font
            matches.append(
                (median(s for s, _ in trusted), face, median(p for _, p in trusted))
            )
    if not matches:
        return bp
    score, _, _ = min(matches)
    if score > 0.38:
        return bp
    from .calibration import tune_candidates

    shortlist = [
        (key, candidates[key], min(120, round(px)))
        for loss, key, px in sorted(matches)[:4]
        if loss <= 0.38
    ]
    if strict:
        # Keep the same projection quality floor during calibration. A stray
        # sticker or an OCR omission can otherwise veto a majority of good rows.
        font = candidates[shortlist[0][0]]
        trusted_lines = {
            i: row for i, row in lines.items()
            if _score(row[1], row[0], font, row[2])[0] <= 0.38
        }
        if (len(trusted_lines) > len(lines) / 2
                and len({row[0] for row in trusted_lines.values()}) >= 3):
            lines = trusted_lines
    face, selected, before, after = tune_candidates(list(lines.values()), shortlist)
    original = shortlist[0]
    if face != original[0]:
        from .edge_feedback import confirms

        # Repeated frames of a held caption count as one observation.
        distinct = {}
        for index, (text, _, scale) in lines.items():
            distinct.setdefault(text, (text, patches[index], scale))
        if not confirms(
            list(distinct.values()), original[1:], (candidates[face], selected)
        ):
            from .calibration import tune_size

            face, font, size = original
            selected, before, after = tune_size(list(lines.values()), font, size)
    if strict and after > 0.46:
        return bp
    return bp.model_copy(
        update={
            "fit_error": (before, after),
            "matched_face": face,
            "caption_px": selected,
            "matched_frames": len(lines),
            "caption_script": script,
        }
    )

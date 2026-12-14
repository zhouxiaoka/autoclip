"""Verify face substitutions on the unthresholded frame with Pillow alone."""

from statistics import median

from PIL import Image, ImageChops, ImageStat

from .calibration import _stamp


def _edges(image):
    # Two-sided gradients keep both dark-on-light and light-on-dark edges.
    gx = ImageChops.difference(
        ImageChops.offset(image, 1, 0), ImageChops.offset(image, -1, 0)
    )
    gy = ImageChops.difference(
        ImageChops.offset(image, 0, 1), ImageChops.offset(image, 0, -1)
    )
    return ImageChops.lighter(gx, gy)


def _alignment(patch, stamp, ratio):
    if stamp is None:
        return None
    w, h = round(stamp.width * ratio), round(stamp.height * ratio)
    if h < 4 or w < 6 or h + 4 > patch.height or w + 4 > patch.width:
        return None
    glyph = Image.new("L", (w + 4, h + 4))
    glyph.paste(stamp.resize((w, h), Image.Resampling.LANCZOS), (2, 2))
    glyph = _edges(glyph)
    norm = ImageStat.Stat(glyph).rms[0]
    if norm < 1:
        return None
    cx, cy = (patch.width - glyph.width) // 2, (patch.height - glyph.height) // 2
    # Compare at natural scale. Only compensate small OCR centre errors.
    best = 0.0
    for x in range(max(1, cx - 10), min(2 * cx, cx + 11)):
        for y in range(max(1, cy - 10), min(2 * cy, cy + 11)):
            window = patch.crop((x, y, x + glyph.width, y + glyph.height))
            rms = ImageStat.Stat(window).rms[0]
            if rms < 2:
                continue
            dot = ImageStat.Stat(ImageChops.multiply(glyph, window)).mean[0] * 255
            best = max(best, dot / (norm * rms))
    return best


def confirms(observations, original, proposal):
    """Reserve face changes for three independent lines and a majority vote."""
    if len(observations) < 3:
        return False
    gains = []
    for text, region, scale in observations:
        patch = _edges(region)
        old, new = [
            _alignment(patch, _stamp(text, font), px / (font.size * scale))
            for font, px in (original, proposal)
        ]
        if old is not None and new is not None:
            gains.append(new - old)
    return (
        len(gains) >= 2
        and median(gains) >= 0.015
        and sum(g > 0 for g in gains) > len(observations) / 2
    )

"""Compare fitted captions to the actual reference mask without stretching glyphs to fit."""

from statistics import median

from PIL import Image, ImageChops, ImageDraw, ImageStat


def residual(ink, text, font, size, scale):
    bounds = font.getbbox(text)
    stamp = Image.new("L", (bounds[2] - bounds[0], bounds[3] - bounds[1]))
    ImageDraw.Draw(stamp).text((-bounds[0], -bounds[1]), text, font=font, fill=255)
    if not stamp.getbbox():
        return 1.0
    stamp = stamp.crop(stamp.getbbox())
    ratio = size / (font.size * scale)
    img = stamp.resize(
        (max(1, round(stamp.width * ratio)), max(1, round(stamp.height * ratio))),
        Image.Resampling.LANCZOS,
    )
    if img.width > ink.width * 1.6 or img.height > ink.height * 1.6:
        return 1.0
    canvas = (max(img.width, ink.width) + 4, max(img.height, ink.height) + 4)
    target = Image.new("L", canvas)
    target.paste(ink, ((canvas[0] - ink.width) // 2, (canvas[1] - ink.height) // 2))
    trial = Image.new("L", canvas)
    trial.paste(img, ((canvas[0] - img.width) // 2, (canvas[1] - img.height) // 2))
    mass = ImageStat.Stat(target).sum[0] + ImageStat.Stat(trial).sum[0]
    return min(
        ImageStat.Stat(
            ImageChops.difference(target, ImageChops.offset(trial, 0, dy))
        ).sum[0]
        for dy in range(-2, 3)
    ) / max(1, mass)


def tune_size(lines, font, initial):
    """Search locally. Require majority support, bounded error and measurable improvement."""
    choices = {}
    for size in range(max(32, initial - 5), min(120, initial + 5) + 1):
        choices[size] = [
            residual(ink, text, font, size, scale) for text, ink, scale in lines
        ]
    before = choices[initial]
    best = min(choices, key=lambda size: (median(choices[size]), abs(size - initial)))
    after = choices[best]
    if (
        median(after) > 0.46
        or median(before) - median(after) < 0.01
        or sum(b - a > 0.005 for a, b in zip(after, before)) <= len(lines) / 2
    ):
        best = initial
    return best, round(median(before), 4), round(median(choices[best]), 4)

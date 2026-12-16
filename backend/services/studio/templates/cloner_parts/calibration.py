"""Compare fitted captions to the actual reference mask without stretching glyphs to fit."""

from statistics import median

from PIL import Image, ImageChops, ImageDraw, ImageStat


def _stamp(text, font):
    bounds = font.getbbox(text)
    stamp = Image.new("L", (bounds[2] - bounds[0], bounds[3] - bounds[1]))
    ImageDraw.Draw(stamp).text((-bounds[0], -bounds[1]), text, font=font, fill=255)
    if not stamp.getbbox():
        return None
    return stamp.crop(stamp.getbbox())


def residual(ink, text, font, size, scale):
    return _compare(ink, _stamp(text, font), size / (font.size * scale))


def _compare(ink, stamp, ratio):
    if stamp is None:
        return 1.0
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


def tune_candidates(lines, candidates):
    """Evaluate unstretched text at one shared size per face across all lines.

    The first candidate is the projection-based winner. Only replace it when
    multiple independent observations favor the exact same alternative.
    """
    choices = {}
    for face, font, initial in candidates:
        stamps = [
            (_stamp(text, font), ink, font.size * scale) for text, ink, scale in lines
        ]
        for size in range(max(32, initial - 5), min(120, initial + 5) + 1):
            choices[face, size] = [
                _compare(ink, stamp, size / divisor) for stamp, ink, divisor in stamps
            ]
    first = candidates[0][0], candidates[0][2]
    before = choices[first]
    base = median(before)
    winner = first
    loss = base
    for key, errors in choices.items():
        value = median(errors)
        if value > 0.46 or value >= loss or base - value < 0.01:
            continue
        improved = {
            line[0]
            for line, old, new in zip(lines, before, errors)
            if old - new > 0.005
        }
        if (
            len(improved) < 2
            or sum(old - new > 0.005 for old, new in zip(before, errors))
            <= len(lines) / 2
        ):
            continue
        if sum(errors) > sum(before):
            continue
        winner, loss = key, value
    return winner[0], winner[1], round(base, 4), round(loss, 4)


def tune_size(lines, font, initial):
    _, size, before, after = tune_candidates(lines, [("", font, initial)])
    return size, before, after

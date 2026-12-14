"""Calibrate estimated caption height with repeated letter-sized components."""
from statistics import median

from PIL import Image, ImageChops


def _letter_height(image, bp):
    w, h = image.size
    if not 0.5 <= w / h <= 0.64:
        return None
    # Search only the dialogue band. Reject scenery by size, baseline and repetition.
    center = round(bp.caption_y * h)
    band = image.crop((w // 12, center - h // 11, w - w // 12, center + h // 11))
    colors = [bp.text_color]
    if bp.caption_paint == 'highlight':
        colors.append(bp.accent_color)
    mask = Image.new('L', band.size)
    for color in colors:
        r, g, b = ImageChops.difference(band, Image.new('RGB', band.size, color)).split()
        delta = ImageChops.lighter(ImageChops.lighter(r, g), b)
        mask = ImageChops.lighter(mask, delta.point(lambda x: 255 if x < 65 else 0))

    pixels = mask.load()
    width, height = band.size
    letters = []
    for y in range(height):
        for x in range(width):
            if not pixels[x, y]:
                continue
            stack = [(x, y)]
            pixels[x, y] = 0
            left = right = x
            top = bottom = y
            area = 0
            while stack:
                i, j = stack.pop()
                area += 1
                left, right = min(left, i), max(right, i)
                top, bottom = min(top, j), max(bottom, j)
                for a, b in ((i-1, j), (i+1, j), (i, j-1), (i, j+1)):
                    if 0 <= a < width and 0 <= b < height and pixels[a, b]:
                        pixels[a, b] = 0
                        stack.append((a, b))
            dy, dx = bottom - top + 1, right - left + 1
            if w * .009 <= dy <= w * .085 and .1 * dy <= dx <= 2.2 * dy and area >= dx * dy * .16:
                letters.append((bottom, dy, left))
    if len(letters) < 4:
        return None
    line = max(([item for item in letters if abs(item[0]-base) <= max(2, size*.22)
                 and .65*size <= item[1] <= 1.45*size] for base, size, _ in letters), key=len)
    if len(line) < 4 or max(t[2] for t in line) - min(t[2] for t in line) < width * .14:
        return None
    return median(t[1] for t in line) * 1080 / w


def calibrate_caption(bp, frames):
    heights = []
    for frame in frames[:6]:
        try:
            with Image.open(frame) as image:
                size = _letter_height(image.convert('RGB'), bp)
        except (OSError, ValueError):
            continue
        if size:
            heights.append(size)
    if len(heights) < 3:
        return bp
    size = median(heights)
    if sum(abs(v-size) < .22*size for v in heights) < 3:
        return bp
    px = round(size / (.72 if bp.uppercase else .60))
    if 32 <= px <= 116 and .65*bp.caption_px <= px <= 2.2*bp.caption_px:
        return bp.model_copy(update={'caption_px': px})
    return bp

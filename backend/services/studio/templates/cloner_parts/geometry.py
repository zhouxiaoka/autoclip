"""Calibrate estimated caption height and pixel colors across portrait & landscape frames."""
from __future__ import annotations

from statistics import median

from PIL import Image, ImageChops, ImageFilter


def parse_normalized_box(raw_box) -> tuple[float, float, float, float] | None:
    """Validate a 0..1000 normalized [l, t, r, b] box; returns None on malformed input."""
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw_box):
        return None
    l, t, r, b = (float(v) for v in raw_box)
    if not (0.0 <= l < r <= 1000.0 and 0.0 <= t < b <= 1000.0):
        return None
    return (l / 1000.0, t / 1000.0, r / 1000.0, b / 1000.0)


def _aspect_canvas_width(w: int, h: int) -> float | None:
    if w <= 0 or h <= 0:
        return None
    ratio = w / h
    if 0.50 <= ratio <= 0.64:
        return 1080.0
    if 1.45 <= ratio <= 2.10:
        return 1920.0
    return None


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int] | None:
    s = (hex_color or '').strip().lstrip('#')
    if len(s) != 6:
        return None
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return None


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f'#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}'


def _color_dist(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]))


def _letter_height(image, bp):
    w, h = image.size
    canvas_w = _aspect_canvas_width(w, h)
    if canvas_w is None:
        return None
    # Search only the dialogue band. Reject scenery by size, baseline and repetition.
    center = round(bp.caption_y * h)
    top_y = max(0, center - h // 11)
    bot_y = min(h, center + h // 11)
    band = image.crop((w // 12, top_y, w - w // 12, bot_y))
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
                for a, b in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)):
                    if 0 <= a < width and 0 <= b < height and pixels[a, b]:
                        pixels[a, b] = 0
                        stack.append((a, b))
            dy, dx = bottom - top + 1, right - left + 1
            if w * 0.009 <= dy <= w * 0.085 and 0.1 * dy <= dx <= 2.2 * dy and area >= dx * dy * 0.16:
                letters.append((bottom, dy, left))
    if len(letters) < 4:
        return None
    line = max(
        (
            [
                item
                for item in letters
                if abs(item[0] - base) <= max(2, size * 0.22) and 0.65 * size <= item[1] <= 1.45 * size
            ]
            for base, size, _ in letters
        ),
        key=len,
    )
    if len(line) < 4 or max(t[2] for t in line) - min(t[2] for t in line) < width * 0.14:
        return None
    return median(t[1] for t in line) * canvas_w / w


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
    if sum(abs(v - size) < 0.22 * size for v in heights) < 3:
        return bp
    px = round(size / (0.72 if bp.uppercase else 0.60))
    if 32 <= px <= 120 and 0.65 * bp.caption_px <= px <= 2.2 * bp.caption_px:
        return bp.model_copy(update={'caption_px': px})
    return bp


def _sample_region_colors(
    image: Image.Image,
    target_rgb: tuple[int, int, int],
    box: tuple[int, int, int, int],
    tol: int,
    *,
    mask: Image.Image | None = None,
) -> tuple[int, int, int] | None:
    crop = image.crop(box)
    if crop.width <= 0 or crop.height <= 0:
        return None
    if mask is not None:
        m_data = mask.crop(box).getdata()
        matched = [px for px, mv in zip(crop.getdata(), m_data) if mv and _color_dist(px, target_rgb) <= tol]
    else:
        matched = [px for px in crop.getdata() if _color_dist(px, target_rgb) <= tol]
    if len(matched) < 16:
        return None
    return (
        round(median(p[0] for p in matched)),
        round(median(p[1] for p in matched)),
        round(median(p[2] for p in matched)),
    )


def _plate_interior_mask(img: Image.Image, bg_hex: str) -> Image.Image:
    """Mask isolating the interior of a solid backdrop plate (excluding outer scenery)."""
    channels = ImageChops.difference(img, Image.new('RGB', img.size, bg_hex)).split()
    bg_mask = ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2])
    bg_mask = bg_mask.point(lambda v: 255 if v < 85 else 0)
    return bg_mask.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.MinFilter(15))


def _foreground_stroke_mask(crop: Image.Image) -> Image.Image:
    """Mask pixels near sharp local contrast edges (real letter strokes), excluding flat backgrounds."""
    gray = crop.convert('L')
    local_max = gray.filter(ImageFilter.MaxFilter(5))
    local_min = gray.filter(ImageFilter.MinFilter(5))
    contrast = ImageChops.subtract(local_max, local_min)
    return contrast.point(lambda v: 255 if v >= 45 else 0)


def _perimeter_bg_median(crop: Image.Image) -> tuple[int, int, int]:
    w, h = crop.size
    px = crop.load()
    rim: list[tuple[int, int, int]] = []
    for x in range(w):
        rim.append(px[x, 0])
        rim.append(px[x, h - 1])
    for y in range(1, h - 1):
        rim.append(px[0, y])
        rim.append(px[w - 1, y])
    return (
        round(median(p[0] for p in rim)),
        round(median(p[1] for p in rim)),
        round(median(p[2] for p in rim)),
    )


def calibrate_colors(bp, frames, samples=None):
    """Eyedropper-verify text_color (and line_box accent_color) using foreground-isolated pixels.

    Preserves the original color estimate whenever foreground confidence is low
    (e.g. light text over a similar-tone flat background).
    """
    text_rgb = _hex_to_rgb(bp.text_color)
    accent_rgb = _hex_to_rgb(bp.accent_color)
    if not text_rgb or not frames:
        return bp

    boxes_by_frame: dict[int, tuple[float, float, float, float]] = {}
    if isinstance(samples, list):
        for entry in samples[:6]:
            if isinstance(entry, dict) and isinstance(entry.get('frame'), int):
                parsed = parse_normalized_box(entry.get('box'))
                if parsed is not None:
                    boxes_by_frame[entry['frame']] = parsed

    text_hits: list[tuple[int, int, int]] = []
    accent_hits: list[tuple[int, int, int]] = []

    for idx, frame in enumerate(frames[:6], start=1):
        try:
            with Image.open(frame) as raw_img:
                img = raw_img.convert('RGB')
        except (OSError, ValueError):
            continue
        w, h = img.size
        if idx in boxes_by_frame:
            lf, tf, rf, bf = boxes_by_frame[idx]
            region = (
                max(0, round(lf * w)),
                max(0, round(tf * h)),
                min(w, round(rf * w)),
                min(h, round(bf * h)),
            )
        else:
            center = round(bp.caption_y * h)
            region = (w // 10, max(0, center - h // 12), w - w // 10, min(h, center + h // 12))

        if region[2] - region[0] < 8 or region[3] - region[1] < 8:
            continue

        if bp.caption_paint in ('line_box', 'white_box', 'black_box'):
            bg_hex = {'line_box': bp.accent_color, 'white_box': '#FFFFFF', 'black_box': '#111111'}[bp.caption_paint]
            bg_rgb = _hex_to_rgb(bg_hex)
            plate_mask = _plate_interior_mask(img, bg_hex)
            sampled_text = _sample_region_colors(img, text_rgb, region, tol=70, mask=plate_mask)
            if sampled_text is not None and (bg_rgb is None or _color_dist(sampled_text, bg_rgb) >= 35):
                text_hits.append(sampled_text)
            if bp.caption_paint == 'line_box' and accent_rgb is not None:
                sampled_bg = _sample_region_colors(img, accent_rgb, region, tol=85)
                if sampled_bg is not None:
                    accent_hits.append(sampled_bg)
        else:
            crop = img.crop(region)
            bg_med = _perimeter_bg_median(crop)
            stroke_mask = _foreground_stroke_mask(crop)
            fg_pixels = [
                px
                for px, mv in zip(crop.getdata(), stroke_mask.getdata())
                if mv and _color_dist(px, text_rgb) <= 55 and _color_dist(px, bg_med) >= 28
            ]
            total_px = max(1, crop.width * crop.height)
            # A real subtitle stroke foreground occupies a bounded fraction of the band.
            if 16 <= len(fg_pixels) <= total_px * 0.45:
                sampled_text = (
                    round(median(p[0] for p in fg_pixels)),
                    round(median(p[1] for p in fg_pixels)),
                    round(median(p[2] for p in fg_pixels)),
                )
                if _color_dist(sampled_text, bg_med) >= 35:
                    text_hits.append(sampled_text)

    updates: dict[str, str] = {}
    if len(text_hits) >= 2:
        med_t = (
            round(median(p[0] for p in text_hits)),
            round(median(p[1] for p in text_hits)),
            round(median(p[2] for p in text_hits)),
        )
        spread = max(_color_dist(hit, med_t) for hit in text_hits)
        if spread <= 25 and _color_dist(med_t, text_rgb) >= 6:
            updates['text_color'] = _rgb_to_hex(med_t)
    if len(accent_hits) >= 2 and accent_rgb is not None:
        med_a = (
            round(median(p[0] for p in accent_hits)),
            round(median(p[1] for p in accent_hits)),
            round(median(p[2] for p in accent_hits)),
        )
        spread = max(_color_dist(hit, med_a) for hit in accent_hits)
        if spread <= 25 and _color_dist(med_a, accent_rgb) >= 6:
            updates['accent_color'] = _rgb_to_hex(med_a)

    return bp.model_copy(update=updates).normalized() if updates else bp

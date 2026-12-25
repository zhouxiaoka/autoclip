"""Deterministic ink materials, grid typography, and shared glass masks."""

from __future__ import annotations

import io
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

from backend.core.failure_codes import UserFacingError
from backend.services.studio import devanagari


def _mix(
    color: tuple[int, int, int], target: tuple[int, int, int], amount: float
) -> tuple[int, int, int]:
    return tuple(round(a + (b - a) * amount) for a, b in zip(color, target))  # type: ignore[return-value]


def shift_mask(mask: Image.Image, x: int, y: int) -> Image.Image:
    result = Image.new("L", mask.size)
    result.paste(mask, (x, y))
    return result


def glyph_mask(text: str, font, shear: float = 0.0, embolden: int = 0) -> Image.Image:
    box = font.getbbox(text)
    mask = Image.new("L", (max(1, box[2] - box[0]) + 8, max(1, box[3] - box[1]) + 8))
    ImageDraw.Draw(mask).text((4 - box[0], 4 - box[1]), text, font=font, fill=255)
    if embolden:
        mask = mask.filter(ImageFilter.MaxFilter(embolden * 2 + 1))
    if shear:
        extra = round(mask.height * shear)
        mask = mask.transform(
            (mask.width + extra, mask.height),
            Image.Transform.AFFINE,
            (1, shear, -extra, 0, 1, 0),
            Image.Resampling.BICUBIC,
        )
    bbox = mask.getbbox()
    return mask.crop(bbox) if bbox else mask


def ink_face(
    art: Image.Image,
    face: Image.Image,
    position: tuple[int, int],
    color: str,
    stroke: int = 0,
    depth: int = 0,
    light: float = 0.12,
) -> None:
    mask = Image.new("L", art.size)
    mask.paste(face, position)
    if stroke or depth:
        outline = mask.filter(ImageFilter.MaxFilter(stroke * 2 + 1)) if stroke else mask
        ink = outline.copy()
        for offset in range(1, depth + 1):
            ink = ImageChops.lighter(
                ink, shift_mask(outline, round(offset * 0.5), offset)
            )
        art.paste("#080e15", (0, 0, *art.size), ink)
    base = ImageColor.getrgb(color)
    gradient = Image.new("RGBA", art.size)
    draw = ImageDraw.Draw(gradient)
    x, y = position
    for row in range(face.height):
        t = row / max(1, face.height - 1)
        mix = light * (1 - t) ** 2
        rgb = tuple(round(v + (255 - v) * mix) for v in base)
        draw.line((x, y + row, x + face.width, y + row), fill=(*rgb, 255))
    gradient.putalpha(mask)
    art.alpha_composite(gradient)


def place_artwork(
    art: Image.Image,
    w: int,
    h: int,
    y: float,
    *,
    angle: float = 0,
    left_aligned: bool = False,
    left_ratio: float = 0.06,
    max_h_ratio: float = 0.28,
    resample=Image.Resampling.BICUBIC,
) -> Image.Image:
    if angle:
        art = art.rotate(angle, resample, expand=True)
    box = art.getbbox()
    if box:
        art = art.crop(box)
    ratio = min(1.0, w * 0.90 / art.width, h * max_h_ratio / art.height)
    if ratio < 1:
        scale_filter = (
            Image.Resampling.NEAREST
            if resample == Image.Resampling.NEAREST
            else Image.Resampling.LANCZOS
        )
        art = art.resize(
            (max(1, round(art.width * ratio)), max(1, round(art.height * ratio))),
            scale_filter,
        )
    canvas = Image.new("RGBA", (w, h))
    left = round(w * left_ratio) if left_aligned else (w - art.width) // 2
    top = max(
        round(h * 0.04), min(round(h * (y - 0.05)), h - round(h * 0.10) - art.height)
    )
    canvas.alpha_composite(art, (left, top))
    return canvas


def _gradient(
    size: tuple[int, int],
    box: tuple[int, int, int, int],
    color: str,
    strength: float = 1.0,
) -> Image.Image:
    base = ImageColor.getrgb(color)
    x0, y0, x1, y1 = box
    layer = Image.new("RGBA", size)
    draw = ImageDraw.Draw(layer)
    stops = [
        (0.0, 0.66),
        (0.18, 0.20),
        (0.40, 0.06),
        (0.46, 0.44),
        (0.51, -0.08),
        (1.0, -0.24),
    ]
    for yy in range(max(0, y0), min(size[1], y1)):
        t = (yy - y0) / max(1, y1 - y0 - 1)
        for (a, va), (b, vb) in zip(stops, stops[1:]):
            if a <= t <= b:
                light = (va + (vb - va) * (t - a) / (b - a)) * strength
                rgb = _mix(
                    base, (255, 255, 255) if light >= 0 else (0, 0, 0), abs(light)
                )
                draw.line((x0, yy, x1, yy), fill=(*rgb, 255))
                break
    return layer


def gloss_text(
    art: Image.Image,
    position: tuple[float, float],
    text: str,
    font,
    color: str,
    strength: float = 1.0,
) -> None:
    mask = Image.new("L", art.size)
    ImageDraw.Draw(mask).text(position, text, font=font, fill=255)
    box = mask.getbbox()
    if not box:
        return
    layer = _gradient(art.size, box, color, strength)
    layer.putalpha(mask)
    art.alpha_composite(layer)
    edge = max(1, round((box[3] - box[1]) * 0.018))
    light = ImageChops.subtract(mask, shift_mask(mask, edge, edge)).point(
        lambda p: round(p * 0.55 * strength)
    )
    dark = ImageChops.subtract(mask, shift_mask(mask, -edge, -edge)).point(
        lambda p: round(p * 0.25 * strength)
    )
    for fill, alpha in (("white", light), ("#09101b", dark)):
        rim = Image.new("RGBA", art.size, fill)
        rim.putalpha(alpha)
        art.alpha_composite(rim)


def gradient_shape(
    art: Image.Image, points: list[tuple[float, float]], color: str, strength: float
) -> None:
    mask = Image.new("L", art.size)
    ImageDraw.Draw(mask).polygon(points, fill=255)
    box = mask.getbbox()
    if box:
        layer = _gradient(art.size, box, color, strength)
        layer.putalpha(mask)
        art.alpha_composite(layer)


def pixel_artwork(
    text: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
    *,
    v6: bool = False,
) -> Image.Image:
    from backend.services.studio.title_art import ACCENTS, FONTS, font_for, lines_for

    if not text.strip():
        return Image.new("RGBA", (w, h))
    latin = all(ord(c) < 0x250 for c in text)
    if latin:
        text = text.upper()
    font = (
        ImageFont.truetype(str(FONTS / "PressStart2P-Regular.ttf"), 8)
        if latin
        else font_for(text, 20)
    )
    lines = lines_for(text, font, 96 if latin else 120)
    if len(lines) > 3:
        raise UserFacingError("开头文字太长，请缩短或减少换行（最多三行）")

    faces: list[Image.Image] = []
    for i, line in enumerate(lines):
        if v6 and latin:
            face = Image.new("L", (len(line) * 8 + 4, 16))
            draw = ImageDraw.Draw(face)
            x = 2
            for ch in line:
                draw.text((x, 0), ch, font=font, fill=255)
                x += 4 if ch == " " else 8
            face = face.crop(face.getbbox())
        elif v6:
            face = glyph_mask(line, font)
        else:
            b = font.getbbox(line)
            face = Image.new("L", (max(1, b[2] - b[0]) + 2, max(1, b[3] - b[1]) + 2))
            ImageDraw.Draw(face).text((1 - b[0], 1 - b[1]), line, font=font, fill=255)
        face = face.point(lambda p: 255 if p >= 110 else 0)
        if v6:
            factor = (1.30 if i < len(lines) - 1 else 1.55) if latin else 1.05
            face = face.resize(
                (face.width, max(1, round(face.height * factor))),
                Image.Resampling.NEAREST,
            )
        faces.append(face)

    pad, gap = 5, 3
    cw = max(f.width for f in faces) + pad * 2
    ch = sum(f.height for f in faces) + gap * (len(faces) - 1) + pad * 2
    bg = (7, 10, 19, 226) if v6 else (9, 16, 26, 206)
    art = Image.new("RGBA", (cw, ch), bg)
    draw = ImageDraw.Draw(art)
    color = accent or ACCENTS["pixel"]
    draw.rectangle(
        (0, 0, cw - 1, ch - 1),
        outline=(*ImageColor.getrgb(color), 125 if v6 else 95),
        width=1,
    )

    top = pad
    for face in faces:
        left = (cw - face.width) // 2
        mask = Image.new("L", art.size)
        mask.paste(face, (left, top))
        edge = mask.filter(ImageFilter.MaxFilter(3))
        art.paste(
            "#160b22" if v6 else "#180d24", (0, 0, cw, ch), shift_mask(edge, 2, 2)
        )
        art.paste(color, (0, 0, cw, ch), edge if v6 else shift_mask(edge, 1, 1))
        if v6:
            art.paste("#fff2c9", (0, 0, cw, ch), mask)
        else:
            grad = _gradient(art.size, mask.getbbox(), "#fff1c4", 0.48)
            grad.putalpha(mask)
            art.alpha_composite(grad)
        top += face.height + gap

    for x, yy, sx, sy in [
        (1, 1, 1, 1),
        (cw - 2, 1, -1, 1),
        (1, ch - 2, 1, -1),
        (cw - 2, ch - 2, -1, -1),
    ]:
        draw.line((x, yy, x + sx * 3, yy), fill=color if v6 else "#fff3d1", width=1)
        draw.line((x, yy, x, yy + sy * 3), fill=color, width=1)
        if v6:
            draw.point((x, yy), fill="#fff2c9")
            draw.point((x + sx, yy), fill="#fff2c9")

    if v6:
        scale_factor = max(
            1, int(min(w * 0.85 / cw, h * 0.255 / ch) * min(scale, 1.15))
        )
        art = art.resize(
            (cw * scale_factor, ch * scale_factor), Image.Resampling.NEAREST
        )
        return place_artwork(art, w, h, y, angle=3, resample=Image.Resampling.NEAREST)

    scale_factor = max(1, int(min(w * 0.88 / cw, h * 0.26 / ch) * min(scale, 1.15)))
    scale_factor = min(scale_factor, max(1, int(min(w * 0.92 / cw, h * 0.30 / ch))))
    art = art.resize((cw * scale_factor, ch * scale_factor), Image.Resampling.NEAREST)
    canvas = Image.new("RGBA", (w, h))
    top_y = max(
        round(h * 0.04), min(round(h * (y - 0.05)), h - round(h * 0.10) - art.height)
    )
    canvas.alpha_composite(art, ((w - art.width) // 2, top_y))
    return canvas


def frosted_layers(
    text: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
    *,
    v6: bool = False,
) -> tuple[Image.Image, Image.Image]:
    from backend.services.studio.title_art import ACCENTS, FONTS, lines_for

    canvas = Image.new("RGBA", (w, h))
    mask = Image.new("L", (w, h))
    if not text.strip():
        return canvas, mask
    if v6 and all(ord(c) < 0x250 for c in text):
        text = text.upper()

    size = max(12, round(min(w * (0.138 if v6 else 0.125), h * 0.12) * scale))
    minimum = max(9, round(min(w, h) * 0.04))
    pad = max(4, round(min(w * 0.055, h * 0.04) if v6 else w * 0.046))
    bar = max(3, round(w * (0.021 if v6 else 0.018)))
    gap = max(3, round(w * (0.018 if v6 else 0.016)))

    while True:
        if devanagari.has_devanagari(text):
            font = devanagari.ShapedFont(size)
        else:
            font = ImageFont.truetype(str(FONTS / "NotoSansSC.ttf"), size)
            font.set_variation_by_axes([900 if v6 else 700])
        lines = lines_for(text, font, w * (0.68 if v6 else 0.70))
        faces = [glyph_mask(line, font) for line in lines] if v6 else []
        heights = (
            [f.height for f in faces]
            if v6
            else [font.getbbox(line)[3] - font.getbbox(line)[1] for line in lines]
        )
        if (
            len(lines) <= 3
            and sum(heights) + gap * (len(lines) - 1) + pad * 2 <= h * 0.28
        ):
            break
        size -= 3
        if size < minimum:
            raise UserFacingError("开头文字太长，请缩短或减少换行（最多三行）")

    cw = round(w * 0.84)
    ch = sum(heights) + gap * (len(lines) - 1) + pad * 2
    left = (w - cw) // 2
    top = max(round(h * 0.04), min(round(h * (y - 0.05)), h - round(h * 0.10) - ch))
    radius = max(4, round(w * (0.048 if v6 else 0.047)))
    box = (left, top, left + cw, top + ch)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)

    panel = Image.new("RGBA", (w, h))
    pdraw = ImageDraw.Draw(panel)
    c_start = (53, 70, 76) if v6 else (49, 67, 77)
    c_end = (16, 28, 35) if v6 else (12, 23, 31)
    for row in range(ch + 1):
        t = row / max(1, ch)
        rgb = _mix(c_start, c_end, t)
        alpha = round((156 + 12 * t) if v6 else (155 + 20 * t))
        pdraw.line((left, top + row, left + cw, top + row), fill=(*rgb, alpha))
    panel.putalpha(ImageChops.multiply(panel.getchannel("A"), mask))
    canvas.alpha_composite(panel)

    draw = ImageDraw.Draw(canvas)
    outline_rgba = (217, 248, 255, 82) if v6 else (221, 248, 255, 92)
    draw.rounded_rectangle(
        box,
        radius=radius,
        outline=outline_rgba,
        width=max(1, round(w * (0.003 if v6 else 0.002))),
    )
    draw.line(
        (left + radius, top + 2, left + cw - radius, top + 2),
        fill=(244, 255, 255, 115 if v6 else 120),
        width=max(1, round(w * 0.002)),
    )
    draw.rounded_rectangle(
        (left + pad * 0.65, top + pad, left + pad * 0.65 + bar, top + ch - pad),
        radius=max(1, bar // (5 if v6 else 4)),
        fill=accent or ACCENTS["frosted"],
    )

    yy = top + pad
    if v6:
        for face in faces:
            ink_face(canvas, face, (left + round(pad * 1.35), yy), "#f8fcff", light=0)
            yy += face.height + gap
    else:
        for line, lh in zip(lines, heights):
            b = font.getbbox(line)
            gloss_text(
                canvas,
                (left + pad * 1.4, yy - b[1]),
                line,
                font,
                "#f5faff",
                strength=0.3,
            )
            yy += lh + gap
    return canvas, mask


def backdrop_png(
    text: str,
    style: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
    version: int = 3,
) -> bytes:
    if style != "frosted" or version not in (3, 6):
        raise UserFacingError("仅磨砂字幕卡支持背景遮罩")
    if w < 16 or h < 16 or w * h > 16777216:
        raise UserFacingError("文字模板支持最大 1600 万像素画布")
    mask = frosted_layers(text, w, h, scale, y, accent, v6=(version == 6))[1]
    image = Image.new("RGBA", (w, h), "white")
    image.putalpha(mask)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def blur_sigma(width: int) -> float:
    return max(1, round(width * 0.016, 2))

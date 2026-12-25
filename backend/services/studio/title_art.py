"""Versioned deterministic title artwork shared by preview and FFmpeg export."""

from __future__ import annotations

from functools import lru_cache
import io
import math
from pathlib import Path
import re
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

from backend.core.failure_codes import UserFacingError
from backend.services.studio import devanagari
from backend.services.studio.title_materials import (
    frosted_layers,
    gloss_text,
    glyph_mask,
    gradient_shape,
    ink_face,
    pixel_artwork,
    place_artwork,
)

STYLES = {"comic", "neon", "arena", "editorial", "pixel", "frosted"}
ACCENTS = {
    "comic": "#ffe52d",
    "neon": "#ccff00",
    "arena": "#dfff00",
    "editorial": "#ff4826",
    "pixel": "#ed327c",
    "frosted": "#00e6dc",
}
FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"


def _check_canvas(w: int, h: int, style: str | None = None) -> None:
    if w < 16 or h < 16 or w * h > 16777216:
        raise UserFacingError("文字模板支持最大 1600 万像素画布，请使用 1080p 画幅")
    if style is not None and style not in STYLES:
        raise UserFacingError("未知文字模板")


def font_for(text: str, size: int, italic: bool = False):
    if devanagari.has_devanagari(text):
        return devanagari.ShapedFont(size)
    latin = all(ord(c) < 0x250 for c in text)
    name = (
        ("BarlowCondensed-BlackItalic.ttf" if italic else "BarlowCondensed-Black.ttf")
        if latin
        else "NotoSansSC.ttf"
    )
    font = ImageFont.truetype(str(FONTS / name), size)
    if not latin:
        font.set_variation_by_axes([900])
    return font


def _anton_or_cjk_font(text: str, size: int, weight: int = 900):
    if devanagari.has_devanagari(text):
        return devanagari.ShapedFont(size)
    if all(ord(c) < 0x250 for c in text):
        return ImageFont.truetype(str(FONTS / "Anton-Regular.ttf"), size)
    font = font_for(text, size)
    font.set_variation_by_axes([weight])
    return font


def lines_for(text: str, font, max_width: float) -> list[str]:
    lines: list[str] = []
    # Explicit line breaks are intentional; automatic breaks keep Latin and Hindi words intact.
    for paragraph in text.splitlines():
        line = ""
        for token in re.findall(rf"[a-zA-Z0-9'’]+|{devanagari.WORD}|[^a-zA-Z0-9'’]", paragraph):
            if line and font.getlength(line + token) > max_width:
                lines.append(line.strip())
                line = ""
            for ch in devanagari.syllables(token):
                if line and font.getlength(line + ch) > max_width:
                    lines.append(line.strip())
                    line = ""
                line += ch
        if line.strip():
            lines.append(line.strip())
    return [item for item in lines if item]


def _fit_three_lines(
    text: str, initial_size: int, min_size: int, max_width: float, font_fn
) -> tuple[int, list[str], object]:
    size = initial_size
    while True:
        font = font_fn(text, size)
        lines = lines_for(text, font, max_width)
        if len(lines) <= 3:
            return size, lines, font
        size -= 3
        if size < min_size:
            raise UserFacingError("开头文字太长，请缩短或减少换行（最多三行）")


def _artwork_v1(
    text: str,
    style: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
) -> Image.Image:
    _check_canvas(w, h, style)
    if not text.strip():
        return Image.new("RGBA", (w, h))
    if all(ord(c) < 0x250 for c in text):
        text = text.upper()
    color = accent or ACCENTS[style]
    size, lines, font = _fit_three_lines(
        text,
        round(min(w * 0.16, h * 0.115) * scale),
        max(14, round(min(w * 0.055, h * 0.055))),
        w * 0.72,
        lambda t, s: font_for(t, s, style in ("comic", "arena")),
    )
    bounds = [font.getbbox(line, stroke_width=0) for line in lines]
    line_h = max(b[3] - b[1] for b in bounds)
    gap = round(size * 0.13)
    pad = round(w * 0.075)
    cw = round(max(font.getlength(line) for line in lines)) + 2 * pad
    ch = (line_h + gap) * len(lines) + 2 * pad
    art = Image.new("RGBA", (cw, ch))
    draw = ImageDraw.Draw(art)
    for i, line in enumerate(lines):
        tw = round(font.getlength(line))
        px = (cw - tw) // 2
        py = pad + i * (line_h + gap) - bounds[i][1]
        top = pad + i * (line_h + gap)
        last = i == len(lines) - 1
        if style == "comic":
            stroke = max(2, round(size * 0.035))
            for offset in range(round(size * 0.065), 0, -2):
                draw.text(
                    (px + offset, py + offset),
                    line,
                    font=font,
                    fill="#11151e",
                    stroke_width=stroke,
                    stroke_fill="#11151e",
                )
            draw.text(
                (px, py),
                line,
                font=font,
                fill=color,
                stroke_width=stroke,
                stroke_fill="#11151e",
            )
        elif style == "neon":
            if last:
                draw.rectangle(
                    (
                        px - pad * 0.45,
                        top - gap * 0.25,
                        px + tw + pad * 0.45,
                        top + line_h + gap * 0.45,
                    ),
                    fill=color,
                )
            draw.text(
                (px, py),
                line,
                font=font,
                fill="#10151d" if last else "#ffffff",
                stroke_width=0 if last else max(1, round(size * 0.012)),
                stroke_fill="#10151d",
            )
        else:
            skew = round(pad * 0.42)
            left, right = px - pad * 0.50, px + tw + pad * 0.50
            yt, yb = top - gap * 0.25, top + line_h + gap * 0.45
            draw.polygon(
                [
                    (left + skew, yt),
                    (right + skew, yt),
                    (right - skew, yb),
                    (left - skew, yb),
                ],
                fill="#121d30",
            )
            if i == 0:
                draw.polygon(
                    [
                        (left + skew - 12, yt),
                        (left + skew, yt),
                        (left - skew, yb),
                        (left - skew - 12, yb),
                    ],
                    fill="#25baff",
                )
            draw.text((px, py), line, font=font, fill=color if last else "#ffffff")

    art = art.rotate(
        {"comic": 5, "neon": 2, "arena": 3}[style],
        Image.Resampling.BICUBIC,
        expand=True,
    )
    if art.width > w * 0.9:
        ratio = w * 0.9 / art.width
        art = art.resize(
            (round(art.width * ratio), round(art.height * ratio)),
            Image.Resampling.LANCZOS,
        )
    canvas = Image.new("RGBA", (w, h))
    top_y = max(
        round(h * 0.04), min(round(h * y) - pad, h - round(h * 0.10) - art.height)
    )
    canvas.alpha_composite(art, ((w - art.width) // 2, top_y))
    return canvas


def _artwork_v2_v3(
    text: str,
    style: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
    *,
    glossy: bool = False,
) -> Image.Image:
    _check_canvas(w, h, style)
    if glossy and style == "pixel":
        return pixel_artwork(text, w, h, scale, y, accent, v6=False)
    if glossy and style == "frosted":
        return frosted_layers(text, w, h, scale, y, accent, v6=False)[0]
    if not text.strip():
        return Image.new("RGBA", (w, h))
    if all(ord(c) < 0x250 for c in text):
        text = text.upper()
    color = accent or ACCENTS[style]
    italic = style in ("comic", "arena")
    minimum = max(10, round(min(w, h) * 0.045))
    size, lines, _ = _fit_three_lines(
        text,
        max(14, round(min(w * 0.205, h * 0.14) * scale)),
        minimum,
        w * 0.80 * min(scale, 1),
        lambda t, s: font_for(t, s, italic),
    )

    sizes: list[int] = []
    for i, line in enumerate(lines):
        target = w * (0.78 if i < len(lines) - 1 else 0.82) * scale
        ref = font_for(line, size, italic)
        fit = round(size * target / max(1, ref.getlength(line)))
        sizes.append(max(minimum, min(fit, round(size * 1.35))))

    fonts = [font_for(line, n, italic) for line, n in zip(lines, sizes)]
    boxes = [f.getbbox(line) for line, f in zip(lines, fonts)]
    heights = [b[3] - b[1] for b in boxes]
    widths = [round(f.getlength(line)) for line, f in zip(lines, fonts)]
    pad = max(4, round(w * 0.065))
    gap = max(3, round(w * (0.012 if style == "editorial" else 0.021)))
    cw = max(widths) + pad * 2
    ch = sum(heights) + gap * (len(lines) - 1) + pad * 2
    art = Image.new("RGBA", (cw, ch))
    draw = ImageDraw.Draw(art)
    top = pad

    for i, (line, font, box, tw, th, n) in enumerate(
        zip(lines, fonts, boxes, widths, heights, sizes)
    ):
        px = pad if style == "editorial" else (cw - tw) // 2
        py = top - box[1]
        last = i == len(lines) - 1
        if style == "comic":
            stroke = max(2, round(n * 0.040))
            for offset in range(max(3, round(n * 0.075)), 0, -1):
                draw.text(
                    (px + offset, py + offset),
                    line,
                    font=font,
                    fill="#090e14",
                    stroke_width=stroke,
                    stroke_fill="#090e14",
                )
            draw.text(
                (px, py),
                line,
                font=font,
                fill=color,
                stroke_width=stroke,
                stroke_fill="#090e14",
            )
            if glossy:
                gloss_text(art, (px, py), line, font, color, strength=1)
        elif style == "neon":
            if last:
                margin = pad * 0.38
                slab = [
                    (px - margin, top - gap * 0.40),
                    (px + tw + margin, top - gap * 0.40),
                    (px + tw + margin, top + th + gap * 0.50),
                    (px - margin, top + th + gap * 0.50),
                ]
                if glossy:
                    gradient_shape(art, slab, color, 0.55)
                else:
                    draw.rectangle(
                        (
                            px - margin,
                            top - gap * 0.40,
                            px + tw + margin,
                            top + th + gap * 0.50,
                        ),
                        fill=color,
                    )
                draw.text((px, py), line, font=font, fill="#08120f")
                ly = top + th + gap * 0.86
                draw.polygon(
                    [
                        (cw * 0.29, ly + gap * 0.2),
                        (cw * 0.70, ly),
                        (cw * 0.70, ly + gap * 0.35),
                        (cw * 0.29, ly + gap * 0.5),
                    ],
                    fill=color,
                )
            else:
                draw.text(
                    (px + 2, py + 4),
                    line,
                    font=font,
                    fill="#101c21",
                    stroke_width=max(1, round(n * 0.014)),
                    stroke_fill="#101c21",
                )
                if glossy:
                    gloss_text(art, (px, py), line, font, "#f1f5ff", strength=0.8)
                else:
                    draw.text((px, py), line, font=font, fill="#ffffff")
        elif style == "arena":
            skew = pad * 0.40
            left, right = px - pad * 0.32, px + tw + pad * 0.32
            yt, yb = top - gap * 0.35, top + th + gap * 0.48
            if i == 0:
                draw.polygon(
                    [
                        (left + skew - pad * 0.29, yt),
                        (right + skew, yt),
                        (right - skew, yb),
                        (left - skew - pad * 0.29, yb),
                    ],
                    fill="#1db8ff",
                )
            plate = [
                (left + skew, yt),
                (right + skew, yt),
                (right - skew, yb),
                (left - skew, yb),
            ]
            if glossy:
                gradient_shape(art, plate, "#111f34", 0.4)
                draw.line(
                    [(left + skew, yt), (right + skew, yt)],
                    fill="#647588",
                    width=max(1, round(w * 0.002)),
                )
                gloss_text(
                    art, (px, py), line, font, color if last else "#f1f5ff", strength=1
                )
            else:
                draw.polygon(plate, fill="#0b1322")
                draw.text((px, py), line, font=font, fill=color if last else "#ffffff")
        else:
            if last:
                draw.rectangle(
                    (px - 4, top + th * 0.83, px + tw + 4, top + th + gap * 0.75),
                    fill=color,
                )
            draw.text(
                (px + 3, py + 5),
                line,
                font=font,
                fill="#090d12",
                stroke_width=max(1, round(n * 0.018)),
                stroke_fill="#090d12",
            )
            draw.text(
                (px, py),
                line,
                font=font,
                fill="#fff9e9",
                stroke_width=max(1, round(n * 0.008)),
                stroke_fill="#090d12",
            )
            if glossy:
                gloss_text(art, (px, py), line, font, "#fff9e9", strength=0.5)
        top += th + gap

    if style == "comic":
        unit = max(3, round(w * 0.015))
        for x, yy, direction in [
            (pad * 0.40, pad + heights[0] * 0.9, -1),
            (cw - pad * 0.40, ch - pad * 0.6, 1),
        ]:
            draw.polygon(
                [
                    (x, yy),
                    (x + direction * unit * 1.5, yy - unit * 1.6),
                    (x + direction * unit * 2, yy - unit * 0.4),
                ],
                fill=color,
                outline="#090e14",
                width=max(1, unit // 4),
            )
    return place_artwork(
        art,
        w,
        h,
        y,
        angle={"comic": 6, "neon": 3, "arena": 5, "editorial": 0}[style],
        left_aligned=(style == "editorial"),
        left_ratio=0.07,
        max_h_ratio=0.26,
    )


def _comic_v4_v5(
    text: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
    *,
    punch: bool = False,
) -> Image.Image:
    _check_canvas(w, h)
    canvas = Image.new("RGBA", (w, h))
    if not text.strip():
        return canvas
    if all(ord(c) < 0x250 for c in text):
        text = text.upper()
    size, lines, _ = _fit_three_lines(
        text,
        max(14, round(min(w * 0.20, h * 0.14) * scale)),
        max(12, math.ceil(w * 0.045)),
        w * 0.77,
        _anton_or_cjk_font,
    )

    faces: list[Image.Image] = []
    for i, line in enumerate(lines):
        font = _anton_or_cjk_font(line, size)
        box = font.getbbox(line)
        mask = Image.new("L", (box[2] - box[0] + 4, box[3] - box[1] + 4))
        ImageDraw.Draw(mask).text((2 - box[0], 2 - box[1]), line, font=font, fill=255)
        extra = round(mask.height * 0.27)
        mask = mask.transform(
            (mask.width + extra, mask.height),
            Image.Transform.AFFINE,
            (1, 0.27, -extra, 0, 1, 0),
            Image.Resampling.BICUBIC,
        )
        mask = mask.filter(ImageFilter.MaxFilter(7 if punch else 5))
        mask = mask.crop(mask.getbbox())
        target_w = w * (0.76 if i < len(lines) - 1 else 0.82) * scale
        factor = min(target_w / mask.width, 1.35)
        faces.append(
            mask.resize(
                (round(mask.width * factor), round(mask.height * factor * 0.78)),
                Image.Resampling.LANCZOS,
            )
        )

    if punch and len(faces) > 1:
        faces = [
            face.resize(
                (
                    round(face.width * (0.96 if i < len(faces) - 1 else 1)),
                    round(face.height * (0.96 if i < len(faces) - 1 else 1.16)),
                ),
                Image.Resampling.LANCZOS,
            )
            for i, face in enumerate(faces)
        ]

    stroke = max(1, round(w * (0.012 if punch else 0.009)))
    depth = max(2, round(w * (0.014 if punch else 0.018)))
    gap = max(4, round(w * (0.010 if punch else 0.019)))
    pad = max(12, round(w * 0.08))
    cw = max(m.width for m in faces) + 2 * pad
    ch = sum(m.height for m in faces) + (len(faces) - 1) * gap + 2 * pad
    art = Image.new("RGBA", (cw, ch))
    top = pad
    rgb = ImageColor.getrgb(accent or "#ffe52d")

    for face in faces:
        mask = Image.new("L", (cw, ch))
        mask.paste(face, ((cw - face.width) // 2, top))
        ink = mask.filter(ImageFilter.MaxFilter(stroke * 2 + 1))
        extrusion = Image.new("L", ink.size)
        for offset in range(depth + 1):
            shifted = Image.new("L", ink.size)
            shifted.paste(ink, (round(offset * 0.60), offset))
            extrusion = ImageChops.lighter(extrusion, shifted)
        art.paste("#080c10", (0, 0, cw, ch), extrusion)

        fill = Image.new("RGBA", (cw, ch))
        fdraw = ImageDraw.Draw(fill)
        for row in range(face.height):
            t = row / max(1, face.height - 1)
            mix = (0.38 if punch else 0.62) * (1 - t) ** 2
            fdraw.line(
                (0, top + row, cw, top + row),
                fill=(*(round(v + (255 - v) * mix) for v in rgb), 255),
            )
        art.paste(fill, (0, 0), mask)

        down = Image.new("L", mask.size)
        down.paste(mask, (0, max(1, round(w * 0.0015))))
        edge = ImageChops.subtract(mask, down).point(lambda v: round(v * 0.55))
        art.paste("#fffac8", (0, 0, cw, ch), edge)
        top += face.height + gap

    draw = ImageDraw.Draw(art)
    cy = pad + faces[0].height + gap * 0.4
    if punch:
        ray = max(4, round(w * 0.10))
        left_x, right_x, bottom_y = (
            (cw - faces[-1].width) // 2,
            (cw + faces[-1].width) // 2,
            ch - pad,
        )
        rays = [
            [
                (left_x - 10, cy),
                (left_x - ray * 0.75, cy - ray * 0.55),
                (left_x - ray * 0.70, cy + ray * 0.06),
            ],
            [
                (left_x - 8, cy - ray * 0.28),
                (left_x - ray * 0.59, cy - ray * 1.10),
                (left_x - ray * 0.25, cy - ray * 0.92),
            ],
            [
                (right_x - ray * 0.25, bottom_y - ray * 0.07),
                (right_x + ray * 0.67, bottom_y + ray * 0.24),
                (right_x + ray * 0.44, bottom_y + ray * 0.57),
            ],
            [
                (right_x - ray * 0.38, bottom_y + ray * 0.03),
                (right_x - ray * 0.11, bottom_y + ray * 0.74),
                (right_x + ray * 0.26, bottom_y + ray * 0.60),
            ],
        ]
    else:
        ray = max(3, round(w * 0.055))
        right_y = ch - pad - faces[-1].height * 0.10
        rays = [
            [
                (pad * 0.78, cy),
                (pad * 0.08, cy - ray * 0.40),
                (pad * 0.16, cy + ray * 0.10),
            ],
            [
                (pad * 0.85, cy - ray * 0.20),
                (pad * 0.47, cy - ray * 0.85),
                (pad * 0.76, cy - ray * 0.62),
            ],
            [
                (cw - pad * 0.84, right_y),
                (cw - pad * 0.08, right_y + ray * 0.28),
                (cw - pad * 0.35, right_y + ray * 0.52),
            ],
            [
                (cw - pad * 0.92, right_y + ray * 0.18),
                (cw - pad * 0.65, right_y + ray * 0.94),
                (cw - pad * 0.25, right_y + ray * 0.72),
            ],
        ]
    for points in rays:
        draw.polygon(
            points,
            fill=accent or "#ffe52d",
            outline="#080c10",
            width=max(1, stroke // 2),
        )

    art = art.rotate(10 if punch else 7, Image.Resampling.BICUBIC, expand=True)
    if bbox := art.getbbox():
        art = art.crop(bbox)
    factor = min(1.0, w * 0.90 / art.width, h * 0.29 / art.height)
    if factor < 1:
        art = art.resize(
            (round(art.width * factor), round(art.height * factor)),
            Image.Resampling.LANCZOS,
        )
    top_y = max(
        round(h * 0.04), min(round(h * (y - 0.06)), h - round(h * 0.10) - art.height)
    )
    canvas.alpha_composite(art, ((w - art.width) // 2, top_y))
    return canvas


def _artwork_v6(
    text: str,
    style: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
) -> Image.Image:
    _check_canvas(w, h, style)
    if not text.strip():
        return Image.new("RGBA", (w, h))
    if style == "comic":
        return _comic_v4_v5(text, w, h, scale, y, accent, punch=True)
    if style == "pixel":
        return pixel_artwork(text, w, h, scale, y, accent, v6=True)
    if style == "frosted":
        return frosted_layers(text, w, h, scale, y, accent, v6=True)[0]
    if all(ord(c) < 0x250 for c in text):
        text = text.upper()

    size, lines, _ = _fit_three_lines(
        text,
        max(14, round(min(w * 0.20, h * 0.14) * scale)),
        max(10, round(min(w, h) * 0.045)),
        w * 0.78 * min(scale, 1),
        _anton_or_cjk_font,
    )
    faces: list[Image.Image] = []
    height_factor = {"neon": 0.82, "arena": 0.78, "editorial": 1.02}[style]
    for i, line in enumerate(lines):
        face = glyph_mask(
            line,
            _anton_or_cjk_font(line, size),
            0.25 if style == "arena" else 0,
            2 if style == "arena" else 0,
        )
        factor = min(
            (w * (0.76 if i < len(lines) - 1 else 0.80) * scale) / face.width, 1.35
        )
        faces.append(
            face.resize(
                (
                    max(1, round(face.width * factor)),
                    max(1, round(face.height * factor * height_factor)),
                ),
                Image.Resampling.LANCZOS,
            )
        )

    pad = max(10, round(w * 0.09))
    gap = max(3, round(w * {"neon": 0.032, "arena": 0.030, "editorial": 0.017}[style]))
    cw = max(f.width for f in faces) + pad * 2
    ch = sum(f.height for f in faces) + gap * (len(faces) - 1) + pad * 2
    art = Image.new("RGBA", (cw, ch))
    draw = ImageDraw.Draw(art)
    top = pad
    color = accent or ACCENTS[style]

    for i, face in enumerate(faces):
        left = pad if style == "editorial" else (cw - face.width) // 2
        last = i == len(faces) - 1
        if style == "neon":
            if last:
                margin = round(w * 0.023)
                yt, yb = top - round(gap * 0.40), top + face.height + round(gap * 0.44)
                draw.polygon(
                    [
                        (left - margin + 3, yt + 5),
                        (left + face.width + margin + 3, yt + 5),
                        (left + face.width + margin + 3, yb + 9),
                        (left - margin + 3, yb + 9),
                    ],
                    fill="#08140c",
                )
                draw.rectangle(
                    (left - margin, yt, left + face.width + margin, yb), fill=color
                )
                draw.line(
                    (left - margin, yt, left + face.width + margin, yt),
                    fill="#e7ff9f",
                    width=max(1, round(w * 0.002)),
                )
                ink_face(art, face, (left, top), "#070d06", light=0)
                line_y = yb + round(w * 0.018)
                draw.polygon(
                    [
                        (cw * 0.28, line_y + 6),
                        (cw * 0.70, line_y),
                        (cw * 0.69, line_y + 8),
                        (cw * 0.27, line_y + 12),
                    ],
                    fill=color,
                )
            else:
                ink_face(
                    art,
                    face,
                    (left, top),
                    "#ffffff",
                    stroke=max(1, round(w * 0.003)),
                    depth=max(2, round(w * 0.005)),
                    light=0,
                )
        elif style == "arena":
            margin, skew = round(w * 0.026), round(w * 0.033)
            yt, yb = top - round(gap * 0.44), top + face.height + round(gap * 0.54)
            x0, x1 = left - margin, left + face.width + margin
            if i == 0:
                draw.polygon(
                    [
                        (x0 + skew - w * 0.04, yt + 6),
                        (x1 + skew, yt + 6),
                        (x1 - skew, yb + 7),
                        (x0 - skew - w * 0.04, yb + 7),
                    ],
                    fill="#13a9ff",
                )
            draw.polygon(
                [(x0 + skew, yt), (x1 + skew, yt), (x1 - skew, yb), (x0 - skew, yb)],
                fill="#080e1c",
            )
            if last:
                draw.polygon(
                    [
                        (x0, yb + 2),
                        (x1 - skew, yb + 2),
                        (x1 - skew - w * 0.013, yb + w * 0.009),
                        (x0 - w * 0.013, yb + w * 0.009),
                    ],
                    fill="#168cdd",
                )
            ink_face(
                art,
                face,
                (left, top),
                color if last else "#ffffff",
                light=0.10 if last else 0,
            )
        else:
            if last:
                yt, yb = (
                    top + round(face.height * 0.79),
                    top + face.height + round(w * 0.032),
                )
                draw.rectangle(
                    (left - 7, yt + 8, left + face.width + 17, yb + 8), fill="#090f16"
                )
                draw.rectangle((left - 12, yt, left + face.width + 12, yb), fill=color)
                draw.line(
                    (left - 12, yt, left + face.width + 12, yt),
                    fill="#ff9476",
                    width=max(1, round(w * 0.003)),
                )
            ink_face(
                art,
                face,
                (left, top),
                "#fff7df",
                stroke=max(1, round(w * 0.003)),
                depth=max(2, round(w * 0.009)),
                light=0.18,
            )
        top += face.height + gap

    return place_artwork(
        art,
        w,
        h,
        y,
        angle={"neon": 4, "arena": 9, "editorial": 0}[style],
        left_aligned=(style == "editorial"),
    )


def artwork(
    text: str,
    style: str,
    w: int,
    h: int,
    scale: float = 1,
    y: float = 0.12,
    accent: str | None = None,
    version: int = 1,
) -> Image.Image:
    if version == 1 and style in ("comic", "neon", "arena"):
        return _artwork_v1(text, style, w, h, scale, y, accent)
    if version == 2 and style in ("comic", "neon", "arena", "editorial"):
        return _artwork_v2_v3(text, style, w, h, scale, y, accent, glossy=False)
    if version == 3:
        return _artwork_v2_v3(text, style, w, h, scale, y, accent, glossy=True)
    if version in (4, 5) and style == "comic":
        return _comic_v4_v5(text, w, h, scale, y, accent, punch=(version == 5))
    if version == 6:
        return _artwork_v6(text, style, w, h, scale, y, accent)
    raise UserFacingError("不支持的文字模板版本")


def png_bytes(text: str, style: str, w: int, h: int, **options) -> bytes:
    image = artwork(text, style, w, h, **options)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def options_for(draft) -> dict:
    return {
        "scale": draft.title_scale,
        "y": draft.title_y,
        "accent": draft.title_accent,
        "version": draft.title_template_version,
    }


def overlay_motion(style: str, enabled: bool, height: int) -> tuple[str, str]:
    if not enabled or style in ("pixel", "frosted"):
        return "0", "0"
    if style == "arena":
        return "-36*max(0,1-t/0.18)", "0"
    return "0", f"{round(height * 0.016)}*max(0,1-t/0.18)"


@lru_cache(maxsize=16)
def thumbnail(style: str, version: int = 1) -> bytes:
    image = artwork("CAN YOU\nESCAPE?", style, 1080, 1920, version=version)
    image = image.crop(image.getbbox())
    image.thumbnail((300, 150), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (324, 174))
    canvas.alpha_composite(image, ((324 - image.width) // 2, (174 - image.height) // 2))
    stream = io.BytesIO()
    canvas.save(stream, format="PNG")
    return stream.getvalue()

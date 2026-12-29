"""Cover typeface selection, CJK/Latin line wrapping, measurement, and Pillow rendering."""
from __future__ import annotations

import io
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from backend.services.studio import devanagari


def _cb():
    from backend.services import cover_brief

    return cover_brief


def typeface(recipe, chinese):
    cd = _cb().cd
    if recipe == "culture_editorial":
        candidates = (
            [
                "/System/Library/Fonts/Supplemental/Songti.ttc",
                "C:/Windows/Fonts/simsun.ttc",
                "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
            ]
            if chinese
            else [
                "/System/Library/Fonts/Supplemental/Georgia.ttf",
                "C:/Windows/Fonts/georgia.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            ]
        )
        for name in candidates:
            if Path(name).is_file():
                return Path(name)
    if not chinese and recipe in ("bold_statement", "tech_question"):
        return cd.FONT.parent / "BarlowCondensed-Black.ttf"
    return cd.FONT


def _font(path, size, recipe):
    if path == devanagari.FONT:
        return devanagari.ShapedFont(size)
    font = ImageFont.truetype(str(path), size)
    if path == _cb().cd.FONT or Path(path).name in _VARIABLE_FALLBACKS:
        try:
            font.set_variation_by_name("Bold" if recipe != "culture_editorial" else "Medium")
        except (ValueError, OSError, AttributeError):
            pass
    return font


def _wrap(text, font, width, emphasis):
    phrase = re.escape(emphasis) + "|" if emphasis and font.getlength(emphasis) <= width else ""
    pattern = (
        phrase
        + r"[一二三两几每这那][家个段年次张位种]|[A-Za-z][a-z]+ [A-Z]{2,}(?=\b)|[0-9]+(?:[.,][0-9]+)*(?:个月|个月份|年|天|次|%|元)?|[A-Za-z0-9]+(?:[’'-][A-Za-z0-9]+)*|"
        + devanagari.WORD
        + r"|\s+|."
    )
    lines = []
    for paragraph in text.splitlines():
        current = ""
        if re.search(r"[\u3400-\u9fff]", paragraph):
            from backend.services.studio.cjk_segment import break_units

            tokens = []
            for unit in break_units(paragraph, emphasis):
                if tokens and unit in ("着", "了", "的", "过", "？", "！", "。", "，"):
                    tokens[-1] += unit
                else:
                    tokens.append(unit)
        else:
            tokens = re.findall(pattern, paragraph)
        for token in tokens:
            trial = current + token
            if (
                current.strip()
                and font.getlength(trial) > width
                and not token.isspace()
                and token not in "，。！？,.!?"
            ):
                lines.append(current.rstrip())
                current = ""
            current += token if current else token.lstrip()
        if current:
            lines.append(current.rstrip())
    return lines


# System fallback faces that are variable (default Thin) and need a named weight like the bundled one.
_VARIABLE_FALLBACKS = frozenset({"NotoSansKR-VF.ttf"})


def _missing_glyphs(candidate_font, content: str) -> bool:
    return _cb().cd.missing_glyphs(candidate_font, content)


def _resolve_cover_font_path(recipe: str, chinese: bool, content: str) -> Path:
    cb = _cb()
    path = cb.typeface(recipe, chinese)
    if path != cb.cd.FONT and _missing_glyphs(_font(path, 32, recipe), content):
        path = cb.cd.FONT
    if path == cb.cd.FONT:
        # The bundled face lacks Hangul, Kana, and Latin Extended glyphs: use a system face that can draw the title.
        return cb.cd.font_for_text(content)
    return path


def _measure(b):
    if b.status != "ready":
        raise ValueError(b.issues[-1]["message"])
    d, c = b.design, b.copy_spec
    w, h = b.export_spec["width"], b.export_spec["height"]
    photo_w, photo_h = b.source["size"]
    cx = b.source.get("centre")
    crop_w = min(photo_w, photo_h * w / h)
    left = min(
        max(0, (cx if cx is not None else 0.5) * photo_w - crop_w / 2),
        photo_w - crop_w,
    )
    side = d["layout"]
    maxw = round(w * (0.86 if side == "bottom" else 0.35 if d["recipe"] == "culture_editorial" else 0.43))
    maxh = round(h * (0.32 if side == "bottom" else 0.66))
    if side == "bottom" and b.source.get("face_box"):
        crop_h = min(photo_h, photo_w * h / w)
        chin = (b.source["face_box"][3] - (photo_h - crop_h) * 0.42) * h / crop_h
        room = int(h * 0.91 - chin)
        if room > h * 0.14:
            maxh = min(maxh, room)
    content = "\n".join([*c["lines"], *c["secondary_text"]])
    path = _resolve_cover_font_path(d["recipe"], c["language"] == "zh", content)
    emphasis = c["emphasis"][0]["text"] if c["emphasis"] else ""

    def _fit_font(font_path: Path):
        cur_size = int(min(w, h) * (0.16 if d["recipe"] == "bold_statement" else 0.145 if h > w else 0.14))
        cur_size = round(cur_size * (1, 0.94, 1.04)[d["revision"] % 3])
        if c["language"] == "zh" and len(content) <= 10 and "\n" not in content:
            while cur_size > min(w, h) * 0.075 and _font(font_path, cur_size, d["recipe"]).getlength(content) > maxw:
                cur_size -= 2
        while cur_size >= min(w, h) * 0.031:
            candidate_font = _font(font_path, cur_size, d["recipe"])
            candidate_lines = (
                content.splitlines() if c["line_breaks_locked"] else _wrap(content, candidate_font, maxw, emphasis)
            )
            candidate_step = int(cur_size * 1.23)
            if (
                candidate_lines
                and max(candidate_font.getlength(v) for v in candidate_lines) <= maxw
                and candidate_step * len(candidate_lines) <= maxh
            ):
                return candidate_font, candidate_lines, candidate_step, cur_size
            cur_size -= 2
        raise ValueError("标题无法在安全区域内完整排版")

    font, lines, step, size = _fit_font(path)
    if _missing_glyphs(font, content):
        raise ValueError("字体缺少标题所需字形")
    x = round(w * 0.07) if side != "right" else w - round(w * 0.07) - maxw
    y = round(h * 0.92) - len(lines) * step if side == "bottom" else round((h - len(lines) * step) * 0.52)
    face = b.source.get("face_box")
    if face:
        crop_h = min(photo_h, photo_w * h / w)
        top = (photo_h - crop_h) * 0.42
        fx1, fy1, fx2, fy2 = face
        projected = (
            (fx1 - left) * w / crop_w,
            (fy1 - top) * h / crop_h,
            (fx2 - left) * w / crop_w,
            (fy2 - top) * h / crop_h,
        )
        block_w = max(font.getlength(line) for line in lines)
        block_h = step * len(lines)

        def clears_face(xx, yy):
            a, bb, cc, dd = projected
            return xx + block_w <= a or xx >= cc or yy + block_h <= bb or yy >= dd

        if not clears_face(x, y):
            placements = [
                (x, round(0.92 * h) - block_h, "bottom"),
                (x, round(0.06 * h), "top"),
                (round(0.93 * w - block_w), round(0.92 * h) - block_h, "bottom"),
            ]
            for xx, yy, zone in placements:
                if clears_face(xx, yy):
                    x, y, side = xx, yy, zone
                    break
            else:
                raise ValueError("画幅与文字要求冲突，无法保留清晰脸部")
    return dict(
        lines=lines,
        font=font.getname(),
        font_size=size,
        text_origin=[x, y],
        line_spacing=step,
        crop_centre=[round(left / max(1, photo_w - crop_w), 5), 0.42],
        overlay=side,
    )


def render(frame, b):
    d, c = b.design, b.copy_spec
    w, h = b.export_spec["width"], b.export_spec["height"]
    typeset = d["typesetting"]
    lines = typeset["lines"]
    step = typeset["line_spacing"]
    x, y = typeset["text_origin"]
    side = typeset["overlay"]
    content = "\n".join([*c["lines"], *c["secondary_text"]])
    font = _font(
        _resolve_cover_font_path(d["recipe"], c["language"] == "zh", content),
        typeset["font_size"],
        d["recipe"],
    )
    img = ImageOps.fit(
        Image.open(io.BytesIO(frame)).convert("RGB"),
        (w, h),
        Image.Resampling.LANCZOS,
        centering=typeset["crop_centre"],
    )
    axis = h if side in ("bottom", "top") else w
    mask = Image.new("L", (1, axis))
    for i in range(axis):
        position = i / axis if side in ("right", "bottom") else 1 - i / axis
        mask.putpixel(
            (0, i),
            round(
                215
                * max(
                    0,
                    min(
                        1,
                        (position - (0.58 if side == "bottom" else 0.30)) / (0.35 if side == "bottom" else 0.63),
                    ),
                )
                ** 1.3
            ),
        )
    if side not in ("bottom", "top"):
        mask = mask.transpose(Image.Transpose.TRANSPOSE)
    img = Image.composite(Image.new("RGB", (w, h), (18, 17, 19)), img, mask.resize((w, h)))
    draw = ImageDraw.Draw(img)
    highlight = c["emphasis"][0]["text"] if c["emphasis"] else ""
    first = content.find(highlight) if highlight else -1
    cursor = 0
    for row, line in enumerate(lines):
        offset = content.index(line, cursor)
        cursor = offset + len(line)
        segments = [0, len(line)]
        if first >= 0:
            segments += [v - offset for v in (first, first + len(highlight)) if offset < v < cursor]
        stops = sorted(set(segments))
        for a, z in zip(stops, stops[1:]):
            color = d["palette"]["accent"] if first <= offset + a < first + len(highlight) else d["palette"]["text"]
            draw.text(
                (x + font.getlength(line[:a]), y + row * step),
                line[a:z],
                font=font,
                fill=color,
                anchor="lt",
            )
    out = io.BytesIO()
    img.save(out, "JPEG", quality=94, subsampling=0)
    return out.getvalue(), typeset


def fit_model(image, size):
    with Image.open(io.BytesIO(image)) as original:
        if original.size == size and original.format == "JPEG":
            original.verify()
            return image
        img = ImageOps.pad(original.convert("RGB"), size, Image.Resampling.LANCZOS, color=(24, 23, 23))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=95, subsampling=0)
        return buf.getvalue()

"""Render a validated plan over a 720x1280 CFR plate, retaining the audio stream."""

import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from ._native import cv2
from PIL import Image, ImageDraw

from backend.services.studio.automotion.clip_art import artwork
from backend.services.studio.automotion.clip_camera import (
    continuous_shots,
    projected_frame,
)
from backend.services.studio.automotion.graphics import font


@lru_cache(maxsize=128)
def sprite(text, size, face, color, width, height):
    for scale in range(size, 11, -1):
        f = font(any(ord(x) > 255 for x in text), scale, face)
        a, b, r, d = f.getbbox(text)
        if r - a <= width and d - b <= height:
            break
    im = Image.new("RGBA", (r - a + 6, d - b + 6))
    ImageDraw.Draw(im).text(
        (3 - a, 3 - b),
        text,
        font=f,
        fill=color,
        stroke_width=2,
        stroke_fill="#09090899",
    )
    return im


def caption_pages(cues):
    pages = []
    for i, c in enumerate(cues):
        lines = []
        line = ""
        for word in re.findall(r"[a-zA-Z0-9.,$’\x27-]+\s*|\S\s*", c.text):
            if line and font(True, 40).getlength(line + word) > 568:
                lines.append(line.strip())
                line = ""
            line += word
        if line.strip():
            lines.append(line.strip())
        end = min(c.end, cues[i + 1].start) if i + 1 < len(cues) else c.end
        for j in range(0, len(lines), 2):
            pages.append(
                (
                    c.start + (end - c.start) * (j // 2) / ((len(lines) + 1) // 2),
                    end,
                    lines[j : j + 2],
                )
            )
    return pages


def animated_points(path, elapsed, span):
    progress = min(1, max(0, (elapsed - 0.35) / max(0.1, span - 0.6)))
    weight = progress**2 * (3 - 2 * progress)
    if path.target is None:
        return path.points
    return [
        (x + (tx - x) * weight, y + (ty - y) * weight)
        for (x, y), (tx, ty) in zip(path.points, path.target)
    ]


def paint(frame, t, plan, pages, caption_y=1090, projection=None, layer=None):
    im = Image.fromarray(frame)
    if layer is not None:
        im.paste(layer, (0, 0), layer)
    for index, s in enumerate(plan.scenes):
        if not s.start <= t < s.end:
            continue
        if plan.art is not None:
            edit = next(e for e in plan.art.edits if e.index == index)
            artwork(im, edit, (t - s.start) / (s.end - s.start), s.end - s.start)
            continue
        y0, h = (62, 328) if s.zone == "top" else (826, 174)
        if s.zone in ("frame", "source"):
            y0, h = 0, 1280
        if s.zone == "source" and projection is None:
            raise ValueError("No source transform")
        alpha = min(1, (s.end - t) / 0.22)
        for p in s.paths:
            u = min(1, (t - s.start - p.delay) / 0.65)
            if u <= 0:
                continue
            elapsed = t - s.start - p.delay
            pts = [
                projection(x, y) if s.zone == "source" else (x * 720, y0 + y * h)
                for x, y in animated_points(p, elapsed, s.end - s.start - p.delay)
            ]
            if p.fill:
                ImageDraw.Draw(im, "RGBA").polygon(
                    pts, p.color + f"{int(min(alpha, u * 3) * 216):02x}"
                )
                continue
            q = u * (len(pts) - 1)
            j = min(int(q), len(pts) - 2)
            tip = tuple(a + (b - a) * (q - j) for a, b in zip(pts[j], pts[j + 1]))
            if s.zone in ("frame", "source"):
                ImageDraw.Draw(im, "RGBA").line(
                    pts[: j + 1] + [tip],
                    "#090908" + f"{int(alpha * 125):02x}",
                    width=p.width + 4,
                    joint="curve",
                )
            ImageDraw.Draw(im, "RGBA").line(
                pts[: j + 1] + [tip],
                p.color + f"{int(alpha * 255):02x}",
                width=p.width,
                joint="curve",
            )
        for l in s.layers:
            age = t - s.start - l.delay
            if age <= 0:
                continue
            drift = max(0, 1 - age / 0.55) ** 3
            cx, cy = (
                projection(l.x, l.y)
                if s.zone == "source"
                else (720 * l.x, y0 + h * l.y)
            )
            if not 0 <= cx <= 720 or not 0 <= cy <= 1280:
                continue
            img = sprite(
                l.text,
                l.size,
                l.font,
                l.color,
                int(max(240, min(cx, 720 - cx) * 2 - 64)),
                h - 8,
            )
            x = max(24, min(696 - img.width, cx - img.width / 2))
            y = max(y0, min(y0 + h - img.height, cy - img.height / 2))
            opacity = min(alpha, age / 0.19)
            mask = img.getchannel("A").point(lambda a, factor=opacity: a * factor)
            im.paste(img, (round(x + drift * l.dx), round(y + drift * l.dy)), mask)
    for start, end, lines in reversed(pages):
        if start <= t < end:
            for j, line in enumerate(lines):
                img = sprite(line, 40, plan.caption_font, plan.ink, 634, 48)
                im.paste(
                    img,
                    (
                        (720 - img.width) // 2,
                        caption_y + 56 * j - 28 * (len(lines) - 1) - img.height // 2,
                    ),
                    img,
                )
            break
    return im.tobytes()


def render(
    plate,
    output,
    plan,
    cues,
    ffmpeg="ffmpeg",
    *,
    free_layer=None,
    editorial=None,
    source_frame=None,
    project=None,
    material=None,
):
    pages = caption_pages(cues)
    shots = continuous_shots(plan.shots)
    from . import panels

    cap = cv2.VideoCapture(str(plate))
    try:
        fps = cap.get(5)
        count = int(cap.get(7))
        if (
            not cap.isOpened()
            or count < 1
            or not 1 <= fps <= 120
            or (not plan.shots and (cap.get(3), cap.get(4)) != (720, 1280))
        ):
            raise ValueError("Expected 720x1280 CFR video")
        cuts = (
            panels.scan(plate, shots, count / fps)
            if shots and editorial and editorial.source_panels
            else {}
        )
        with tempfile.TemporaryDirectory(dir=Path(output).parent) as root:
            tmp = Path(root) / "result.mp4"
            args = [
                ffmpeg,
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                "720x1280",
                "-r",
                str(fps),
                "-i",
                "pipe:0",
                "-i",
                str(plate),
                "-map",
                "0:v",
                "-map",
                "1:a:0?",
                "-c:a",
                "copy",
                "-c:v",
                "libx264",
                "-threads",
                "3",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "17",
                "-preset",
                "veryfast",
                "-movflags",
                "+faststart",
                str(tmp),
            ]
            with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
                for i in range(count):
                    ok, frame = cap.read()
                    if not ok:
                        raise ValueError("Incomplete clip")
                    if source_frame is not None:
                        frame = source_frame(i / fps, frame)
                    caption_y = 1090
                    projection = None
                    current = (
                        next(
                            (s.start for s in reversed(shots) if s.start <= i / fps),
                            None,
                        )
                        if cuts
                        else None
                    )
                    picture = project(frame, i / fps) if project else None
                    if picture is not None:
                        frame, caption_y, projection = picture
                    elif current in cuts and not editorial.uses_native(i / fps):
                        frame = panels.stack(frame, cuts[current])
                        caption_y = 640
                    elif plan.shots:
                        frame, caption_y, projection = projected_frame(
                            frame,
                            shots,
                            i / fps,
                            count / fps,
                            extend=plan.art is not None or free_layer is not None,
                        )
                    t = i / fps
                    native = editorial is not None and editorial.uses_native(t)
                    if editorial is not None and editorial.takes_over(t):
                        caption_y = 1100
                    layer = free_layer(t) if free_layer else None
                    if material and layer is not None:
                        layer = material(
                            layer,
                            frame,
                            editorial is not None and editorial.takes_over(t),
                        )
                    proc.stdin.write(
                        paint(
                            cv2.cvtColor(frame, cv2.COLOR_BGR2RGB),
                            i / fps,
                            plan,
                            [] if native else pages,
                            caption_y,
                            projection,
                            layer,
                        )
                    )
            if proc.returncode:
                raise RuntimeError("AutoMotion encode failed")
            tmp.replace(output)
    finally:
        cap.release()

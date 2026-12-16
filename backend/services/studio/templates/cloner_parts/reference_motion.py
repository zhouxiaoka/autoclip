"""Recover a recurring subtitle entrance from short local windows around OCR samples."""

from __future__ import annotations

import math
import subprocess
from statistics import median

from PIL import Image, ImageChops, ImageStat

from .caption_spec import MotionPoint

FPS = 25
WIDTH, HEIGHT = 480, 128


def _ink(image, colors):
    result = Image.new("L", image.size)
    for color in colors:
        channels = ImageChops.difference(
            image, Image.new("RGB", image.size, color)
        ).split()
        delta = ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2])
        result = ImageChops.lighter(result, delta.point(lambda x: 255 if x < 64 else 0))
    return result


def _measure(mask, box):
    """Robust bounds and baseline slope from column centroids in a single text row."""
    region = mask.crop(box)
    w, h = region.size
    projection = list(region.resize((w, 1), Image.Resampling.BOX).tobytes())
    columns = [x for x, v in enumerate(projection) if 14 < v < 226]
    if len(columns) < max(16, w * 0.2):
        return None
    left, right = columns[0], columns[-1] + 1
    if right - left < w * 0.48:
        return None
    pixels = region.load()
    points = []
    for x in columns[::3]:
        ys = [y for y in range(h) if pixels[x, y]]
        if ys:
            points.append((x, sum(ys) / len(ys)))
    cx = sum(x for x, _ in points) / len(points)
    cy = sum(y for _, y in points) / len(points)
    slope = sum((x - cx) * (y - cy) for x, y in points) / max(
        1, sum((x - cx) ** 2 for x, _ in points)
    )
    angle = math.degrees(math.atan(slope))
    # Compare aligned shapes to reject cuts, background motion, and different words.
    aligned = region.rotate(angle, Image.Resampling.BILINEAR, center=(cx, cy)).crop(
        (left, 0, right, h)
    )
    bounds = aligned.getbbox()
    if not bounds or abs(angle) > 14:
        return None
    shape = aligned.crop(bounds).resize((96, 24), Image.Resampling.BOX)
    return right - left, angle, shape


def _track(masks, box):
    anchor = _measure(masks[-1], box)
    if not anchor:
        return []
    samples = []
    for frame in reversed(masks):
        sample = _measure(frame, box)
        if not sample:
            break
        width, angle, shape = sample
        scale = width / anchor[0]
        residual = ImageStat.Stat(ImageChops.difference(anchor[2], shape)).mean[0] / 255
        if residual > 0.23 or not 0.65 <= scale <= 1.25 or abs(angle - anchor[1]) > 9:
            break
        samples.append((scale, angle - anchor[1]))
    # A full window can start mid-hold. Require an observed transition and a settling tail.
    if (
        not 4 <= len(samples) < len(masks)
        or abs(samples[1][0] - 1) > 0.04
        or abs(samples[1][1]) > 1.5
    ):
        return []
    samples.reverse()
    if (
        max(abs(s - 1) for s, _ in samples) < 0.045
        and max(abs(a) for _, a in samples) < 1.5
    ):
        return []
    return samples


def consensus(tracks):
    """Require independent entries with compatible timing and direction."""
    for seed in tracks:
        group = [
            t
            for t in tracks
            if abs(len(t) - len(seed)) <= 4
            and abs(t[0][0] - seed[0][0]) < 0.09
            and abs(t[0][1] - seed[0][1]) < 2.5
        ]
        if len(group) < 2:
            continue
        count = round(median(map(len, group)))
        result = []
        for i in range(count):
            points = [t[round(i * (len(t) - 1) / (count - 1))] for t in group]
            result.append(
                MotionPoint(
                    ms=i * 1000 // FPS,
                    scale=round(median(s for s, _ in points), 3),
                    rotation=round(median(a for _, a in points), 2),
                )
            )
        if any(abs(p.scale - 1) >= 0.04 or abs(p.rotation) >= 1.5 for p in result):
            return result
    return []


def analyze(video, frames, samples, bp):
    from .media_and_vision import _ffmpeg_bin, _ffprobe_bin

    if not frames or not video or not isinstance(samples, list):
        return []
    tracks = []
    seen = set()
    try:
        duration = min(
            15.0,
            float(
                subprocess.check_output(
                    [
                        _ffprobe_bin() or "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "csv=p=0",
                        str(video),
                    ],
                    timeout=8,
                )
            ),
        )
        with Image.open(frames[0]) as im:
            height = round(WIDTH * im.height / im.width / 2) * 2
        if height < HEIGHT or height > 1280:
            return []
        for sample in samples[:6]:
            if not isinstance(sample, dict):
                continue
            k = sample.get("frame")
            box = sample.get("box")
            if (
                type(k) is not int
                or not 1 <= k <= len(frames)
                or k in seen
                or not isinstance(box, list)
                or len(box) != 4
            ):
                continue
            if not all(type(v) in (int, float) and 0 <= v <= 1000 for v in box):
                continue
            l, t, r, b = box
            if r - l < 100 or not 8 <= b - t <= 160:
                continue
            seen.add(k)
            y = max(
                0, min(height - HEIGHT, round((t + b) * height / 2000) - HEIGHT // 2)
            )
            rect = (
                max(0, int(l * WIDTH / 1000) - 12),
                max(0, int(t * height / 1000) - y - 4),
                min(WIDTH, int(r * WIDTH / 1000) + 12),
                min(HEIGHT, int(b * height / 1000) - y + 4),
            )
            end = round(k * duration / 7, 2)
            start = max(0, end - 0.56)
            count = round((end - start) * FPS) + 1
            cmd = [
                _ffmpeg_bin(),
                "-v",
                "error",
                "-ss",
                str(start),
                "-i",
                str(video),
                "-an",
                "-vf",
                f"fps={FPS},scale={WIDTH}:{height},crop={WIDTH}:{HEIGHT}:0:{y}",
                "-frames:v",
                str(count),
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
            raw = subprocess.check_output(cmd, timeout=10, stderr=subprocess.DEVNULL)
            stride = WIDTH * HEIGHT * 3
            if len(raw) != stride * count:
                continue
            colors = [bp.text_color] + (
                [bp.accent_color] if bp.caption_paint == "highlight" else []
            )
            masks = [
                _ink(
                    Image.frombytes("RGB", (WIDTH, HEIGHT), raw[i : i + stride]), colors
                )
                for i in range(0, len(raw), stride)
            ]
            track = _track(masks, rect)
            if track:
                tracks.append(track)
    except (subprocess.SubprocessError, OSError, ValueError, OverflowError):
        return []
    return consensus(tracks)


def timing_sheet(video):
    """One bounded contact sheet in place of the last still, never an extra request."""
    from .media_and_vision import _ffmpeg_bin

    try:
        return subprocess.check_output(
            [_ffmpeg_bin(), "-v", "error", "-t", "6", "-i", str(video), "-an",
             "-vf", "fps=10,scale=240:240:force_original_aspect_ratio=decrease,"
             "pad=240:240:(ow-iw)/2:(oh-ih)/2,tile=10x6",
             "-frames:v", "1", "-c:v", "mjpeg", "-f", "image2pipe", "-"],
            timeout=8, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return b""

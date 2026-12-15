"""Opt-in foreground typography and rack focus in portrait preview space."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .graphics import font, label
from .spatial import camera
from .staging import smooth


def prepare(path, stage, helper):
    cap = cv2.VideoCapture(str(path))
    masks = {}
    try:
        for event in stage["events"]:
            if event["use"] == "detail":
                event["focus"] = True
                continue
            if "title" not in event or "fraction" in event:
                continue
            for frame in stage["frames"]:
                if "camera" not in frame or "upper" in frame["camera"]:
                    continue
                a = max(frame["start"], event["start"])
                b = min(frame["end"], event["end"], event["start"] + event["hold"])
                if b - a < 1.5:
                    continue
                first, last = int(np.ceil(a * 25)), int(np.ceil(b * 25))
                with TemporaryDirectory() as tmp:
                    paths = []
                    cap.set(1, first)
                    for j in range(first, last):
                        ok, f = cap.read()
                        if not ok:
                            raise ValueError("Missing matte source frame")
                        p = Path(tmp) / f"{j}.png"
                        camera(Image.fromarray(f[:, :, ::-1]), frame, j / 25).resize(
                            (360, 640)
                        ).save(p)
                        paths.append(p)
                    subprocess.run(
                        [str(helper), *map(str, paths)], check=True, timeout=90
                    )
                    seq = [cv2.imread(str(p) + ".mask.png", 0) for p in paths]
                    if any(m is None for m in seq):
                        raise ValueError("Incomplete matte sequence")
                    accept(frame, event, seq, first, masks)
    finally:
        cap.release()
    return masks


def accept(frame, event, seq, first, masks):
    """Allow a stray cut at a boundary, never bridge a missing mask."""
    best = []
    run = []
    for i, mask in enumerate(seq):
        rows = np.mean(mask > 160, axis=1)
        solid = np.flatnonzero(rows > 0.085)
        y = round(solid[0] * 1280 / len(rows)) if len(solid) else -1
        if not 10 <= y <= 245 or rows[: len(rows) // 3].max() > 0.86:
            run = []
            continue
        if run and abs(run[-1][1] - y) > 40:
            run = []
        run.append((i, y))
        if len(run) > len(best):
            best = run
    if len(best) < 38 or len(best) < 0.8 * len(seq):
        return
    start = first + best[0][0]
    last = start + len(best)
    event["portrait"] = True
    frame["depth"] = {
        "offsets": np.maximum(
            0,
            193
            - np.rint(
                np.convolve(
                    np.pad([y for _, y in best], 6, mode="edge"),
                    np.ones(13) / 13,
                    mode="valid",
                )
            ),
        )
        .astype(int)
        .tolist(),
        "first": start,
        "last": last,
    }
    masks.update({first + i: seq[i] for i, _ in best})


def portrait(im, mask, title, offset, phase, fade):
    from .photo import shade

    mask = cv2.resize(mask, im.size)
    mask = cv2.GaussianBlur(mask, (7, 7), 1.7)
    plate = Image.new("RGB", im.size)
    plate.paste(im, (0, offset))
    if offset:
        strip = cv2.resize(np.asarray(im)[:10], (12, 1), interpolation=cv2.INTER_AREA)
        plate.paste(Image.fromarray(cv2.resize(strip, (720, offset))))
    backdrop = plate.copy()
    shade(backdrop, True, 540, 0.97)
    hero = title["hero"]
    cjk = not hero.isascii()
    size = 155
    while size > 25 and font(cjk, size, "condensed").getlength(hero) > 654:
        size -= 2
    g = ImageDraw.Draw(backdrop)
    g.text(
        (350 + round(20 * phase), 225),
        hero,
        anchor="mb",
        font=font(cjk, size, "condensed"),
        fill="#FFF5E1",
    )
    foreground = Image.new("L", im.size)
    foreground.paste(Image.fromarray(mask), (0, offset))
    backdrop.paste(plate, mask=foreground)
    shade(backdrop, False, 520, 0.84)
    label(ImageDraw.Draw(backdrop), 360, 920, title["context"], 36, 620, "#FFF0D2")
    return Image.blend(plate, backdrop, fade)


def focus(im, event, t):
    j = round((t - event["start"]) * 25)
    pts = event["points"]
    if not 0 <= j < len(pts):
        return im
    cx, cy = np.mean(pts[max(0, j - 3) : j + 4], axis=0)
    width = 404 / 1280
    px = round((cx - np.clip(cx - width / 2, 0, 1 - width)) * 720 / width)
    py = round(cy * 1280)
    fade = smooth((min(t - event["start"], event["end"] - t) - 0.54) / 0.24)
    if not fade or not (100 < px < 620 and 240 < py < 930):
        return im
    y, x = np.mgrid[0:128:1, 0:72:1]
    r = np.hypot(x * 10 - px, y * 10 - py)
    weights = np.clip((r - 105) / 240, 0, 1)
    soft = cv2.GaussianBlur(cv2.resize(np.asarray(im), (180, 320)), (11, 11), 3)
    layer = Image.fromarray(cv2.resize(soft, im.size))
    mask = Image.fromarray(np.uint8(175 * weights)).resize(im.size)
    layer = Image.composite(layer, im, mask)
    g = ImageDraw.Draw(layer)
    for w, c in [(5, "#422816"), (2, "#FFF6DF")]:
        g.arc((px - 110, py - 110, px + 110, py + 110), 200, 340, c, w)
    label(
        g,
        px,
        py - 155,
        event["label"],
        33,
        2 * min(px, 720 - px) - 26,
        "#FFF6DF",
        outline=2,
    )
    return Image.blend(im, layer, fade)

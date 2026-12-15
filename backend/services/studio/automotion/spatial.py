"""Second-pass camera blocking and grounded part-to-whole illustration."""

import re
from typing import Annotated

import cv2
import numpy as np
from PIL import Image, ImageDraw
from pydantic import Field

from .choreography import Schema
from .staging import smooth

Unit = Annotated[float, Field(ge=0, le=1)]


class Shot(Schema):
    id: int = Field(ge=0)
    why: str = Field(min_length=1, max_length=400)


class Move(Shot):
    start: Unit
    end: Unit


class Pair(Shot):
    upper: Unit
    lower: Unit


class Share(Schema):
    scene: str
    value: str = Field(pattern=r"^(?:[1-9]?\d)(?:\.\d+)?%$")


class Blocking(Schema):
    moves: list[Move] = Field(default_factory=list, max_length=36)
    pairs: list[Pair] = Field(default_factory=list, max_length=36)
    shares: list[Share] = Field(default_factory=list, max_length=8)


def block(stage, draft, raw):
    if not raw:
        return
    plan = Blocking.model_validate(raw)
    frames = stage["frames"]
    for item in [*plan.moves, *plan.pairs]:
        if item.id >= len(frames):
            continue
        frame = frames[item.id]
        if (
            frame["baked"]
            or "camera" in frame
            or any(e.get("shot") == item.id for e in stage["events"])
        ):
            continue
        if isinstance(item, Pair):
            if (
                abs(item.upper - item.lower) < 0.34
                or frame["end"] - frame["start"] < 1.2
            ):
                continue
        elif abs(item.start - item.end) > 0.2 * (frame["end"] - frame["start"]):
            continue
        frame["camera"] = item.model_dump()
    speech = {s.id: s.evidence for s in draft.scenes}
    for e in stage["events"]:
        title = e.get("title")
        if not title:
            continue
        # Avoid long headline holds across cuts and the face area in tight shots.
        if any(
            f.get("camera")
            and "upper" not in f["camera"]
            and f["start"] < e["end"]
            and e["start"] < f["end"]
            for f in frames
        ):
            e["title"] = dict(title, placement="bottom")
        e["hold"] = min(4.0, 2.4 + len(title["context"]) / 32)
        for share in plan.shares:
            if (
                share.scene == e["scene"]
                and share.value == title["hero"]
                and share.value
                in re.findall(
                    r"(?<![.\d+-])\d+(?:\.\d+)?%", speech.get(share.scene, "")
                )
            ):
                e["fraction"] = float(share.value[:-1]) / 100


def lens(video, center, width, height):
    # Subpixel sampling prevents one-pixel steps amplified by portrait enlargement.
    scale = width / 720
    x = np.clip(720 * center - width / 2, 0, 720 - width)
    matrix = np.array([[scale, 0, x], [0, scale, (404 - height * scale) / 2]])
    return cv2.warpAffine(
        np.asarray(video),
        matrix,
        (720, height),
        flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE,
    )


def camera(video, frame, t):
    c = frame["camera"]
    u = smooth((t - frame["start"]) / (frame["end"] - frame["start"]))
    if "upper" in c:
        return Image.fromarray(
            np.vstack(
                [
                    lens(video, c["upper"], 375 - 25 * u, 637),
                    np.full((6, 720, 3), 13, np.uint8),
                    lens(video, c["lower"], 350 + 25 * u, 637),
                ]
            )
        )
    return Image.fromarray(
        lens(video, c["start"] + (c["end"] - c["start"]) * u, 227 - 12 * u, 1280)
    )


def alloy(fraction, u):
    """Orthographic annulus. Intersect the lid and two visible cylinder walls."""
    y, x = np.mgrid[-135:135, -135:135].astype(np.float32) / 123
    tilt = 0.56 + 0.24 * smooth(u)
    depth = 0.27 * np.sqrt(1 - tilt**2)
    yy = (y + depth / 2) / tilt
    r = np.hypot(x, yy)
    lid = (r <= 1) & (r >= 0.62)
    outer = np.sqrt(np.maximum(0, 1 - x * x))
    inner = -np.sqrt(np.maximum(0, 0.62**2 - x * x))
    front = (abs(x) <= 1) & (abs(y - outer * tilt) <= depth / 2)
    back = (abs(x) <= 0.62) & (abs(y - inner * tilt) <= depth / 2)
    a = np.arctan2(np.where(lid, yy, np.where(front, outer, inner)), x)
    phase = a + 0.45 - 0.9 * smooth(u)
    active = ((phase + np.pi / 2) % (2 * np.pi)) < fraction * 2 * np.pi
    gloss = np.cos(phase * 2 + 0.9) ** 12
    rim = np.exp(-np.minimum(abs(r - 1), abs(r - 0.62)) * 85)
    light = np.where(
        lid,
        0.83 + 0.18 * np.sin(phase * 2) + 0.15 * gloss,
        0.34 + 0.45 * gloss + 0.14 * np.cos(phase * 6),
    )
    tint = np.where(active[..., None], [245, 173, 95], [98, 118, 139])
    rgb = tint * light[..., None] + (gloss * 54 + np.where(lid, rim * 95, 0))[..., None]
    return Image.fromarray(
        np.dstack((rgb.clip(0, 255), 255 * (lid | front | back))).astype("uint8")
    )


def proportion(im, title, fraction, u):
    from .graphics import label
    from .photo import shade

    shade(im, True, 610, 0.94)
    ring = alloy(fraction, u)
    im.paste(ring, (392, 62), ring)
    g = ImageDraw.Draw(im)
    label(g, 207, 190, title["hero"], 151, 323, "#FFCF92", lettering="condensed")
    label(g, 360, 354, title["context"], 34, 620, "#FFFFFF")

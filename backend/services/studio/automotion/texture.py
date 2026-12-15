"""A gentle optical push and print texture sampled from clip time."""

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def paper():
    rng = np.random.default_rng(812)
    texture = rng.normal(0, 5.8, (1280, 720)).astype("float32")
    texture += cv2.resize(
        rng.normal(0, 3, (320, 180)).astype("float32"),
        (720, 1280),
        interpolation=cv2.INTER_CUBIC,
    )
    y, x = np.ogrid[:1280, :720]
    falloff = np.clip((y - 930) / 280, 0, 1)
    shade = 1 - 0.55 * (falloff**2 * (3 - 2 * falloff)) - 0.06 * ((x - 360) / 360) ** 2
    return texture, shade.astype("float32")


def finish(image, elapsed, length):
    u = elapsed / length
    ramp = min(1, elapsed / 0.24, (length - elapsed) / 0.24)
    zoom = 1.015 + 0.085 * u + 0.075 * (1 - ramp) ** 2
    matrix = cv2.getRotationMatrix2D((360, 565), 0, zoom)
    frame = cv2.warpAffine(
        np.asarray(image),
        matrix,
        (720, 1280),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if ramp < 1:
        frame = cv2.GaussianBlur(frame, (0, 0), 0.35 + 6 * (1 - ramp) ** 2)
        frame[:, :, 3] = (frame[:, :, 3] * (ramp * ramp * (3 - 2 * ramp))).astype(
            np.uint8
        )
    texture, shade = paper()
    noise = np.roll(texture, (int(elapsed * 12) * 127) % 1280, axis=0)
    rgb = frame[:, :, :3].astype("float32")
    rgb *= shade[:, :, None]
    rgb += noise[:, :, None]
    frame[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return Image.fromarray(frame)

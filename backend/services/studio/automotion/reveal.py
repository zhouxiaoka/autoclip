"""Spatial compositing of a model-directed reveal over the moving footage."""

from math import pi

from PIL import Image, ImageChops

from ._native import np


def _panels(image, field, wave, u, x, y):
    # Rotate each cell about its local axis. Compute the inverse projection so
    # its far edge moves inward and never samples a neighbouring panel.
    nx, ny = field["tiles"]
    vertical = abs(field["axis"][1]) > abs(field["axis"][0])
    a, b, cols, rows = (y, x, ny, nx) if vertical else (x, y, nx, ny)
    turn = np.clip((u - 0.62 * wave) / 0.38, 0.0, 1.0)
    angle = (turn * turn * (3 - 2 * turn)) * np.float32(pi / 2)
    sine = np.sin(angle)
    sign = -1 if field["axis"][int(vertical)] < 0 else 1
    dx = (a * cols % 1 - 0.5) * 2
    dz = 0.23 * sine * sign
    # A hinge tips toward the viewer on one side.
    local = dx / np.maximum(0.001, np.cos(angle) - dx * dz)
    other = (b * rows % 1 - 0.5) * 2 * (1 + np.clip(local, -1, 1) * dz)
    edge = np.maximum(abs(local), abs(other))
    opacity = np.clip((1 - edge) * 64, 0.0, 1.0) * (turn < 1)
    ax = (np.floor(a * cols) + 0.5 + 0.5 * local) / cols
    bx = (np.floor(b * rows) + 0.5 + 0.5 * other) / rows
    sx, sy = (bx, ax) if vertical else (ax, bx)
    w, h = image.size
    original = np.asarray(image)
    pixels = original[
        (sy * h).astype(int).clip(0, h - 1), (sx * w).astype(int).clip(0, w - 1)
    ].copy()
    reflection = np.exp(-((local * sign + 1.2 - 2.6 * turn) ** 2) * 33) * sine
    shine = reflection * 82 + np.clip((edge - 0.94) * 17, 0, 1) * sine * 125
    pixels[:, :, :3] = np.clip(
        pixels[:, :, :3] * (1 - 0.28 * sine[:, :, None]) + shine[:, :, None], 0, 255
    )
    pixels[:, :, 3] = np.minimum(pixels[:, :, 3], original[:, :, 3]) * opacity
    return Image.fromarray(pixels)


def reveal(image, field, progress):
    if not field or progress <= 1 - field["tail"]:
        return image
    u = min(1.0, (progress - 1 + field["tail"]) / field["tail"])
    if u >= 1 - 1e-6:
        image.putalpha(0)
        return image
    w, h = image.size
    nx, ny = field["tiles"]
    # Limit working buffers independently of export resolution.
    cols, rows = (432, 768) if nx * ny > 1 else (216, 384)
    x = (np.arange(cols, dtype="f")[None, :] + 0.5) / cols
    y = (np.arange(rows, dtype="f")[:, None] + 0.5) / rows
    ox, oy = field["origin"]
    dx, dy = field["axis"]
    if nx * ny > 1:
        rx = (np.floor(x * nx) + 0.5) / nx - ox
        ry = (np.floor(y * ny) + 0.5) / ny - oy
    else:
        rx = x - ox
        ry = y - oy
    wave = rx * dx + ry * dy + field["curve"] * np.hypot(rx, ry)
    wave -= wave.min()
    span = float(wave.max())
    wave = wave / span if span > 1e-5 else np.full_like(wave, 0.5)
    if nx * ny > 1:
        result = _panels(image.resize((cols, rows)), field, wave, u, x, y).resize(
            (w, h)
        )
        result.putalpha(
            ImageChops.darker(result.getchannel("A"), image.getchannel("A"))
        )
        return result
    edge = (wave + 0.07 - 1.14 * u * u * (3 - 2 * u)) / 0.07
    opacity = np.clip(edge + 0.5, 0.0, 1.0)
    alpha = Image.fromarray((255 * opacity).astype("uint8")).resize(
        (w, h), Image.Resampling.BILINEAR
    )
    image.putalpha(ImageChops.multiply(image.getchannel("A"), alpha))
    return image

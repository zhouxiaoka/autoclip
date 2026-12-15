"""Protect an existing right-hand infographic in a stacked camera shot."""

import cv2
import numpy as np


def boundary(frame):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    width = gray.shape[1]
    reach = max(2, round(width * 0.005))
    contrast = cv2.absdiff(gray[:, reach:], gray[:, :-reach])
    scores = (contrast > 40).mean(axis=0)
    left, right = int(width * 0.33), int(width * 0.65)
    if right <= left or width < 160:
        return None
    x = int(scores[left:right].argmax()) + left
    if scores[x] < 0.90:
        return None
    split = x + reach
    # Require a mostly uniform panel, not a doorway between two people.
    field = gray[:, split + reach :]
    bins = np.bincount(field.ravel(), minlength=256)
    if np.convolve(bins, np.ones(20), mode="valid").max() < field.size * 0.44:
        return None
    return split


def scan(path, shots, duration):
    cap = cv2.VideoCapture(str(path))
    cuts = {}
    try:
        for s, end in zip(
            shots, [x.start for x in shots[1:]] + [duration], strict=True
        ):
            if not s.secondary or s.path[0][1] >= s.secondary[0][1]:
                continue
            values = []
            for u in (0.2, 0.5, 0.8):
                cap.set(1, int((s.start + (end - s.start) * u) * cap.get(5)))
                ok, f = cap.read()
                if ok and (x := boundary(f)) is not None:
                    values.append(x)
            if len(values) >= 2 and max(values) - min(values) <= 5:
                cuts[s.start] = round(float(np.median(values)))
    finally:
        cap.release()
    return cuts


def stack(frame, split):
    left = frame[:, :split]
    right = frame[:, split:]
    out = np.full((1280, 720, 3), 17, np.uint8)
    height = 560
    h, w = left.shape[:2]
    ratio = max(720 / w, height / h)
    fg = cv2.resize(left, (round(w * ratio), round(h * ratio)))
    top = max(0, (fg.shape[0] - height) // 4)
    x = (fg.shape[1] - 720) // 2
    out[:height] = fg[top : top + height, x : x + 720]
    h, w = right.shape[:2]
    ratio = min(720 / w, height / h)
    fg = cv2.resize(
        right, (round(w * ratio), round(h * ratio)), interpolation=cv2.INTER_AREA
    )
    y = 720 + (height - fg.shape[0]) // 2
    x = (720 - fg.shape[1]) // 2
    out[720:] = cv2.resize(fg[:1, :1], (720, 560))
    out[y : y + fg.shape[0], x : x + fg.shape[1]] = fg
    return out

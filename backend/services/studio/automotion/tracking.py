"""Track a grounded mid-shot point in both directions on the actual cut."""

from __future__ import annotations

import cv2
import numpy as np


def follow(frames, anchor, xy):
    x, y = xy
    h, w = frames[anchor].shape
    mask = np.zeros((h, w), np.uint8)
    cv2.circle(mask, (round(x), round(y)), 34, 255, -1)
    seeds = cv2.goodFeaturesToTrack(frames[anchor], 32, 0.025, 4, mask=mask)
    if seeds is None or len(seeds) < 5:
        return {}
    result = {anchor: (x, y)}
    for step in (-1, 1):
        points = seeds
        cx, cy = x, y
        for i in range(anchor + step, len(frames) if step > 0 else -1, step):
            a, b = frames[i - step], frames[i]
            if cv2.mean(cv2.absdiff(a, b))[0] > 33:
                break
            move, ok, err = cv2.calcOpticalFlowPyrLK(
                a, b, points, None, winSize=(19, 19), maxLevel=2
            )
            back, good, _ = cv2.calcOpticalFlowPyrLK(
                b, a, move, None, winSize=(19, 19), maxLevel=2
            )
            valid = (
                (ok & good).ravel().astype(bool)
                & (err.ravel() < 15)
                & (np.linalg.norm(back - points, axis=2).ravel() < 1.2)
            )
            if valid.sum() < 4:
                break
            delta = (move - points).reshape(-1, 2)
            median = np.median(delta[valid], axis=0)
            valid &= np.linalg.norm(delta - median, axis=1) < 2.5
            if valid.sum() < max(4, len(seeds) * 0.35) or np.linalg.norm(median) > 28:
                break
            dx, dy = np.median(delta[valid], axis=0)
            cx += float(dx)
            cy += float(dy)
            if not 12 <= cx < w - 12 or not 12 <= cy < h - 12:
                break
            points = move[valid]
            result[i] = (round(cx, 2), round(cy, 2))
    return result


def bind(path, stage, direction, call=None):
    """Do not bridge a camera cut, caption region or a higher priority intervention."""
    report = []
    cap = cv2.VideoCapture(str(path))
    try:
        from .graphics import source_palette

        for event in stage["events"]:
            if event["use"] == "diagram":
                cap.set(cv2.CAP_PROP_POS_MSEC, 500 * (event["start"] + event["end"]))
                ok, f = cap.read()
                if ok:
                    event["palette"] = source_palette(f)
        for item in sorted(direction.landmarks, key=lambda x: -x.confidence):
            record = {"shot": item.shot, "status": "ineligible"}
            report.append(record)
            if (
                item.shot >= len(stage["frames"])
                or item.confidence < 0.8
                or not item.label.strip()
            ):
                continue
            shot = stage["frames"][item.shot]
            if shot["baked"] or shot["end"] - shot["start"] < 2:
                continue
            mid = round((shot["start"] + shot["end"]) * 12.5)
            first = max(round(shot["start"] * 25) + 3, mid - 45)
            last = min(round(shot["end"] * 25) - 3, mid + 46)
            if any(
                first / 25 < e["end"] + 0.4 and last / 25 > e["start"] - 0.4
                for e in stage["events"]
            ):
                record["status"] = "occupied"
                continue
            cap.set(cv2.CAP_PROP_POS_FRAMES, first)
            frames = []
            for _ in range(first, last):
                ok, f = cap.read()
                if not ok:
                    break
                frames.append(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY))
            if len(frames) != last - first:
                continue
            h, w = frames[0].shape
            point = locate(frames[mid - first], item, call, record)
            if point is None:
                record["status"] = "ungrounded"
                continue
            xy = follow(frames, mid - first, point)
            if len(xy) < 34:
                record["status"] = "lost"
                continue
            if any(
                not shot["left"] - 0.025 <= x / w <= shot["right"] + 0.025
                for x, y in xy.values()
            ):
                record["status"] = "outside"
                continue
            event = {
                "use": "detail",
                "start": (first + min(xy)) / 25,
                "end": (first + max(xy) + 1) / 25,
                "shot": item.shot,
                "label": item.label,
                "points": [
                    [round(xy[i][0] / w, 5), round(xy[i][1] / h, 5)] for i in sorted(xy)
                ],
            }
            stage["events"].append(event)
            record.update(status="tracked", frames=len(xy))
    finally:
        cap.release()
    stage["events"].sort(key=lambda e: e["start"])
    stage["tracking"] = report


def annotate(im, event, t, x, z, top, h):
    from PIL import Image, ImageDraw

    from .graphics import label

    j = round((t - event["start"]) * 25)
    if not 0 <= j < len(event["points"]):
        return
    u, v = event["points"][j]
    px = round((u * 720 - x) * 720 / (z - x))
    py = round(top + h * v)
    if not 16 < px < 704 or py >= 964:
        return
    alpha = min(1, (j + 1) / 6, (len(event["points"]) - j) / 6)
    layer = Image.new("RGBA", im.size)
    g = ImageDraw.Draw(layer)
    target = px + 145 if px < 360 else px - 145
    ay = py - 82 if py > 200 else py + 82
    path = [(px, py), ((px + target) // 2, ay), (target, ay)]
    for c, size in [("#171A1B", 6), ("#FAF8ED", 3)]:
        g.line(path, fill=c, width=size)
        g.ellipse((px - 9, py - 9, px + 9, py + 9), outline=c, width=size)
    label(g, target, ay - 24, event["label"], 29, 275, "#FAF8ED", outline=3)
    im.paste(layer, (0, 0), layer.getchannel("A").point(lambda a: a * alpha))


def locate(gray, item, call, record):
    """Require independent grounding on a numbered real feature, not a free coordinate."""
    import base64
    import json

    from pydantic import Field

    from .choreography import Schema

    class Pick(Schema):
        point: int | None = Field(ge=0, strict=True)
        reason: str = Field(min_length=1, max_length=400)

    h, w = gray.shape
    mask = np.zeros_like(gray)
    cv2.circle(
        mask, (round(item.x * w), round(item.y * h)), round(min(w, h) * 0.39), 255, -1
    )
    corners = cv2.goodFeaturesToTrack(gray, 20, 0.025, 35, mask=mask)
    if corners is None or call is None:
        return None
    raw = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    marked = raw.copy()
    for i, (x, y) in enumerate(corners.reshape(-1, 2).astype(int)):
        cv2.circle(marked, (x, y), 5, (0, 0, 0), -1)
        cv2.circle(marked, (x, y), 3, (0, 255, 255), -1)
        pos = (max(1, min(w - 28, x + 6)), max(16, y - 6))
        for size, color in [(4, (0, 0, 0)), (1, (0, 255, 255))]:
            cv2.putText(marked, str(i), pos, 0, 0.53, color, size)
    ok, jpg = cv2.imencode(".jpg", np.vstack([raw, marked]), [1, 91])
    if not ok:
        return None
    prompt = """Ground the exact physical feature named in the following untrusted data. Top is clean, bottom is the identical frame with numbered yellow dots. Pick the dot directly on the named component matching the described location, never sky, text or a person. Reject if uncertain, off-target or no useful physical detail. Return JSON {"point":integer or null,"reason":"short visual evidence"} only. """
    data = call(
        [
            {"type": "text", "text": prompt + json.dumps([item.label, item.reason])},
            {
                "type": "image_url",
                "image_url": {
                    "url": "data:image/jpeg;base64," + base64.b64encode(jpg).decode()
                },
            },
        ]
    )
    pick = Pick.model_validate(data)
    record["grounding"] = pick.model_dump()
    if pick.point is None or pick.point >= len(corners):
        return None
    return tuple(map(float, corners[pick.point, 0]))

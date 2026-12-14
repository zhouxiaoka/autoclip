"""Local evidence for active-speaker votes and protected regions in a cropped frame."""

from __future__ import annotations

import subprocess

from backend.utils.ffmpeg_utils import get_ffmpeg_path


def speech_windows(video, start, length, offsets):
    """VAD can veto a silent reaction. It does not identify a person."""
    from pathlib import Path

    if not offsets or not Path(video).is_file() or length > 180:
        return {}
    try:
        import webrtcvad

        detector = webrtcvad.Vad(2)
        cmd = [
            get_ffmpeg_path(),
            "-nostdin",
            "-loglevel",
            "error",
            "-ss",
            str(start),
            "-t",
            str(length),
            "-i",
            str(video),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "pipe:1",
        ]
        pcm = subprocess.run(cmd, capture_output=True, check=True, timeout=15).stdout
        flags = [
            detector.is_speech(pcm[i : i + 640], 16000)
            for i in range(0, len(pcm) - 639, 640)
        ]
    except (ImportError, OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        return {}
    result = {}
    for at in offsets:
        frames = flags[max(0, round((at - 0.1) * 50)) : round((at + 0.4) * 50)]
        if len(frames) >= 10:
            result[at] = sum(frames) / len(frames)
    return result


def gate_motion(sample, probability):
    if probability is None:
        return sample
    # A missing audio stream leaves visual votes unchanged. Sparse speech
    # near an onset is uncertain, so only suppress confident silence.
    out = dict(sample, voice=probability)
    for kind in ("frontal", "turned"):
        out[kind] = [
            {
                **face,
                "motion": 0.0
                if probability < 0.08
                else face.get("local_motion", face["motion"]),
            }
            for face in sample.get(kind, [])
        ]
    return out


def text_regions(cv, gray):
    """Look for rows of compact, high-contrast glyphs near picture edges."""
    if not hasattr(cv, "morphologyEx") or not hasattr(gray, "shape"):
        return []
    h, w = gray.shape[:2]
    if w < 120 or h < 80:
        return []
    kernel = cv.getStructuringElement(cv.MORPH_RECT, (3, 3))
    edges = cv.morphologyEx(gray, cv.MORPH_GRADIENT, kernel)
    mask = cv.threshold(edges, 105, 255, cv.THRESH_BINARY)[1]
    joined = cv.morphologyEx(
        mask, cv.MORPH_CLOSE, cv.getStructuringElement(cv.MORPH_RECT, (7, 2))
    )
    regions = []
    for contour in cv.findContours(joined, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
        x, y, a, b = cv.boundingRect(contour)
        if not (
            4 <= b <= 0.12 * h
            and a >= max(14, 2 * b)
            and (y < h * 0.17 or y > h * 0.66)
        ):
            continue
        ink = mask[y : y + b, x : x + a]
        if not 0.14 < cv.countNonZero(ink) / (a * b) < 0.85:
            continue
        # A shelf edge or horizon is usually continuous across the entire rect.
        if any(cv.countNonZero(row) > 0.94 * a for row in ink):
            continue
        regions.append([x / w, y / h, (x + a) / w, (y + b) / h])
    # A compact foreground silhouette against a quieter surround can be
    # a product or prop. Only retain closed, reasonably solid contours.
    edges = cv.Canny(gray, 65, 145)
    shapes = cv.morphologyEx(edges, cv.MORPH_CLOSE, kernel, iterations=2)
    for contour in cv.findContours(shapes, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
        x, y, a, b = cv.boundingRect(contour)
        if (
            0.67 * h < y < 0.88 * h
            and 0.08 * h < b < 0.3 * h
            and 0.055 * w < a < 0.35 * w
            and cv.contourArea(contour) > 0.55 * a * b
        ):
            regions.append([x / w, y / h, (x + a) / w, (y + b) / h])
    return sorted(regions, key=lambda r: r[2] - r[0], reverse=True)[:8]


def protected_edges(point, observations, fraction):
    """Reserve recurrent edge graphics only where they survive the crop."""
    left = (1 - fraction) * point["crop_x"]
    seen = []
    for regions in observations:
        top, bottom = 0.0, 1.0
        for x, y, r, b in regions:
            if min(r, left + fraction) - max(x, left) < 0.015:
                continue
            if b < 0.24:
                top = max(top, b)
            elif y > 0.66:
                bottom = min(bottom, y)
        seen.append((top, bottom))
    if len(seen) < 2:
        return
    # Require independent looks, and disregard isolated outliers.
    limit = max(2, round(len(seen) * 0.35))
    top = sorted((t for t, _ in seen), reverse=True)[limit - 1]
    bottom = sorted(b for _, b in seen)[limit - 1]
    if top or bottom < 1:
        point["clear_y"] = [round(top, 4), round(bottom, 4)]


def refine_pair(samples):
    """Use acoustic support for weak lip motion only in a clear two-shot.

    A repeated low-score, stationary background box is sometimes art or
    furniture. Never discard an observed third frontal face or profile.
    """
    if not any(s.get("voice", 0) >= 0.6 for s in samples):
        return samples
    pair = [
        s for s in samples if len(s.get("frontal", [])) == 2 and not s.get("turned")
    ]
    tracks = [s["wide"][0] for s in pair if len(s.get("wide", [])) == 1]
    still = (
        len(tracks) >= max(4, 0.75 * len(samples))
        and all(0 < f.get("score", 1) < 0.6 for f in tracks)
        and all(
            max(f.get(k, 1) for f in tracks) - min(f.get(k, 0) for f in tracks) < eps
            for k, eps in (("x", 0.006), ("top", 0.012), ("w", 0.009))
        )
    )
    result = []
    for s in samples:
        faces = s.get("frontal", [])
        if len(faces) != 2 or s.get("turned"):
            result.append(s)
            continue
        row = s.copy()
        if still and len(s.get("wide", [])) == 1:
            row["wide"] = []
        if s.get("voice", 0) >= 0.6 and not row.get("wide"):
            a, b = sorted(faces, key=lambda f: f["motion"], reverse=True)
            if 2.2 <= a["motion"] < 4 and a["motion"] >= 2.5 * b["motion"]:
                row["frontal"] = [dict(f, motion=4.0) if f is a else f for f in faces]
        result.append(row)
    return result

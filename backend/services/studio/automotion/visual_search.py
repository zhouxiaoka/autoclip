"""Supplement transcript search with bounded, speech-independent shot retrieval."""

from __future__ import annotations


def descriptor(frame):
    import cv2
    import numpy as np

    thumb = cv2.resize(frame, (128, 72), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(thumb, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist(
        [hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256]
    ).ravel()
    gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY)
    grad = cv2.Canny(gray, 60, 135)
    features = (
        cv2.resize(grad, (8, 6), interpolation=cv2.INTER_AREA).astype("float32").ravel()
    )
    return np.concatenate(
        (
            np.sqrt(hist / hist.sum()) * 0.8,
            features / max(1, float(np.linalg.norm(features))) * 0.6,
        )
    )


def diversify(src, draft, duration, spoken):
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        cap.release()
        return spoken

    def sample(t):
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * t)
        ok, f = cap.read()
        return descriptor(f) if ok else None

    result = [dict(f, origin="speech") for f in spoken]
    try:
        # Each beat receives an equal budget. No topic or source-specific rules.
        references = []
        for s in draft.scenes:
            seen = [sample(s.start + (s.end - s.start) * p) for p in (0.2, 0.5, 0.8)]
            references.append([r for r in seen if r is not None])
        pool = []
        for t in np.linspace(1.3, duration - 1.3, min(80, int(duration / 4))):
            if any(s.start - 2.4 < t < s.end + 2.4 for s in draft.scenes):
                continue
            if any(abs(t - 1.2 - x["start"]) < 5 for x in spoken):
                continue
            vector = sample(t)
            if vector is not None:
                pool.append((float(t), vector))
    finally:
        cap.release()
    picked = []
    for _ in range(2):
        for s, refs in zip(draft.scenes, references):
            if not refs or len(result) >= 20:
                continue
            ranks = []
            for j, (t, vec) in enumerate(pool):
                if any(abs(t - u) < 5 or vec @ other > 0.96 for u, other in picked):
                    continue
                similarity = max(float(vec @ ref) for ref in refs)
                if 0.2 < similarity < 0.975:
                    ranks.append((similarity, j))
            if not ranks:
                continue
            score, j = max(ranks)
            t, vec = pool[j]
            picked.append((t, vec))
            result.append(
                {
                    "start": round(t - 1.2, 3),
                    "origin": "visual",
                    "text": "",
                    "row": None,
                    "score": round(score, 3),
                    "scene": s.id,
                }
            )
    return result

"""Detect existing on-screen text without changing speaker selection."""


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

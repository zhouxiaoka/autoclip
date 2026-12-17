"""Local coordinates for bounded lofts and transported curve profiles."""

from math import pi

from ._native import np


def _normalized(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _loft(part):
    # Sample at equal polar angles so near-flat faces still have round corners.
    angle = np.arange(96) * 2 * pi / 96
    power = part.get("power", 6)
    x, z = np.cos(angle), np.sin(angle)
    r = (abs(x) ** power + abs(z) ** power) ** (-1 / power)
    rings = np.array(
        [
            np.stack(
                (ox + x * r * w * 0.5, np.full_like(x, y), oz + z * r * d * 0.5),
                axis=-1,
            )
            for y, w, d, ox, oz in part["sections"]
        ]
    )
    around = np.roll(rings, -1, axis=1) - np.roll(rings, 1, axis=1)
    slope = _normalized(np.diff(rings, axis=0))
    up = np.vstack((slope[:1], slope[:-1] + slope[1:], slope[-1:]))
    return rings, _normalized(np.cross(up, around)), np.array([[0, -1, 0], [0, 1, 0]])


def _sweep(part):
    # Round the corners without overshooting the control polygon. Transport
    # a normal along the tangent, including straight and vertical paths.
    path = np.array(part["path"], dtype=float)
    centers = [path[0]]
    for a, b, c in zip(path, path[1:], path[2:]):
        left = b + 0.28 * (a - b)
        right = b + 0.28 * (c - b)
        centers.extend(
            (1 - u) ** 2 * left + 2 * u * (1 - u) * b + u * u * right
            for u in np.linspace(0, 1, 7)
        )
    centers = np.array([*centers, path[-1]])
    tangents = _normalized(np.gradient(centers, axis=0))
    angle = np.arange(24)[:, None] * 2 * pi / 24
    normals = []
    side = np.zeros(3)
    for i, t in enumerate(tangents):
        if np.linalg.norm(t) < 0.5:
            t = tangents[i - 1]
        side = side - np.dot(side, t) * t
        if np.linalg.norm(side) < 1e-6:
            side = np.cross(t, np.eye(3)[np.argmin(abs(t))])
        side = _normalized(side)
        normals.append(np.cos(angle) * side + np.sin(angle) * np.cross(t, side))
    normals = np.array(normals)
    return (
        centers[:, None, :] + part["radius"] * normals,
        normals,
        np.stack((-tangents[0], tangents[-1])),
    )


def custom_mesh(part):
    rings, normals, caps = (_loft if part["shape"] == "loft" else _sweep)(part)
    vertices = np.concatenate([rings, normals], axis=-1)
    adjacent = np.roll(vertices, -1, axis=1)
    a, b = vertices[:-1], vertices[1:]
    c, d = adjacent[:-1], adjacent[1:]
    triangles = [np.stack([a, b, c, c, b, d], axis=2).reshape(-1, 6)]
    for ring, normal in zip(rings[[0, -1]], caps):
        edge = np.concatenate([ring, np.broadcast_to(normal, ring.shape)], axis=1)
        center = np.broadcast_to(edge.mean(axis=0), edge.shape)
        triangles.append(
            np.stack([center, edge, np.roll(edge, 1, axis=0)], axis=1).reshape(-1, 6)
        )
    return np.concatenate(triangles).astype("f4")

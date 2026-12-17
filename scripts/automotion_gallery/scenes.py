"""Original AutoMotion studies. Scene factories return validated director documents."""

from math import cos, pi, sin

from backend.services.studio.automotion.director_schema import Design

gold = "#D78F47"
pearl = "#E2E1D7"
ink = "#202731"
blue = "#458CF2"
ice = "#7BCDED"
lime = "#BEE752"
mint = "#4ACAB2"
pink = "#FA7464"
silver = "#91A4B5"
metal = "metal"
glass = "glass"
glow = "light"


def piece(shape, c, pos, size, finish="satin", **kw):
    return dict(shape=shape, color=c, pos=pos, size=size, finish=finish, **kw)


def tube(c, path, r, finish=metal, **kw):
    return piece("sweep", c, [0, 0, 0], [1, 1, 1], finish, path=path, radius=r, **kw)


def orb(c, pos, r, finish=metal, **kw):
    return piece("sphere", c, pos, [r] * 3, finish, **kw)


def slab(c, pos, size, finish=metal, **kw):
    return piece(
        "loft",
        c,
        pos,
        size,
        finish,
        power=9,
        sections=[
            [-0.5, 0.91, 0.91, 0, 0],
            [-0.38, 1, 1, 0, 0],
            [0.34, 1, 1, 0, 0],
            [0.5, 0.94, 0.94, 0, 0],
        ],
        **kw,
    )


def shot(parts, a, b, via=None, base="#101622"):
    s = {
        "objects": parts,
        "target": [0, 0, 0],
        "camera": [a, b],
        "why": "Inspect the change in the model",
        "out": 4,
    }
    if via:
        s["via"] = via
    return Design(opening={"in": 0, **s}, shots=[], base=base).scene(4)


def lens():
    parts = []
    for i, (kind, c, r, h, f) in enumerate(
        [
            ("pipe", ink, 1.88, 0.36, metal),
            ("pipe", gold, 1.89, 0.055, metal),
            ("sphere", ice, 1.64, 0.37, glass),
            ("pipe", silver, 1.8, 0.12, metal),
            ("ring", ink, 1.94, 0.2, "rubber"),
            ("sphere", blue, 1.65, 0.3, glass),
            ("pipe", gold, 1.73, 0.06, metal),
            ("pipe", ink, 1.72, 0.42, metal),
            ("ring", pearl, 1.67, 0.055, metal),
        ]
    ):
        y = i - 4
        parts.append(
            piece(
                kind,
                c,
                [0, y * 0.15, 0],
                [r, h, r],
                f,
                to=[0, y * 0.42, 0],
                delay=0.02 * i,
                stop=0.78 + 0.02 * i,
            )
        )
    parts.append(
        piece(
            "ring",
            silver,
            [0, 0.45, 0],
            [1.73, 0.016, 1.73],
            count=7,
            step=[0, 0.046, 0],
            to=[0, 1.14, 0],
        )
    )
    return shot(parts, [1, 3.6, 2.9], [5, 2.7, 4.3], [2.8, 3.4, 4.5], "#202327")


def silicon():
    parts = []
    for i, c in enumerate([ink, gold, blue, ice, pearl]):
        y = i - 2
        parts.append(
            slab(
                c,
                [0, y * 0.16, 0],
                [2.4, 0.125, 2.4],
                glass if i in (3, 4) else metal,
                to=[0, y * 0.64, 0],
            )
        )
    for i in range(5):
        parts.append(
            piece(
                "box",
                gold,
                [-0.9, 0.1, (i - 2) * 0.41],
                [0.345, 0.07, 0.345],
                metal,
                count=5,
                step=[0.445, 0, 0],
                turn=[0, 90, 0],
            )
        )
    parts.append(
        tube(
            ice,
            [
                [-1.4, 1.4, 0],
                [-0.5, 0.8, 0],
                [0, 0.2, 0],
                [0.2, -0.2, 0],
                [1.4, -1.2, 0],
            ],
            0.016,
            glow,
            count=5,
            step=[0, 0, 0.12],
        )
    )
    return shot(parts, [1.1, 1.2, 3.8], [-3.4, 3, 5.6], [2.75, 2, 5.2], "#142947")


def growth():
    parts = [slab(ink, [0, -1.15, 0], [3.8, 0.14, 1.36])]
    for i, h in enumerate([0.32, 0.48, 0.85, 0.75, 1.32, 1.86, 2.6]):
        x = (i - 3) * 0.49
        parts.append(
            slab(
                lime if i == 6 else mint,
                [x, -1, 0],
                [0.39, 0.1, 0.68],
                metal if i != 6 else "satin",
                grow=[0.39, h, 0.68],
                to=[x, h / 2 - 1.07, 0],
                delay=i * 0.08,
                stop=0.45 + i * 0.08,
            )
        )
        parts.append(
            slab(
                pearl,
                [x, -0.92, 0],
                [0.39, 0.035, 0.68],
                to=[x, h - 1.05, 0],
                delay=i * 0.08,
                stop=0.45 + i * 0.08,
            )
        )
    return shot(parts, [4, 4, 3], [-1.9, 1.7, 5.6], base="#063735")


def globe():
    parts = [orb("#194274", [0, 0, 0], 2.67)]
    for i in range(6):
        parts.append(
            piece(
                "ring",
                ice,
                [0, 0, 0],
                [2.715, 0.009, 2.715],
                metal,
                rot=[90, i * 30, 0],
            )
        )
    for y in [-0.88, -0.46, 0, 0.46, 0.88]:
        d = 2 * (1.35**2 - y * y) ** 0.5
        parts.append(piece("ring", ice, [0, y, 0], [d, 0.011, d], metal))
    for j, path in enumerate(
        [
            [[-1, 0.38, 0.82], [-0.6, 1.6, 1.7], [0.8, 0.5, 0.96]],
            [[0.8, 0.5, 0.96], [2, 0.3, 1.1], [0.99, -0.6, 0.68]],
        ]
    ):
        parts.extend(
            [
                tube(gold, path, 0.022, glow),
                orb(pearl, path[0], 0.14, glow, grow=[0.22] * 3),
            ]
        )
    return shot(parts, [-2.9, 0.85, 2.9], [3, 1, 5.4], [0, 1, 6], "#071E4B")


def cash():
    parts = []
    for i in range(3):
        x = (i - 1) * 1.14
        parts.extend(
            [
                piece(
                    "cylinder",
                    gold,
                    [x, -1, 0],
                    [1.02, 0.125, 1.02],
                    metal,
                    count=4 + 4 * i,
                    step=[0, 0.153, 0],
                    to=[x, -1 + 0.12 * i, 0],
                ),
                piece(
                    "ring",
                    pearl,
                    [x, -0.94, 0],
                    [0.89, 0.012, 0.89],
                    metal,
                    count=4 + 4 * i,
                    step=[0, 0.153, 0],
                    to=[x, -0.94 + 0.12 * i, 0],
                ),
            ]
        )
    for i in range(5):
        parts.append(
            piece(
                "cylinder",
                gold,
                [1.14, 2.6 + i * 0.3, 0],
                [1.02, 0.125, 1.02],
                metal,
                to=[1.14, 1.08 + i * 0.153, 0],
                rot=[0, 0, 80],
                turn=[0, 0, 360],
                delay=0.09 * i,
                stop=0.54 + 0.09 * i,
            )
        )
    return shot(parts, [-3.2, 3.6, 3.6], [1.6, 1.9, 5.8], base="#442912")


def clock():
    parts = [
        piece("cylinder", ink, [0, 0, -0.2], [3.2, 0.26, 3.2], metal, rot=[90, 0, 0]),
        piece("ring", gold, [0, 0, -0.05], [3.3, 0.12, 3.3], metal, rot=[90, 0, 0]),
    ]
    for i in range(6):
        a = i * pi / 6
        parts.append(
            piece(
                "box",
                pearl,
                [-1.19 * sin(a), 1.19 * cos(a), 0.05],
                [0.035, 0.17, 0.045],
                count=2,
                step=[2.38 * sin(a), -2.38 * cos(a), 0],
                rot=[0, 0, i * 30],
            )
        )
    parts.extend(
        [
            tube(
                pink,
                [[0, -0.22, 0.19], [0, 1.23, 0.19]],
                0.024,
                glow,
                turn=[0, 0, -275],
            ),
            tube(gold, [[0, -0.18, 0.11], [0, 0.84, 0.11]], 0.055, turn=[0, 0, -65]),
            orb(gold, [0, 0, 0.22], 0.2),
        ]
    )
    return shot(parts, [3, 1.5, 3], [0, 0, 5.2], base="#342324")


def network():
    parts = [
        orb("#B9A2F7", [0, 0, 0], 0.93),
        piece(
            "ring",
            pearl,
            [0, 0, 0],
            [1.3, 0.045, 1.3],
            metal,
            rot=[25, 0, 20],
            turn=[160, 0, 40],
        ),
    ]
    for i in range(7):
        a = 2 * pi * i / 7
        p = [1.55 * cos(a), 1.55 * sin(a), 0.65 * cos(a * 2)]
        parts.extend(
            [
                orb(
                    gold if i == 2 else "#A699E5",
                    p,
                    0.4,
                    grow=[0.52] * 3,
                    delay=i * 0.08,
                ),
                piece(
                    "sweep",
                    pearl,
                    [0, 0, 0],
                    [0.1] * 3,
                    metal,
                    path=[[0, 0, 0], p],
                    radius=0.018,
                    grow=[1] * 3,
                    delay=i * 0.08,
                ),
            ]
        )
    return shot(parts, [4, 2.1, 3.5], [-1, 0.3, 5.75], base="#2B1C45")


def typeform():
    parts = []
    for i, path in enumerate(
        [
            [[-1.55, 0.51, 0], [-1.13, 0.86, 0], [-1.13, -0.76, 0]],
            [[-1.46, -0.76, 0], [-0.82, -0.76, 0]],
            [[0.73, 0.39, 0], [1.57, -0.45, 0]],
            [[1.57, 0.39, 0], [0.73, -0.45, 0]],
        ]
    ):
        parts.append(
            tube(
                pearl if i < 2 else pink,
                path,
                0.105,
                metal if i < 2 else glow,
                rot=[0, 80, 0],
                turn=[0, 0, 0],
                delay=0.08 * i,
            )
        )
    parts.append(
        piece(
            "ring",
            pearl,
            [-0.12, 0, 0],
            [1.19, 0.28, 1.9],
            metal,
            rot=[0, 0, 90],
            turn=[90, 0, 0],
        )
    )
    return shot(parts, [-3, 0, 3.5], [0, 0, 5.55], base="#561B21")


def depth():
    parts = [orb("#FF9B50", [0, 0.75, -2.45], 1.88, glow)]
    for i in range(5):
        x = (-1) ** i * (1.25 - i * 0.1)
        parts.append(
            piece(
                "loft",
                ["#F0A67D", "#C16757", "#813742", "#442744", "#161838"][i],
                [x, -1.42 - i * 0.12, -1.75 + i * 0.75],
                [5, 3.45, 0.62],
                sections=[
                    [-0.5, 1, 1, 0, 0],
                    [-0.1, 1, 1, 0, 0],
                    [0.18, 0.89, 0.91, -0.07 * x, 0],
                    [0.28, 0.53, 0.68, 0.05 * x, 0],
                    [0.43, 0.21, 0.34, 0, 0],
                    [0.48, 0.02, 0.05, 0, 0],
                ],
            )
        )
    return shot(parts, [-2.5, 1, 4.75], [2.6, 0.35, 5.15], base="#AE4842")


def turbine():
    parts = [
        piece("pipe", silver, [0, 0, -0.55], [3.2, 0.7, 3.2], metal, rot=[90, 0, 0]),
        piece("ring", gold, [0, 0, -0.19], [3.16, 0.05, 3.16], metal, rot=[90, 0, 0]),
        orb(ink, [0, 0, 0.06], 0.8),
        orb(gold, [0, 0, 0.36], 0.3),
    ]
    for i in range(12):
        parts.append(
            piece(
                "loft",
                ice if i % 3 == 0 else silver,
                [0, 0, 0],
                [1, 1, 1],
                metal,
                rot=[0, 0, 30 * i],
                turn=[0, 0, 30 * i + 216],
                sections=[
                    [0.27, 0.15, 0.14, 0, 0],
                    [0.67, 0.31, 0.14, 0.18, 0.05],
                    [1.01, 0.43, 0.08, 0.12, 0],
                    [1.34, 0.24, 0.04, -0.17, -0.05],
                ],
            )
        )
    return shot(parts, [0, 0, 5.3], [3.1, 0.8, 3.9], base="#132A37")


def portal():
    parts = []
    for i in range(12):
        parts.append(
            piece(
                "ring",
                gold if i % 3 == 0 else "#6977BA",
                [0, 0, -i * 0.75],
                [4, 0.19, 4],
                glow if i % 3 == 0 else metal,
                rot=[90, 0, 0],
                to=[0, 0, 5.5 - i * 0.75],
            )
        )
    return shot(parts, [-0.6, 0, 4.3], [0.3, 0.15, 2.2], base="#181033")


def ribbon():
    parts = []
    for i in range(9):
        path = [
            [
                1.32 * cos(j * 0.47 + i * 0.065),
                -0.98 + j * 0.19 + 0.05 * i,
                1.32 * sin(j * 0.47 + i * 0.065),
            ]
            for j in range(11)
        ]
        parts.append(
            tube(
                [blue, ice, pearl, mint][i // 3],
                path,
                0.034,
                metal,
                rot=[0, 0, 0],
                turn=[20, 210, 30],
                delay=0.04 * i,
            )
        )
    return shot(parts, [1.7, 2.5, 3.6], [-2, 0.5, 5.1], base="#11244A")

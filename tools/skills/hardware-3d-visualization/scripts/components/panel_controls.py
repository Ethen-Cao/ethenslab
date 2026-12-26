"""Controls sharing the external panel datum. All states are illustrative."""

from math import cos, sin, radians
from kit import need, rect


def _button(b, ring, lod):
    # Through body, sealing washer and bezel share a physical axis.
    b.cyl("steel", (0, 6.3, 0), 16, 12.6, "y")
    b.cyl("resin", (0, 15.1, 0), 14.2, 5, "y")
    b.cyl("rubber", (0, -0.15, 0), 18.2, 0.3, "y")
    b.turn(
        "satin",
        (0, 0, 0),
        [(19, 0.3), (19, 1.34), (17.52, 2.19), (16.9, 2.38), (14.1, 2.38), (13.74, 2.12), (13.74, 0.3)],
    )
    b.turn(
        ring,
        (0, 0, 0),
        [(13.74, 0.3), (13.74, 2.42), (13.52, 2.53), (11.96, 2.53), (11.8, 2.39), (11.8, 0.3)],
    )
    b.turn("black", (0, 0, 0), [(11.8, 0.3), (11.8, 2.25), (11.34, 2.25), (11.34, 0.3)])
    b.turn(
        "silver",
        (0, 0, 0),
        [
            (11.34, 0.3),
            (11.34, 2.49),
            (11.05, 2.72),
            (10.59, 2.8),
            (10.12, 2.8),
            (9.94, 2.73),
            (0, 2.73),
            (0, 0.3),
        ],
    )
    if lod:
        # The printed glyph belongs to presentation only.
        b.ink = True
        angles = [radians(t) for t in range(120, 421, 5)]
        arc = [
            (r * cos(t), r * sin(t) - 0.3)
            for r, ts in ((3.05, angles), (2.4, reversed(angles)))
            for t in ts
        ]
        b.extrude("face", (0, -2.732, 0), [arc], 0.004)
        b.extrude("face", (0, -2.732, 0), [rect(0.68, 3.5, 0, 1.69, 0.28)], 0.004)
        b.ink = False


def _dip(b, states, lod):
    need(
        isinstance(states, list)
        and len(states) in (4, 8)
        and all(type(v) is int and v in (0, 1) for v in states),
        "invalid DIP positions",
    )
    width = 2.54 * len(states) + 1.44
    xs = [2.54 * (i - (len(states) - 1) / 2) for i in range(len(states))]
    b.extrude("dark", (0, 2.9, 0), [rect(width, 8, r=0.28)], 5.8)
    b.extrude(
        "blue",
        (0, -1.14, 0),
        [rect(width + 1.25, 9.35, r=0.52), *[rect(1.83, 4.86, x, 0.40, 0.16) for x in xs]],
        2.28,
    )
    for i, (x, position) in enumerate(zip(xs, states)):
        z = 0.40 + 1.14 * (2 * position - 1)
        b.box("dielectric", (x, -1.475, z), (1.55, 2.95, 2.05), 0.11, 0.07)
        if lod == 2:
            b.flat_ink = True
            b.text("ink", str(i + 1), (x, -2.284, -3.31), 1.3, "front")


def build(b, spec, lod):
    p = spec["parameters"]
    if p.get("style") == "button":
        need(
            p.keys() == {"style", "ring"} and p["ring"] in ("optic", "aqua", "orange", "dark"),
            "unknown button colour",
        )
        _button(b, p["ring"], lod)
    elif p.get("style") == "dip":
        need(p.keys() == {"style", "positions"}, "unknown DIP field")
        _dip(b, p["positions"], lod)
    elif p == {"style": "reset"}:
        b.cyl("black", (0, 5.4, 0), 5.2, 4.4, "y")
        b.cyl("resin", (0, 1.6, 0), 5.2, 3.2, "y", 2.15)
        b.turn(
            "blackSteel",
            (0, 0, 0),
            [(7, 0), (7, 0.94), (6.44, 1.25), (2.89, 1.25), (2.15, 0.85), (2.15, 0)],
        )
        b.cyl("orange", (0, 2.77, 0), 1.86, 0.86, "y")
    else:
        need(p == {"style": "audio"}, "unknown panel control")
        b.cyl("black", (0, 6.9, 0), 6.1, 13.8, "y", 3.56)
        b.turn(
            "turned",
            (0, 0, 0),
            [
                (8.4, 0),
                (8.4, 1.22),
                (8, 1.42),
                (6.3, 1.42),
                (6.3, 1.99),
                (5.91, 2.2),
                (4.2, 2.2),
                (3.56, 1.88),
                (3.56, 0),
            ],
        )
        b.cyl("dark", (0, 13.5, 0), 3.56, 0.6, "y")

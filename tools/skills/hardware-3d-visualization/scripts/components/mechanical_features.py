"""Panel breather, bonding studs, and open guard geometry. No ratings implied."""

from math import cos, sin, tau

from kit import circle, need, rect


def _arc(count, index, r1, r2, gap):
    # Non-crossing annular sectors produce physical through slots in both exports.
    mid = tau * index / count
    half = (tau / count - gap) * 0.5
    angles = [mid + half * (i / 6 - 1) for i in range(13)]
    return [(r * cos(a), r * sin(a)) for r, seq in ((r2, angles), (r1, reversed(angles))) for a in seq]


def _vent(b, n, lod):
    b.cyl("resin", (0, 4.5, 0), 12, 9, "y", 8.4)
    b.cyl("rubber", (0, -0.28, 0), 16.44, 0.56, "y", 8.4)
    b.extrude("black", (0, -1.87, 0), [circle(17, 6), circle(8.4)], 2.62)
    b.cyl("mask", (0, -3.31, 0), 13.28, 0.26, "y")
    # Clear flow path from the radial openings to the porous insert.
    for i in range(n):
        b.extrude("resin", (0, -4.52, 0), [_arc(n, i, 5.3, 7.94 if lod == 2 else 6.36, 4.6 / n)], 2.16)
    b.turn(
        "black",
        (0, 0, 0),
        [(16.3, 5.6), (16.62, 5.84), (16.62, 6.21), (16.14, 6.6), (13.15, 7), (0, 7), (0, 5.6)],
    )


def _stud(b, d, lod):
    # Groove rings show relief only. Polygonal hex bore clears the thread crests.
    end = 2 * d + 2
    washer = 1.0
    h = d * 0.79
    pitch = {4: 0.7, 5: 0.8}[d]
    b.cyl("nickel", (0, 3, 0), d, 6, "y")
    b.cyl("satin", (0, -washer / 2, 0), d + 6, washer, "y", d)
    b.extrude("steel", (0, -washer - h / 2, 0), [circle(2 * d, 6), circle(d + 0.14)], h)
    b.turn(
        "nickel",
        (0, 0, 0),
        [
            (d * 1.71, washer + h),
            (d * 1.58, washer + h + 0.32),
            (d + 0.16, washer + h + 0.32),
            (d + 0.16, washer + h),
        ],
    )
    profile = [(d, 0), (d, washer + h + 0.43)]
    if lod:
        t = washer + h + 0.43
        while t + pitch < end - 0.45:
            profile.extend(
                [
                    (d - 0.54, t + 0.32 * pitch),
                    (d - 0.54, t + 0.49 * pitch),
                    (d, t + 0.85 * pitch),
                    (d, t + pitch),
                ]
            )
            t += pitch
    profile.extend([(d, end - 0.39), (d - 0.76, end), (0, end), (0, 0)])
    b.turn("nickel", (0, 0, 0), profile)


def _guard(b, n, lod):
    b.cyl("black", (0, 4.5, 0), 39.8, 9, "y", 36.9, sides=80)
    grid = [rect(44, 44, r=3.4)]
    for inner, outer in ((4.3, 7.96), (9.18, 12.9), (14.1, 17.84)):
        for i in range(n):
            grid.append(_arc(n, i, inner, outer, 1.26 / inner))
    b.extrude("blackSteel", (0, -0.7, 0), grid, 1.4)
    # The cover in this proxy is a guard only, with no fictitious driven rotor.


def build(b, spec, lod):
    p = spec["parameters"]
    if p.get("style") == "blank":
        need(p == {"style": "blank", "diameter": 6.1}, "invalid blanking plug")
        # The rubber head seats at Y=0, with no metal coaxial insert behind it.
        d = p["diameter"]
        b.turn(
            "rubber",
            (0, 0, 0),
            [
                (0, -5),
                (d - 0.5, -5),
                (d, -4.68),
                (d, 0),
                (8.5, 0),
                (8.5, 0.61),
                (8.25, 0.93),
                (7.71, 1.15),
                (6.65, 1.15),
                (6.35, 0.99),
                (0, 0.99),
            ],
            sides=(24, 48, 64)[lod],
        )
    elif p.get("style") == "vent":
        need(
            p.keys() == {"style", "slots"} and type(p["slots"]) is int and 6 <= p["slots"] <= 12,
            "invalid vent slots",
        )
        _vent(b, p["slots"], lod)
    elif p.get("style") == "stud":
        need(
            p.keys() == {"style", "diameter"} and type(p["diameter"]) is int and p["diameter"] in (4, 5),
            "invalid bonding stud",
        )
        _stud(b, p["diameter"], lod)
    else:
        need(
            p.keys() == {"style", "spokes"}
            and p["style"] == "guard"
            and type(p["spokes"]) is int
            and 4 <= p["spokes"] <= 10,
            "invalid guard or spoke count",
        )
        _guard(b, p["spokes"], lod)

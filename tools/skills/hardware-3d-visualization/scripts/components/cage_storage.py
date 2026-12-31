"""SFP and card-slot proxies. Removable hardware has discrete presentation states."""

from kit import need, rect


def _fingers(b):
    # Spring tips return toward the metal wall and keep clear of the panel.
    section = [
        (-0.94, 0),
        (-0.62, 0.23),
        (0.18, 0.23),
        (1.65, 0.10),
        (2.1, 0),
        (1.27, 0),
        (0.18, 0.12),
        (-0.59, 0.12),
        (-0.74, 0),
    ]
    for side in (-1, 1):
        for i in range(8):
            x = (i - 3.5) * 1.65
            b.extrude("satin", (x, 0, 0), [[(-side * (4.95 + h), y) for y, h in section]], 1.12, "x")
        for i in range(5):
            z = (i - 2) * 1.72
            b.extrude("satin", (0, 0, z), [[(side * (7.25 + h), y) for y, h in section]], 1.10, "z")


def _duplex(b, front, seat, lod):
    # The rear metal body seats against the end stop and both stamped guides.
    nose = front + 0.90
    shoulder = nose + 5.55
    b.extrude("nickel", (0, (seat + shoulder) / 2, 0), [rect(13.58, 8.8, r=0.4)], seat - shoulder)
    cavities = []
    for x in (-3.1, 3.1):
        outline = [
            (-2.66, -2.86),
            (2.66, -2.86),
            (2.66, 2.57),
            (1.05, 2.57),
            (1.05, 3.39),
            (-1.05, 3.39),
            (-1.05, 2.57),
            (-2.66, 2.57),
        ]
        cavities.append([(u + x, z) for u, z in outline])
        if lod:
            b.cyl("dark", (x, shoulder - 0.31, 0), 4.75, 0.62, "y")
            b.turn(
                "silver",
                (x, shoulder - 0.62, 0),
                [(3.8, 0), (3.8, 0.88), (3.2, 1.23), (1.94, 1.23), (1.94, 0)],
            )
            b.cyl("dielectric", (x, shoulder - 1.70, 0), 1.94, 2.16, "y", bore=1.16, sides=48)
            b.cyl("glass", (x, shoulder - 0.91, 0), 1.16, 0.58, "y", sides=48)
    b.extrude(
        "black", (0, (nose + shoulder) / 2, 0), [rect(13.58, 8.8, r=0.4), *cavities], shoulder - nose
    )
    # U-shaped bail wraps around the front, held by the two side arms.
    b.box("blue", (0, front + 0.30, 3.78), (14.78, 0.60, 0.94), 0.17, 0.09)
    for sign in (-1, 1):
        b.box("blue", (sign * 7.09, front + 2.3, 2.02), (0.60, 3.4, 4.26), 0.095, 0.04)
        b.cyl("nickel", (sign * 7.46, front + 2.9, 1.04), 1.25, 0.14, "x")


def _sfp(b, state, front, back, lod):
    mouth = -1
    stop = back - 1.0
    opening = rect(14.06, 9.46, r=0.23)
    b.extrude("silver", (0, (mouth + back) / 2, 0), [rect(14.50, 9.90, r=0.44), opening], back - mouth)
    b.extrude("dark", (0, (back + stop) / 2, 0), [opening], back - stop)
    for sign in (-1, 1):
        b.box("steel", (sign * 5.7, (stop + mouth) / 2, -4.565), (1.60, stop - mouth, 0.33))
    _fingers(b)
    if state == "lc":
        _duplex(b, front, stop, lod)
    elif state == "cap":
        b.extrude(
            "rubber",
            (0, (front + 0.52 + mouth) / 2, 0),
            [rect(14.24, 9.65, r=0.5)],
            mouth - front - 0.52,
        )
        b.box("rubber", (0, front + 0.26, 0), (9.6, 0.52, 1.55), 0.23, 0.09)
        b.extrude("rubber", (0, mouth + 1.7, 0), [rect(13.65, 8.8, r=0.4)], 3.4)


def _card(b, front, back, lod):
    cavity = rect(11.42, 1.33, r=0.15)
    b.extrude("silver", (0, (front + back) / 2, 0), [rect(12.7, 1.85, r=0.32), cavity], back - front)
    b.extrude("black", (0, back - 0.6, 0), [cavity], 1.2)
    if lod == 2:
        for i in range(8):
            profile = [
                (4.34, -0.665),
                (4.72, -0.665),
                (9.0, -0.33),
                (9.74, -0.39),
                (9.74, -0.26),
                (9, -0.20),
            ]
            b.extrude("gold", ((i - 3.5) * 1.1, 0, 0), [[(-z, y) for y, z in profile]], 0.48, "x")


def _sim(b, front, back, lod):
    """Empty slot with opposed finger scallops in a thin metal surround."""
    bezel = rect(18.6, 5.1, r=0.48)
    cavity = rect(16.8, 1.68, r=0.14)
    n = (6, 12, 24)[lod]
    upper = (
        [(-8.65, 1.12)]
        + [(5.48 * (2 * i / n - 1), 2.26 - 1.14 * (2 * i / n - 1) ** 2) for i in range(n + 1)]
        + [(8.65, 1.12)]
    )
    mouth = upper + [(-x, -z) for x, z in upper]
    b.extrude("satin", (0, (front + 0.56) / 2, 0), [bezel, mouth], 0.56 - front)
    stop = back - 1.5
    b.extrude("black", (0, (0.56 + stop) / 2, 0), [bezel, cavity], stop - 0.56)
    b.extrude("resin", (0, back - 0.75, 0), [bezel], 1.5)
    if lod == 2:
        for side in (-1, 1):
            # Spring guides tucked into the chamber, separate from the scoop.
            b.box("nickel", (side * 8.19, 7.5, 0), (0.42, 12, 0.76), 0.09, 0.045)


def build(b, spec, lod):
    p = spec["parameters"]
    front, back = spec["depth"]
    need(
        set(p) == {"standard", "state"} and spec.get("ports", [[0, 0]]) == [[0, 0]],
        "invalid storage fields",
    )
    if p["standard"] == "sim":
        need(p["state"] == "empty", "unknown SIM state")
        _sim(b, -front, back, lod)
    elif p["standard"] == "sfp":
        need(p["state"] in ("empty", "cap", "lc"), "unknown SFP state")
        _sfp(b, p["state"], -front, back, lod)
    else:
        need(p == {"standard": "micro_sd", "state": "empty"}, "unsupported card slot")
        _card(b, -front, back, lod)

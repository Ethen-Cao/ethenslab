"""Pluggable block headers, polarised DC pair and three-blade inlet proxies."""

from contracts import number
from kit import circle, need, rect


def _terminal(b, p, lod):
    need(
        p.keys() == {"style", "pins", "pitch", "flange", "finish"}
        and type(p["pins"]) is int
        and 2 <= p["pins"] <= 24
        and type(p["flange"]) is bool
        and number(p["pitch"])
        and p["pitch"] in (3.5, 3.81, 5.08)
        and p["finish"] in ("terminalGreen", "black"),
        "invalid terminal block configuration",
    )
    n, pitch, finish = p["pins"], p["pitch"], p["finish"]
    width = n * pitch + 1.18
    b.extrude(finish, (0, 3.75, 0), [rect(width, 9.3, r=0.42)], 7.5)
    b.extrude(finish, (0, -0.7, 0), [rect(width + (8.8 if p["flange"] else 1.8), 12, r=0.65)], 1.4)
    # Square pin and separate recessed guide in each chamber.
    centres = [pitch * (i - (n - 1) / 2) for i in range(n)]
    half = (pitch - 0.55) / 2
    slots = [
        [
            (x + u, v)
            for u, v in [
                (-half, 3.84),
                (-half, -3.14),
                (-half + 0.64, -3.84),
                (half - 0.64, -3.84),
                (half, -3.14),
                (half, 3.84),
            ]
        ]
        for x in centres
    ]
    body = [rect(width, 10.15, r=0.38), *slots]
    if p["flange"]:
        # Captive inserts for the mating plug. There are no extra panel drills.
        for sign in (-1, 1):
            x = sign * (width / 2 + 2.03)
            b.extrude(finish, (x, -4.7, 0), [rect(4.05, 8.5, r=0.66), circle(3.24, 24)], 6.6)
            b.turn(
                "gold",
                (x, 0, 0),
                [(3.16, 1.4), (3.16, 7.8), (2.92, 7.97), (2.24, 7.97), (1.9, 7.78), (1.9, 1.4)],
            )
    b.extrude(finish, (0, -4.7, 0), body, 6.6)
    if lod:
        for x in centres:
            b.box("nickel", (x, -4.15, -0.52), (0.91, 5.5, 0.91), 0.19, 0.14)
            if lod == 2:
                b.box(finish, (x, -4.44, 3.47), (1.55, 6.08, 0.74), 0.14, 0.085)
                b.box(finish, (x, -7.64, 5.29), (pitch - 0.96, 0.72, 0.43), 0.12, 0.04)


def _locking(b, p, lod):
    """Recessed terminal banks. Captive inserts share the same panel aperture."""
    rows, columns, pitch = p.get("rows"), p.get("columns"), p.get("pitch")
    need(
        p.keys() == {"style", "rows", "columns", "pitch"}
        and type(rows) is int
        and type(columns) is int
        and (rows, columns, pitch) in ((1, 2, 3.81), (2, 5, 3.5)),
        "invalid locking terminal configuration",
    )
    w, h = (13.8, 7.2) if rows == 2 else (8.8, 3.5)
    shoulder = w - 4.55
    outside = [
        (-w, -h),
        (w, -h),
        (w, h - 0.64),
        (shoulder, h - 0.64),
        (shoulder, h),
        (-shoulder, h),
        (-shoulder, h - 0.64),
        (-w, h - 0.64),
    ]
    # Lead-in shoulders narrow the upper guide in each individual cavity.
    d = (pitch - 0.46) / 2
    entry = [
        (-d, -2.64),
        (d, -2.64),
        (d, 1.36),
        (0.8, 1.7),
        (0.8, 2.05),
        (1.12, 2.05),
        (1.12, 2.67),
        (-1.12, 2.67),
        (-1.12, 2.05),
        (-0.8, 2.05),
        (-0.8, 1.7),
        (-d, 1.36),
    ]
    holes = []
    for row in range(rows):
        z = (row - (rows - 1) / 2) * 6.72
        for sign in (-1, 1):
            x = sign * (w - 2.22)
            holes.append(circle(3.16, 32, x, z))
            # Inward-facing blind bore. Front chamfer catches the key light.
            b.turn(
                "gold",
                (x, 0, z),
                [(3.08, -7.35), (3.08, 0.35), (2.83, 0.51), (2.17, 0.51), (1.88, 0.29), (1.88, -7.35)],
            )
        for i in range(columns):
            x = pitch * (i - (columns - 1) / 2)
            holes.append([(x + u, z + v) for u, v in entry])
            b.box(
                "nickel", (x, 4.25, z - 0.32), (0.78, 6.2, 0.78), 0.16 if lod else 0, 0.1 if lod else 0
            )
    b.extrude("terminalGreen", (0, 3.35, 0), [outside, *holes], 8)
    b.extrude("terminalGreen", (0, 9.175, 0), [outside], 3.65)


def _xt(b, p, lod):
    need(
        p.keys() == {"style", "pitch"} and number(p["pitch"]) and p["pitch"] in (5.04, 7.2),
        "unsupported polarised pair",
    )
    scale = p["pitch"] / 7.2

    def sleeve(shrink):
        return [
            (scale * x, scale * z)
            for x, z in [
                (-8 + shrink, -4.2 + shrink),
                (8 - shrink, -4.2 + shrink),
                (8 - shrink, 2.42 - shrink),
                (6.22 - shrink, 4.2 - shrink),
                (-8 + shrink, 4.2 - shrink),
            ]
        ]

    b.extrude("safetyYellow", (0, 4.1 * scale, 0), [sleeve(0)], 8.2 * scale)
    b.extrude(
        "safetyYellow",
        (0, -0.7 * scale, 0),
        [rect(18.3 * scale, 10.2 * scale, r=0.75 * scale)],
        1.4 * scale,
    )
    bores = [circle(5.64 * scale, 32, sign * 3.6 * scale, 0) for sign in (-1, 1)]
    b.extrude("safetyYellow", (0, -4.95 * scale, 0), [sleeve(0), *bores], 7.1 * scale)
    if lod:
        for sign in (-1, 1):
            b.turn(
                "gold",
                (sign * 3.6 * scale, 0, 0),
                [
                    (a * scale, d * scale)
                    for a, d in [
                        (5.38, 1.4),
                        (5.38, 7.66),
                        (4.98, 7.96),
                        (4.69, 7.96),
                        (4.26, 7.67),
                        (4.26, 1.4),
                    ]
                ],
            )


def _c14(b, lod):
    # Recessed mouth with two clipped upper shoulders. The upper blade leads.
    inside = [(-11.9, -7.95), (11.9, -7.95), (11.9, 3.92), (7.87, 7.95), (-7.87, 7.95), (-11.9, 3.92)]
    b.extrude("black", (0, -1.25, 0), [rect(32.2, 24.2, r=1.43), inside], 2.5)
    b.extrude("resin", (0, 6, 0), [rect(27.8, 19.8, r=1.05), inside], 12)
    b.extrude("black", (0, 15, 0), [rect(27.8, 19.8, r=1.05)], 6)
    if lod:
        for x, z, d in [(-7, -3.3, 11), (7, -3.3, 11), (0, 3.1, 12.4)]:
            b.box("nickel", (x, 12 - d / 2, z), (2, d, 4), 0.44, 0.19)


def build(b, spec, lod):
    p = spec["parameters"]
    if p.get("style") == "terminal":
        _terminal(b, p, lod)
    elif p.get("style") == "locking":
        _locking(b, p, lod)
    elif p.get("style") == "xt":
        _xt(b, p, lod)
    else:
        need(p == {"style": "c14"}, "unknown power connector")
        _c14(b, lod)

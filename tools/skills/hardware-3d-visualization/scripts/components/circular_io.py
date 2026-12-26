"""Panel-mount RF, round power and keyed circular connectors. All are proxies."""

from math import asin, atan2, cos, sin, tau

from contracts import number
from kit import circle, need

# A family controls the pattern, shell and locking method together.
# Values represent body diameter, bore, hex outside diameter, nominal relief pitch.
SHELLS = {
    "sma": (6.25, 4.39, 9.60, 0.71),
    "bnc": (10.1, 8.23, 14.7, 0.0),
    "power": (13, 10.34, 17.8, 0.85),
    "m12": (12, 9.33, 17.8, 1),
    "m8": (8, 6.15, 12.4, 0.8),
    "dc": (8, 5.5, 12.4, 0.0),
}
PATTERNS = {
    "sma": {"none": (1,)},
    "bnc": {"none": (1,)},
    "power": {"key": (2, 3, 4, 5, 6)},
    "m8": {"A": (3, 4)},
    "m12": {"A": (3, 4, 5), "D": (4,), "X": (8,), "L": (4, 5)},
    "dc": {"none": (1,)},
}


def _nut(b, metal, diameter, hex_size):
    # Give the polygonal hole clearance at its *inradius*. Circular washer to
    # barrel and washer to nut have a true shared surface without overlap.
    washer = hex_size * 0.88
    b.turn(
        "blackSteel",
        (0, 0, 0),
        [(washer, 0), (washer, 0.39), (washer - 0.18, 0.5), (diameter, 0.5), (diameter, 0)],
    )
    hole = (diameter + 0.08) / cos(tau / 96)
    b.extrude(metal, (0, -1.22, 0), [circle(hex_size, 6), circle(hole)], 1.44)
    face = hex_size * 0.86
    b.turn(metal, (0, 0, 0), [(face, 1.94), (face - 0.52, 2.21), (diameter, 2.21), (diameter, 1.94)])


def _threaded(b, metal, outer, bore, pitch, reach, lod):
    # Continuous revolved schematic, with a relief and lead-in at the rim.
    # These grooves do not define a helical mating or machining surface.
    wall = [(outer, 0), (outer, 2.35)]
    if pitch and lod:
        root = outer - 0.65 * pitch
        teeth = int((reach - 2.74) / pitch)
        for i in range(teeth):
            t = reach - 0.30 - (teeth - i) * pitch
            wall.extend(
                [
                    (root, t),
                    (root, t + 0.16 * pitch),
                    (outer, t + 0.5 * pitch),
                    (outer, t + 0.65 * pitch),
                ]
            )
    wall.extend(
        [
            (outer, reach - 0.20),
            (outer - 0.36, reach),
            (bore + 0.32, reach),
            (bore, reach - 0.19),
            (bore, 0),
        ]
    )
    b.turn(metal, (0, 0, 0), wall)


def _bayonet(b, outer, bore, reach):
    """Two pins with flat seating lands in a through-drilled BNC collar."""
    mid = reach - 3.7
    a, e = mid - 1.2, mid + 1.2
    b.cyl("turned", (0, -a / 2, 0), outer, a, "y", bore, 48)
    # Trim the top/bottom chord to a flat seat for each radial lug.
    r = outer / 2
    seat = r - 0.23
    section = [(x, z) for x, z in circle(outer, 64) if abs(z) < seat]
    chord = (r * r - seat * seat) ** 0.5
    section += [(side * chord, sign * seat) for sign in (-1, 1) for side in (-1, 1)]
    section.sort(key=lambda v: atan2(v[1], v[0]))
    # The collar and hex use polygonal holes, not turned ones.
    hole = (bore + 0.01) / cos(tau / 96)
    b.extrude("turned", (0, -mid, 0), [section, circle(hole)], e - a)
    b.turn(
        "turned",
        (0, 0, 0),
        [
            (outer, e),
            (outer, reach - 0.23),
            (outer - 0.36, reach),
            (bore + 0.31, reach),
            (bore, reach - 0.19),
            (bore, e),
        ],
    )
    for sign in (-1, 1):
        b.cyl("satin", (0, -mid, sign * (seat + 0.64)), 1.84, 1.28)


def _contact(b, point, d, length, gender):
    if gender == "pin":
        profile = [(d, 0), (d, length - 0.20 * d), (d * 0.66, length), (0, length), (0, 0)]
    else:
        profile = [
            (d, 0),
            (d, length - 0.08 * d),
            (0.93 * d, length),
            (0.71 * d, length),
            (0.62 * d, length - 0.11 * d),
            (0.62 * d, 0),
        ]
    b.turn("gold", point, profile, sides=32)


def _socket_carrier(b, bore, base, length, points, diameter, divided):
    """Recess female sleeves into an insulating boss with genuine through bores."""
    hole = (diameter + 0.045) / cos(tau / 96)
    y = -(base + length / 2)
    if not divided:
        loops = [circle(bore * 0.75), *[circle(hole, 48, x, z) for x, z in points]]
        b.extrude("resin", (0, y, 0), loops, length)
        return
    # The X insert has four sectors separated by a conductive cross. Keep
    # the outer boss within the separator radius and each hole on its side.
    radius = bore * 0.412
    gap = bore * 0.018
    start = asin(gap / radius)
    arc = [start + (tau / 4 - 2 * start) * j / 16 for j in range(17)]
    for sx in (-1, 1):
        for sz in (-1, 1):
            sector = [(sx * gap, sz * gap), *[(sx * radius * cos(a), sz * radius * sin(a)) for a in arc]]
            holes = [circle(hole, 48, x, z) for x, z in points if x * sx > 0 and z * sz > 0]
            b.extrude("resin", (0, y, 0), [sector, *holes], length)


def _round_insert(b, p, bore, reach):
    code, pins = p["coding"], p["pins"]
    base = reach * 0.34
    # Dielectric and polarisation key share a complete face inside the bore.
    b.turn("black", (0, 0, 0), [(bore, 0), (bore, base - 0.11), (bore - 0.15, base), (0, base), (0, 0)])
    shift = {"key": 0, "D": 0.5, "A": 0, "L": 0.25, "X": 0}[code]
    center = pins == 5
    count = pins - int(center)
    radius = bore * (0.285 if code != "X" else 0.30)
    points = [
        (radius * sin(tau * (j + 0.5 + shift) / count), radius * cos(tau * (j + 0.5 + shift) / count))
        for j in range(count)
    ]
    if center:
        points.append((0, 0))
    if code == "X":
        # Cross-shaped divider separates the four differential quadrants.
        wall = bore * 0.42
        cross = [
            (a * wall, c * wall)
            for a, c in (
                (-1, -0.04),
                (-0.04, -0.04),
                (-0.04, -1),
                (0.04, -1),
                (0.04, -0.04),
                (1, -0.04),
                (1, 0.04),
                (0.04, 0.04),
                (0.04, 1),
                (-0.04, 1),
                (-0.04, 0.04),
                (-1, 0.04),
            )
        ]
        b.extrude("satin", (0, -(base + reach - 0.97) / 2, 0), [cross], reach - 0.97 - base)
    else:
        # Angular feature placement is indicative. Do not infer a rated key.
        direction = 1 if code in ("key", "A") else -1
        h = bore * 0.078
        depth = reach - base - 0.72
        b.box(
            "resin",
            (0, -base - depth / 2, direction * bore * 0.435),
            (bore * 0.136, depth, h),
            0.09,
            0.04,
        )
    d = bore * (0.088 if code == "X" else 0.113)
    if p["gender"] == "socket":
        _socket_carrier(b, bore, base, reach - base - 0.46, points, d, code == "X")
    for x, z in points:
        _contact(b, (x, -base, z), d, reach - base - 0.68, p["gender"])


def build(b, spec, lod):
    p = spec["parameters"]
    need(
        type(lod) is int
        and lod in (0, 1, 2)
        and set(p) == {"style", "coding", "diameter", "pins", "gender"},
        "circular parameters",
    )
    style, code, pins = p["style"], p["coding"], p["pins"]
    need(
        isinstance(style, str)
        and style in SHELLS
        and isinstance(code, str)
        and type(pins) is int
        and pins in PATTERNS[style].get(code, ()),
        "unsupported circular pattern",
    )
    need(p["gender"] in ("pin", "socket") and (style != "dc" or p["gender"] == "pin"), "circular gender")
    diameter, bore, hex_size, pitch = SHELLS[style]
    need(number(p["diameter"]) and p["diameter"] == diameter, "circular body diameter")
    reach, inside = spec["depth"]
    need(
        inside >= 3
        and (8 if style == "bnc" else 5) <= reach <= 30
        and len(spec["cutout"]) == 1
        and diameter < spec["cutout"][0] < hex_size * 0.86,
        "circular mounting clearance",
    )
    need(spec.get("ports", [[0, 0]]) == [[0, 0]], "circular connector has one axis")
    metal = "gold" if style == "sma" else "turned"
    _nut(b, metal, diameter, hex_size)
    b.cyl("nickel", (0, inside / 2, 0), diameter, inside, "y", bore, 48)
    b.cyl("resin", (0, inside / 2, 0), bore, inside, "y", sides=48)
    b.port = 1
    if style == "bnc":
        _bayonet(b, diameter, bore, reach)
    else:
        _threaded(b, "black" if style == "dc" else metal, diameter, bore, pitch, reach, lod)
    if style in ("bnc", "sma"):
        outer = bore * 0.34
        seat = reach * (0.65 if style == "bnc" else 0.76)
        b.turn(
            "dielectric",
            (0, 0, 0),
            [(bore, 0), (bore, seat - 0.17), (bore - 0.26, seat), (outer, seat), (outer, 0)],
        )
        _contact(b, (0, 0, 0), outer, reach - 0.38, p["gender"])
    elif style == "dc":
        b.cyl("dark", (0, -0.35, 0), bore, 0.7, "y", sides=48)
        b.turn(
            "satin",
            (0, -0.7, 0),
            [(2.1, 0), (2.1, reach - 1.33), (1.84, reach - 1.2), (0, reach - 1.2), (0, 0)],
        )
    else:
        _round_insert(b, p, bore, reach)
    b.port = None

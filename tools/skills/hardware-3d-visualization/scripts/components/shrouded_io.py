"""Keyed high-speed panel headers. Dimensions are illustrative, in millimetres."""

from contracts import vec
from kit import need, rect

# Local +Z is up. Move both coding ribs when a code changes.
CODES = {
    "A": ("codeBlack", 0.86, -1.12),
    "B": ("codeWhite", -0.86, 1.12),
    "C": ("codeBlue", 1.47, 0.15),
    "D": ("codeViolet", -1.47, -0.15),
    "Z": ("waterBlue", 1.46, -1.46),
}
# Cell spans, pitches, sleeve diameter and dielectric configuration are local
# design presets. Changing the plastic colour alone never selects a series.
CELLS = {
    "mini": (6.2, 6.2, 7, 7),
    "fakra": (10.8, 10.8, 12.4, 12.4),
    "hsd": (10.8, 10.8, 12.4, 12.4),
    "pair": (8.8, 6.2, 10, 7.5),
}


def _latch(b, colour, width, height, front, openings):
    # The moulding has an open roof window with a short retaining bridge.
    floor = height / 2 - 1.07
    outer = rect(width, height, r=0.82)
    top = next(i for i, (x, z) in enumerate(outer) if z > height / 2 - 1e-5 and x < 0)
    outer[top:top] = [(1.65, height / 2), (1.65, floor), (-1.65, floor), (-1.65, height / 2)]
    b.extrude(colour, (0, -front / 2, 0), [outer, *openings], front)
    for y in (-0.46, 0.46 - front):
        b.box(colour, (0, y, height / 2 - 0.22), (3.30, 0.92, 0.44), 0.09, 0.05)
    # A catch ramp in the X-oriented extrusion's local (-Z, Y) plane.
    ramp = [(-front + 1.05, 0), (-1.12, 0), (-1.12, 0.72), (-1.61, 0.72), (-front + 1.05, 0.16)]
    b.extrude(colour, (0, 0, floor), [[(-z, y) for y, z in ramp]], 2.6, "x")


def _pins(b, center, offsets, diameter, reach, lod):
    x, y, z = center
    for dx, dz in offsets:
        tip = diameter * 0.46
        profile = [(diameter, 0), (diameter, reach - tip), (tip, reach), (0, reach), (0, 0)]
        b.turn("gold", (x + dx, y, z + dz), profile, sides=(16, 24, 36)[lod])


def _insert(b, series, x, z, reach, lod):
    at = (x, 0, z)
    if series == "pair":
        # A capsule shield enclosing one pair, not two coaxial ports.
        b.extrude("satin", (x, -reach / 2, z), [rect(6.56, 4.04, r=1.94), rect(6, 3.48, r=1.66)], reach)
        b.extrude("black", (x, -0.38, z), [rect(6, 3.48, r=1.66)], 0.76)
        _pins(b, (x, -0.76, z), [(-1.18, 0), (1.18, 0)], 0.56, reach - 1, lod)
        return
    outer = 4.40 if series == "mini" else 7.78
    inner = outer - 0.68
    segments = (24, 36, 48)[lod]
    b.turn(
        "satin",
        at,
        [
            (outer, 0),
            (outer, reach - 0.12),
            (outer - 0.22, reach),
            (inner + 0.20, reach),
            (inner, reach - 0.1),
            (inner, 0),
        ],
        sides=segments,
    )
    if series == "hsd":
        b.cyl("black", (x, -0.49, z), inner, 0.98, "y", sides=segments)
        _pins(
            b,
            (x, -0.98, z),
            [(u * 1.33, v * 1.33) for u in (-1, 1) for v in (-1, 1)],
            0.61,
            reach - 1.22,
            lod,
        )
        return
    pin = 0.55 if series == "mini" else 0.91
    seat = inner * 0.52
    b.turn(
        "steel",
        at,
        [(inner, 0), (inner, 0.47), (inner - 0.28, 0.33), (seat, 0.33), (seat, 0)],
        sides=segments,
    )
    b.turn(
        "dielectric",
        at,
        [(seat, 0), (seat, 0.51), (seat - 0.24, 0.61), (pin, 0.61), (pin, 0)],
        sides=segments,
    )
    _pins(b, at, [(0, 0)], pin, reach - 0.18, lod)


def build(b, spec, lod):
    p = spec["parameters"]
    need(
        type(lod) is int and lod in (0, 1, 2) and set(p) == {"series", "grid", "coding"},
        "shroud parameters",
    )
    series, code, grid = p["series"], p["coding"], p["grid"]
    need(
        isinstance(series, str) and series in CELLS and isinstance(code, str) and code in CODES,
        "unknown series or coding",
    )
    need(
        vec(grid, 2) and all(type(i) is int for i in grid) and grid in ([1, 1], [1, 2], [1, 4], [2, 2]),
        "invalid shroud grid",
    )
    rows, cols = grid
    cell_w, cell_h, dx, dz = CELLS[series]
    centers = [
        [(i - (cols - 1) / 2) * dx, ((rows - 1) / 2 - j) * dz] for j in range(rows) for i in range(cols)
    ]
    ports = spec.get("ports", [[0, 0]])
    need(
        isinstance(ports, list) and all(vec(pos, 2) for pos in ports) and centers == ports,
        "shroud ports must follow the cavity grid",
    )
    width = cell_w + (cols - 1) * dx + 2.8
    height = cell_h + (rows - 1) * dz + 2.8
    front, inside = spec["depth"]
    need(
        front >= 4.5
        and inside >= 3
        and len(spec["cutout"]) == 2
        and spec["cutout"][0] > width
        and spec["cutout"][1] > height,
        "shroud mounting clearance",
    )
    colour, left, right = CODES[code]
    b.extrude("resin", (0, inside / 2, 0), [rect(width, height, r=0.82)], inside)
    _latch(b, colour, width, height, front, [rect(cell_w, cell_h, x, z, 0.64) for x, z in centers])
    for index, (x, z) in enumerate(centers, 1):
        b.port = index
        if lod:
            for sign, level, key_width in ((-1, left, 0.50), (1, right, 0.38)):
                b.box(
                    colour,
                    (x + sign * (cell_w - key_width) / 2, -(front - 0.26) / 2, z + level),
                    (key_width, front - 0.26, 0.76),
                    0.095,
                    0.06,
                )
        _insert(b, series, x, z, front - 1.65, lod)
    b.port = None

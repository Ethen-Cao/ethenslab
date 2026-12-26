"""Illustrative four-way shrouded header. Dimensions in mm, not a footprint."""

from kit import need, rect

# Local front is -Y; the back of the moulding meets the edge adapter.
WIDTH, HEIGHT = 28, 18
FRONT, SEAT = 7.0, 2.5
SLEEVE, REACH, PIN = 4.6, 2.7, 0.64
PITCH = (12, 9)
CENTERS = tuple((x, z) for z in (4.5, -4.5) for x in (-6, 6))


def header(b, options, lod):
    # The keyed shell and the carrier meet at the same physical mounting face.
    b.extrude("resin", (0, (7 - SEAT) / 2, 0), [rect(WIDTH, HEIGHT, r=1.05)], 7 + SEAT)
    # Top opening between the two upper cavities. A bridge at the mouth leaves
    # a real latch window behind it, open to the top as well as the front.
    outline = rect(WIDTH, HEIGHT, r=1.05)
    i = next(i for i, (x, z) in enumerate(outline) if z > 8.999 and x < 0)
    outline[i:i] = [(1.52, 9), (1.52, 4.55), (-1.52, 4.55), (-1.52, 9)]
    holes = [rect(8.0, 7.62, x, z, 0.78) for x, z in CENTERS]
    b.extrude("waterBlue", (0, -(FRONT + SEAT) / 2, 0), [outline, *holes], FRONT - SEAT)
    b.box("waterBlue", (0, -6.45, 8.52), (3.04, 1.1, 0.96), 0.12, 0.07)
    b.box("waterBlue", (0, -3.025, 8.52), (3.04, 1.05, 0.96), 0.12, 0.07)
    # An inclined polarising catch; no metal is exposed outside the moulding.
    ramp = [
        (-2.0, 4.55),
        (1.98, 4.55),
        (1.98, 4.88),
        (0.91, 4.88),
        (0.91, 5.70),
        (0.35, 5.70),
        (-2.0, 4.90),
    ]
    # The kit's X axis maps (u, v, depth) to (depth, v, -u).
    b.extrude("waterBlue", (0, -4.75, 0), [[(-z, y) for y, z in ramp]], 2.12, "x")
    for index, (x, z) in enumerate(CENTERS):
        # Each rib starts at the wall. The nearest key is >3 mm from the axis.
        for sign, offset, width in ((-1, 1.5, 0.75), (1, -1.08, 0.46)):
            if index >= 2:
                offset = -offset
            b.box(
                "waterBlue",
                (x + sign * (4 - width / 2), -4.60, z + offset),
                (width, 4.20, 1.05),
                0.15,
                0.085,
            )
        if lod and "marks" in options:
            b.flat_ink = True
            b.text(
                "ink", options["marks"][index], (-11.95 if x < 0 else 11.95, -7.005, z), 1.82, "front"
            )


def contact(b):
    # True annular gap between the deep dielectric support and the rolled mouth.
    b.turn(
        "turned",
        (0, 0, 0),
        [
            (SLEEVE, 0),
            (SLEEVE, REACH - 0.12),
            (4.40, REACH),
            (4.12, REACH),
            (3.96, REACH - 0.10),
            (3.96, 0),
        ],
    )
    # Stepped annular seat at the floor keeps the dielectric narrow.
    b.turn(
        "steel",
        (0, 0, 0),
        [(3.96, 0), (3.96, 0.48), (3.74, 0.32), (2.16, 0.32), (2.04, 0.25), (2.04, 0)],
    )
    b.turn(
        "dielectric",
        (0, 0, 0),
        [(2.04, 0), (2.04, 0.38), (1.94, 0.44), (1.24, 0.44), (1.08, 0.60), (PIN, 0.60), (PIN, 0)],
    )
    b.turn("gold", (0, 0, 0), [(PIN, 0), (PIN, 2.16), (0.36, 2.46), (0.21, 2.52), (0, 2.52), (0, 0)])


def inspect_mount(housing, contacts, bounds):
    """Check actual exported envelopes as well as the four anchored origins."""
    rear = housing["shape"].get("rear", False)
    lo, hi = bounds[housing["id"]]
    sign = 1 if rear else -1
    front = hi[1] if rear else -lo[1]
    # Exclude the printed numerals from the physical mouth datum.
    front = min(front, sign * housing["at"][1] + FRONT)
    gaps = []
    for p in contacts:
        low, high = bounds[p["id"]]
        tip = high[1] if rear else -low[1]
        root = low[1] if rear else -high[1]
        gaps.append(front - tip)
        need(
            abs(root - sign * housing["at"][1] - SEAT) < 0.001
            and all(abs(high[k] - low[k] - SLEEVE) < 0.001 for k in (0, 2))
            and abs(front - tip - (FRONT - SEAT - REACH)) < 0.02,
            f"{p['id']}: quad recessed contact envelope",
        )
    return dict(
        result="model only",
        profile="mini",
        pitchMm=list(PITCH),
        sleeveMm=SLEEVE,
        pinMm=PIN,
        recessMm=round(min(gaps), 2),
        verticalGapMm=round(PITCH[1] - SLEEVE, 2),
    )

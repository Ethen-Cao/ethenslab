"""Chassis keyhole plates and flush cross-drive screws. All dimensions in mm."""

import math

from contracts import number, vec
from kit import circle, need, rect

KINDS = frozenset(("keyholePlate", "crossScrew", "crossSeat"))


def _finish(name):
    need(isinstance(name, str) and name.isascii() and name.isidentifier(), "invalid mounting finish")
    return name


def _arc(x, y, radius, start, end, count):
    for i in range(count + 1):
        t = start + (end - start) * i / count
        yield x + radius * math.cos(t), y + radius * math.sin(t)


def _slot(x, y, entry, throat, travel, n):
    # Tangential junctions at the small end. The large end meets the
    # parallel neck exactly where the circle reaches x = +/- throat/2.
    a = math.acos(throat / entry)
    return [
        *_arc(x, y - travel / 2, entry / 2, math.pi - a, math.tau + a, 3 * n),
        *_arc(x, y + travel / 2, throat / 2, 0, math.pi, 2 * n),
    ]


def _plate(b, s, lod, finish):
    size = s.get("size", [220, 150, 2])
    slot = s.get("slot", [8, 4.5, 6])
    wing, pitch = s.get("wing", 18), s.get("pitch", 110)
    need(vec(size) and min(size) > 0 and vec(slot), "keyholePlate: invalid size or slot")
    w, d, h = size
    gauge = s.get("thickness", h)
    need(number(wing) and 0 < 2 * wing < w and number(pitch), "keyholePlate: width or pitch")
    need(
        number(gauge) and gauge >= 0.5 and (gauge == h or 2 * gauge < h),
        "keyholePlate: invalid gauge or bend",
    )
    entry, throat, travel = slot
    need(
        entry > throat >= 1 and travel > math.sqrt(entry * entry - throat * throat) / 2,
        "keyholePlate: invalid entry, throat or travel",
    )
    bend = 2 * gauge if gauge < h else 0
    corner = min(4, wing / 4, d / 12)
    gap = 0.5
    need(wing >= entry + 2 * (bend + gap), "keyholePlate: slot outside usable wing")
    need(
        travel + (entry + throat) / 2 + gap <= pitch <= d - 2 * (corner + gap) - travel - entry,
        "keyholePlate: slot overlap or inadequate end clearance",
    )
    n = (4, 8, 12)[lod]
    holes = [
        _slot(x, y, entry, throat, travel, n)
        for x in (-(w - wing) / 2, (w - wing) / 2)
        for y in (-pitch / 2, pitch / 2)
    ]
    outer = rect(w - 2 * bend, d, r=corner)
    bottom = -h / 2
    if not bend:
        a = min(0.23, h * 0.2, corner * 0.25)
        b.extrude(finish, (0, 0, -a / 2), [outer, *holes], h - a, "z")
        top = rect(w - 2 * a, d - 2 * a, r=corner - a)
        b.rim(finish, (0, 0, (h - a) / 2), outer, top, holes, a)
        return
    # The turned long edges have a constant gauge and end at the corner tangents.
    b.extrude(finish, (0, 0, bottom + gauge / 2), [outer, *holes], gauge, "z")
    x = w / 2 - bend
    z = bottom + bend
    side = [
        *_arc(x, z, bend, -math.pi / 2, 0, n),
        (w / 2, h / 2),
        (w / 2 - gauge, h / 2),
        *_arc(x, z, bend - gauge, 0, -math.pi / 2, n),
    ]
    for sign in (-1, 1):
        b.extrude(finish, (0, 0, 0), [[(sign * u, v) for u, v in side]], d - 2 * corner, "y")


def seat(b, center, depth=3, rear=False, finish="alloy", lod=2):
    """A countersunk insert at the panel face, inside a 48-sided Ø6 opening."""
    need(type(lod) is int and 0 <= lod <= 2, "invalid seat detail")
    need(number(depth) and depth > 1.3 and type(rear) is bool, "crossSeat: invalid depth or face")
    # The 5.96 OD clears even the flats of the panel's polygonal hole.
    # The inner cone runs from Ø5.8 at the face to Ø3.2 at depth 1.3.
    path = [(5.96, -depth), (5.96, 0), (5.8, 0), (3.2, -1.3), (3.2, -depth)]
    if rear:
        path = [(d, -u) for d, u in reversed(path)]
    b.turn(_finish(finish), center, path, "y", (24, 48, 96)[lod])


def _screw(b, length, finish, rear, lod):
    need(number(length) and length >= 2, "crossScrew: invalid length")
    b.reverse = rear
    n = (24, 48, 96)[lod]
    # The cross is cut through the two head courses. The cone underneath
    # closes the recess and lands on the seat along the same 45-degree line.
    x, y = 1.62, 0.36
    drive = (
        (-y, -x),
        (y, -x),
        (y, -y),
        (x, -y),
        (x, y),
        (y, y),
        (y, x),
        (-y, x),
        (-y, y),
        (-x, y),
        (-x, -y),
        (-y, -y),
    )

    def course(start, stop, d0, d1):
        params = (tuple(circle(d1, n)), tuple(circle(d0, n)), (drive,), stop - start)
        b.add(finish, (0, (start + stop) / 2, 0), "rim", params, "y")

    course(0, 0.1, 5.40, 5.60)
    course(0.1, 0.76, 5.6, 4.28)
    # Sloping floors in the four drive arms, leaving a deeper square centre.
    # The same facets intercept the key light in an axial view and go into STEP.
    for axis in ("x", "z"):
        for side in (-1, 1):
            ramp = [(side * y, 0.76), (side * x, 0.76), (side * x, 0.26)]
            b.extrude(finish, (0, 0, 0), [ramp], 2 * y, axis)

    b.turn(
        finish,
        (0, 0, 0),
        [(0, -length), (2.22, -length), (2.7, -length + 0.24), (2.7, -1.55), (4.28, -0.76), (0, -0.76)],
        "y",
        n,
    )


def build(b, s, lod):
    kind = s.get("kind")
    need(type(lod) is int and 0 <= lod <= 2, "invalid mounting detail")
    need(
        s.get("type") == "component" and isinstance(kind, str) and kind in KINDS,
        "invalid IPC mounting part",
    )
    fields = {
        "keyholePlate": {"size", "thickness", "wing", "pitch", "slot"},
        "crossScrew": {"rear", "length"},
        "crossSeat": {"rear", "depth"},
    }
    need(s.keys() <= {"type", "kind", "finish"} | fields[kind], f"{kind}: unknown field")
    finish = _finish(s.get("finish", "satin" if kind == "crossScrew" else "alloy"))
    if kind == "keyholePlate":
        _plate(b, s, lod, finish)
        return
    rear = s.get("rear", False)
    need(type(rear) is bool, "invalid mounting face")
    if kind == "crossScrew":
        _screw(b, s.get("length", 8), finish, rear, lod)
    else:
        seat(b, (0, 0, 0), s.get("depth", 3), rear, finish, lod)

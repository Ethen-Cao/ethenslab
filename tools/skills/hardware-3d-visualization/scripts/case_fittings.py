"""Sidewall fittings in millimetres, referenced to the mounting face."""

import math

from contracts import number
from kit import circle, need


_LUG = dict(width=28, reach=22, thickness=3.5, hole=8, offset=13, corner=2, ribHeight=8, ribThickness=2)
_PORT = dict(length=22, diameter=12, bore=8, seat=17, seatLength=5, bead=14, beadWidth=3)
KINDS = frozenset(("caseLug", "coolantPort"))


def _lug(b, s, lod, front):
    half, reach, h = s["width"] / 2, s["reach"], s["thickness"]
    hole, offset, r = s["hole"], s["offset"], s["corner"]
    rise, gauge = s["ribHeight"], s["ribThickness"]
    need(0 <= r < half and r <= reach - offset, "caseLug corner crosses the hole centreline")
    need(hole / 2 < offset < reach - hole / 2, "caseLug hole breaks through an edge")
    need(half > hole / 2 + gauge, "caseLug gussets obstruct the mounting hole")

    # Only the two outboard corners are rounded. Do not trim the bearing face
    # at x=0. A clockwise quarter-turn puts the same footprint on the front.
    def xy(x, y):
        return (y, -x) if front else (x, y)

    n = (4, 7, 12)[lod]

    def outline(inset):
        ends = [(0, -half + inset)]
        if r:
            for side in (-1, 1):
                for i in range(n + 1):
                    angle = (i / n + (side - 1) / 2) * math.pi / 2
                    ends.append(
                        (
                            reach - r + (r - inset) * math.cos(angle),
                            side * (half - r) + (r - inset) * math.sin(angle),
                        )
                    )
        else:
            ends.extend([(reach - inset, -half + inset), (reach - inset, half - inset)])
        ends.append((0, half - inset))
        return [xy(x, y) for x, y in ends]

    margin = (half - hole / 2 - gauge) / 2
    bevel = min(0.35, h * 0.15, margin / 2, (reach - offset - hole / 2) / 2, r / 3 if r else h)
    web = outline(0)
    drill = circle(hole, (24, 40, 64)[lod], *xy(offset, 0))
    b.extrude("castAlloy", (0, 0, (h - bevel) / 2), [web, drill], h - bevel, "z")
    b.rim("castAlloy", (0, 0, h - bevel / 2), web, outline(bevel), [drill], bevel)

    run = min(offset, reach * 0.65)
    profile = [(0, 0), (run, 0), (run, rise * 0.06), (run * 0.09, rise), (0, rise)]
    # kit's X extrusion maps local (u,v) to (y,z)=(v,-u).
    if front:
        profile = [(-z, -x) for x, z in profile]
    for sign in (-1, 1):
        at = xy(0, sign * (half - margin - gauge / 2))
        b.extrude("castAlloy", (*at, h), [profile], gauge, "x" if front else "y")


def _port(b, s, lod, front):
    length, d, bore = s["length"], s["diameter"], s["bore"]
    seat, root = s["seat"], s["seatLength"]
    bead, width = s["bead"], s["beadWidth"]
    need(bore < d < seat and bead > d, "coolantPort bore, barrel, bead or seat diameter")
    need(root + width < length, "coolantPort seat and bead exceed the available length")
    # Both parts are hollow all the way to the wall. The plate itself and its
    # internal fluid circuit are independent of this exterior feature.
    axis, sides = ("y" if front else "x"), (24, 48, 96)[lod]
    b.turn(
        "castAlloy",
        (0, 0, 0),
        [(seat, 0), (seat, root * 0.72), (seat - (seat - d) * 0.4, root), (bore, root), (bore, 0)],
        axis,
        sides,
    )
    tip = min(d * 0.23, (length - root - width) * 0.4)
    lip = min(0.32, tip * 0.35, (d - bore) * 0.17)
    start = length - tip - width
    b.turn(
        "satin",
        (0, 0, 0),
        [
            (d, root),
            (d, start),
            (bead, start + width * 0.18),
            (bead, start + width * 0.63),
            (d, length - tip),
            (d, length - lip),
            (d - 2 * lip, length),
            (bore + 2 * lip, length),
            (bore, length - lip),
            (bore, root),
        ],
        axis,
        sides,
    )


def build(b, s, lod):
    kind, face = s.get("kind"), s.get("face")
    need(type(lod) is int and 0 <= lod <= 2, "invalid fitting detail")
    need(
        s.get("type") == "component" and isinstance(kind, str) and kind in KINDS, "invalid case fitting"
    )
    need(face in ("front", "rear", "right", "left"), f"{kind}: invalid mounting face")
    defaults = _LUG if kind == "caseLug" else _PORT
    need(s.keys() <= defaults.keys() | {"type", "kind", "face"}, f"{kind}: unknown field")
    params = {key: s.get(key, default) for key, default in defaults.items()}
    need(
        all(number(v) and (v >= 0 if k == "corner" else v > 0) for k, v in params.items()),
        f"{kind}: invalid dimension",
    )
    b.reverse = face in ("left", "rear")
    (_lug if kind == "caseLug" else _port)(b, params, lod, face in ("front", "rear"))

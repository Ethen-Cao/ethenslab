"""Panel-side mounting flanges and tapered cooling ribs. Dimensions in mm."""

import math

from contracts import number, vec
from kit import need

KINDS = frozenset(("mountWing", "coolingRib"))


def _arc(x, y, radius, start, end, segments):
    for i in range(segments + 1):
        t = start + (end - start) * i / segments
        yield x + radius * math.cos(t), y + radius * math.sin(t)


def _wing(b, s, lod):
    w, d, h = s["size"]
    pitch = s.get("pitch")
    need(type(s.get("side")) is int and s["side"] in (-1, 1), "invalid mountWing side")
    need(number(pitch) and vec(s.get("slot"), 2), "invalid mountWing slot or pitch")
    length, width = s["slot"]
    # Keep the expanded mouths clear of the radiused corners and one another.
    r = min(0.22 * w, 0.09 * d)
    relief = min(0.32, h * 0.13, width * 0.06, r * 0.25)
    need(
        h >= 0.7
        and width >= 1
        and length >= width + 0.2
        and length + 2 * (relief + 0.5) <= w
        and width + 2 * relief + 0.5 <= pitch <= d - 2 * r - width - 1,
        "mountWing slot spacing or edge clearance",
    )
    b.reverse = s["side"] < 0
    finish = s["finish"]
    x, y = w / 2, d / 2
    n = (3, 6, 10)[lod]
    half_pi = math.pi / 2
    shoulder = (length - width) / 2

    def rounded_edge(inset):
        return [
            *_arc(x - r, -y + r, r - inset, -half_pi, 0, n),
            *_arc(x - r, y - r, r - inset, 0, half_pi, n),
        ]

    # The straight web extends right up to the start of the mouth chamfer.
    perimeter = [(-x, -y), *rounded_edge(0), (-x, y)]
    slots = []
    for v in (-pitch / 2, pitch / 2):
        slots.append(
            [
                *_arc(shoulder, v, width / 2, -half_pi, half_pi, 2 * n),
                *_arc(-shoulder, v, width / 2, half_pi, 3 * half_pi, 2 * n),
            ]
        )
    b.extrude(finish, (0, 0, -relief / 2), [perimeter, *slots], h - relief, "z")

    # Each half carries two open notches. Lofting matching edges of the
    # notches widens the slots without adding a sleeve or filling a cutout.
    def cheek(right, inset):
        edge = rounded_edge(inset) if right else [(-x, -y), (-x, y)]
        side = 1 if right else -1
        contour = [(0, -y + inset), *edge, (0, y - inset)]
        rad = width / 2 + inset
        for v in (pitch / 2, -pitch / 2):
            contour.extend(
                [
                    (0, v + rad),
                    *((side * u, t) for u, t in _arc(shoulder, v, rad, half_pi, -half_pi, 2 * n)),
                    (0, v - rad),
                ]
            )
        return contour if right else contour[::-1]

    for right in (False, True):
        b.rim(finish, (0, 0, (h - relief) / 2), cheek(right, 0), cheek(right, relief), [], relief)


def _rib(b, s, lod):
    w, length, height = s["size"]
    need(w >= 0.6 and height >= w * 0.8 and length >= w * 2, "invalid coolingRib proportions")
    root, crown = 0.14 * w, 0.19 * w
    relief = min(0.22, 0.07 * w)
    n = (2, 4, 8)[lod]

    def section(inset):
        # The heel rolls into the bearing plane. Keep its foot coplanar
        # across the end bevels. Round the shoulders of the flat crest.
        half = [
            *_arc(w / 2 - inset, root, root, -math.pi / 2, -math.pi, n),
            *_arc(0.12 * w, height - crown, crown - inset, 0, math.pi / 2, n),
        ]
        return tuple(half + [(-x, z) for x, z in reversed(half)])

    outer, end = section(0), section(relief)
    finish = s["finish"]
    b.extrude(finish, (0, 0, 0), [outer], length - 2 * relief, "y")
    # kit maps section +Z to world -Y, hence the reversed rear pair.
    for sign, low, high in ((-1, outer, end), (1, end, outer)):
        b.add(finish, (0, sign * (length - relief) / 2, 0), "rim", (low, high, (), relief), "y")


def build(b, s, lod):
    kind = s.get("kind")
    need(type(lod) is int and 0 <= lod <= 2, "invalid machining detail")
    need(
        s.get("type") == "component" and isinstance(kind, str) and kind in KINDS, "invalid machined part"
    )
    fields = {"type", "kind", "size", "finish"}
    if kind == "mountWing":
        fields.update({"side", "pitch", "slot"})
    need(s.keys() == fields and vec(s["size"]) and min(s["size"]) > 0, f"invalid {kind} fields or size")
    need(
        isinstance(s["finish"], str) and s["finish"].isascii() and s["finish"].isidentifier(),
        f"invalid {kind} finish",
    )
    (_wing if kind == "mountWing" else _rib)(b, s, lod)

"""Continuous XZ aluminium profile, axial screw bores and matching removable end plates."""

from math import cos, sin, pi, dist

from contracts import number, vec
from kit import circle, need


def _pitch(edge, ribs):
    return (edge - ribs["spine"][0] / 2) / ribs["top"][0]


def _section(s, lod, ribs=None):
    """Trace the right half from foot to centre, then mirror it without a centre seam."""
    w, _, h = s["size"]
    a, t = w / 2, h / 2
    spec = s["endProfile"]
    need(
        isinstance(spec, dict)
        and spec.keys() == {"rise", "shoulder", "flare"}
        and all(number(v) for v in spec.values()),
        "invalid endProfile",
    )
    rise, shoulder, flare = spec["rise"], spec["shoulder"], spec["flare"]
    need(
        4 <= rise <= h / 2 and 3 <= shoulder and 0 < flare <= shoulder and a - shoulder - rise > 0,
        "invalid shoulder dimensions",
    )
    edge = a - shoulder - rise
    right = [
        (a + 0.74 * flare, -t),
        (a + flare, -t + 0.075 * h),
        (a + 0.19 * flare, -t + 0.096 * h),
        (a, -t + 0.123 * h),
    ]
    if ribs:
        count, reach, thickness = ribs["side"]
        need(
            type(count) is int and 0 <= count <= 48 and reach > 0 and thickness > 0, "invalid side ribs"
        )
        step = 0.8 * h / (count + 1)
        need(
            not count
            or (
                thickness < step * 0.8
                and reach > 0.18 * thickness
                and -0.4 * h + step - thickness / 2 > right[-1][1] + 1e-6
            ),
            "side ribs overlap or cut into the wall",
        )
        for i in range(count):
            z = -0.4 * h + (i + 1) * step
            # Short tapered horizontal webs. Flat bearing surfaces at the roots.
            right.extend(
                [
                    (a, z - thickness / 2),
                    (a + reach - 0.18 * thickness, z - 0.36 * thickness),
                    (a + reach, z - 0.24 * thickness),
                    (a + reach, z + 0.24 * thickness),
                    (a + reach - 0.18 * thickness, z + 0.36 * thickness),
                    (a, z + thickness / 2),
                ]
            )
    right.extend(
        [
            (a, t + rise * 0.21),
            (a + flare * 0.18, t + rise * 0.34),
            (a + flare, t + 0.48 * rise),
            (a + flare * 0.78, t + 0.73 * rise),
            (a - shoulder + 0.18 * shoulder, t + rise),
        ]
    )
    segments = (4, 8, 14)[lod]
    for j in range(segments + 1):
        angle = pi * j / (2 * segments)
        right.append((edge + rise * cos(angle), t + rise * (1 - sin(angle))))
    if ribs:
        count, gauge, amplitude = ribs["top"]
        flange, stem, cap = ribs["spine"]
        need(
            type(count) is int and 1 <= count <= 48 and 0.4 <= gauge < rise and 0 <= amplitude <= gauge,
            "invalid top fins",
        )
        need(0 < stem < flange < 2 * edge and 0 < cap < rise, "invalid centre spine")
        step = _pitch(edge, ribs)
        need(step > gauge + 2 * amplitude, "top fins overlap")
        n = (4, 8, 14)[lod] if amplitude else 1
        for i in range(count):
            x = edge - (i + 0.5) * step

            def flank(k, side):
                f = k / n
                return (
                    x + amplitude * sin(2 * pi * f) + side * gauge * (0.5 - 0.14 * f),
                    t + f * (rise - 0.14 * gauge),
                )

            right.extend(flank(k, 1) for k in range(n + 1))
            right.extend([(x + 0.22 * gauge, t + rise), (x - 0.22 * gauge, t + rise)])
            right.extend(flank(k, -1) for k in range(n, -1, -1))
        right.extend(
            [
                (stem / 2, t),
                (stem / 2, t + rise - cap),
                (flange / 2, t + rise - cap),
                (flange / 2, t + rise),
            ]
        )
    return [(round(x, 8), round(z, 8)) for x, z in right + [(-x, z) for x, z in reversed(right)]]


def end_plate(b, s, cuts, lod):
    need(
        type(s.get("rear", False)) is bool
        and not s.keys() & {"split", "seats", "faceRadius", "returnRadius", "reveal"},
        "incompatible end plate fields",
    )
    b.extrude(s["finish"], (0, 0, 0), [_section(s, lod), *cuts[1:]], s["size"][1])


def _hollow(s):
    # Keep solid corners for the longitudinal screw bores. Paired guides are
    # rebates in the inside wall, never separate solids overlapping the wall.
    w, _, h = s["size"]
    wall = s["wall"]
    a, t = w / 2, h / 2
    land = s["land"]
    need(number(wall) and number(land) and 0 < wall < land < min(a, t), "invalid wall or screw land")
    slots = s.get("guides", [])
    need(
        isinstance(slots, list) and len(slots) <= 16 and all(vec(v) for v in slots), "invalid PCB guides"
    )
    right = [(a - land, -t + wall), (a - land, -t + land), (a - wall, -t + land)]
    for z, gap, reach in sorted(slots):
        need(
            gap > 0
            and 0 < reach < a - wall
            and z - gap / 2 - wall > right[-1][1]
            and z + gap / 2 + wall < t - land,
            "PCB guide outside inner wall",
        )
        for level, x0, x1 in [
            (z - gap / 2 - wall, a - wall, a - wall - reach),
            (z - gap / 2, a - wall - reach, a - wall),
            (z + gap / 2, a - wall, a - wall - reach),
            (z + gap / 2 + wall, a - wall - reach, a - wall),
        ]:
            right.extend([(x0, level), (x1, level)])
    right.extend([(a - wall, t - land), (a - land, t - land), (a - land, t - wall)])
    holes = s.get("bores", [])
    need(
        isinstance(holes, list) and all(vec(row) for row in holes) and len(holes) <= 32,
        "invalid axial bores",
    )
    loops = [right + [(-x, z) for x, z in reversed(right)]]
    for j, (x, z, d) in enumerate(holes):
        need(
            0 < d / 2 < min(a - abs(x), t - abs(z), abs(x) - a + land, abs(z) - t + land)
            and all(dist((x, z), (u, v)) > (d + other) / 2 for u, v, other in holes[:j]),
            "bore exceeds screw land",
        )
        loops.append(circle(d, 32, x, z))
    return loops


def build(b, s, lod):
    keys = {"type", "kind", "finish", "size", "wall", "land", "endProfile", "top", "side", "spine"}
    need(
        keys <= s.keys() <= keys | {"guides", "bores"}
        and vec(s["size"])
        and min(s["size"]) > 0
        and isinstance(s["finish"], str)
        and s["finish"],
        "invalid extruded enclosure",
    )
    need(all(vec(s[k]) for k in ("top", "side", "spine")), "expected top, side and spine dimensions")
    b.extrude(s["finish"], (0, 0, 0), [_section(s, lod, s), *_hollow(s)], s["size"][1])


def projection_datum(parts, ids):
    """Outermost fin centrelines at both extrusion ends and the two outer panel planes."""
    body, front, rear = (parts[uid] for uid in ids)
    shape = body["shape"]
    x, y, z = body["at"]
    w, depth, h = shape["size"]
    profile = shape["endProfile"]
    edge = w / 2 - profile["shoulder"] - profile["rise"]
    reach = edge - 0.5 * _pitch(edge, shape)
    return dict(
        group=body["group"],
        bounds=[
            [x - reach, y - depth / 2, z + h / 2],
            [x + reach, y + depth / 2, z + h / 2 + profile["rise"]],
        ],
        ends=[
            [p["group"], p["at"][1] + sign * p["shape"]["size"][1] / 2]
            for p, sign in ((front, -1), (rear, 1))
        ],
    )


def check(parts, ids):
    """Compare the opposed caps and screw patterns in the same assembled coordinates."""
    need(len(ids) == 3, "extrudedCase expects body, front and rear")
    body = parts[ids[0]]
    shape = body["shape"]
    need(shape.get("kind") == "extrudedEnclosure", "invalid extrusion reference")
    w, depth, h = shape["size"]
    x, y, z = body["at"]
    for end, sign in zip(ids[1:], (-1, 1)):
        p = parts[end]
        face = p["shape"]
        need(
            face.get("kind") == "panel"
            and face.get("rear", False) == (sign > 0)
            and face.get("endProfile") == shape["endProfile"]
            and face["size"][::2] == [w, h],
            "end plate does not match extrusion",
        )
        thick = face["size"][1]
        need(dist(p["at"], [x, y + sign * (depth + thick) / 2, z]) < 1e-5, "end plate datum mismatch")
        holes = [o["cut"] for o in face["openings"] if o.get("feature") == "fastener"]
        bores = shape.get("bores", [])
        need(
            len(holes) == len(bores)
            and all(
                any(len(c) == 3 and dist(c[:2], [u, v]) < 1e-5 and c[2] >= d for c in holes)
                for u, v, d in bores
            ),
            "end plate screw pattern mismatch",
        )
    return dict(
        type="extrudedCase",
        parts=ids,
        boresPerFace=len(shape.get("bores", [])),
        result="profile and screw datums only",
    )

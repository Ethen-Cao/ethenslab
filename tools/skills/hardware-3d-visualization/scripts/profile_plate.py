"""Stepped XY plates. A signed corner sweep keeps the same arc centres on every tier."""

from math import atan2, ceil, cos, dist, pi, sin, tan

from contracts import vec
from kit import need


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _simple(points):
    """Reject a crossed or pinched perimeter, including after a deep inset."""
    edges = list(zip(points, points[1:] + points[:1]))
    boxes = [(min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])) for a, b in edges]
    for i, (a, b) in enumerate(edges):
        left, right, bottom, top = boxes[i]
        need(dist(a, b) > 1e-5, "profilePlate: collapsed edge")
        for j in range(i + 2, len(edges) - (i == 0)):
            c, d = edges[j]
            x0, x1, y0, y1 = boxes[j]
            if right < x0 or x1 < left or top < y0 or y1 < bottom:
                continue
            need(
                _cross(a, b, c) * _cross(a, b, d) > 0 or _cross(c, d, a) * _cross(c, d, b) > 0,
                "profilePlate: intersecting outline",
            )


def _corners(rows, lod):
    need(
        isinstance(rows, list) and 3 <= len(rows) <= 64 and all(vec(p) and p[2] >= 0 for p in rows),
        "profilePlate: outline needs [x,y,r] corners",
    )
    area = sum(x * v - y * u for (x, y, _), (u, v, _) in zip(rows, rows[1:] + rows[:1]))
    need(abs(area) > 1e-5, "profilePlate: zero area")
    if area < 0:
        rows = rows[::-1]
    points = [(x, y) for x, y, r in rows]
    _simple(points)
    tangents = [
        ((u - x) / dist((u, v), (x, y)), (v - y) / dist((u, v), (x, y)))
        for (x, y), (u, v) in zip(points, points[1:] + points[:1])
    ]
    corners = []
    for i, (x, y, r) in enumerate(rows):
        (ax, ay), (bx, by) = tangents[i - 1], tangents[i]
        dot = ax * bx + ay * by
        angle = atan2(ax * by - ay * bx, dot)
        need(1e-5 < abs(angle) < pi - 1e-5, "profilePlate: redundant or folded corner")
        if not r:
            corners.append([(x, y, -(ay + by) / (1 + dot), (ax + bx) / (1 + dot))])
            continue
        sign = 1 if angle > 0 else -1
        trim = r * tan(abs(angle) / 2)
        cx, cy = x - trim * ax - sign * r * ay, y - trim * ay + sign * r * ax
        steps = ceil(abs(angle) * 2 / pi * (4, 8, 16)[lod])
        arc = []
        for j in range(steps + 1):
            t = angle * j / steps
            nx, ny = -ay * cos(t) - ax * sin(t), ax * cos(t) - ay * sin(t)
            arc.append((cx - sign * r * nx, cy - sign * r * ny, nx, ny))
        corners.append(arc)
    return corners, tangents


def build(b, s, lod):
    need(not s.keys() - {"type", "kind", "finish", "outline", "tiers"}, "profilePlate: unknown option")
    need(type(lod) is int and 0 <= lod <= 2, "profilePlate: invalid level of detail")
    material = s.get("finish", "alloy")
    need(isinstance(material, str) and material.isidentifier(), "profilePlate: invalid finish")
    tiers = s.get("tiers")
    need(
        isinstance(tiers, list) and 1 <= len(tiers) <= 8 and all(vec(t) for t in tiers),
        "profilePlate: tiers need [inset,height,bevel]",
    )
    corners, tangents = _corners(s.get("outline"), lod)

    def profile(inset):
        rows = [
            [(round(x + inset * nx, 8), round(y + inset * ny, 8)) for x, y, nx, ny in arc]
            for arc in corners
        ]
        for i, (tx, ty) in enumerate(tangents):
            x, y = rows[i][-1]
            u, v = rows[(i + 1) % len(rows)][0]
            need((u - x) * tx + (v - y) * ty > 1e-5, "profilePlate: radii or inset consume edge")
        path = [point for arc in rows for point in arc]
        _simple(path)
        return path

    z = last = 0
    for inset, h, bevel in tiers:
        need(inset >= last and h > bevel >= 0 and (z or inset == 0), "profilePlate: invalid tier")
        last = inset + bevel
        need(all(not r or r > last for _, _, r in s["outline"]), "profilePlate: inset collapses fillet")
        low = profile(inset)
        b.extrude(material, (0, 0, z + (h - bevel) / 2), [low], h - bevel, "z")
        if bevel:
            b.rim(material, (0, 0, z + h - bevel / 2), low, profile(last), [], bevel)
        z += h

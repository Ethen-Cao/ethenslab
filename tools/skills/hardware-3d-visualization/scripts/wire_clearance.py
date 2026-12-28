"""Clearance of different round leads along sampled centreline segments, in mm."""

import math

from contracts import number
from kit import need


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _cross(a, b):
    ax, ay, az = a
    bx, by, bz = b
    return ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _clamp(x):
    return min(1, max(0, x))


def _distance(p, u, q, v):
    """Distance of finite segments p..p+u and q..q+v, both non-degenerate."""
    r = _sub(p, q)
    a, b, c = _dot(u, u), _dot(u, v), _dot(u, r)
    e, f = _dot(v, v), _dot(v, r)
    # A cross product avoids subtracting nearly equal squared lengths for close parallels.
    normal = _cross(u, v)
    det = _dot(normal, normal)
    s = _clamp(_dot(_cross(v, r), normal) / det) if det else 0.0
    t = (b * s + f) / e
    if t < 0:
        t, s = 0, _clamp(-c / a)
    elif t > 1:
        t, s = 1, _clamp((b - c) / a)
    return math.hypot(
        r[0] + s * u[0] - t * v[0],
        r[1] + s * u[1] - t * v[1],
        r[2] + s * u[2] - t * v[2],
    )


def _point(p):
    return isinstance(p, (list, tuple)) and len(p) == 3 and all(map(number, p))


def check(parts):
    """Return minimum signed gaps for separate leads and local three-point bend radii.

    The signed gap is axis distance less both jacket radii. This screens sampled
    centrelines only. Clips, self-contact and the unsampled cable are outside scope.
    """
    lengths = {}
    segments = []
    travel = [0, 0, 0]
    min_radius = math.inf
    largest = 0
    for part in parts:
        shape = part.get("shape", {})
        if shape.get("kind") != "wireRun":
            continue
        name, origin = part.get("id"), part.get("at")
        points, d = shape.get("points"), shape.get("diameter")
        need(isinstance(name, str) and name and name not in lengths, "invalid or duplicate wire ID")
        need(_point(origin) and number(d) and d > 0, f"{name}: invalid origin or diameter")
        need(
            isinstance(points, (list, tuple)) and len(points) > 1 and all(map(_point, points)),
            f"{name}: invalid wire points",
        )
        path = [tuple(a + b for a, b in zip(p, origin)) for p in points]
        largest = max(largest, d / 2)
        edges = []
        for p, q in zip(path, path[1:]):
            u = _sub(q, p)
            size = math.hypot(*u)
            need(math.isfinite(size) and size > 1e-8, f"{name}: collapsed wire segment")
            if edges:
                prev, length = edges[-1]
                cross = math.hypot(*_cross(prev, u))
                if cross > length * size * 1e-12:
                    chord = math.hypot(*(a + b for a, b in zip(prev, u)))
                    min_radius = min(min_radius, length * size * chord / (2 * cross))
                else:
                    need(_dot(prev, u) > 0, f"{name}: reversed segment")
            edges.append((u, size))
            for i in range(3):
                travel[i] += abs(u[i])
            segments.append((name, d / 2, p, u, tuple(map(min, p, q)), tuple(map(max, p, q))))
        lengths[name] = math.fsum(length for _, length in edges)

    # Sweep along the largest accumulated travel. Never prune a potential overlap,
    # even after finding a negative global gap elsewhere in the bundle.
    k = max(range(3), key=travel.__getitem__)
    x, z = (k + 1) % 3, (k + 2) % 3
    segments.sort(key=lambda s: s[4][k])
    best = math.inf
    closest = None
    collisions = {}
    for i, (name, radius, p, u, lo, hi) in enumerate(segments):
        for j in range(i + 1, len(segments)):
            other, r, q, v, low, high = segments[j]
            bound = max(0, best) + radius
            if low[k] > hi[k] + bound + largest:
                break
            if name == other:
                continue
            reach = bound + r
            if low[x] > hi[x] + reach or lo[x] > high[x] + reach:
                continue
            if low[z] > hi[z] + reach or lo[z] > high[z] + reach:
                continue
            gap = _distance(p, u, q, v) - (radius + r)
            if gap < best:
                best = gap
                closest = sorted((name, other))
            if gap < -1e-8:
                pair = tuple(sorted((name, other)))
                collisions[pair] = min(gap, collisions.get(pair, 0))

    return dict(
        wires=len(lengths),
        totalLengthMM=round(math.fsum(lengths.values()), 6),
        lengthsMM={name: round(value, 6) for name, value in lengths.items()},
        minRadiusMM=round(min_radius, 6) if math.isfinite(min_radius) else None,
        minGapMM=round(best, 8) if closest else None,
        closest=closest,
        overlaps=[
            dict(first=a, second=b, gapMM=round(gap, 8)) for (a, b), gap in sorted(collisions.items())
        ],
    )

"""Continuous separation test for vertical, smoothstep-only exploded views."""

from itertools import combinations
from math import sqrt

import enclosure


def displacement(group, t):
    a, b = group["interval"]
    u = max(0, min(1, (t - a) / (b - a)))
    return group["offset"][2] * u * u * (3 - 2 * u)


def speed(group, left, right):
    # Quadratic in (t - left) on one interval. The factor 6 is common.
    a, b = group["interval"]
    if left < a or right > b:
        return (0.0, 0.0, 0.0)
    k = group["offset"][2] / (b - a) ** 3
    return -k, k * (a + b - 2 * left), k * (left - a) * (b - left)


def minimum(lower, upper):
    times = sorted({0, 1, *lower["interval"], *upper["interval"]})
    candidates = list(times)
    for x, y in zip(times, times[1:]):
        a, b, c = [u - v for u, v in zip(speed(upper, x, y), speed(lower, x, y))]
        roots = []
        if not a:
            if b:
                roots = [-c / b]
        elif b * b >= 4 * a * c:
            d = sqrt(b * b - 4 * a * c)
            roots = [(-b - d) / (2 * a), (-b + d) / (2 * a)]
        candidates.extend(x + t for t in roots if 0 < t < y - x)
    return min((displacement(upper, t) - displacement(lower, t), t) for t in candidates)


def vertical(groups, parts, bounds):
    named = {g["id"]: g for g in groups}
    if any(any(g["offset"][:2]) for g in groups):
        raise ValueError("verticalTravel requires vertical displacement")
    _, fasteners = enclosure.fastener_checks(parts, bounds)
    minima = {}
    count = 0
    for x, y in combinations(parts, 2):
        if x["group"] == y["group"]:
            continue
        a, b = bounds[x["id"]]
        c, d = bounds[y["id"]]
        if any(min(b[i], d[i]) - max(a[i], c[i]) <= 1e-6 for i in (0, 1)):
            continue
        stack = fasteners.get(frozenset((x["id"], y["id"])))
        if stack:
            lower, upper, engaged = stack
            lo, hi = (x, y) if x["id"] == lower else (y, x)
            first, last = named[lo["group"]], named[hi["group"]]
            delta, _ = minimum(first, last)
            if delta < -1e-6 or displacement(last, 1) - displacement(first, 1) < engaged - 1e-6:
                raise ValueError(f"travel: {lower} vs {upper}: screw does not withdraw axially")
            count += 1
            continue
        if a[2] > c[2]:
            x, y, a, b, c, d = y, x, c, d, a, b
        pair = x["group"], y["group"]
        if pair not in minima:
            minima[pair] = minimum(named[pair[0]], named[pair[1]])
        change, t = minima[pair]
        gap = c[2] - b[2] + change
        if gap < -1e-6:
            raise ValueError(f"travel: {x['id']} vs {y['id']} at {t:.5f}, Z gap {gap:.4f} mm")
        count += 1
    if fasteners:
        return dict(
            type="verticalTravel",
            pairs=count,
            borePairs=len(fasteners),
            result="cross-group vertical envelopes and validated axial withdrawals",
        )
    return dict(type="verticalTravel", pairs=count, result="cross-group vertical envelopes only")

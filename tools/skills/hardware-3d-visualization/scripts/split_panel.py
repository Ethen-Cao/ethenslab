"""Two complementary XZ profiles cut from one mounted panel description."""

import math

from contracts import number, vec
from kit import need

EPS = 1e-6


def _notch(loop, z, side):
    """Trace one continuous notch on one side of a horizontal cut."""
    inside = [side * (v - z) > EPS for _, v in loop]
    need(any(inside) and not all(inside), "split misses aperture")
    starts = [i for i, yes in enumerate(inside) if yes and not inside[i - 1]]
    need(len(starts) == 1, "split requires a single notch per aperture")
    start = starts[0]
    ring = loop[start:] + loop[:start]
    n = sum(inside)

    def intersect(a, b):
        x, y = a
        u, v = b
        return x + (u - x) * ((z - y) / (v - y)), z

    chain = [intersect(ring[-1], ring[0]), *ring[:n], intersect(ring[n - 1], ring[n])]
    return chain if chain[0][0] < chain[-1][0] else chain[::-1]


def _segments(s):
    w, depth, h = s["size"]
    r = s.get("returnRadius", 0)
    need(
        not {"seats", "reveal", "faceRadius"}.intersection(s)
        and type(s.get("rear", False)) is bool
        and number(r)
        and 0 <= r < min(w / 2, depth),
        "split panel requires plain sides or a return radius",
    )
    split = s["split"]
    need(isinstance(split, dict) and split.keys() == {"levels", "gap"}, "expected split levels and gap")
    levels, gap = split["levels"], split["gap"]
    need(
        isinstance(levels, list)
        and 1 <= len(levels) <= 128
        and all(vec(v, 2) for v in levels)
        and abs(levels[0][0] + w / 2) <= EPS
        and number(gap)
        and gap > EPS,
        "split levels must start at the left panel edge with positive gap",
    )
    edge = w / 2 - r
    xs = [-edge, *(x for x, _ in levels[1:]), edge]
    for i, (_, z) in enumerate(levels):
        need(
            xs[i + 1] - xs[i] > gap + EPS
            and abs(z) + gap / 2 < h / 2 - EPS
            and (not i or abs(z - levels[i - 1][1]) > EPS),
            "split steps require increasing X, distinct adjacent heights and room for the gap",
        )
    return xs, [z for _, z in levels], gap / 2


def _returns(b, s, side, heights, half):
    """Continue each split through the XY corner, in the same frame as enclosure.panel_body."""
    w, depth, h = s["size"]
    r = s.get("returnRadius", 0)
    if not r:
        return
    front = 1 if s.get("rear", False) else -1
    for sign, z in ((-1, heights[0]), (1, heights[-1])):
        x, y = sign * (w / 2 - r), front * (depth / 2 - r)
        points = [(x, -front * depth / 2), (sign * w / 2, -front * depth / 2)]
        for i in range(9):
            t = math.pi * i / 16
            points.append((x + sign * r * math.cos(t), y + front * r * math.sin(t)))
        a, c = side * h / 2, z + side * half
        b.extrude(s["finish"], (0, 0, (a + c) / 2), [points], abs(c - a), "z")


def build(b, s, cuts, boxes):
    """Retain one logical hole per mate, even when the gap crosses the connector."""
    _, depth, h = s["size"]
    xs, levels, half = _segments(s)
    notches = [[] for _ in levels]
    holes = {-1: [], 1: []}
    for (x, _, width, _), loop in zip(boxes, cuts[1:], strict=True):
        need(abs(x) + width / 2 < xs[-1] - EPS, "aperture crosses panel return")
        need(
            all(abs(x - a) > width / 2 + half + EPS for a in xs[1:-1]),
            "split vertical step crosses aperture",
        )
        i = next(i for i, end in enumerate(xs[1:]) if x < end)
        z = levels[i]
        lo, hi = min(y for _, y in loop), max(y for _, y in loop)
        if hi < z - half - EPS:
            holes[-1].append(loop)
        elif lo > z + half + EPS:
            holes[1].append(loop)
        else:
            need(lo < z - half - EPS and hi > z + half + EPS, "split grazes aperture edge")
            notches[i].append((x, loop))

    for side in (-1, 1):
        outline = [(xs[0], side * h / 2)]
        x = xs[0]
        for i, height in enumerate(levels):
            z = height + side * half
            outline.append((x, z))
            for _, loop in sorted(notches[i]):
                outline.extend(_notch(loop, z, side))
            # An upward step puts the upper profile to the left of the nominal riser.
            x = xs[i + 1]
            if i + 1 < len(levels):
                x -= side * math.copysign(half, levels[i + 1] - height)
            outline.append((x, z))
        outline.append((xs[-1], side * h / 2))
        b.extrude(s["finish"], (0, 0, 0), [outline, *holes[side]], depth)
        _returns(b, s, side, levels, half)

    # Use the same no-print check as through holes, including the vertical risers.
    for i, z in enumerate(levels):
        x, end = xs[i : i + 2]
        boxes.append(((x + end) / 2, z, end - x + 2 * half, 2 * half))
        if i:
            other = levels[i - 1]
            boxes.append((x, (z + other) / 2, 2 * half, abs(z - other) + 2 * half))

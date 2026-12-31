"""Compact original single-stroke legends. Paths on a 7 x 11 grid, Y up."""

import math
from functools import lru_cache

GLYPHS = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./",
        [
            "003A60 1555",
            "000A5A69565505 5564615000",
            "695A1A0901105061",
            "000A4A68524000",
            "6A0A000060 0555",
            "000A6A 0555",
            "695A1A09011050616434",
            "000A 606A 0565",
            "1A5A 3A30 1050",
            "6A61501001",
            "000A 046A 2460",
            "0A0060",
            "000A346A60",
            "000A606A",
            "105061695A1A090110",
            "000A5A69665505",
            "105061695A1A090110 3260",
            "000A5A69665505 3560",
            "695A1A090615556461501001",
            "0A6A 3A30",
            "0A011050616A",
            "0A306A",
            "0A1035506A",
            "006A 0A60",
            "0A356A 3530",
            "0A6A0060",
            "105061695A1A090110 0268",
            "183A30 1050",
            "091A5A69670060",
            "0A6A35556461501001",
            "505A0363",
            "6A0A06566461501001",
            "695A1A090110506164551505",
            "0A6A20",
            "155566695A1A09061504011050616455",
            "01105061695A1A0906155565",
            "0565",
            "3031",
            "006A",
        ],
        strict=True,
    )
)


# The compact Type-C legend has three lower-case letters. The descenders
# and polarity signs stay within the existing cap-height clearance box.
GLYPHS.update(
    {
        "y": "0733 673201",
        "p": "00075766635202",
        "e": "03636556160501105061",
        "_": "0060",
        "+": "0565 3238",
    }
)


def validate_text(text):
    """Only engrave glyphs understood by the offline lettering renderer."""
    if not isinstance(text, str) or not text.strip() or len(text) > 64:
        raise ValueError("invalid legend")
    for char in text:
        if char != " " and char not in GLYPHS:
            raise ValueError(f"unsupported label character {char!r}")


def print_text(b, m, text, c, h, face):
    validate_text(text)
    if face not in ("top", "front") or h <= 0:
        raise ValueError("invalid legend")
    for j, char in enumerate(text):
        if char == " ":
            continue
        level = 0
        for stroke in GLYPHS[char].split():
            path = [
                (int(x, 16) * 0.09 - 0.27, int(y, 16) * 0.09 - 0.45)
                for x, y in zip(stroke[::2], stroke[1::2])
            ]
            for (x, y), (u, v) in zip(path, path[1:]):
                length = math.hypot(u - x, v - y)
                if not length:
                    continue
                dx, dy = (u - x) / length * 0.066, (v - y) / length * 0.066
                poly = [
                    (
                        h * (a + s * dx - t * dy + 0.82 * (j - (len(text) - 1) / 2)),
                        h * (d + s * dy + t * dx),
                    )
                    for a, d, s, t in [
                        (x, y, -0.45, -1),
                        (u, v, 0.45, -1),
                        (u, v, 0.45, 1),
                        (x, y, -0.45, 1),
                    ]
                ]
                # Layer stroke faces by microns so two coincident caps cannot
                # cancel at a junction in the path tracer.
                level += 1
                if face == "front":
                    b.extrude(m, (c[0], c[1] - 0.0025 * level, c[2]), [poly], 0.015 + 0.005 * level, "y")
                else:
                    b.extrude(
                        m,
                        (c[0], c[1], c[2] - 0.00025 * (level - 1)),
                        [poly],
                        0.015 - 0.0005 * (level - 1),
                        "z",
                    )


# Original rounded lettering. Each glyph is the planar union of its strokes.
# No font installation, image texture or z-stacked caps are required.
def _paths(char):
    def arc(x, y, rx, ry, a, b, steps=6):
        return [
            (x + rx * math.cos(t), y + ry * math.sin(t))
            for i in range(steps + 1)
            for t in [math.radians(a + (b - a) * i / steps)]
        ]

    def round_bowl(cy):
        return (
            [(-0.26, cy + 0.217), (0.054, cy + 0.217)]
            + arc(0.054, cy, 0.211, 0.217, 90, -90, 9)[1:]
            + [(-0.26, cy - 0.217)]
        )

    if char == "C":
        return [arc(0, 0.175, 0.26, 0.26, 26, 180, 8) + arc(0, -0.175, 0.26, 0.26, 180, 334, 8)]
    if char == "U":
        return [[(-0.26, 0.435)] + arc(0, -0.175, 0.26, 0.26, 180, 360, 9) + [(0.26, 0.435)]]
    if char in "BPR":
        parts = [[(-0.26, -0.435), (-0.26, 0.435)], round_bowl(0.217)]
        if char == "B":
            parts.append(round_bowl(-0.217))
        elif char == "R":
            parts.append([(0.014, 0), (0.269, -0.435)])
        return parts
    if char == "S":
        return [arc(0, 0.23, 0.246, 0.203, 32, 254, 11) + arc(0, -0.23, 0.251, 0.203, 74, -148, 11)]
    if char == "M":
        return [[(-0.278, -0.435), (-0.278, 0.435), (0, -0.106), (0.278, 0.435), (0.278, -0.435)]]
    if char == "A":
        return [
            [(-0.284, -0.435), (-0.01, 0.435), (0.01, 0.435), (0.284, -0.435)],
            [(-0.197, -0.18), (0.197, -0.18)],
        ]
    if char == "1":
        return [[(-0.147, 0.29), (0.04, 0.435), (0.04, -0.435)]]
    if char == "2":
        return [
            arc(0, 0.224, 0.241, 0.211, 164, -38, 9)
            + [(-0.236, -0.394), (-0.236, -0.435), (0.262, -0.435)]
        ]
    if char == "3":
        return [
            [(-0.226, 0.435), (0.218, 0.435), (-0.04, 0.078)]
            + arc(0.001, -0.179, 0.254, 0.256, 90, -146, 12)
        ]
    if char == "4":
        return [[(0.092, 0.435), (-0.267, -0.142), (0.287, -0.142)], [(0.158, 0.105), (0.158, -0.435)]]
    if char == "y":
        return [
            [(-0.24, 0.22), (0, -0.23)],
            [(0.24, 0.22), (-0.065, -0.36), (-0.14, -0.43), (-0.24, -0.43)],
        ]
    if char == "p":
        return [[(-0.22, -0.43), (-0.22, 0.22)], arc(0.01, -0.015, 0.23, 0.235, -180, 180, 21)]
    if char == "e":
        return [[(-0.23, -0.045)] + arc(0, -0.045, 0.23, 0.265, 0, 315, 19)]
    if char == "-":
        return [[(-0.184, 0), (0.184, 0)]]
    return [
        [
            (int(x, 16) * 0.088 - 0.264, int(y, 16) * 0.086 - 0.43)
            for x, y in zip(stroke[::2], stroke[1::2])
        ]
        for stroke in GLYPHS[char].split()
    ]


def _strokes(char):
    r = 0.060
    for line in _paths(char):
        for a, c in zip(line, line[1:]):
            dx, dy = c[0] - a[0], c[1] - a[1]
            length = math.hypot(dx, dy)
            if length < 1e-7:
                continue
            nx, ny = -dy * r / length, dx * r / length
            yield [(x + nx * sign, y + ny * sign) for (x, y), sign in ((a, 1), (c, 1), (c, -1), (a, -1))]
        for x, y in line:
            yield [
                (x + r * math.cos(i * math.pi / 5), y + r * math.sin(i * math.pi / 5)) for i in range(10)
            ]


def _union(polys):
    # Vertical decomposition of convex strokes. Include every crossing so that
    # interval endpoints cannot swap order inside a trapezoid.
    events = set()
    contours = []
    for poly in polys:
        edges = []
        for (x, y), (u, v) in zip(poly, poly[1:] + poly[:1]):
            events.add(round(x, 8))
            if abs(x - u) < 1e-9:
                continue
            m = (v - y) / (u - x)
            edges.append((min(x, u), max(x, u), m, y - m * x))
        contours.append(edges)
    flat = [e for loop in contours for e in loop]
    for i, (x, u, m, b) in enumerate(flat):
        for y, v, n, c in flat[:i]:
            if abs(m - n) < 1e-9 or x >= v or y >= u:
                continue
            t = (c - b) / (m - n)
            if max(x, y) < t < min(u, v):
                events.add(round(t, 8))
    cuts = sorted(events)
    spans = []
    for left, right in zip(cuts, cuts[1:]):
        t = (left + right) * 0.5
        intervals = []
        for loop in contours:
            hits = sorted((m * t + b, m, b) for x, u, m, b in loop if x < t < u)
            if len(hits) == 2:
                intervals.append((hits[0], hits[1]))
        merged = []
        for lo, hi in sorted(intervals):
            if merged and lo[0] <= merged[-1][1][0] + 1e-8:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
            else:
                merged.append((lo, hi))
        for (_, a, b), (_, c, d) in merged:
            if spans and spans[-1][1:] == (left, a, b, c, d):
                spans[-1] = (spans[-1][0], right, a, b, c, d)
            else:
                spans.append((left, right, a, b, c, d))
    for x, u, a, b, c, d in spans:
        yield ((x, a * x + b), (u, a * u + b), (u, c * u + d), (x, c * x + d))


def outline(text, h):
    validate_text(text)
    quads = []
    advance = [0.372 if char == " " else 0.816 if char in "WM" else 0.748 for char in text]
    cursor = -sum(advance) / 2
    for char, step in zip(text, advance):
        if char != " ":
            for poly in glyph(char):
                quads.append(tuple(((x + cursor + step / 2) * h, y * h) for x, y in poly))
        cursor += step
    return tuple(quads)


@lru_cache(maxsize=len(GLYPHS))
def glyph(char):
    return tuple(_union(_strokes(char)))


def decal(quads):
    points, faces = [], []
    for poly in quads:
        base = len(points)
        points.extend((x, y, 0) for x, y in poly)
        if poly[2][1] > poly[1][1] + 1e-7:
            faces.append((base, base + 1, base + 2))
        if poly[3][1] > poly[0][1] + 1e-7:
            faces.append((base, base + 2, base + 3))
    return points, faces

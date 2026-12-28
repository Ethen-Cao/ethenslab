"""Panel sockets and mating shells. Coordinates describe this proxy, not a pinout."""

from kit import need, rect

# Width, height, blade columns, row heights. X right, Z up, outside along -Y.
_LAYOUT = {
    "amp_left": (32, 19, (-9, -3, 3, 9), (2, -3.8)),
    "amp_split": (62, 20, (-25, -20, -16, -12, *[i * 3.1 - 2.7 for i in range(10)]), (2.2, -3.8)),
    "amp_bank": (34, 18, tuple((i - 3.5) * 3.8 for i in range(8)), (1.9, -3.6)),
    "amp_small": (24, 15, (-7.2, -2.4, 2.4, 7.2), (1.4, -3.2)),
}
_FRONT, _BACK, _TIP, _EXIT = 10, 9, 6.5, 23


def _layout(spec):
    need(isinstance(spec, str) and spec in _LAYOUT, "unknown amplifier header")
    return _LAYOUT[spec]


def pins(spec):
    """Tip centres for the unrotated front view. Upper row first, left to right."""
    _, _, columns, rows = _layout(spec)
    return [(x, -_TIP, z) for z in rows for x in columns]


def exits(spec):
    """Wire jacket starts on the outer face of the matching fully seated plug."""
    return [(x, -_EXIT, z) for x, _, z in pins(spec)]


def _cavities(spec):
    """Left and right limits, floor, shoulder and asymmetric roof slots."""
    if spec == "amp_split":
        return [
            (-29.7, -6.3, -8.65, 5.3, [(-27.8, -25.7), (-23.8, -18.6), (-16.8, -10.9), (-9.2, -7.5)]),
            (
                -5.1,
                29.7,
                -8.65,
                5.3,
                [(-3.9, -1.1), (0.8, 3.0), (6.1, 11.3), (13.6, 18.1), (22.5, 25.4), (27.2, 28.6)],
            ),
        ]
    w, h, *_ = _layout(spec)
    slot = w / 2 - 4.2
    return [
        (
            -w / 2 + 1.25,
            w / 2 - 1.25,
            -h / 2 + 1.25,
            h / 2 - 3.3,
            [(-slot, -slot + 2.35), (-2.4, 2.4), (slot - 2.35, slot)],
        )
    ]


def _mouth(left, right, floor, shoulder, slots, ceiling):
    """Keying profile with a pair of shallow rails on the socket floor."""
    path = [(left, floor + 0.48), (left + 0.48, floor)]
    for x in (left + 3.55, right - 3.55):
        path.extend(
            [(x - 0.73, floor), (x - 0.47, floor + 0.45), (x + 0.47, floor + 0.45), (x + 0.73, floor)]
        )
    path.extend([(right - 0.48, floor), (right, floor + 0.48), (right, shoulder)])
    for lo, hi in reversed(slots):
        path.extend(
            [
                (hi + 0.2, shoulder),
                (hi, shoulder + 0.2),
                (hi, ceiling - 0.25),
                (hi - 0.25, ceiling),
                (lo + 0.25, ceiling),
                (lo, ceiling - 0.25),
                (lo, shoulder + 0.2),
                (lo - 0.2, shoulder),
            ]
        )
    return path + [(left, shoulder)]


def _blade(b, center, wide, lod):
    x, y, z = center
    w, t = (2, 0.60) if wide else (1.45, 0.44)
    half = w / 2
    # Sheared corners at the free end of each stamped contact.
    profile = [
        (-half, 0),
        (-half, y + 0.5),
        (-half + 0.2, y),
        (half - 0.2, y),
        (half, y + 0.5),
        (half, 0),
    ]
    b.extrude("silver", (x, 0, z), [profile], t, "z")
    if lod == 2:
        # Raised retention tongue near the fixed end.
        b.box("satin", (x, -1.66, z + t / 2 + 0.055), (w * 0.52, 1.68, 0.11), 0.12, 0.035)


def build(b, spec, lod):
    """Build a single board-side aperture. Individual pins are not extra ports."""
    p = spec["parameters"]
    key = p.get("profile")
    w, h, *_ = _layout(key)
    need(
        p.keys() == {"profile"}
        and not spec.get("ports")
        and not spec.get("holes")
        and spec["cutout"] == [w + 0.6, h + 0.6]
        and spec["depth"] == [_FRONT, _BACK],
        "invalid amplifier header specification",
    )
    split = key == "amp_split"
    colour = "shellWhite" if split else "shellBlack"
    b.extrude(colour, (0, _BACK / 2, 0), [rect(w, h, r=1.05)], _BACK)
    cavities = _cavities(key)
    holes = [_mouth(*cavity, h / 2 - 1.23) for cavity in cavities]
    # Short lock windows above the mating shoulders, well clear of the main cavity.
    if lod and split:
        holes += [rect(1.94, 1.85, x, 7.35, 0.23) for x in (4.55, 20.3)]
    if lod and not split:
        holes += [rect(1.86, 1.02, sign * 4.25, h / 2 - 1.56, 0.12) for sign in (-1, 1)]
    lip = 0.34 if lod else 0
    outer = rect(w, h, r=1.05)
    b.extrude(colour, (0, -(_FRONT - lip) / 2, 0), [outer, *holes], _FRONT - lip)
    if lip:
        # Outer lead-in on the face; the through slots keep their full section.
        smaller = rect(w - 0.44, h - 0.44, r=0.83)
        b.add(
            colour,
            (0, -_FRONT + lip / 2, 0),
            "rim",
            (tuple(outer), tuple(smaller), tuple(map(tuple, holes)), lip),
            "y",
        )
    for pt in pins(key):
        _blade(b, pt, key == "amp_left" or (split and pt[0] < -6), lod)
    if lod:
        for left, right, *_ in cavities:
            for x in (left + 0.32, right - 0.32):
                b.box(colour, (x, -4.65, -0.75), (0.64, 9.3, 0.48), 0.16, 0.08)


def _latch(b, material, top, lod):
    """Cantilever with ramped latch, side cheeks and a ribbed release pad."""
    for sign in (-1, 1):
        b.box(material, (sign * 4.57, -16.36, top + 1.08), (0.75, 7.8, 2.16), 0.2, 0.08)
    b.box(material, (0, -12.62, top + 0.52), (6.2, 1.44, 1.04), 0.22, 0.10)
    b.box(material, (0, -16.46, top + 1.46), (6.2, 9.12, 0.84), 0.34, 0.14)
    b.extrude(
        material,
        (0, 0, top + 1.88),
        [[(0, -15.2), (0, -12.15), (-0.86, -13.93), (-0.86, -15.2)]],
        4.54,
        "x",
    )
    if lod:
        for y in (-17.38, -18.18, -18.98, -19.78, -20.58):
            b.box(material, (0, y, top + 2.03), (5.65, 0.37, 0.30), 0.13, 0.075)


def build_plug(b, s, lod):
    """Mating shell with per-wire strain relief. Datum is the panel, not the nose."""
    key = s.get("spec")
    w, h, *_ = _layout(key)
    need(
        s.keys() <= {"type", "kind", "spec", "rear", "roll"}
        and s.get("type") == "component"
        and s.get("kind") == "ampPlug"
        and type(s.get("rear", False)) is bool
        and type(s.get("roll", 0)) is int
        and s.get("roll", 0) in (0, 90, 180, 270)
        and type(lod) is int
        and 0 <= lod <= 2,
        "invalid amplifier plug",
    )
    b.roll, b.reverse = s.get("roll", 0), s.get("rear", False)
    material = "shellWhite" if key == "amp_split" else "shellBlack"
    # One nose per chamber. The blades terminate 0.5 mm behind the nose plane.
    for left, right, floor, upper, _ in _cavities(key):
        nose = rect(right - left - 1.85, upper - floor - 1.65, r=0.50)
        b.extrude(material, ((left + right) / 2, -8.62, (floor + upper) / 2), [nose], 3.24)
    b.extrude(material, (0, -10.97, 0), [rect(w - 0.55, h - 0.55, r=0.93)], 1.46)
    top, bottom = h / 2 - 3.35, -h / 2 + 1.1
    center = (top + bottom) / 2
    b.extrude(material, (0, -16.50, center), [rect(w - 2.2, top - bottom, r=0.85)], 9.60)
    _latch(b, material, top, lod)
    if lod:
        for sign in (-1, 1):
            for y in (-14.22, -16.16, -18.1, -20.04):
                b.box(
                    material,
                    (sign * (w / 2 - 0.82), y, center),
                    (0.56, 0.93, top - bottom - 2.6),
                    0.16,
                    0.09,
                )
    # A dark backing at each opening meets the insulation at y = -23.
    wells = []
    for x, _, z in exits(key):
        size = 3.49 if key == "amp_left" else 2.68
        wells.append(rect(size, size, x, z))
        b.cyl("resin", (x, -22.15, z), size - 0.20, 1.70, "y", sides=24 if lod else 12)
    frame = rect(w - 1.6, top - bottom + 0.65, 0, center, r=0.69)
    b.extrude(material, (0, -22.15, 0), [frame, *wells], 1.7)

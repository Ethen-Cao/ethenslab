"""Board headers for a stacked vehicle panel, in mm. All pin sites are illustrative."""

from kit import need, rect


def _wall(b, material, front, width, height, holes, lod):
    """Moulded mouth, front lip and through keyways. Each hole follows the full depth."""
    lip = 0.23 if lod else 0
    outer = rect(width, height, r=0.76)
    b.extrude(material, (0, -(front - lip) / 2, 0), [outer, *holes], front - lip)
    if lip:
        edge = rect(width - 0.24, height - 0.24, r=0.64)
        b.extrude(material, (0, -front + lip / 2, 0), [edge, *holes], lip)


def _contact(b, x, z, reach, lod, blade=False):
    w, h, finish = (2.65, 0.72, "satin") if blade else (0.64, 0.64, "gold")
    bevel = 0.12 if lod else 0
    b.box(finish, (x, -reach / 2, z), (w, reach, h), 0.16 if lod else 0, bevel)


def _dual(b, front, lod):
    # Guide recesses are above the 51 x 8.4 mating envelope. The lower step
    # of the top rail carries the locking tongue behind the central slot.
    guides = [rect(2.36, 2.12, x, 4.98, 0.2) for x in (-22, -14, -10, 0, 10, 14, 22)]
    _wall(b, "codeBlack", front, 54, 14, [rect(51, 8.4, 0, -1.2, 0.33), *guides], lod)
    if lod:
        b.extrude(
            "black", (0, 0, 0), [[(-3.92, -4.6), (-4.8, -3.4), (-4.8, -2.6), (-3.92, -2.6)]], 1.68, "x"
        )
    for x in range(20):
        for z in (0.6, -2.6):
            _contact(b, (x - 9.5) * 2.4, z, 5.5, lod)


def _mixed(b, front, lod):
    # Different blade and signal sections, with the two polarising shoulders
    # cut directly into the outline of the mating cavity.
    cavity = [
        (-14.5, -6.9),
        (14.5, -6.9),
        (14.5, 6.9),
        (12, 6.9),
        (12, 4.5),
        (6.2, 4.5),
        (6.2, 6.9),
        (-6.2, 6.9),
        (-6.2, 4.5),
        (-12, 4.5),
        (-12, 6.9),
        (-14.5, 6.9),
    ]
    slots = [rect(4.25, 1.65, x, 6.45, 0.24) for x in (-9.1, 9.1)]
    _wall(b, "codeBlack", front, 32, 17, [cavity, *slots], lod)
    b.extrude("black", (0, -1, 0), [rect(0.82, 13.8)], 2)
    for i in range(4):
        _contact(b, -12.4 + i * 3.5, -2.8, 6.82, lod, blade=True)
        for z in (-2.8, 1.4):
            _contact(b, 2.35 + i * 3.5, z, 6.24, lod)
    if lod == 2:
        b.extrude(
            "black", (0, 0, 0), [[(-6.9, -4.8), (-5.35, -4.8), (-5.35, -3.4), (-6.9, -2.3)]], 6.8, "x"
        )
        for x in (-10, 10):
            b.box("resin", (x, -4, -6.58), (1.35, 8, 0.64), 0.14, 0.055)


def _shielded(b, finish, front, back, lod):
    # Open metal jacket with separate folded straps down each side. The
    # insulating core extends beyond the shield at the mating face.
    b.extrude("resin", (0, back / 2, 0), [rect(11.2, 13.3, r=0.76)], back)
    _wall(b, finish, front, 11.2, 13.3, [rect(9.05, 11.1, r=0.32)], lod)
    top = 6.825
    for sign in (-1, 1):
        b.box("satin", (0, 2.25, sign * top), (11.2, 13.5, 0.35), 0.2, 0.06)
        apertures = [rect(3, 3.7, 0, -3.5, 0.15), rect(1.8, 3.7, -3.4, -3.5, 0.15)] if lod else []
        b.extrude("silver", (sign * 5.8, 2.25, 0), [rect(14, 13.5, r=0.3), *apertures], 0.4, "x")
        if lod:
            # Tabs sit flush against the inner edge of the shield slots.
            for z, h in ((0, 2.6), (3.4, 1.4)):
                b.box("nickel", (sign * 5.835, 0.02, z), (0.33, 1.16, h), 0.06, 0.02)
        b.box(finish, (sign * 2.45, -2.41, 4.28), (0.96, 4.82, 2.54), 0.16, 0.07)
    b.extrude("black", (0, -0.38, -1.18), [rect(6.88, 5.7, r=0.55)], 0.76)
    for x in (-1.48, 1.48):
        for z in (-2.5, 0.14):
            b.box("turned", (x, -2.11, z), (0.74, 2.7, 0.52), 0.16, 0.08)


# Two staggered rows, with the blade terminals below the narrow pins.
def _stacked(b, front, lod):
    cavity = [
        (-14.65, -7),
        (14.65, -7),
        (14.65, 7),
        (12.7, 7),
        (12.7, 4.35),
        (5, 4.35),
        (5, 7),
        (-5, 7),
        (-5, 4.35),
        (-12.7, 4.35),
        (-12.7, 7),
        (-14.65, 7),
    ]
    _wall(b, "codeBlack", front, 32, 17, [cavity], lod)
    for n in range(8):
        _contact(b, (n - 3.5) * 2.84, 0.42, 6.04, lod)
    for n in range(4):
        _contact(b, (n - 1.5) * 5.68, -3.36, 6.77, lod, True)
    for side in (-1, 1):
        b.box("black", (side * 8.85, -front * 0.5, 4.16), (7.56, front - 0.35, 0.38), 0.12, 0.064)
        b.box("black", (side * 11.98, -2.91, -6.79), (1.28, 5.8, 0.42), 0.12, 0.05)


def _keyed(b, finish, front, back, lod):
    b.extrude("resin", (0, back / 2, 0), [rect(11.2, 13.3, r=0.76)], back)
    shift = 0.78
    opening = [
        (-4.63, -5.92),
        (4.63, -5.92),
        (4.63, -3.66 + shift),
        (3.49, -3.66 + shift),
        (3.49, 0.60 + shift),
        (4.63, 0.60 + shift),
        (4.63, 5.91),
        (2.77, 5.91),
        (2.77, 3.52),
        (1.72, 3.52),
        (1.72, 5.03),
        (-1.72, 5.03),
        (-1.72, 3.52),
        (-2.77, 3.52),
        (-2.77, 5.91),
        (-4.63, 5.91),
        (-4.63, 0.60),
        (-3.49, 0.60),
        (-3.49, -3.66),
        (-4.63, -3.66),
    ]
    _wall(b, finish, front, 11.2, 13.3, [opening], lod)
    for sign in (-1, 1):
        b.box("satin", (0, 3.68, sign * 6.825), (11.2, 10.62, 0.35), 0.18, 0.045)
        b.extrude(
            "silver",
            (sign * 5.8, 2.25, 0),
            [rect(14, 13.5, r=0.3), rect(3, 3.7, 0, -3.5, 0.15)],
            0.4,
            "x",
        )
        b.box("nickel", (sign * 3.33, -1.72, -1.24), (0.32, 3.42, 2.52), 0.12, 0.035)
        b.box("black", (sign * 1.13, -0.31, -1.32), (1.70, 0.62, 5.28), 0.17, 0.04)
        for z in (-2.37, -0.33):
            b.box("turned", (sign * 1.13, -1.89, z), (0.48, 2.54, 0.45), 0.096, 0.038)


# Distance from the centre to the lower polarising rib in the mating view.
# The colour/key combinations are concept variants, not manufacturer codes.
_KEY_X = {"shellBlue": -3.5, "shellBlack": 0, "shellBerry": 3.5}


def _keyed_eight(b, finish, front, lod):
    k = _KEY_X[finish]
    opening = [
        (-6.8, -7.7),
        (k - 1, -7.7),
        (k - 1, -5.85),
        (k + 1, -5.85),
        (k + 1, -7.7),
        (6.8, -7.7),
        (6.8, 3.6),
        (5.8, 3.6),
        (5.8, 4.75),
        (6.8, 4.75),
        (6.8, 6.65),
        (5.75, 7.7),
        (3.22, 7.7),
        (3.22, 5.72),
        (2.12, 5.72),
        (2.12, 7.7),
        (-2.12, 7.7),
        (-2.12, 5.72),
        (-3.22, 5.72),
        (-3.22, 7.7),
        (-5.75, 7.7),
        (-6.8, 6.65),
        (-6.8, 4.75),
        (-5.8, 4.75),
        (-5.8, 3.6),
        (-6.8, 3.6),
    ]
    _wall(b, finish, front, 16, 18, [opening], lod)
    b.extrude("black", (0, -0.4, -0.6), [rect(11.8, 6.7, r=0.65)], 0.8)
    for x in (-4.35, -1.45, 1.45, 4.35):
        for z in (-2.3, 1.1):
            b.box("satin", (x, -2.15, z), (0.86, 2.7, 0.78), 0.16 if lod else 0, 0.1 if lod else 0)
    if lod:
        # Ramp between the twin upper guides, clear of both terminal rows.
        ramp = [(-7.7, -4.28), (-6.55, -2.75), (-6.55, -1.8), (-7.7, -1.8)]
        b.extrude(finish, (0, 0, 0), [ramp], 3.45, "x")
    if lod == 2:
        for side in (-1, 1):
            b.box(finish, (side * 6.46, -2.62, -4.4), (0.68, 5.24, 1.34), 0.13, 0.055)


def _recessed(b, finish, front, lod):
    # A shared guide hood around a deeply set, shielded oblong jack. No bus
    # assignment or electrical pin count can be derived from this appearance.
    mouth = [
        (-6.92, -5.38),
        (6.92, -5.38),
        (6.92, 2.6),
        (3.2, 2.6),
        (3.2, 4.58),
        (-3.2, 4.58),
        (-3.2, 2.6),
        (-6.92, 2.6),
    ]
    _wall(b, finish, front, 16, 13, [mouth], lod)
    b.extrude(finish, (0, -2.3, 3.62), [rect(4.2, 1.92)], 4.6)
    b.extrude("steel", (0, -0.8, -0.94), [rect(9.68, 3.68, r=1.82)], 1.6)
    b.extrude(
        "satin",
        (0, -2.93, -0.94),
        [rect(9.68, 3.68, r=1.82), rect(9.06, 3.06, r=1.51)],
        2.66,
    )
    b.box("black", (0, -2.39, -0.94), (7.4, 1.58, 0.64), 0.23, 0.09)
    if lod:
        for sign in (-1, 1):
            b.box("nickel", (sign * 6.66, -3.45, -1.33), (0.52, 6.9, 3.76), 0.14, 0.05)
            b.box(finish, (sign * 2.63, -3.92, -5.18), (0.47, 7.84, 0.4), 0.13, 0.06)


def build(b, spec, lod):
    p = spec["parameters"]
    style = p.get("style")
    finish = p.get("finish")
    variants = {
        "stacked": (32, 17, 9, (None,)),
        "keyed": (12, 14, 5, ("codeGray",)),
        "keyed8": (16, 18, 6, tuple(_KEY_X)),
        "mixed": (32, 17, 9, (None,)),
        "dual": (54, 14, 8, (None,)),
        "shielded": (12, 14, 5, ("codeBlack", "codeGray")),
        "recessed": (16, 13, 8, ("codeBlack", "codeWhite")),
    }
    need(isinstance(style, str) and style in variants, "invalid vehicle header style")
    width, height, front, finishes = variants[style]
    need(
        p.keys() == ({"style"} if finish is None else {"style", "finish"})
        and finish in finishes
        and not spec.get("ports")
        and not spec.get("holes")
        and spec["depth"] == [front, 9]
        and spec["cutout"] == [width + 0.4, height + 0.4],
        "invalid vehicle header specification",
    )
    if style == "keyed":
        _keyed(b, finish, front, spec["depth"][1], lod)
        return
    if style == "shielded":
        _shielded(b, finish, front, spec["depth"][1], lod)
        return
    b.extrude("resin", (0, 4.5, 0), [rect(width, height, r=0.76)], 9)
    if style == "keyed8":
        _keyed_eight(b, finish, front, lod)
    elif style == "mixed":
        _mixed(b, front, lod)
    elif style == "stacked":
        _stacked(b, front, lod)
    elif style == "dual":
        _dual(b, front, lod)
    else:
        _recessed(b, finish, front, lod)

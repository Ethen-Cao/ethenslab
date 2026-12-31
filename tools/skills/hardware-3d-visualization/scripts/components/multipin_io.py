"""Illustrative D-sub, diagnostic socket and mixed pin/blade headers in local mm."""

from kit import circle, need, rect


# Number of sites per row, horizontal pitch, row pitch, extra shell width.
_PATTERNS = {
    "de9": ((5, 4), 2.74, 2.84, 0),
    "db25": ((13, 12), 2.74, 2.84, 22),
    "hd15": ((5, 5, 5), 2.28, 1.96, 0),
}


def _d_outline(width, height, inset):
    # The stamped shoulder tapers toward -Z. Inset profiles share a centreline.
    return [
        (x * (0.5 * width - (0.5 - z / height) * 1.35 - inset) / (0.5 * width - inset), z)
        for x, z in rect(width - 2 * inset, height - 2 * inset, r=1.55 - inset)
    ]


def _dsub(b, spec, p, lod):
    need(
        p.keys() == {"style", "pattern", "gender"}
        and isinstance(p["pattern"], str)
        and p["pattern"] in _PATTERNS
        and p["gender"] in ("male", "female"),
        "invalid D-sub pattern or gender",
    )
    rows, pitch, step, extra = _PATTERNS[p["pattern"]]
    holes = [[sign * (12.5 + extra / 2), 0, 3.1] for sign in (-1, 1)]
    need(spec.get("holes") == holes, "D-sub jackscrew centres differ from flange holes")
    b.extrude("resin", (0, 4.4, 0), [rect(18.2 + extra, 9.8, r=1.12)], 8.8)
    b.extrude(
        "satin",
        (0, -0.6, 0),
        [rect(31 + extra, 12.5, r=1.75), *[circle(d, 24, x, z) for x, z, d in holes]],
        1.2,
    )
    for x, z, _ in holes:
        b.extrude("nickel", (x, -3.8, z), [circle(5.36, 6), circle(2.45, 24)], 5.2)
        if lod == 2:
            b.turn("silver", (x, 0, z), [(4.53, 6.4), (4.26, 6.59), (2.68, 6.59), (2.48, 6.4)])

    def outline(inset):
        return _d_outline(16.4 + extra, 8.8, inset)

    b.extrude("silver", (0, -3.95, 0), [outline(0), outline(0.42)], 5.5)
    b.extrude("turned", (0, -6.85, 0), [outline(0.04), outline(0.48)], 0.3)
    mask = "blue" if p["pattern"] == "hd15" else "black"
    sites = [
        (
            pitch * (i - (count - 1) / 2) + (0.78 if len(rows) == 3 and j == 1 else 0),
            step * ((len(rows) - 1) / 2 - j),
        )
        for j, count in enumerate(rows)
        for i in range(count)
    ]
    if p["gender"] == "male":
        b.extrude(mask, (0, -1.78, 0), [outline(0.55)], 1.16)
        if lod:
            profile = [(0.99, 2.36), (0.99, 6.05), (0.75, 6.31), (0.43, 6.43), (0, 6.43), (0, 2.36)]
            for x, z in sites:
                b.turn("gold", (x, 0, z), profile, sides=24)
    else:
        # Keep real holes in the carrier. Slightly undersized ferrules avoid a
        # circular solid intersecting a polygonal cut of the same diameter.
        b.extrude(mask, (0, -3.9, 0), [outline(0.55), *[circle(1.43, 16, x, z) for x, z in sites]], 5.4)
        if lod:
            for x, z in sites:
                b.turn(
                    "gold",
                    (x, 0, z),
                    [(1.37, 1.2), (1.37, 6.54), (1.22, 6.67), (1.09, 6.67), (0.88, 6.48), (0.88, 1.2)],
                    sides=20,
                )


def _obd16(b, spec, p, lod):
    """One polarised panel socket. The two rows are cavities, not separate ports."""
    need(
        p.keys() == {"style"} and not spec.get("holes") and not spec.get("ports"),
        "invalid diagnostic socket layout",
    )
    # A moulded flange sits on the mounting plane. Only the tail passes the panel.
    b.extrude("resin", (0, 8, 0), [rect(40, 18, r=1.4)], 16)
    b.extrude("black", (0, -0.8, 0), [rect(46, 21.4, r=2.1)], 1.6)

    def outline(inset):
        # Wider at +Z. Maintain the same taper at the recessed insert and rim.
        return [
            (x * (1 + 0.009 * z), z) for x, z in rect(37.4 - 2 * inset, 16.6 - 2 * inset, r=1.65 - inset)
        ]

    sites = [(4 * (i - 3.5), z) for z in (4.3, -4.3) for i in range(8)]
    keyway = rect(30, 2.2, r=0.32)
    cavities = [rect(2.46, 1.66, x, z) for x, z in sites]
    b.extrude("codeBlack", (0, -4, 0), [outline(0), outline(0.95)], 4.8)
    b.extrude("resin", (0, -3.64, 0), [outline(0.95), keyway, *cavities], 4.08)
    if lod == 2:
        # Shallow wider entries ahead of the recessed female contacts.
        entries = [rect(2.9, 2.1, x, z) for x, z in sites]
        b.extrude("resin", (0, -5.84, 0), [outline(1.05), keyway, *entries], 0.32)
    if lod:
        for x, z in sites:
            b.extrude("nickel", (x, -3.28, z), [rect(2.32, 1.52), rect(1.89, 0.98)], 3.36)


_MIXED_KEYS = {
    "A": (-9.5, "codeBlack"),
    "B": (-3.5, "codeWhite"),
    "C": (3.5, "codeBlue"),
    "D": (9.5, "codeViolet"),
}


def _mixed(b, spec, p, lod):
    need(
        {"style", "rows", "signalPins", "powerBlades"}
        <= p.keys()
        <= {"style", "rows", "signalPins", "powerBlades", "key"}
        and all(type(p[k]) is int for k in ("rows", "signalPins", "powerBlades")),
        "invalid ECU pin count",
    )
    key = p.get("key")
    need(key is None or (isinstance(key, str) and key in _MIXED_KEYS), "invalid ECU keying code")
    rows, signals, blades = p["rows"], p["signalPins"], p["powerBlades"]
    need(
        2 <= rows <= 4
        and 4 <= signals <= 120 - blades
        and signals % rows == 0
        and blades in (2, 4)
        and not spec.get("holes"),
        "invalid ECU pin layout",
    )
    cols = signals // rows
    w = 2 * cols + 16
    b.extrude("resin", (0, 4.5, 0), [rect(w, 15, r=1.34)], 9)
    b.extrude("black", (0, -0.75, 0), [rect(w + 3.4, 18.2, r=1.92)], 1.5)

    def windows(inset):
        return [
            rect(w - 14 + 2 * inset, 10.4 + 2 * inset, r=0.48),
            *[rect(4.6 + 2 * inset, 10.4 + 2 * inset, sign * (w / 2 - 4), 0, 0.49) for sign in (-1, 1)],
        ]

    b.extrude("resin", (0, -6.05, 0), [rect(w, 14, r=1.3), *windows(0)], 9.1)
    b.extrude("black", (0, -10.8, 0), [rect(w - 0.26, 13.74, r=1.17), *windows(0.09)], 0.4)
    # Polarising rib (offset and colour-coded when keyed), latch ramp and retaining shoulders.
    if key is None:
        b.box("black", (0, -5.95, 4.8), (1.24, 8.9, 0.8), 0.16, 0.08)
    else:
        kx, key_mat = _MIXED_KEYS[key]
        need(abs(kx) + 1.0 < (w - 14) / 2, "keying rib outside central cavity")
        b.box(key_mat, (kx, -5.95, 4.8), (1.4, 8.9, 0.8), 0.16, 0.08)
        b.box(key_mat, (0, -1.72, 8.05), (w - 8.0, 0.44, 1.3), 0.16, 0.08)
    b.extrude("black", (0, -6, 0), [[(-7, -3.8), (-7, 1.8), (-8.6, 1.8), (-8.6, 0.35)]], 7.8, "x")
    for sign in (-1, 1):
        b.box("resin", (sign * (w / 2 + 0.65), -6.05, -0.35), (1.3, 6.4, 3.2), 0.2, 0.09)
    if not lod:
        return
    for i in range(cols):
        for j in range(rows):
            b.box(
                "gold",
                (2 * (i - (cols - 1) / 2), -5.28, 2.1 * (j - (rows - 1) / 2)),
                (0.56, 7.56, 0.56),
                0.13,
                0.08,
            )
    for sign in (-1, 1):
        for j in range(blades // 2):
            b.box(
                "satin",
                (sign * (w / 2 - 4), -5.63, 4.5 * (j - (blades // 2 - 1) / 2)),
                (3, 8.26, 0.82),
                0.17,
                0.085,
            )


def build(b, spec, lod):
    p = spec["parameters"]
    if p.get("style") == "dsub":
        _dsub(b, spec, p, lod)
    elif p.get("style") == "obd16":
        _obd16(b, spec, p, lod)
    else:
        need(p.get("style") == "mixed", "unknown multipin style")
        _mixed(b, spec, p, lod)

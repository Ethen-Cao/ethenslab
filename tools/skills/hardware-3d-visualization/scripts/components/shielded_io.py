"""Shielded panel sockets. Dimensions in mm, mounting datum Y=0, exterior -Y."""

from kit import Builder, need, rect


def _shield(b, front, back, loops, lod):
    """Exact openings are shared by the front lip and the long outer wall."""
    lip = 0.26 if lod else 0
    if lip:
        b.extrude("satin", (0, front + lip / 2, 0), loops, lip)
    b.extrude("silver", (0, (front + lip + back) / 2, 0), loops, back - front - lip)


def _mouth(b, front, back, outside, opening, lod, *, closure=True):
    """The closure follows the opening, including radii and asymmetric cutbacks."""
    seat = back - 0.85
    _shield(b, front, back, [outside, opening], lod)
    if closure:
        b.extrude("dark", (0, (seat + back) / 2, 0), [opening], back - seat)
    return seat


def _slots(b, xs, width, start, end, span, z, side, pitch, material):
    """Separate insulating skin with cut-through seats keeps contact surfaces flush."""
    row = (start + end) / 2
    seat = [rect(pitch * 0.49, span, x, row) for x in xs]
    pos = (0, 0, z + side * 0.035)
    b.extrude(material, pos, [rect(width, end - start, 0, row), *seat], 0.07, "z")
    for slot in seat:
        b.extrude("gold", pos, [slot], 0.07, "z")


def _type_c(b, front, back, pins, lod):
    base = _mouth(b, front, back, rect(8.88, 3.10, r=1.54), rect(8.34, 2.56, r=1.27), lod)
    # Central stainless stiffener, with a narrow exposed edge around the tongue.
    start = front + 1.43
    b.box("nickel", (0, (start + base) / 2, 0), (6.74, base - start, 0.12), 0.18, 0.02)
    start += 0.19
    populated = list(range(1, 13)) if pins == 24 else [1, 4, 5, 6, 7, 8, 9, 12]
    for side in (-1, 1):
        skin = 0.07 if lod == 2 else 0
        b.box(
            "black",
            (0, (start + base) / 2, side * (0.205 - skin / 2)),
            (6.52, base - start, 0.29 - skin),
        )
        if skin:
            xs = [side * (n - 6.5) * 0.5 for n in populated]
            _slots(b, xs, 6.52, start, base, 3.5, 0.28 * side, side, 0.5, "black")


def _spring(b, x, width, profile, material="gold"):
    # kit's +X extrusion maps (u,v,t) onto (t,v,-u).
    b.extrude(material, (x, 0, 0), [[(-z, y) for y, z in profile]], width, "x")


def _type_a(b, front, back, pins, lod, ports):
    need(ports in ([[0, 0]], [[0, 4], [0, -4]]), "USB-A port grid")
    count = len(ports)
    mouths = [rect(13.7, 6.2, x, z, 0.26) for x, z in ports]
    _shield(b, front, back, [rect(14.5, 7 + 8 * (count - 1), r=0.5), *mouths], lod)
    base = back - 0.85
    insert = Builder()
    _a_insert(insert, front, base, pins, lod)
    for index, ((x, z), opening) in enumerate(zip(ports, mouths), 1):
        b.port = index if count > 1 else None
        b.extrude("dark", (0, (base + back) / 2, 0), [opening], back - base)
        for mat, (px, py, pz), op, params, axis, tilt, _ in insert.ops:
            b.add(mat, (px + x, py, pz + z), op, params, axis, tilt)
    b.port = None


def _a_insert(b, front, base, pins, lod):
    start = front + 1.15
    b.box(
        "usb" if pins == 9 else "black",
        (0, (start + base) / 2, 1.46),
        (12.1, base - start, 1.52),
        0.22,
        0.06,
    )
    if lod < 2:
        return
    for x in (-3.5, -1, 1, 3.5):
        _spring(
            b,
            x,
            0.90,
            [(0.52, 0.70), (0.52, 0.56), (1.26, 0.18), (5.76, 0.56), (5.76, 0.70), (1.32, 0.36)],
        )
    if pins == 9:
        for x in range(-2, 3):
            b.box("gold", (x, 8.82, 0.635), (0.48, 3.9, 0.13), 0.09, 0.04)
    for x in (-4, 4):
        _spring(b, x, 1.68, [(0.54, -3.10), (3.35, -3.10), (2.76, -2.76), (1.93, -2.76)], "satin")


def _display(b, front, back, hdmi, lod):
    def contour(k):
        if hdmi:
            # A double shoulder, including the short tangential lead into each fold.
            half = [
                (7.35 - k, 2.95 - k),
                (7.35 - k, -1.0 + k),
                (7.21 - k, -1.18 + k),
                (6.65 - k, -1.18 + k),
                (6.50 - k, -1.34 + k),
                (6.50 - k, -1.58 + k),
                (5.32 - k, -2.84 + k),
                (5.10 - k, -2.95 + k),
            ]
            return half + [(-x, z) for x, z in reversed(half)]
        x, z = 8.35 - k, 2.65 - k
        return [(-x, z), (-x, -z), (x - 2, -z), (x, -z + 2), (x, z)]

    base = _mouth(b, front, back, contour(0), contour(0.35), lod)
    pitch = 0.99 if hdmi else 1.24
    width = 10.48 if hdmi else 13.14
    start = front + 1.42
    b.box("black", (0, (start + base) / 2, 0), (width, base - start, 0.66 if lod == 2 else 0.80))
    if lod < 2:
        return
    for side in (-1, 1):
        n = 9 if hdmi and side < 0 else 10
        xs = [(i - (n - 1) / 2) * pitch for i in range(n)]
        _slots(b, xs, width, start, base, 6.42, side * 0.33, side, pitch, "black")
        wall = (2.60 if hdmi else 2.30) * side
        for x in (-3.44, 3.44):
            _spring(
                b,
                x,
                1.52,
                [(-0.4, wall), (2.25, wall), (1.55, wall - side * 0.32), (0.61, wall - side * 0.32)],
                "nickel",
            )


def _ethernet(b, front, back, ports, latch, leds, lod):
    n = len(ports)
    need(n in (1, 2, 4) and ports == [[(i - (n - 1) / 2) * 16, 0] for i in range(n)], "RJ45 port grid")
    sign = 1 if latch == "up" else -1
    inner = rect(16 * n - 0.32, 12.88, r=0.29)
    base = _mouth(b, front, back, rect(16 * n + 0.4, 13.6, r=0.56), inner, lod, closure=False)
    for index, (x, _) in enumerate(ports, 1):
        b.port = index if n > 1 else None
        port_body = rect(15.68, 12.88, x, 0, 0.29)
        apertures = []
        half = [(6.2, -4.2), (6.2, 3.18), (3.34, 3.18), (3.34, 4.44), (2.3, 4.44), (2.3, 5.72)]
        apertures.append([(x + u, z * sign) for u, z in half + [(-u, z) for u, z in reversed(half)]])
        if leds:
            for side in (-1, 1):
                apertures.append(rect(3.28, 1.70, x + 5.43 * side, 4.84 * sign, 0.20))
                b.extrude("led" if side == -1 else "orange", (0, front + 0.57, 0), [apertures[-1]], 1.14)
        if lod == 2:
            for i in range(8):
                _spring(
                    b,
                    x + (i - 3.5) * 1.02,
                    0.46,
                    [
                        (y, z * sign)
                        for y, z in [
                            (1.76, -4.2),
                            (2.37, -4.2),
                            (9.39, -1.52),
                            (9.85, -1.52),
                            (9.85, -1.30),
                            (9.39, -1.30),
                        ]
                    ],
                )
        lip = front + 0.19
        b.extrude("black", (0, (lip + base) / 2, 0), [port_body, *apertures], base - lip)
        b.extrude("dark", (0, (base + back) / 2, 0), [port_body], back - base)
    b.port = None


def build(b, spec, lod):
    p = spec["parameters"]
    mode = p.get("standard")
    out, back = spec["depth"]
    ports = spec.get("ports", [[0, 0]])
    if mode == "rj45":
        need(
            set(p) == {"standard", "latch", "leds"}
            and p["latch"] in ("up", "down")
            and type(p["leds"]) is bool,
            "invalid RJ45 options",
        )
        _ethernet(b, -out, back, ports, p["latch"], p["leds"], lod)
        return
    allowed = {"usb_c": (16, 24), "usb_a": (4, 9), "hdmi_a": (19,), "dp": (20,)}
    need(
        set(p) == {"standard", "pins"}
        and isinstance(mode, str)
        and type(p["pins"]) is int
        and p["pins"] in allowed.get(mode, ())
        and (mode == "usb_a" or ports == [[0, 0]]),
        "invalid shielded port specification",
    )
    if mode == "usb_c":
        _type_c(b, -out, back, p["pins"], lod)
    elif mode == "usb_a":
        _type_a(b, -out, back, p["pins"], lod, ports)
    else:
        _display(b, -out, back, mode == "hdmi_a", lod)

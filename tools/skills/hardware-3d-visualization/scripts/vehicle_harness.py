"""Removable vehicle plug proxies. The local origin is the contact plane, -Y is out."""

import math

import catalog
from contracts import number, vec
from kit import circle, need, rect
from project import ident

# Distance from the panel plane to the exposed end of the receptacle, in mm.
# Tips meet this datum without claiming insertion depth or electrical contact.
SEAT = {
    "coax": 5.6,
    "pair": 5.5,
    "header40": 5.5,
    "header12": 6.82,
    "shielded": 3.46,
    "recess": 4.26,
    "oblong": 0.8,
}
STYLES = {
    "vehicle_pair_dual": "pair",
    "ecu_40_dual": "header40",
    "ecu_12_mixed": "header12",
    "auto_usb_black": "shielded",
    "auto_usb_gray": "shielded",
    "auto_recess_black": "recess",
    "auto_recess_white": "recess",
    "usb_c_24": "oblong",
}


def harness_parts(parts, selected, *, gap=0, extended=False):
    """Return separate line-side parts at the selected unexpanded catalog contacts."""
    need(type(extended) is bool, "invalid lead length mode")
    need(number(gap) and gap >= 0, "invalid withdrawal distance")
    need(isinstance(selected, (tuple, list)) and all(map(ident, selected)), "expected port IDs")
    need(len(set(selected)) == len(selected), "duplicate port selection")
    targets, names = {}, set()
    need(isinstance(parts, (tuple, list)), "expected unexpanded part list")
    for p in parts:
        need(isinstance(p, dict) and isinstance(p.get("ports", []), list), "invalid harness target")
        for item in [p, *p.get("ports", [])]:
            need(isinstance(item, dict), "invalid harness target")
            uid = item.get("id")
            need(ident(uid) and uid not in names, "invalid or duplicate harness target ID")
            names.add(uid)
            if uid in selected:
                targets[uid] = (p, item)
    result = []
    for uid in selected:
        need(uid in targets, f"unknown harness contact {uid}")
        part, item = targets[uid]
        shape = part.get("shape", {})
        need(isinstance(shape, dict), "invalid harness mount")
        spec = catalog.describe(shape)
        key = shape["spec"]
        style = "coax" if key.startswith("vehicle_quad_") else STYLES.get(key)
        need(style, f"{key}: no plug proxy")
        need("mating" not in part, f"{uid}: choose either mating keepout or plug geometry")
        need(vec(part.get("at")) and "repeat" not in part, f"{uid}: expected single mount")
        contacts = part.get("ports", [part])
        need(
            len(contacts) == len(spec["ports"]) and item in contacts,
            f"{uid}: select one ID per child port, not the housing",
        )
        index = contacts.index(item)
        dx, dz = spec["ports"][index]
        rear = shape.get("rear", False)
        roll = shape.get("roll", 0)
        x, y, z = part["at"]
        name = f"plug_{uid}"
        need(ident(name) and name not in names, f"invalid or duplicate plug ID {name}")
        result.append(
            dict(
                id=name,
                label=f"Plug / {uid}",
                group="harness",
                precision="proxy",
                material="black",
                at=[x + dx, y + (1 if rear else -1) * (SEAT[style] + gap), z + dz],
                shape=dict(
                    type="component",
                    kind="vehiclePlug",
                    style=style,
                    roll=roll,
                    rear=rear,
                    extended=extended,
                ),
            )
        )
    return result


def _braid(b):
    """Alternating twill marks over the round jacket; non-structural, as for printed ink."""
    b.ink = True
    step = math.tau / 16

    def edge(a):
        return tuple(
            (r * math.cos(a + d), r * math.sin(a + d))
            for r, d in ((2.25, 0), (2.31, 0), (2.31, step * 0.4), (2.25, step * 0.4))
        )

    for row in range(16):
        for col in range(16):
            s = 1 if (row + col) % 2 else -1
            a = step * (col + (0.55 if s < 0 else 0))
            b.add(
                "resin" if s == 1 else "black",
                (0, -19.5 - row, 0),
                "rim",
                (edge(a), edge(a + s * step * 0.55), (), 0.93),
                "y",
            )
    b.ink = False


def _lead(b, lod, style, end):
    n = (16, 24, 40)[lod]
    if style == "pair":
        # Two shielded pins use a common overmould. Keep the flexible latch outside the opening.
        b.extrude("satin", (0, -1.25, 0), [rect(6.8, 4.2, r=0.68)], 2.5)
        b.box("black", (0, -6.25, 0), (8.7, 7.5, 6.4), 0.64, 0.33)
        b.box("resin", (0, -4.1, 3.56), (3.1, 2, 0.72), 0.15, 0.08)
        b.box("black", (0, -6.8, 4.25), (3.1, 7.4, 0.66), 0.24, 0.1)
        if lod:
            for i in range(4):
                b.box("resin", (0, -7.5 - 0.7 * i, 4.68), (2.7, 0.33, 0.2), 0.08, 0.05)
        jacket, neck = 4.5, 6.0
    elif style == "coax":
        # Swaged ferrule, rolled lip and a narrow annular groove.
        b.turn(
            "turned",
            (0, 0, 0),
            [
                (4.6, 0),
                (4.6, 2.4),
                (5.12, 2.68),
                (5.12, 3.25),
                (4.6, 3.54),
                (4.6, 4.4),
                (4.22, 4.5),
                (4.22, 4.94),
                (4.6, 5.04),
                (4.6, 6.9),
                (3.95, 7.3),
                (0, 7.3),
                (0, 0),
            ],
            sides=n,
        )
        b.cyl("steel", (0, -8.65, 0), 4.9, 2.7, "y", sides=6)
        jacket, neck = 3.15, 4.46

    else:
        width, height, radius, z, reach, grip = {
            "shielded": (8.3, 7.6, 0.6, -1.18, 2.1, 10.6),
            "recess": (9.5, 3.45, 1.68, -0.94, 4.12, 12.2),
            "oblong": (8.6, 2.88, 1.4, 0, 1.25, 11.2),
        }[style]
        b.extrude("satin", (0, -reach / 2, z), [rect(width, height, r=radius)], reach)
        body = 10 if style == "shielded" else 6.5
        b.box("black", (0, -(10 + reach) / 2, 0), (grip, 10 - reach, body), 0.82, 0.46)
        if lod:
            for t in (7, 8, 9):
                b.box("resin", (0, -t, (body + 0.24) / 2), (grip - 3, 0.46, 0.24), 0.18, 0.06)
        jacket, neck = 4.5, 5.9

    profile = [(neck, 10)]
    if lod:
        for i in range(5):
            d = neck - 0.18 * i
            y = 10 + 1.45 * i
            profile.extend([(d, y + 0.85), (d - 0.44, y + 1), (d - 0.44, y + 1.3), (d - 0.18, y + 1.45)])
    profile.extend([(jacket + 0.22, 18), (0, 18), (0, 10)])
    b.turn("rubber", (0, 0, 0), profile, sides=n)
    b.cyl(
        "black" if style == "coax" else "rubber", (0, -(18 + end) / 2, 0), jacket, end - 18, "y", sides=n
    )
    if style in ("pair", "recess") and lod == 2:
        _braid(b)


def _strand(b, lod, mat, d, start, end, x, z, target):
    # Offset matching cross-sections together so they meet the straight lead at a flush plane.
    if end > 38:
        u, v = target
        n = (8, 12, 16)[lod]
        profiles = tuple(tuple(circle(d, n, a, c)) for a, c in ((x, z), (u, v)))
        b.add(mat, (0, -(start + 30) / 2, 0), "rim", (*profiles, (), 30 - start), "y")
        x, z, start = u, v, 30
    b.cyl(mat, (x, -(start + end) / 2, z), d, end - start, "y", sides=(12, 16, 24)[lod])


def _mixed(b, lod, end):
    b.extrude("resin", (0, -1.4, -0.85), [rect(28.4, 10.15, r=0.56)], 2.8)
    b.box("black", (0, -7.3, 0), (31, 9, 14.8), 0.6, 0.3)
    b.box("resin", (0, -5.2, 8.18), (7, 2.4, 1.56), 0.3, 0.15)
    b.box("black", (0, -8, 9.44), (7, 8, 0.96), 0.4, 0.18)
    for col in range(4):
        for x, z, d in [(-12.4, -2.8, 2.82), (2.35, -2.8, 2.03), (2.35, 1.4, 2.03)]:
            x += 3.5 * col
            if lod:
                b.cyl("resin", (x, -12.5, z), d + 0.52, 1.4, "y", sides=20)
            start = 13.2 if lod else 11.8
            target = (
                (-10.4 + col * 3.1, -4.0) if x < 0 else (2.55 + col * 2.36, -3.4 if z < 0 else -1.05)
            )
            _strand(b, lod, "rubber", d, start, end, x, z, target)
    if end > 38:
        for x, z, w, h in [(-5.75, -4, 12.48, 3.2), (6.09, -2.225, 9.45, 4.68)]:
            b.extrude("black", (x, -37, z), [rect(w + 0.62, h + 0.62, r=1.5), rect(w, h, r=1.19)], 7.4)


def _header(b, lod, end):
    # The 40-way socket has a low, offset opening and a latch above it.
    b.extrude("dielectric", (0, -1.5, -1.2), [rect(50.4, 7.9, r=0.55)], 3)
    b.box("ink", (0, -7.1, 0), (53, 8.2, 12.4), 0.81, 0.28)
    b.box("dielectric", (0, -8, 6.95), (18, 6.3, 1.5), 0.63, 0.2)
    b.box("dark", (0, -10.9, 7.98), (8.8, 0.46, 0.56), 0.16, 0.09)
    b.box("ink", (0, -9, 8.58), (13, 4.9, 0.64), 0.5, 0.15)
    for side in (-1, 1):
        b.box("ink", (side * 12.5, -7.1, 7.15), (5, 8.2, 1.9), 0.62, 0.19)
    for col in range(20):
        for z in (0.6, -2.6):
            x = (col - 9.5) * 2.4
            if lod:
                b.box("rubber", (x, -11.45, z), (2.1, 0.5, 2.36), 0.14, 0.1)
            start = 11.7 if lod else 11.2
            mat = "usb" if col == 2 else ("black" if col < 5 else "ceramic")
            group = col // 5
            target = (
                (group - 1.5) * 10.65 + (col % 5 - 2) * 1.88,
                -2.6 + group * 0.29 + (1 if z > 0 else -1),
            )
            _strand(b, lod, mat, 1.68, start, end, x, z, target)
    # One tape band per five wire columns. The colour accents carry no pin assignment.
    for group in range(4):
        if end > 38:
            center = ((group - 1.5) * 10.65, -36 - (group % 2) * 3, -2.6 + group * 0.29)
            w, h = 9.42, 3.9
        else:
            center = ((group - 1.5) * 12, -31.5, -1)
            w, h = 11.42, 5.28
        b.extrude("rubber", center, [rect(w + 0.5, h + 0.5, r=1.21), rect(w, h, r=0.96)], 6.8)


def build(b, shape, lod):
    style = shape.get("style")
    need(
        set(shape) <= {"type", "kind", "style", "roll", "rear", "extended"}
        and type(shape.get("extended", False)) is bool
        and shape.get("type") == "component"
        and shape.get("kind") == "vehiclePlug"
        and isinstance(style, str)
        and style in SEAT
        and type(shape.get("roll", 0)) is int
        and shape.get("roll", 0) in (0, 90, 180, 270)
        and type(shape.get("rear", False)) is bool
        and type(lod) is int
        and lod in (0, 1, 2),
        "invalid vehicle plug",
    )
    b.roll = shape.get("roll", 0)
    b.reverse = shape.get("rear", False)
    end = (
        165 - SEAT[style] if shape.get("extended", False) else (38 if style.startswith("header") else 37)
    )
    if style == "header40":
        _header(b, lod, end)
    elif style == "header12":
        _mixed(b, lod, end)
    else:
        _lead(b, lod, style, end)

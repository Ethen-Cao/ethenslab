"""Illustrative panel parts, face towards -Y. No manufacturer footprint is implied."""

import math

import enclosure
import mini_coax
from contracts import number, vec
from kit import circle, need, rect
from markings import validate_text

# Body envelopes (width, insertion depth, height) of rectangular jack families.
PORTS = {
    "rj45": (17.8, 12.8, 13.8),
    "usb_a": (15.27, 11.1, 6.02),
    "usb_c": (9.4, 8, 3.6),
    "hdmi": (15, 11, 5.4),
    "quad": (28, 12, 18),
    "coax": (8.75, 6.1, 8.75),
    "power": (16.9, 12.75, 14.64),
}


def _spring(b):
    """Eight isolated arc segments meet the shell; these are generic visual proxies."""
    for i in range(8):
        angles = [math.tau * (i + (0.07 + 0.86 * j / 8)) / 8 for j in range(9)]
        arc = [
            (r * math.cos(t), r * math.sin(t))
            for r, ts in ((3.06, angles), (2.83, reversed(angles)))
            for t in ts
        ]
        b.extrude("nickel", (0, -4.76, 0), [arc], 2.0)
    b.turn("dark", (0, 0, 0), [(6.11, 2.7), (6.11, 3.76), (5.7, 3.76), (5.7, 2.7)])


def socket(b, k, lod, options):
    if options.get("profile") == "mini":
        if k == "quad":
            mini_coax.header(b, options, lod)
        else:
            mini_coax.contact(b)
        return
    w, d, h = PORTS[k]
    detailed = options.get("detail") == "industrial"
    metal = "turned" if detailed else "silver"
    if k == "coax":
        b.turn(
            metal,
            (0, 0, 0),
            [
                (8.75, 0),
                (8.75, 0.55),
                (7.78, 0.55),
                (7.78, 4.06),
                (7.32, 4.06),
                (7.32, 4.55),
                (7.91, 4.55),
                (7.91, 5.82),
                (7.42, 6.1),
                (6.57, 6.1),
                (6.12, 5.86),
                (6.12, 0),
            ],
        )
        b.cyl("dark", (0, -0.55, 0), 6.12, 1.1, "y")
        if lod:
            b.turn(
                "dielectric",
                (0, 0, 0),
                [(4.55, 1.1), (4.55, 4.39), (4.29, 4.52), (2.13, 4.52), (2.13, 1.1)],
            )
            b.turn(
                "gold",
                (0, 0, 0),
                [(1.83, 1.1), (1.83, 4.99), (1.67, 5.16), (1.26, 5.16), (0.96, 4.94), (0.96, 1.1)],
            )
        if lod == 2:
            b.cyl("steel", (0, -4.30, 0), 7.39, 0.27, "y", 7.32)
            if detailed:
                _spring(b)
                # A narrow witness ring at the base of the turned barrel.
                b.turn(
                    "nickel",
                    (0, 0, 0),
                    [(8.15, 0.55), (8.15, 0.77), (7.82, 0.88), (7.78, 0.88), (7.78, 0.55)],
                )
        return
    if k == "power":
        if detailed:
            # Stepped washer, six flats and a turned lead-in on the clamping face.
            b.turn(
                "blackSteel", (0, 0, 0), [(14.55, 0), (14.55, 0.22), (14.4, 0.32), (13, 0.32), (13, 0)]
            )
            b.extrude("nickel", (0, -0.91, 0), [circle(16.9, 6), circle(13)], 1.18)
            b.turn("turned", (0, 0, 0), [(14.6, 1.50), (13.94, 1.75), (13, 1.75), (13, 1.50)])
        else:
            b.extrude("nickel", (0, -0.875, 0), [circle(16.9, 6), circle(13)], 1.75)
        b.turn(
            metal,
            (0, 0, 0),
            [(13, 0), (13, 5.39), (12.54, 5.73), (10.78, 5.73), (10.34, 5.46), (10.34, 0)],
        )
        b.cyl("black", (0, 1.8, 0), 10.34, 10.8, "y")
        b.cyl("nickel", (0, 3.6, 0), 13, 7.2, "y", 10.34)
        if lod:
            for x in (-2, 2):
                for z in (-2, 2):
                    b.cyl("dark", (x, -3.79, z), 1.95, 0.38, "y")
                    b.turn(
                        "gold",
                        (x, 0, z),
                        [(1.13, 3.98), (1.13, 5.05), (0.85, 5.19), (0, 5.19), (0, 3.98)],
                    )
            b.box("black", (0, -4.48, 4.6), (1.43, 1.76, 0.88), 0.18, 0.1)
        if lod == 2:
            for i in range(4):
                t = 2 + i * 0.82
                b.turn(
                    "silver", (0, 0, 0), [(13, t), (13.84, t + 0.21), (13.84, t + 0.32), (13, t + 0.61)]
                )
        return
    if k == "quad":
        b.box("resin", (0, 0, 0), (w, d, h), 0.7, 0.35)
        if detailed and lod:
            # Asymmetric polarising ribs in the clear strip between the four barrels.
            for x in (-1.06, 1.06):
                b.box("dark", (x, -6.64, 0), (0.56, 1.28, 13.4), 0.12, 0.09)
            b.box("resin", (0, -6.64, 6.1), (1.56, 1.28, 1.2), 0.12, 0.08)
            b.box("black", (0, -6.47, -3.8), (1.56, 0.94, 2.5), 0.12, 0.08)
            b.box("resin", (0, -6.71, 0), (1.56, 1.42, 1.86), 0.19, 0.12)
            b.box("satin", (0, -7.49, 0.22), (1.32, 0.14, 0.36), 0.055, 0.025)
        if lod:
            for sign in (-1, 1):
                b.box("resin", (sign * 13.5, -5.8, 0), (0.95, 0.65, 10), 0.17, 0.08)
                if "marks" in options:
                    for row in range(2):
                        b.text(
                            "ink",
                            options["marks"][row * 2 + int(sign > 0)],
                            (sign * 12.1, -6.01, 4.5 - 9 * row),
                            1.42,
                            "front",
                        )
        return
    t = 0.36 if k != "usb_c" else 0.23

    def wall(width, height, thick, depth, mat):
        def outline(a, c):
            if k == "hdmi":
                return [
                    (x * a / 2, z * c / 2)
                    for x, z in [(-1, 1), (-1, -0.45), (-0.82, -1), (0.82, -1), (1, -0.45), (1, 1)]
                ]
            return rect(a, c, r=c * 0.49 if k == "usb_c" else 0.21)

        b.extrude(
            mat,
            (0, 0, 0),
            [outline(width, height), outline(width - 2 * thick, height - 2 * thick)],
            depth,
        )

    wall(w, h, t, d, "silver")
    if detailed and lod == 2 and k in ("usb_a", "rj45"):
        # Narrow return at the entry. Keep the original mounting envelope.
        b.extrude(
            "satin",
            (0, -d / 2 + 0.185, 0),
            [rect(w - 2 * t, h - 2 * t, r=0.21), rect(w - 2 * t - 0.23, h - 2 * t - 0.23, r=0.24)],
            0.37,
        )
        for x in (-1, 1):
            b.box(
                "blackSteel", (x * (w / 2 - t - 0.14), -d / 2 + 0.19, 0), (0.05, 0.36, 0.61), 0.018, 0.01
            )
    b.box(
        "dark",
        (0, d / 2 - 0.5, 0),
        (w - 2 * t - (1.9 if k in ("hdmi", "usb_c") else 0), 1, h - 2 * t),
        0.13,
        0.05,
    )
    if not lod:
        return
    if k == "rj45":
        wall(17.08, 13.08, 1.14, d - 2, "black")
        b.box("dark", (0, -0.4, -4.5), (12.5, 11.35, 1.7), 0.12, 0.06)
        for sign in (-1, 1):
            b.box("black", (sign * 6.73, -0.45, -0.25), (1.34, 11.5, 7.25), 0.16, 0.09)
            b.box("black", (sign * 4.83, -0.47, 3.95), (5.1, 11.67, 2.9), 0.15, 0.09)
            b.box(
                "led" if sign < 0 else "orange",
                (sign * 6.32, -6.38, 4.5),
                (2.96, 0.45, 1.42),
                0.18,
                0.08,
            )
            if lod == 2:
                b.box("nickel", (sign * 5.97, -4.86, -0.54), (0.36, 2.6, 1.6), 0.1, 0.05)
        if lod == 2:
            for i in range(8):
                b.box("gold", ((i - 3.5) * 1.04, 0.35, -2.1), (0.47, 7.2, 0.29), 0.08, 0.04, tilt=0.43)
    else:
        usb = k == "usb_a"
        width, thick, z = (12.4, 1.58, -0.6) if usb else (w - 2.9, 0.68, 0)
        b.box("usb" if usb else "black", (0, -0.155, z), (width, d - 1.69, thick), 0.14, 0.06)
        if lod == 2:
            n = {"usb_a": 4, "usb_c": 12, "hdmi": 10}[k]
            pitch = width / (n + 1)
            for j in range(n):
                b.box(
                    "gold",
                    ((j - (n - 1) / 2) * pitch, -0.36, z + thick / 2 + 0.05),
                    (pitch * 0.36, d * 0.54, 0.1),
                    0.036,
                    0.015,
                )
            if usb:
                for sign in (-1, 1):
                    b.box("nickel", (sign * 4.15, -3, 2.5), (2.07, 3.56, 0.29), 0.12, 0.06)


def panel(b, s, lod):
    need(vec(s.get("size")) and min(s["size"]) > 0, "invalid panel")
    w, d, h = s["size"]
    need(isinstance(s.get("finish"), str) and s["finish"], "missing panel finish")
    need(isinstance(s.get("openings"), list), "expected panel openings")
    need(isinstance(s.get("legends", []), list), "expected panel legends")
    ticks = s.get("ticks", False)
    need(type(ticks) is bool, "panel ticks must be boolean")
    cuts = [rect(w, h)]
    boxes = []
    for i, opening in enumerate(s["openings"]):
        need(
            isinstance(opening, dict)
            and (
                (isinstance(opening.get("mate"), str) and opening["mate"])
                or opening.get("feature") in ("mount", "vent", "reserved", "fastener")
            ),
            f"openings[{i}].mate: expected part ID",
        )
        cut = opening.get("cut")
        need(
            vec(cut) or vec(cut, 4), f"openings[{i}].cut: expected X, Z and diameter or width and height"
        )
        x, z, a, c = (*cut, cut[-1]) if len(cut) == 3 else cut
        need(
            opening.keys() in ({"cut", "mate"}, {"cut", "feature"}, {"cut", "mate", "_contour"})
            and a > 0
            and c > 0
            and abs(x) + a / 2 < w / 2
            and abs(z) + c / 2 < h / 2,
            "invalid aperture",
        )
        need(
            all(abs(x - u) > (a + r) / 2 or abs(z - v) > (c + t) / 2 for u, v, r, t in boxes),
            "overlapping apertures",
        )
        boxes.append((x, z, a, c))
        if "_contour" in opening:
            # Derived by mounting.prepare. A panel opening cannot override its mate's contour.
            cuts.append([(x + u, z + v) for u, v in opening["_contour"]])
        else:
            cuts.append(circle(a, 48, x, z) if len(cut) == 3 else rect(a, c, x, z))
    if "endProfile" in s:
        import extrusion

        extrusion.end_plate(b, s, cuts, lod)
    elif "split" in s:
        import split_panel

        split_panel.build(b, s, cuts, boxes)
    else:
        enclosure.panel_body(b, s, cuts, boxes)

    printed = []

    def check_print(x, z, width, height):
        need(
            abs(x) + width / 2 < w / 2 - s.get("returnRadius", 0)
            and abs(z) + height / 2 < h / 2
            and z + height / 2 < h / 2 - s.get("reveal", 0),
            "mark outside panel",
        )
        r = s.get("faceRadius", 0)
        if r:
            need(
                math.hypot(
                    max(0, abs(x) + width / 2 - w / 2 + r), max(0, abs(z) + height / 2 - h / 2 + r)
                )
                < r,
                "mark over panel radius",
            )
        need(
            all(abs(x - u) > (width + a) / 2 or abs(z - v) > (height + c) / 2 for u, v, a, c in boxes),
            "mark over aperture",
        )
        printed.append((x, z, width, height))

    # Turn the lettering around Z for a +Y panel. Keep the opening and
    # label centres in the panel's original X coordinates.
    b.reverse_ink = s.get("rear", False)
    for i, legend in enumerate(s.get("legends", [])):
        need(
            isinstance(legend, list) and len(legend) == 4, f"legends[{i}]: expected X, Z, label, height"
        )
        x, z, label, height = legend
        need(
            all(number(v) for v in (x, z, height)) and 0.4 <= height <= 6,
            f"legends[{i}]: invalid dimensions",
        )
        validate_text(label)
        # Include the full stroke envelope, even at LOD 0 where no text is printed.
        check_print(x, z, 0.82 * len(label) * height, 1.05 * height)
        if ticks:
            tick_z = z - height * 0.93
            check_print(x, tick_z, 1.85, 0.28)
        if lod:
            x = -x if b.reverse_ink else x
            b.text("ink", label, (x, -d / 2 - 0.008, z), height, "front")
            if ticks:
                # Ink is a display layer only. Do not create extra STEP bodies.
                b.ink = True
                b.box("mark", (x, -d / 2 - 0.01, tick_z), (1.85, 0.02, 0.28))
                b.ink = False

    if s.keys() & {"portLabels", "pinTables", "labelGroups"}:
        import panel_ink

        panel_ink.build(b, s, lod, check_print, printed)


def build(b, s, lod):
    need(type(lod) is int and lod in (0, 1, 2), "invalid industrial detail")
    need(s.get("type") == "component" and isinstance(s.get("kind"), str), "invalid industrial component")
    k = s["kind"]
    common = {"type", "kind"}
    if "detail" in s:
        need((k in PORTS or k == "indicator") and s["detail"] == "industrial", "unknown socket detail")
        common.add("detail")
    if k in PORTS:
        if "profile" in s:
            need(k in ("quad", "coax") and s["profile"] == "mini", "invalid connector profile")
            common.add("profile")
        if k == "quad" and "marks" in s:
            need(
                isinstance(s["marks"], str) and len(s["marks"]) == 4 and len(set(s["marks"])) == 4,
                "expected four distinct marks",
            )
            for glyph in s["marks"]:
                validate_text(glyph)
            common.add("marks")
        need(
            s.keys() <= common | {"rear"} and type(s.get("rear", False)) is bool, "unknown socket option"
        )
        b.reverse = s.get("rear", False)
        socket(b, k, lod, s)
    elif k in enclosure.KINDS:
        enclosure.build(b, s)
    elif k == "panel":
        need(
            s.keys()
            <= common
            | {
                "size",
                "openings",
                "split",
                "endProfile",
                "finish",
                "legends",
                "portLabels",
                "pinTables",
                "labelGroups",
                "ticks",
                "returnRadius",
                "faceRadius",
                "rear",
                "reveal",
                "seats",
                "printStyle",
            }
            and s.get("printStyle", "outline") == "outline",
            "unknown panel option",
        )
        panel(b, s, lod)
    elif k == "fin":
        need(
            s.keys() == common | {"length"} and number(s.get("length")) and s["length"] > 0,
            "invalid fin",
        )
        edge = [
            (-1.89, 0),
            (-1.62, 0.05),
            (-1.41, 0.23),
            (-1.32, 0.50),
            (-1.15, 7.7),
            (-1.10, 7.87),
            (-0.96, 7.98),
            (-0.82, 8),
        ]
        if lod == 0:
            edge = [edge[0], edge[-1]]
        b.extrude("graphite", (0, 0, 0), [edge + [(-x, z) for x, z in reversed(edge)]], s["length"])
    elif k == "screw":
        need(s.keys() == common | {"axis"} and s["axis"] in ("y", "z"), "invalid screw")
        axis = s["axis"]
        b.cyl("steel", (0, 0, 0), 3.8, 0.38, axis)
        c = (0, -0.475, 0) if axis == "y" else (0, 0, 0.475)
        b.extrude("steel", c, [circle(3.8), circle(1.8, 6)], 0.57, axis)
    elif k == "indicator":
        need(
            s.keys() == common | {"lens"} and s["lens"] in ("glass", "led", "aqua", "orange"),
            "indicator lens",
        )
        if s.get("detail"):
            b.turn(
                "blackSteel",
                (0, 0, 0),
                [(2.4, -0.20), (2.4, 0.12), (2.24, 0.24), (1.83, 0.24), (1.66, 0.16), (1.66, -0.20)],
            )
            b.turn(
                "optic" if s["lens"] == "led" else s["lens"],
                (0, 0, 0),
                [
                    (1.66, -0.2),
                    (1.66, 0.20),
                    (1.57, 0.31),
                    (1.30, 0.39),
                    (0.94, 0.44),
                    (0.42, 0.46),
                    (0, 0.46),
                    (0, -0.2),
                ],
            )
        else:
            b.cyl("dark", (0, 0, 0), 2.4, 0.4, "y", 1.66)
            b.cyl(s["lens"], (0, -0.13, 0), 1.66, 0.66, "y")
    else:
        raise ValueError(f"unsupported component {k}")

"""Z-axis fan and matching through-duct. Dimensions in mm, centred on the flange."""

import math

from contracts import number
from kit import circle, need, rect

KINDS = frozenset(("axialFan", "airDuct"))


def _polar(r, angle):
    return r * math.cos(angle), r * math.sin(angle)


def _motor_frame(b, flange, r, height, segments):
    # The four windows leave solid spokes from the motor seat to the flange.
    quarter = math.pi / 2
    windows = []
    for i in range(4):
        arc = [quarter * (i + 0.06 + 0.88 * j / segments) for j in range(segments + 1)]
        windows.append([_polar(0.96 * r, a) for a in arc] + [_polar(0.32 * r, a) for a in reversed(arc)])
    b.extrude("black", (0, 0, -0.44 * height), [*flange, *windows], 0.12 * height, "z")
    b.cyl("graphite", (0, 0, -0.33 * height), 0.42 * r, 0.10 * height, sides=4 * segments)


def _rotor(b, r, height, blades):
    # Each root rests on a flat of the hub. The two blade sections are
    # translations, so even the inclined faces stay planar in both exports.
    angles = [math.tau * i / blades for i in range(blades)]
    alpha = 0.70 * math.pi / blades
    hub = [_polar(0.39 * r, a + offset) for a in angles for offset in (-alpha, alpha)]
    b.extrude("ceramic", (0, 0, 0.05 * height), [hub], 0.66 * height, "z")
    root, chord = _polar(0.39 * r, alpha)
    tip = 0.91 * r
    sweep = 0.25 * r * math.sin(math.pi / blades)
    for angle in angles:
        c, s = math.cos(angle), math.sin(angle)

        def section(shift):
            points = [
                (root, -0.14 * chord),
                (tip, sweep - 0.09 * chord),
                (tip, sweep + 0.09 * chord),
                (root, 0.14 * chord),
            ]
            return [(x * c - (y + shift) * s, x * s + (y + shift) * c) for x, y in points]

        b.rim(
            "ceramic",
            (0, 0, 0.05 * height),
            section(-0.71 * chord),
            section(0.71 * chord),
            [],
            0.56 * height,
        )


def build(b, s, lod):
    kind = s.get("kind")
    need(type(lod) is int and 0 <= lod <= 2, "invalid air cooling detail")
    need(
        s.get("type") == "component" and isinstance(kind, str) and kind in KINDS,
        "invalid air cooling part",
    )
    dims = ("width", "height", "bore", "boltPitch", "boltDiameter")
    fields = {"type", "kind", *dims}
    if kind == "axialFan":
        fields.add("blades")
        need(type(s.get("blades")) is int and 4 <= s["blades"] <= 12, "invalid axialFan blade count")
    need(s.keys() == fields and all(number(s[k]) for k in dims), f"invalid {kind} fields")
    width, h, bore, pitch, bolt = (s[k] for k in dims)
    need(10 <= width <= 500 and 2 <= h <= 250 and 4 <= bore <= width - 0.5, f"invalid {kind} size")
    need(
        0.5 <= bolt < pitch
        and pitch + bolt <= width - 0.5
        and math.sqrt(2) * pitch >= bore + bolt + 0.5,
        f"invalid {kind} bolt clearance",
    )
    segments = (8, 12, 20)[lod]
    flange = [rect(width, width, r=min(0.07 * width, (width - pitch) / 2))]
    centres = (-pitch / 2, pitch / 2)
    flange.extend(circle(bolt, 2 * segments, x, y) for x in centres for y in centres)
    shell = [*flange, circle(bore, 4 * segments)]
    if kind == "airDuct":
        b.extrude("graphite", (0, 0, 0), shell, h, "z")
        return
    b.extrude("black", (0, 0, 0.06 * h), shell, 0.88 * h, "z")
    _motor_frame(b, flange, bore / 2, h, segments)
    _rotor(b, bore / 2, h, s["blades"])

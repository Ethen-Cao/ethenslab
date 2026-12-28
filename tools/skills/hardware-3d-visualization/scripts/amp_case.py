"""Finned power amplifier study. Datum at the centre of the front lower edge, in mm."""

import math

from contracts import number
from kit import need

ALLOY = "ampAluminum"
_SUPPORTS = [(x, y) for x in (-110, 110) for y in (28, 168)]
_STAGES = [(x, y) for x in (-63, 63) for y in (56, 98, 140)]


def materials():
    return {
        ALLOY: dict(
            color="#A5A5A1",
            metallic=0.84,
            roughness=0.43,
            finish=dict(grain=0.35, spread=0.12, depth=0.011, stretch=[1, 1, 1]),
        )
    }


def _section(width, front, rear, steps):
    """Rounded plan of one fin. Every station retains matching vertex order."""
    half = width / 2
    radius = half * 0.8
    loop = []
    for i, (x, y) in enumerate(((1, front), (1, rear), (-1, rear), (-1, front))):
        for j in range(steps + 1):
            t = (i - 1 + j / steps) * math.pi / 2
            loop.append(
                (
                    x * (half - radius) + radius * math.cos(t),
                    y + (radius if y == front else -radius) + radius * math.sin(t),
                )
            )
    return loop


def build(b, s, lod):
    """Build the cast top alone. Its local Z = 0 bears on the perimeter walls."""
    need(
        s.keys() == {"type", "kind", "count", "rise", "setback"}
        and s["type"] == "component"
        and s["kind"] == "ampCover"
        and type(lod) is int
        and lod in (0, 1, 2),
        "invalid amplifier lid",
    )
    count, rise, setback = s["count"], s["rise"], s["setback"]
    need(
        type(count) is int
        and 13 <= count <= 27
        and number(rise)
        and 12 <= rise <= 24
        and number(setback)
        and 8 <= setback <= 32,
        "invalid amplifier fin dimensions",
    )
    b.box(ALLOY, (0, 92, 2.5), (252, 184, 5), 1.85, 0.46)
    # The long front ramp leaves a continuous flat above the socket row.
    # Keep the rear ramp short and round the crest so it catches a thin highlight.
    stations = [
        (0, 4.9, 23, 181),
        (0.34, 3.8, 23.72, 180.38),
        (1.0, 3.2, 24.1, 180.18),
        (rise - 0.52, 1.96, 23 + setback - 0.5, 177.7),
        (rise - 0.15, 1.66, 23 + setback - 0.18, 177.5),
        (rise, 1.04, 23 + setback, 177.2),
    ]
    if lod == 0:
        stations = [stations[0], stations[2], stations[-1]]
    sections = [(z, _section(w, f, r, (1, 2, 3)[lod])) for z, w, f, r in stations]
    for index in range(count):
        x = 236 * (index / (count - 1) - 0.5)
        for (z1, low), (z2, high) in zip(sections, sections[1:]):
            b.rim(ALLOY, (x, 0, 5 + (z1 + z2) / 2), low, high, [], z2 - z1)


def parts(*, count=19, rise=19, setback=19):
    """Assembly fragment. Reserve Y=0..3 for the separate connector face, Y<19 for tails."""
    rows = []

    def add(uid, group, position, kind, mat, **params):
        if kind in ("box", "cylinder"):
            shape = dict(type=kind, **params)
        else:
            shape = dict(type="component", kind=kind, **params)
        rows.append(
            dict(id=uid, group=group, material=mat, precision="proxy", at=list(position), shape=shape)
        )

    def casting(uid, at, size, radius, bevel, group="base"):
        add(uid, group, at, "box", ALLOY, size=size, radius=radius, bevel=bevel)

    casting("ampFloor", (0, 93.5, 1.25), [252, 181, 2.5], 1.7, 0.36)
    casting("ampRear", (0, 182, 18.25), [244, 4, 31.5], 0.5, 0.2)
    for side, direction in (("L", -1), ("R", 1)):
        x = direction * 123.6
        casting("ampWall" + side, (x, 93.5, 18.25), [3.2, 181, 31.5], 0.95, 0.26)
        for tag, z in (("Lower", 5), ("Upper", 31.5)):
            casting("ampRail" + tag + side, (direction * 125.6, 93.5, z), [0.8, 179, 4], 0.31, 0.16)
        for i, y in enumerate((18, 165)):
            # Surface fastener heads only; no inferred drillings or thread geometry.
            key = f"ampSeat{side}{i}"
            add(
                key,
                "base",
                (direction * 125.55, y, 18),
                "cylinder",
                "satin",
                diameter=6.4,
                height=0.7,
                axis="x",
                bore=2.7,
            )
            add(
                key + "Core",
                "base",
                (direction * 125.32, y, 18),
                "cylinder",
                "steel",
                diameter=2.67,
                height=0.24,
                axis="x",
            )

    add("ampLid", "lid", (0, 0, 34), "ampCover", ALLOY, count=count, rise=rise, setback=setback)
    add(
        "ampBoard",
        "pcb",
        (0, 98, 9),
        "pcb",
        "pcb",
        size=[238, 158, 2],
        radius=3,
        finish="pcb",
        holes=[[x, y - 98, 3.6] for x, y in _SUPPORTS],
        matchedDrills=True,
        fiducials=True,
    )
    for i, (x, y) in enumerate(_SUPPORTS):
        add(f"ampPost{i}", "base", (x, y, 5.25), "standoff", "nickel", height=5.5)
        add(f"ampFix{i}", "pcb", (x, y, 10.8), "board_screw", "steel")

    # Illustrative power stages with paired output passives and an exposed top pad.
    for i, (x, y) in enumerate(_STAGES):
        sign = 1 if x > 0 else -1
        add(f"ampStage{i}", "pcb", (x, y, 11.5), "package", "resin", style="qfn", size=[15, 19, 3])
        add(f"ampCap{i}", "pcb", (x, y, 13.5), "heatCap", "nickel", size=[13, 17, 1])
        add(f"ampPad{i}", "pcb", (x, y, 14.75), "box", "thermal", size=[10, 14, 1.5], radius=0.55)
        casting(f"ampBoss{i}", (x, y, 24.75), [19, 23, 18.5], 1.5, 0.38, "lid")
        for j, dy in enumerate((-5.4, 5.4)):
            add(f"ampCoil{i}_{j}", "pcb", (sign * 84, y + dy, 11.9), "inductor", "ceramic")
            add(f"ampFilter{i}_{j}", "pcb", (sign * 99, y + dy, 13.2), "electrolytic", "solder")
        add(
            f"ampDecoupling{i}",
            "pcb",
            (sign * 45, y, 10.42),
            "passive_bank",
            "mlcc",
            style="mlcc",
            axis="y",
            count=8,
            pitch=2.2,
        )
        add(
            f"ampBank{i}",
            "pcb",
            (x, y + 15, 10.29),
            "passive_bank",
            "resin",
            style="resistor",
            axis="x",
            count=7,
            pitch=1.85,
        )

    add("ampControl", "pcb", (0, 96, 11.15), "package", "resin", size=[27, 27, 2.3], style="bga")
    add("ampClock", "pcb", (0, 116, 10), "xtal", "nickel")
    for side, x in (("L", -23), ("R", 23)):
        add(
            "ampCentral" + side,
            "pcb",
            (x, 96, 10.42),
            "passive_bank",
            "mlcc",
            axis="y",
            count=12,
            pitch=2.3,
            style="mlcc",
        )
        add("ampAux" + side, "pcb", (x, 141, 10.9), "package", "resin", size=[11, 11, 1.8], style="qfn")
        for i in range(3):
            add(f"ampSupply{side}{i}", "pcb", (x, 34 + 10 * i, 13.2), "electrolytic", "solder")
    return rows


def checks():
    rows = []

    def stack(*keys):
        rows.extend(dict(type="contact", lower=a, upper=b) for a, b in zip(keys, keys[1:]))

    for i in range(len(_SUPPORTS)):
        stack("ampFloor", f"ampPost{i}", "ampBoard", f"ampFix{i}")
    for i in range(len(_STAGES)):
        stack("ampBoard", f"ampStage{i}", f"ampCap{i}")
        rows.append(dict(type="thermalStack", parts=[f"ampCap{i}", f"ampPad{i}", f"ampBoss{i}"]))
        stack(f"ampBoss{i}", "ampLid")
    for wall in ("ampWallL", "ampWallR", "ampRear"):
        stack("ampFloor", wall, "ampLid")
    return rows

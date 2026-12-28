"""Two-board vehicle enclosure study. Dimensions are illustrative millimetres."""

import math

from kit import circle, need, rect


def materials():
    return {
        "castAlloy": dict(
            color="#939496",
            metallic=0.81,
            roughness=0.44,
            finish=dict(grain=0.48, spread=0.13, depth=0.016, stretch=[1, 1, 1]),
        ),
        "capRed": dict(color="#C11C17", metallic=0.0, roughness=0.33),
    }


def _lug(b, lod):
    # Datum is the root on the side wall. The annular seat sits on the cast web.
    n = (12, 16, 24)[lod]
    perimeter = (
        [(0, -16)]
        + [
            (9 + 8 * math.cos(i * math.pi / n), 8 * math.sin(i * math.pi / n))
            for i in range(-n // 2, n // 2 + 1)
        ]
        + [(0, 16)]
    )
    b.extrude("castAlloy", (0, 0, 0), [perimeter, circle(8, n * 2, 9)], 4, "z")
    b.turn(
        "satin", (9, 0, 2), [(14, 0), (14, 0.7), (13.6, 0.9), (8.4, 0.9), (8, 0.7), (8, 0)], "z", n * 2
    )
    for sign in (-1, 1):
        b.extrude("castAlloy", (0, sign * 9.6, 0), [[(0, 2), (5, 2), (0, 7)]], 1.7)


def _stub(b, capped, lod):
    n = (20, 32, 48)[lod]
    # A hollow metal stem, retaining bead and a closed protective cap. Its
    # internal clearance is intentional. There is no inferred fluid circuit.
    b.turn(
        "satin",
        (0, 0, 0),
        [
            (12, 0),
            (12, 3.6),
            (11.2, 4),
            (9.8, 4),
            (9.8, 16),
            (10.8, 16),
            (10.8, 17.4),
            (9.8, 18.5),
            (9.8, 20),
            (9.3, 20.25),
            (7.4, 20.25),
            (7, 20),
            (7, 0),
        ],
        "x",
        n,
    )
    if capped:
        b.turn(
            "capRed",
            (0, 0, 0),
            [
                (13.8, 4),
                (14.4, 4.3),
                (14.4, 6.6),
                (13.2, 7.2),
                (13.2, 22.4),
                (12.9, 23),
                (11.8, 23.6),
                (11.4, 23.6),
                (11.4, 5),
                (11.0, 4),
            ],
            "x",
            n,
        )
        b.cyl("capRed", (22.8, 0, 0), 11.4, 1.6, "x", sides=n)


def _cover(b, lod):
    # Bearing face at local z=0. Raised ribs and visible screw heads only.
    b.box("castAlloy", (0, 0, 0.7), (210, 142, 1.4), 3.5, 0.34)
    for size, y in [((184, 104), -10), ((70, 56), -10)]:
        w, h = size
        b.extrude("castAlloy", (0, y, 1.94), [rect(w, h, r=7), rect(w - 5, h - 5, r=4.5)], 1.08, "z")
    b.box("blackSteel", (0, 58, 2.15), (206, 24, 1.5), 4.5, 0.42)
    if lod:
        b.box("dark", (0, 54, 2.92), (202, 0.45, 0.04))
        arrow = [(-6, -0.8), (2, -0.8), (2, -2.6), (6, 0), (2, 2.6), (2, 0.8), (-6, 0.8)]
        for sign in (-1, 1):
            b.extrude("nickel", (79, 34 * sign, 1.55), [[(x * sign, y) for x, y in arrow]], 0.3, "z")
    for x in (-1, 1):
        for a, y in [(94, 50), (43, 62)]:
            b.cyl("satin", (x * a, y, 2.94), 5.6, 0.08)
            if lod:
                b.cyl("blackSteel", (x * a, y, 2.99), 2.6, 0.02, sides=6)
        for a, y in [(97, -56), (97, 38), (27, -30), (27, 10)]:
            pos = (x * a, y, 1.4)
            b.turn(
                "silver",
                pos,
                [(6.7, 0), (6.7, 0.6), (5.8, 1), (5.8, 1.4), (5.4, 1.54), (0, 1.54), (0, 0)],
                "z",
            )
            if lod:
                b.cyl("steel", (x * a, y, 2.97), 3, 0.06, sides=6)


def build(b, s, lod):
    kind = s.get("kind")
    fields = {"vehicleCover": set(), "vehicleLug": {"side"}, "coolantStub": {"capped"}}
    need(
        type(lod) is int
        and lod in (0, 1, 2)
        and isinstance(kind, str)
        and kind in fields
        and s.get("type") == "component"
        and s.keys() == fields[kind] | {"type", "kind"},
        "invalid vehicle case part",
    )
    if kind == "vehicleCover":
        _cover(b, lod)
    elif kind == "vehicleLug":
        need(type(s["side"]) is int and s["side"] in (-1, 1), "invalid lug side")
        b.reverse = s["side"] < 0
        _lug(b, lod)
    else:
        need(type(s["capped"]) is bool, "expected boolean cap state")
        _stub(b, s["capped"], lod)


_POSTS = [(-91, 19), (91, 19), (-91, 129), (91, 129)]
_HEADERS = [(-64, 126), (8, 126), (60, 126)]


def parts(*, capped=True):
    """Assembly fragment for a 210 by 56 front. Supply source and revision via defaults."""
    rows = []

    def add(key, group, pos, kind, mat, **kwargs):
        shape = dict(type="component", kind=kind, **kwargs)
        if kind == "box":
            shape = dict(type=kind, **kwargs)
        rows.append(
            dict(id=key, group=group, material=mat, precision="proxy", at=list(pos), shape=shape)
        )

    def casting(key, pos, size, radius, bevel, group="base"):
        add(key, group, pos, "box", "castAlloy", size=size, radius=radius, bevel=bevel)

    casting("floorPlate", (0, 77, 1), [210, 136, 2], 2.5, 0.3)
    casting("rearWall", (0, 142.5, 21.5), [204, 5, 39], 0.6, 0.23)
    for i, side in enumerate((-1, 1)):
        casting(f"sideWall{i}", (103.5 * side, 74, 21.5), [3, 142, 39], 1.1, 0.24)
        casting(f"lipSupport{i}", (103.5 * side, 6, 46.5), [3, 6, 11], 0.55, 0.12, "lid")
        for j, y in enumerate((22, 126)):
            add(f"lug{i}{j}", "base", (105 * side, y, 10), "vehicleLug", "castAlloy", side=side)
    for i, y in enumerate((40, 108)):
        add(f"stub{i}", "lid", (105, y, 47), "coolantStub", "satin", capped=capped)
    casting("coldPlate", (0, 77, 47), [210, 136, 12], 3.2, 0.48, "lid")
    casting("frontLip", (0, 6, 52.5), [210, 6, 1], 0.65, 0.12, "lid")
    add("castCover", "lid", (0, 74, 53), "vehicleCover", "castAlloy")

    for group, z in [("main", 4), ("aux", 32)]:
        add(
            group + "Board",
            group,
            (0, 74, z - 1),
            "pcb",
            "pcb",
            size=[202, 130, 2],
            radius=3,
            finish="pcb",
            holes=[[x, y - 74, 3.6] for x, y in _POSTS],
            matchedDrills=True,
            fiducials=True,
        )
        for side in (-1, 1):
            for i, y in enumerate((39, 65, 92)):
                suffix = f"{group}{side}_{i}"
                add("power" + suffix, group, (side * 78, y, z + 1.9), "inductor", "ceramic")
                add("caps" + suffix, group, (side * 89, y, z + 3.2), "electrolytic", "solder")
                add(
                    "decouple" + suffix,
                    group,
                    (side * 68, y, z + 0.42),
                    "passive_bank",
                    "mlcc",
                    style="mlcc",
                    axis="y",
                    count=10,
                    pitch=1.95,
                )
                if group == "main":
                    add(
                        "memory" + suffix,
                        group,
                        (side * 47, y + 8, z + 1),
                        "package",
                        "resin",
                        style="bga",
                        size=[17, 19, 2],
                    )
                else:
                    add("shield" + suffix, group, (side * 47, y + 2, z), "shield", "satin")
                    add("crystal" + suffix, group, (side * 47, y + 12, z), "xtal", "nickel")
                add(
                    "resistors" + suffix,
                    group,
                    (side * 59, y + 8, z + 0.29),
                    "passive_bank",
                    "resin",
                    style="resistor",
                    axis="y",
                    count=8,
                    pitch=2,
                )
        for i, x in enumerate((-63, -22, 23, 62)):
            add(
                f"{group}Chip{i}",
                group,
                (x, 21, z + 0.8),
                "package",
                "resin",
                style="qfn",
                size=[10, 10, 1.6],
            )
            add(
                f"{group}Bank{i}",
                group,
                (x + 12, 21, z + 0.42),
                "passive_bank",
                "mlcc",
                style="mlcc",
                axis="y",
                count=5,
                pitch=2,
            )
        add(
            group + "Processor",
            group,
            (0, 70, z + 1.5),
            "package",
            "resin",
            style="bga",
            size=[34, 34, 3],
        )
        add(group + "Cap", group, (0, 70, z + 3.5), "heatCap", "nickel", size=[32, 32, 1])
        add(group + "Pad", group, (0, 70, z + 4.5), "box", "thermal", size=[28, 28, 1], radius=1)
    for i, (x, y) in enumerate(_POSTS):
        add(f"spacer{i}", "main", (x, y, 17), "standoff", "nickel", height=26)
        add(f"fastener{i}", "aux", (x, y, 32.8), "board_screw", "steel")
    for i, (x, y) in enumerate(_HEADERS):
        for group, z, face in [("main", 10.5, "up"), ("aux", 23.5, "down")]:
            add(
                f"{group}Header{i}",
                group,
                (x, y, z),
                "mezzanine",
                "resin",
                face=face,
                height=13,
                count=23,
                pitch=1.4,
            )
    add("auxSpreader", "lid", (0, 70, 39), "box", "satin", size=[41, 41, 4], radius=1.8, bevel=0.4)
    add("mainSpreader", "main", (0, 70, 10), "box", "satin", size=[60, 48, 2], radius=1.2, bevel=0.2)
    for i in range(10):
        add(
            f"fin{i}",
            "main",
            (0, 49.3 + i * 4.6, 15),
            "box",
            "satin",
            size=[58, 1.5, 8],
            radius=0.45,
            bevel=0.18,
        )
    return rows


def checks():
    rows = []

    def stack(*keys):
        rows.extend(dict(type="contact", lower=a, upper=b) for a, b in zip(keys, keys[1:]))

    for i in range(len(_POSTS)):
        stack("mainBoard", f"spacer{i}", "auxBoard", f"fastener{i}")
    for i in range(len(_HEADERS)):
        stack("mainBoard", f"mainHeader{i}", f"auxHeader{i}", "auxBoard")
    for group in ("main", "aux"):
        stack(group + "Board", group + "Processor", group + "Cap")
        rows.append(dict(type="thermalStack", parts=[group + "Cap", group + "Pad", group + "Spreader"]))
    stack("floorPlate", "mainBoard")
    stack("auxSpreader", "coldPlate", "castCover")
    return rows

#!/usr/bin/env python3
"""Write a self-contained liquid-cooled controller exterior study. Dimensions in mm."""

import argparse
from pathlib import Path

import catalog
import mechanical_demo
from panel_row import layout


# The first and last bands pass through connector mouths. Steps stay on solid webs.
BANKS = [
    ("J", -115, 17, ["keyed_8_blue", "keyed_8_black", "keyed_8_berry"]),
    ("X", -54, 16, ["vehicle_quad_white", "vehicle_quad_black", "vehicle_quad_brown"]),
    ("C", 35, 17, ["vehicle_quad_black", "vehicle_quad_white", "vehicle_quad_berry"]),
    ("U", 79, 14, ["auto_usb_black", "usb_c_24"]),
    ("R", 118, 15, ["fakra_c", "fakra_d"]),
]

# Two pipe lands at X=150. The re-entrant edge between them leaves a service recess.
COVER = [
    [-137, 18, 22],
    [-31, 18, 10],
    [-19, 24, 10],
    [84, 24, 8],
    [93, 18, 7],
    [150, 18, 4],
    [150, 55, 4],
    [116, 68, 4],
    [150, 81, 4],
    [150, 119, 4],
    [67, 119, 10],
    [53, 111, 9],
    [-39, 111, 12],
    [-39, 152, 21],
    [-137, 152, 36],
]


def component(kind, **fields):
    return dict(type="component", kind=kind, **fields)


def front():
    parts, directory, openings = [], [], []
    for prefix, mid, z, specs in BANKS:
        xs, _ = layout(specs, gap=1.7 if prefix not in ("U", "R") else 4.5)
        for index, (x, spec) in enumerate(zip(xs, specs), 1):
            uid = prefix + str(index)
            shape = component("catalog", spec=spec)
            info = catalog.describe(shape)
            item = dict(
                id=uid, group="base", label=info["label"], shape=shape, at=[round(mid + x, 4), 0, z]
            )
            count = len(info["ports"])
            if count > 1:
                item["ports"] = [
                    dict(id=f"{uid}_{n}", label=f"{uid} / {n}") for n in range(1, count + 1)
                ]
            for port in item.get("ports", [item]):
                directory.append(
                    dict(
                        part=port["id"],
                        ref=port["id"].replace("_", "."),
                        spec=spec,
                        role="Mechanical study",
                        sourceRef="study",
                    )
                )
            openings.append(dict(mate=uid))
            parts.append(item)
    split = dict(
        levels=[[-150, -5], [-83, -3], [-25, -1], [5, -4], [63, -5], [97, -3], [140, -5]], gap=0.36
    )
    face = component("panel", size=[300, 3, 26], finish="castAlloy", openings=openings, split=split)
    parts.append(dict(id="fascia", group="base", at=[0, 1.5, 16], shape=face))
    return parts, directory


def housing(items):
    def add(uid, at, shape, group="base", finish="castAlloy"):
        items.append(dict(id=uid, at=at, shape=shape, group=group, material=finish))

    def block(uid, at, size, r, b, group="plate", finish="castAlloy"):
        add(uid, at, dict(type="box", size=size, radius=r, bevel=b), group, finish)

    block("tray", [0, 87, 1.5], [300, 174, 3], 1.4, 0.4, "base")
    for name, offset, z, h in [
        ("Skirt", 0, 7, 8),
        ("Joint", 0.65, 11.18, 0.36),
        ("Rim", 0, 20.18, 17.64),
    ]:
        for side, sign in [("left", -1), ("right", 1)]:
            block(side + name, [(148.5 - offset) * sign, 87, z], [3, 168, h], 0.34, 0.06, "base")
        block("back" + name, [0, 172.5, z], [300, 3, h], 1, 0.08, "base")
    for name, x, y, face in [
        ("frontFoot", -9, 0, "front"),
        ("leftFoot", -150, 135, "left"),
        ("rightToe", 150, 20, "right"),
        ("rightHeel", 150, 151, "right"),
    ]:
        add(
            name,
            [x, y, 0],
            component("caseLug", face=face, width=26, reach=21, offset=12, thickness=3.2, ribHeight=7),
        )
    # Separate perimeter ledge, cover and upper lands; the cover is an exterior envelope.
    block("deck", [0, 87, 31], [300, 174, 4], 1.7, 0.52)
    add(
        "jacket",
        [0, 0, 33],
        component(
            "profilePlate",
            outline=COVER,
            tiers=[[0, 15, 0.45], [1.60, 1.35, 0.34]],
            finish="jacketAlloy",
        ),
        "plate",
        "jacketAlloy",
    )
    for n, y in enumerate((36, 100), 1):
        add(
            f"neck{n}",
            [150, y, 40.25],
            component(
                "coolantPort",
                face="right",
                length=21,
                diameter=11.6,
                bore=8.3,
                seat=14,
                seatLength=5.4,
                bead=13.6,
                beadWidth=3,
            ),
            "plate",
        )
    block("rearLip", [0, 171, 41.5], [300, 6, 17], 1.25, 0.55)
    block("rearFlange", [0, 170.5, 51.1], [298, 7, 2.2], 1.65, 0.42)
    block("lipReinforcement", [111, 165, 39.5], [65, 6, 13], 1.3, 0.42)
    block("leftReturn", [-147, 137, 39], [6, 62, 12], 1, 0.5)
    block("rightReturn", [147, 153, 39], [6, 30, 12], 1, 0.5)
    block("frontLand", [-116, 5, 34.5], [67, 10, 3], 1.8, 0.42)
    block("rimPad", [137, 7, 34.5], [26, 9, 3], 1.5, 0.42)
    block("rearBoss", [11, 137, 35], [42, 13, 4], 6.45, 0.54)
    block("sideBoss", [-146, 82, 38], [8, 42, 10], 1.6, 0.5)
    for n, x in enumerate((-114, -67, -17, 32, 68), 1):
        block(f"rib{n}", [x, 164.5, 39.5], [3.5, 7, 13], 0.85, 0.33)
    for n, (x, y, h) in enumerate(((63, 142, 7), (89, 134, 5)), 1):
        add(f"boss{n}", [x, y, 33 + h / 2], dict(type="cylinder", height=h, diameter=14), "plate")
    for n, (x, y, z) in enumerate(
        [
            (-142, 5, 36),
            (-91, 5, 36),
            (-62, 9, 33),
            (-7, 9, 33),
            (55, 9, 33),
            (132, 7, 36),
            (140, 68, 33),
            (140, 128, 33),
            (105, 156, 33),
            (1, 156, 33),
            (-126, 159, 33),
            (-144, 46, 33),
        ],
        1,
    ):
        add(
            f"seat{n}",
            [x, y, z + 0.3],
            dict(type="cylinder", height=0.6, diameter=6.8),
            "plate",
            "satin",
        )
        add(f"fix{n}", [x, y, z + 0.79], component("screw", axis="z"), "plate", "steel")


def camera(uid, center, width, aspect, yaw, pitch, distance):
    return dict(
        id=uid,
        center=center,
        width=width,
        aspect=aspect,
        yaw=yaw,
        pitch=pitch,
        distance=distance,
        mark="compact",
        exposure=-0.60,
        fill=1.1,
    )


def documents():
    items, directory = front()
    housing(items)
    finishes = {
        name: dict(
            color=color,
            metallic=0.72,
            roughness=0.34,
            finish=dict(grain=0.08, spread=0.034, depth=0.00075, stretch=[1, 1, 1]),
        )
        for name, color in [("castAlloy", "#A9ADAF"), ("jacketAlloy", "#A1A4A6")]
    }
    docs = mechanical_demo.documents(
        variant="LiquidController",
        title="Liquid-cooled controller",
        groups=[("base", "Lower housing", 0), ("plate", "Cold plate", 75)],
        directory=directory,
        materials=finishes,
        items=items,
        plugs=[],
        guides=False,
        checks=[
            dict(type="contact", lower=a, upper=b)
            for a, b in [("tray", "fascia"), ("fascia", "deck"), ("deck", "jacket")]
        ],
        focus=["C2", "R1"],
    )
    pres = docs["presentation"]
    pres["studio"]["photography"] = "product"
    pres["camera"].update(yaw=0.46, pitch=0.49, openYaw=0.46, openPitch=0.49)
    pres["views"] = [
        dict(camera("assembly", [5, 80, 22], 433, 1.6, 26, 29.5, 3.15), framing="oblique"),
        dict(camera("panel", [0, 0, 23], 375, 4.5, 0, 0, 8), projection="orthographic"),
        camera("coolant", [145, 79, 25], 219, 1.7, 66, 20, 3.0),
    ]
    docs["requirements"]["openItems"] = [
        "Exterior study only. Confirm envelope, connector selection, pinout and bolt pattern.",
        "Coolant ports end at the outer wall. Internal passages, seals and thermal performance are unspecified.",
    ]
    return docs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    mechanical_demo.write(parser.parse_args().folder, documents())

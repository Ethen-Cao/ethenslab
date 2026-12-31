"""Generate the source records for a fanless industrial gateway exterior study."""

import argparse
from pathlib import Path

import mechanical_demo

# Panel coordinates in mm. All dimensions and legends are modelling proposals.
PORTS = [
    ("sim", "sim_slot", -73.5, 26, "SIM", 0, -7.3),
    ("lan1", "rj45", -52, 32, "LAN1", 0, -11.3),
    ("lan2", "rj45", -32.5, 32, "LAN2", 0, -11.3),
    ("uart", "terminal_2x5", -6.8, 33, "UART2", 0, -10.4),
    ("display", "hdmi_a", 15.6, 34.5, "HDMI", 90, -13),
    ("supply", "terminal_2_lock", 31.6, 29.7, "DC_IN", 0, -7.6),
    ("usb", "usb_c_24", 65.5, 27.8, "Type-C", 0, -6.6),
]
FITTINGS = {"empty": None, "capped": "antenna_cap", "sma": "sma_jack"}


def component(kind, **options):
    return dict(type="component", kind=kind, **options)


def front(antenna):
    parts, directory, openings, labels = [], [], [], []
    ports = list(PORTS)
    spec = FITTINGS[antenna]
    for i, (x, mark) in enumerate(zip((46.5, 59.2, 72, 84.5), ("5G", "5G", "WIFI", "WIFI")), 1):
        if spec:
            ports.append((f"rf{i}", spec, x, 15, mark, 0, -6))
        else:
            openings.append(dict(feature="reserved", cut=[x, -10, 6.5]))
            labels.append(dict(at=[x, -16], text=mark, height=1.9))
    for index, (uid, spec, x, z, mark, roll, dz) in enumerate(ports, 1):
        shape = component("catalog", spec=spec, roll=roll)
        parts.append(dict(id=uid, group="front", at=[x, 0, z], shape=shape))
        if spec != "antenna_cap":
            directory.append(
                dict(
                    part=uid,
                    ref=f"J{index}",
                    spec=spec,
                    mark=mark,
                    role="Mechanical study",
                    sourceRef="study",
                )
            )
        openings.append(dict(mate=uid))
        labels.append(
            dict(mate=uid, offset=[0, dz], text=mark, height=2.25 if index <= len(PORTS) else 1.9)
        )
    table = dict(
        mate="uart",
        offset=[0, -16.9],
        cell=[5.62, 3.8],
        height=1.22,
        stroke=0.15,
        rows=[["GND", "RX", "TX", "GPIO6", "GPIO5"], ["GND", "GPIO1", "GPIO2", "GPIO3", "GPIO4"]],
    )
    return (
        parts,
        directory,
        dict(openings=openings, printStyle="outline", portLabels=labels, pinTables=[table]),
    )


def housing(items, face, depth, mount):
    end = dict(rise=12, shoulder=7.5, flare=5)
    bores = [[x, z, 3.2] for x in (-86, 86) for z in (-21, 20)]

    def add(uid, group, at, kind, finish, **params):
        shape = component(kind, finish=finish, **params)
        items.append(dict(id=uid, group=group, at=at, material=finish, shape=shape))

    add(
        "chassis",
        "body",
        [0, depth / 2, 25],
        "extrudedEnclosure",
        "anodized",
        size=[184, depth - 6, 50],
        wall=3,
        land=10,
        endProfile=end,
        top=[14, 1.65, 0.32],
        side=[10, 7.8, 1.4],
        spine=[14.2, 5.5, 1.9],
        bores=bores,
        guides=[[-1, 2.1, 3], [8, 2.1, 3]],
    )
    if mount:
        add(
            "mountPlate",
            "body",
            [0, depth / 2, -1],
            "keyholePlate",
            "anodized",
            size=[232, depth, 2],
            wing=19,
            pitch=depth - 36,
            slot=[8, 4.5, 6],
        )
    for rear, group, y, opts in [(False, "front", 0, face), (True, "back", depth, dict(openings=[]))]:
        for i, (x, z, _) in enumerate(bores, 1):
            opts["openings"].append(dict(feature="fastener", cut=[x, z, 6]))
            add(f"{group}Seat{i}", group, [x, y, 25 + z], "crossSeat", "etched", depth=3, rear=rear)
            add(f"{group}Bolt{i}", group, [x, y, 25 + z], "crossScrew", "steel", length=8, rear=rear)
        add(
            group + "Panel",
            group,
            [0, y + (-1.5 if rear else 1.5), 25],
            "panel",
            "etched",
            size=[184, 3, 50],
            rear=rear,
            endProfile=end,
            **opts,
        )


def camera(uid, center, width, aspect, yaw, pitch, distance, projection="perspective"):
    return dict(
        id=uid,
        center=center,
        width=width,
        aspect=aspect,
        yaw=yaw,
        pitch=pitch,
        distance=distance,
        mark="compact",
        projection=projection,
        exposure=-0.73,
        fill=0.92,
    )


def documents(antenna="empty", mount=False, depth=150):
    if not 75 <= depth <= 300:
        raise ValueError("example depth must be between 75 and 300 mm")
    items, directory, face = front(antenna)
    housing(items, face, depth, mount)
    finishes = {
        name: dict(
            color=color,
            metallic=metallic,
            roughness=rough,
            finish=dict(grain=0.095, spread=0.042, depth=0.0012, stretch=[1, 1, 1]),
        )
        for name, color, metallic, rough in [
            ("anodized", "#9299A4", 0.76, 0.36),
            ("etched", "#393F49", 0.55, 0.48),
        ]
    }
    finishes["terminalGreen"] = dict(color="#10634A", metallic=0, roughness=0.41)
    docs = mechanical_demo.documents(
        variant="IndustrialGateway",
        title="Fanless edge gateway",
        groups=[("body", "Extrusion", 0), ("front", "I/O panel", 0), ("back", "Rear cover", 0)],
        directory=directory,
        materials=finishes,
        items=items,
        plugs=[],
        guides=False,
        checks=[dict(type="extrudedCase", parts=["chassis", "frontPanel", "backPanel"])],
        focus=["uart", "lan2"],
    )
    docs["assembly"]["verticalTravel"] = False
    pres = docs["presentation"]
    pres["groups"][1]["offset"] = [0, -70, 0]
    pres["groups"][2]["offset"] = [0, 70, 0]
    pres["camera"].update(framing="assembly", yaw=0, pitch=0.41, openYaw=0.60, openPitch=0.55)
    pres["studio"]["photography"] = "product"
    pres["views"] = [
        camera(
            "assembly",
            [0, depth / 2, 26],
            (288 if mount else 260) + 0.46 * (depth - 150),
            1.56,
            0,
            23,
            3.1,
        ),
        camera("panel", [0, 0, 31], 262 if mount else 226, 2.87, 0, 0, 9.5, "orthographic"),
        camera("pinout", [9.75, 0, 26], 65.5, 1.58, 0, 0, 8, "orthographic"),
    ]
    req = docs["requirements"]
    req["sources"][0]["reference"] = "Generic industrial enclosure study"
    req["openItems"] = [
        "Exterior concept only. Verify dimensions, screw seats and guide spacing.",
        "Connector selection and printed pin assignments are illustrative. Rear face assumed blank.",
        "PCB layout, thermal performance and electrical compatibility are unspecified.",
    ]
    return docs


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--antenna", choices=list(FITTINGS), default="empty")
    cli.add_argument("--mount", action="store_true", help="Add a keyhole mounting plate")
    cli.add_argument("--depth", type=float, default=150, help="Overall case depth in mm")
    args = cli.parse_args()
    mechanical_demo.write(args.folder, documents(args.antenna, args.mount, args.depth))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Create a portable mechanical study with standard, editable v1 project files."""

import argparse
from pathlib import Path

import catalog
import mechanical_demo
import vehicle_case
import vehicle_harness


# X and Z in mm. References identify locations in the study, never a wiring order.
ROWS = {
    "aux": [
        ("P1", -81, 41, "ecu_12_mixed"),
        ("P2", -32, 40, "ecu_40_dual"),
        ("P3", 25, 40, "auto_usb_black"),
        ("P4", 39, 40, "auto_usb_gray"),
        ("P5", 56, 35, "usb_c_24"),
        ("P6", 79, 41, "vehicle_quad_brown"),
    ],
    "main": [
        ("M1", -86, 12, "vehicle_pair_dual"),
        ("M2", -58, 13, "vehicle_quad_berry"),
        ("M3", -34, 13, "vehicle_quad_black"),
        ("M4", -10, 13, "vehicle_quad_blue"),
        ("M5", 14, 10, "auto_recess_white"),
        ("M6", 38, 13, "vehicle_quad_white"),
        ("M7", 62, 13, "vehicle_quad_green"),
        ("M8", 88, 10, "auto_recess_black"),
    ],
}


def panels():
    parts, directory = [], []
    for group, mounts in ROWS.items():
        upper = group == "aux"
        plate = dict(
            type="component",
            kind="panel",
            size=[210, 3, 27.75],
            finish="castAlloy",
            faceRadius=1.45,
            openings=[dict(mate=uid) for uid, *_ in mounts],
        )
        parts.append(
            dict(id=group + "Front", group=group, at=[0, 1.5, 42 if upper else 14], shape=plate)
        )
        for uid, x, z, spec in mounts:
            shape = dict(type="component", kind="catalog", spec=spec)
            attrs = catalog.describe(shape)
            item = dict(id=uid, group=group, at=[x, 0, z], label=attrs["label"], shape=shape)
            n = len(attrs["ports"])
            if n > 1:
                item["ports"] = [dict(id=f"{uid}_{i}", label=f"{uid} / {i}") for i in range(1, n + 1)]
            for entry in item.get("ports", [item]):
                directory.append(
                    dict(
                        part=entry["id"],
                        ref=entry["id"].replace("_", "."),
                        spec=spec,
                        role="Mechanical study",
                        sourceRef="study",
                    )
                )
            parts.append(item)
    return parts, directory


def front_trim():
    """Stamped lower retaining rail with raised lands in the inter-socket gaps."""
    rows = []

    def part(name, at, typ, mat, **shape):
        rows.append(dict(id=name, at=at, group="main", material=mat, shape=dict(type=typ, **shape)))

    part("sill", [0, -0.30, 1.55], "box", "railAlloy", size=[207, 0.6, 2.4], radius=0.26, bevel=0.12)
    gaps = []
    for _, x, _, spec in ROWS["main"]:
        half = catalog.lookup(spec)[1]["cutout"][0] / 2
        gaps.append((x - half, x + half))
    for i, ((_, left), (right, _)) in enumerate(zip(gaps, gaps[1:])):
        x = (left + right) / 2
        part(
            f"land{i}",
            [x, -0.30, 7.0],
            "box",
            "railAlloy",
            size=[round(right - left - 0.8, 3), 0.60, 8.5],
            radius=0.26,
            bevel=0.12,
        )
        part(
            f"seat{i}",
            [x, -0.71, 8.2],
            "cylinder",
            "satin",
            axis="y",
            diameter=2.22,
            height=0.22,
            bore=1.33,
        )
    return rows


def documents(contacts=(), gap=0, extended=False):
    items, directory = panels()
    for side in (-1, 1):
        for key, group, z, h in (("Top", "aux", 42, 21), ("Edge", "main", 14, 17)):
            items.append(
                dict(
                    id=key + ("L" if side < 0 else "R"),
                    group=group,
                    material="castAlloy",
                    at=[side * 102, -1, z],
                    shape=dict(type="box", size=[4.6, 2, h], radius=0.87, bevel=0.50),
                )
            )
    # Short stand-off between the narrow shell and the board edge.
    items.append(
        dict(
            id="serviceTail",
            group="aux",
            material="resin",
            at=[56, 8.35, 35],
            shape=dict(type="box", size=[8.6, 1.3, 2.9], radius=0.22),
        )
    )
    items.extend(front_trim())
    plugs = vehicle_harness.harness_parts(items, contacts, gap=gap, extended=extended)
    materials = vehicle_case.materials()
    materials["railAlloy"] = dict(
        color="#A2A29F",
        metallic=0.91,
        roughness=0.35,
        finish=dict(grain=0.19, spread=0.14, depth=0.007, stretch=[0.15, 1, 1]),
    )
    groups = [
        ("base", "Housing", 0),
        ("main", "Compute board", 40),
        ("aux", "Interface board", 92),
        ("lid", "Cold plate", 142),
    ]
    return mechanical_demo.documents(
        variant="VehicleIO",
        title="Vehicle interface study",
        groups=groups,
        directory=directory,
        materials=materials,
        items=items + vehicle_case.parts(),
        plugs=plugs,
        checks=vehicle_case.checks(),
        focus=["M2", "M1", "M3", "M4"],
    )


def write(folder, contacts=(), gap=0, extended=False):
    mechanical_demo.write(folder, documents(contacts, gap, extended))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    selection = cli.add_mutually_exclusive_group()
    selection.add_argument("--all-ports", action="store_true", help="Populate every receptacle")
    selection.add_argument(
        "--plug", nargs="+", default=[], metavar="CONTACT", help="e.g. M1_1 M2_2 M4_3 P2"
    )
    cli.add_argument("--gap", type=float, default=0, help="Additional plug withdrawal in millimetres")
    cli.add_argument(
        "--long-leads", action="store_true", help="Continue selected cables beyond the detail view"
    )
    args = cli.parse_args()
    if args.all_ports:
        args.plug = [entry["part"] for entry in panels()[1]]
    if (args.long_leads or args.gap) and not args.plug:
        cli.error("--long-leads and --gap require --plug or --all-ports")
    try:
        write(args.folder, args.plug, args.gap, args.long_leads)
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Generate a generic amplifier study with replaceable cable states."""

import argparse
from pathlib import Path

import amp_case
import amp_harness
import catalog
import mechanical_demo

# Panel datum (x, z) in mm. These labels are local to the study.
MOUNTS = {
    "A1": (-85, 16, "amp_left"),
    "A2": (-14, 17, "amp_split"),
    "A3": (40, 16, "amp_bank"),
    "A4": (94, 14, "amp_small"),
}


def panel():
    face = dict(
        type="component",
        kind="panel",
        size=[252, 3, 34],
        finish="ampAluminum",
        faceRadius=1.0,
        openings=[dict(mate=key) for key in MOUNTS],
    )
    parts = [dict(id="ampFront", at=[0, 1.5, 17], group="pcb", shape=face)]
    directory = []
    for key, (x, z, spec) in MOUNTS.items():
        shape = dict(type="component", kind="catalog", spec=spec)
        parts.append(
            dict(id=key, label=catalog.describe(shape)["label"], at=[x, 0, z], group="pcb", shape=shape)
        )
        directory.append(dict(part=key, ref=key, spec=spec, role="Mechanical study", sourceRef="study"))
    return parts, directory


def documents(mode="bench", pins=None):
    parts, directory = panel()
    harness = amp_harness.make(parts, mode, pins)
    return mechanical_demo.documents(
        variant="Amplifier",
        title="Automotive amplifier",
        groups=[("base", "Housing", 0), ("pcb", "Amplifier board", 42), ("lid", "Heat sink", 88)],
        directory=directory,
        materials={**amp_case.materials(), **amp_harness.materials()},
        items=parts + amp_case.parts(),
        plugs=harness,
        checks=amp_case.checks(),
        focus=["A2", "A3"],
        guides=False,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument(
        "--mode",
        choices=amp_harness.MODES,
        default="bench",
        help="bench (default), bare, probes or full",
    )
    cli.add_argument(
        "--pins",
        nargs="+",
        type=int,
        metavar="POSITION",
        help="A2 visual positions, 1 to 28. Only for bench and probes.",
    )
    args = cli.parse_args()
    try:
        mechanical_demo.write(args.folder, documents(args.mode, args.pins))
    except (OSError, ValueError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Legacy camera selection and connector-visibility rules for the two mechanical examples."""

import json
from pathlib import Path

from view_config import check_views
import views

PRESETS = Path(__file__).resolve().parents[1] / "assets/views"


def _presets(name):
    return check_views(json.loads((PRESETS / (name + ".json")).read_text(encoding="utf-8")))


VIEWS = _presets("vehicle")
AMP_VIEWS = _presets("amplifier")


def select(model, args):
    variant = model.get("variant")
    if (
        variant not in ("VehicleIO", "Amplifier")
        or model.get("version") != 1
        or not model.get("concept")
    ):
        raise ValueError("expected a vehicle or amplifier concept build")
    wired = any(g["id"] == "harness" for g in model["groups"])
    if variant == "Amplifier":
        cameras = AMP_VIEWS
        ids = {p["id"] for p in model["parts"]}
        has_probes = any(uid.startswith("clip_A2_") for uid in ids)
        defaults = ["amplifier", "panel", "socket"]
        if wired:
            defaults = ["bench", "loom"]
            if "plug_A3" in ids:
                defaults.append("bundle")
            if has_probes:
                defaults.append("probes")
        if args.views and not has_probes and {"terminal", "probes"}.intersection(args.views):
            raise ValueError("a single-terminal view requires individual A2 leads")
        if args.views and "terminal" in args.views:
            left_clips = {f"clip_A2_{n:02}" for n in (1, 2, 3, 4, 15, 16, 17, 18)}
            if not ids.intersection(left_clips):
                raise ValueError("terminal focuses on the left bay of A2, use probes for the right bay")
        if args.views and "socket" in args.views and "plug_A2" in ids:
            raise ValueError("the seated A2 plug obscures the socket, use the bare assembly")
        if args.views and "bundle" in args.views and "plug_A3" not in ids:
            raise ValueError("the bundle view requires the A3 plug")
    else:
        cameras = VIEWS
        defaults = ["front", "coax", "detail", "headers", "service", "case"]
    args.views = args.views or defaults
    if set(args.views) - cameras.keys():
        raise ValueError("view does not match the selected assembly")
    if not wired and {"mating", "harness", "bench", "probes", "terminal", "bundle", "loom"}.intersection(
        args.views
    ):
        raise ValueError("a cable view requires a project with a harness")
    return cameras


if __name__ == "__main__":
    views.main(select)

"""Data-only, bounded camera presets for independent review shots."""

import re

from contracts import number, vec


def framing(item):
    key = item["id"]
    default = {"hero": "assembly", "panel": "front", "rear_quarter": "rear_oblique"}.get(key, key)
    choices = ("assembly", "oblique", "rear_oblique", "exploded", "front", "rear")
    if "framing" not in item:
        return default if default in choices else None
    mode = item["framing"]
    if mode not in choices or (
        default in choices
        and default != mode
        and (default, mode) not in (("assembly", "oblique"), ("rear_oblique", "oblique"))
    ):
        raise ValueError(f"{key}: invalid camera framing")
    return mode


def check_views(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
        raise ValueError("presentation.views needs 1..32 camera records")
    cameras = {}
    limits = {
        "width": (1, 5000),
        "aspect": (0.5, 5),
        "yaw": (-360, 360),
        "pitch": (-89, 89),
        "distance": (1, 10),
        "exposure": (-4, 4),
        "fill": (0, 2),
    }
    required = {"id", "center", "width", "aspect", "yaw", "pitch", "distance"}
    for item in rows:
        if not isinstance(item, dict) or not required <= item.keys() <= required | {
            "exposure",
            "lighting",
            "projection",
            "framing",
            "mark",
            "lightBounds",
            "fill",
            "paper",
        }:
            raise ValueError("invalid camera fields in presentation.views")
        key = item["id"]
        if not isinstance(key, str) or not re.fullmatch("[a-z][a-z0-9_-]{0,23}", key) or key in cameras:
            raise ValueError("invalid or duplicate camera id")
        if not vec(item["center"]) or any(abs(x) > 10000 for x in item["center"]):
            raise ValueError(f"{key}: invalid camera center")
        for param, (lo, hi) in limits.items():
            value = item.get(param, 0)
            if not number(value) or not lo <= value <= hi:
                raise ValueError(f"{key}: invalid camera {param}")
        if item.get("projection", "perspective") not in ("perspective", "orthographic"):
            raise ValueError(f"{key}: invalid projection")
        framing(item)
        if item.get("lighting", "studio") not in ("macro", "studio") or item.get("mark", "left") not in (
            "left",
            "right",
            "compact",
            "center",
        ):
            raise ValueError(f"{key}: invalid lighting or proof mark")
        if "paper" in item and not (vec(item["paper"]) and all(0 <= v <= 1 for v in item["paper"])):
            raise ValueError(f"{key}: invalid backdrop color")
        if "lightBounds" in item:
            box = item["lightBounds"]
            if not (
                isinstance(box, list)
                and len(box) == 2
                and all(vec(v) for v in box)
                and all(-10000 <= a < b <= 10000 for a, b in zip(*box))
            ):
                raise ValueError(f"{key}: invalid lighting bounds")
        cameras[key] = item
    return cameras

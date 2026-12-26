"""Validate one JSON illustration and optionally compare its published SVG."""

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from drawing import check
from render import ASSETS, load_model, render


def contrast(fg, bg):
    def luminance(color):
        channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
        return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055)**2.4)
                   for w, v in zip((.2126, .7152, .0722), channels))

    low, high = sorted([luminance(fg), luminance(bg)])
    return (high + .05) / (low + .05)


def audit(svg, reading_width=None):
    """Inspect renderer output. Geometry checks live next to their layout algorithms."""
    settings = json.loads((ASSETS / "tokens.json").read_text(encoding="utf-8"))
    colors = settings["colors"]
    root = ET.fromstring(svg)
    ids, idle, links = set(), set(), set()
    sizes = []
    for node in root.iter():
        key = node.get("id")
        if key:
            check(key not in ids, f"duplicate SVG id {key}")
            ids.add(key)
            if node.get("data-idle") == "true":
                idle.add(key)
        if node.tag.endswith("}text"):
            sizes.append(float(node.get("font-size")))
            if root.get("data-layout"):
                for bg in ("canvas", "surface", "primarySurface"):
                    check(contrast(node.get("fill"), colors[bg]) >= 4.5,
                          f"low-contrast text {node.text!r} against {bg}")
        if "data-from" in node.attrib or "data-to" in node.attrib:
            a, b = node.get("data-from"), node.get("data-to")
            check(a and b and a != b and (a, b) not in links, f"invalid edge {a} → {b}")
            links.add((a, b))
    for a, b in links:
        for name in (a, b):
            key = name if root.get("data-layout") == "comparison" else "node-" + name
            check(key in ids and key not in idle, f"missing or idle endpoint {key}")
    for node in root.iter():
        for attr, value in node.attrib.items():
            if attr.split("}")[-1] in ("href", "src"):
                check(value.startswith("#") and value[1:] in ids, f"unresolved reference {value}")
            for target in re.findall(r"url\((.*?)\)", value):
                check(target.startswith("#") and target[1:] in ids, f"unresolved reference {target}")
    check(sizes and (links or root.get("data-layout") == "metrics"), "missing labels or paths")
    width = settings["readingWidth"] if reading_width is None else reading_width
    check(width > 0, "reading width must be positive")
    size = min(sizes) * min(1, width / int(root.get("width")))
    check(size >= settings["minReadingSize"],
          f"smallest text {size:.1f}px at {width}px. Split the diagram or use a wider view.")
    return f"{len(links)} edges, minimum text {size:.1f}px at {width}px"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--svg", type=Path, help="require an exact match to the current render")
    parser.add_argument("--width", type=int, help="intended display width in pixels")
    args = parser.parse_args()
    try:
        model = load_model(args.model)
        svg, _, _ = render(model)
        if args.svg:
            check(svg == args.svg.read_bytes(), "SVG differs from the current source or renderer")
        summary = audit(svg, args.width)
        if model.get("layout") == "layered":
            check(not re.search(r"红色?实线|红线|red (?:line|path)", model["description"], re.I),
                  "review the description: light layered focus lines are blue")
        print(f"OK  {args.model} · {summary}")
    except (ValueError, TypeError, KeyError, OSError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

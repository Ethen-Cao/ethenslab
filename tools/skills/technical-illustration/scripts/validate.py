"""Check sources, topology, paint surfaces and optionally the exported SVGs."""

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from drawing import check
from inspection import contrast, expected_edges, inspect_paint
from render import ASSETS, load_model, render
from source import inspect_svg, scan


def audit(svg, reading_width=None, *, fonts=False, model=None):
    """Inspect renderer output. Geometry checks live next to their layout algorithms."""
    settings = json.loads((ASSETS / "tokens.json").read_text(encoding="utf-8"))
    inspect_svg(svg)
    root = ET.fromstring(svg)
    inspect_paint(root, fonts)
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
        if "data-from" in node.attrib or "data-to" in node.attrib:
            a, b = node.get("data-from"), node.get("data-to")
            check(a and b and a != b and (a, b) not in links, f"invalid edge {a} → {b}")
            links.add((a, b))
    if model is not None:
        expected = expected_edges(model)
        check(links == expected, f"model and SVG disagree: missing {expected-links}, extra {links-expected}")
    if root.get("data-layout") == "pipeline":
        stages = [n.get("id")[5:] for n in root if n.get("id", "").startswith("node-")]
        check(links == set(zip(stages, stages[1:])), "pipeline stages are disconnected or out of order")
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
    check(sizes and (links or root.get("data-layout") in ("metrics", "intervals", "paired")), "missing labels or paths")
    width = settings["readingWidth"] if reading_width is None else reading_width
    check(width > 0, "reading width must be positive")
    size = min(sizes) * min(1, width / int(root.get("width")))
    check(size >= settings["minReadingSize"],
          f"smallest text {size:.1f}px at {width}px. Split the diagram or use a wider view.")
    return f"{len(links)} edges, minimum text {size:.1f}px at {width}px"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path, nargs="+")
    parser.add_argument("--svg", type=Path, help="one matching SVG, or a directory of same-stem SVGs")
    parser.add_argument("--width", type=int, help="intended display width in pixels")
    parser.add_argument("--fonts", action="store_true", help="also verify actual local font advances with Pango")
    parser.add_argument("--step", help="compare a single named explanation step")
    parser.add_argument("--embed-model", action="store_true", help="compare output containing source metadata")
    parser.add_argument("--strict", action="store_true", help="fail on unresolved editorial reminders")
    args = parser.parse_args()
    if args.svg and len(args.models) > 1:
        if not args.svg.is_dir() or len({f.stem for f in args.models}) != len(args.models):
            parser.error("batch --svg requires a directory and unique model basenames")
    failed = 0
    for path in args.models:
        try:
            model = load_model(path)
            warnings = scan(model)
            if model.get("layout") == "layered" and isinstance(model.get("description"), str):
                check(not re.search(r"红色?实线|红线|red (?:line|path)", model.get("description", ""), re.I),
                      "review the description: light layered focus lines are blue")
            svg = render(model, step=args.step, embed_model=args.embed_model)[0]
            if args.svg:
                output = args.svg / (path.stem + ".svg") if args.svg.is_dir() else args.svg
                actual = output.read_bytes()
                warnings.extend(inspect_svg(actual))
                check(svg == actual, f"{output}: SVG differs from current source or renderer")
            for warning in dict.fromkeys(warnings):
                print(f"WARNING {path}: {warning}", file=sys.stderr)
            check(not (args.strict and warnings), "review reminders before publication")
            summary = audit(svg, args.width, fonts=args.fonts, model=model)
            if args.step is None:
                for step in model.get("steps", []):
                    audit(render(model, step=step["id"])[0], args.width, fonts=args.fonts, model=model)
            print(f"OK  {path} · {summary}")
        except (ValueError, TypeError, KeyError, OSError, ET.ParseError) as error:
            failed += 1
            print(f"ERROR {path}: {error}", file=sys.stderr)
    if failed:
        parser.exit(1, f"{failed}/{len(args.models)} model(s) failed\n")


if __name__ == "__main__":
    main()

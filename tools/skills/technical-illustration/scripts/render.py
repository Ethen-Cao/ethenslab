#!/usr/bin/env python3
"""Render a technical illustration from JSON to standalone SVG and optional PNG."""

import argparse
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from drawing import check, label
from layouts import classic

ASSETS = SCRIPTS.parent / "assets"


def load_model(source):
    def unique(pairs):
        obj = dict(pairs)
        check(len(obj) == len(pairs), "duplicate JSON key")
        return obj

    return json.loads(source.read_text(encoding="utf-8"), object_pairs_hook=unique)


def render(model):
    check(isinstance(model, dict), "expected a JSON object")
    if "layout" not in model:
        return classic.render(model)
    from layouts import comparison, flow, layered, metrics

    modes = {"fanout": flow.render, "aggregation": flow.render, "pipeline": flow.render,
             "comparison": comparison.render, "layered": layered.render, "metrics": metrics.render}
    mode = label(model["layout"])
    check(mode in modes, f"unknown layout {mode}, choose from {', '.join(modes)}")
    label(model.get("title"))
    label(model.get("description"))
    tokens = json.loads((ASSETS / "tokens.json").read_text(encoding="utf-8"))
    return modes[mode](model, tokens)


def export_png(data, w, h, scale):
    import io

    import gi

    gi.require_version("Rsvg", "2.0")
    import cairo
    from gi.repository import Rsvg

    check(w > 0 and h > 0 and 0 < w * h * scale**2 <= 40_000_000, "invalid PNG size")
    vp = Rsvg.Rectangle()
    vp.width = w * scale
    vp.height = h * scale
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * scale, h * scale)
    Rsvg.Handle.new_from_data(data).render_document(cairo.Context(surface), vp)
    stream = io.BytesIO()
    surface.write_to_png(stream)
    return stream.getvalue()


def at_width(data, w, h, width):
    check(1 <= width <= 16000, "PNG width must be 1..16000")
    return export_png(data, width, max(1, round(h * width / w)), 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--png", type=Path)
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--scale", type=int, choices=(1, 2, 3, 4), default=2)
    size.add_argument("--png-width", type=int, help="exact output width for a reading-size preview")
    args = parser.parse_args()
    try:
        check(
            args.svg.suffix.lower() == ".svg" and (not args.png or args.png.suffix.lower() == ".png"),
            "use .svg and .png file extensions",
        )
        targets = [args.model, args.svg] + ([args.png] if args.png else [])
        check(len({f.resolve() for f in targets}) == len(targets), "use distinct input and output paths")
        svg, w, h = render(load_model(args.model))
        outputs = [(args.svg, svg)]
        check(args.png or args.png_width is None, "--png-width requires --png")
        if args.png:
            png = (at_width(svg, w, h, args.png_width) if args.png_width is not None
                   else export_png(svg, w, h, args.scale))
            outputs.append((args.png, png))
        for target, data in outputs:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            print(target)
    except (ValueError, KeyError, TypeError, ImportError, OSError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()

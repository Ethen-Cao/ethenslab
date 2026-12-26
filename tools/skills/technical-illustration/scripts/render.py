#!/usr/bin/env python3
"""Render static illustrations and optional offline presentation steps."""
import argparse
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from drawing import check, label
from layouts import classic, comparison, flow, intervals, layered, metrics, paired, references
from source import embed, extract, load_model, prepare, scan
from steps import explain

ASSETS = SCRIPTS.parent / "assets"


def render(model, *, step=None, embed_model=False):
    check(isinstance(model, dict), "expected a JSON object")
    scan(model)
    source = prepare(model)
    if "$schema" in source:
        label(source.pop("$schema"))  # Editor-only hint. Never load user-provided URLs.
    if "layout" not in source:
        check(step is None, "steps require a light layout")
        result = classic.render(source)
    else:
        modes = {"fanout": flow.render, "aggregation": flow.render, "pipeline": flow.render,
                 "comparison": comparison.render, "layered": layered.render, "metrics": metrics.render,
                 "intervals": intervals.render, "paired": paired.render, "references": references.render}
        mode = label(source["layout"])
        check(mode in modes, f"invalid layout {mode}")
        tokens = json.loads((ASSETS / "tokens.json").read_text(encoding="utf-8"))
        result = modes[mode]({k: v for k, v in source.items() if k != "steps"}, tokens)
        if "steps" in source or step is not None:
            result = explain(result, source.get("steps"), step, tokens)
    if embed_model:
        svg, w, h = result
        return embed(svg, model), w, h
    return result


def export_png(data, w, h, scale):
    import io

    check(w > 0 and h > 0 and 0 < w * h * scale**2 <= 40_000_000, "invalid PNG size")
    try:
        import gi
        gi.require_version("Rsvg", "2.0")
        import cairo
        from gi.repository import Rsvg
    except (ImportError, ValueError) as error:
        binary = shutil.which("rsvg-convert")
        if not binary:
            raise ValueError("PNG needs PyGObject + librsvg + Pycairo or rsvg-convert") from error
        print("PNG backend: rsvg-convert", file=sys.stderr)
        proc = subprocess.run([binary, "--width", str(w*scale), "--height", str(h*scale)],
                              input=data, capture_output=True, timeout=45)
        check(not proc.returncode and proc.stdout.startswith(b"\x89PNG\r\n\x1a\n"),
              proc.stderr.decode(errors="replace")[:320] or "rsvg-convert failed")
        return proc.stdout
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


def outputs(args):
    if args.extract:
        check(args.svg.suffix.lower() == ".json" and args.model.suffix.lower() == ".svg" and
              not (args.png or args.png_width or args.step or args.steps_dir or args.embed_model),
              "use --extract input.svg output.json without render options")
        model = extract(args.model.read_bytes())
        render(model)
        return [(args.svg, (json.dumps(model, indent=2, ensure_ascii=False) + "\n").encode())]
    check(args.svg.suffix.lower() == ".svg" and (not args.png or args.png.suffix.lower() == ".png"),
          "use .svg and .png file extensions")
    check(args.png or args.png_width is None, "--png-width requires --png")
    model = load_model(args.model)
    for warning in scan(model):
        print(f"warning: {warning}", file=sys.stderr)
    svg, w, h = render(model, step=args.step, embed_model=args.embed_model)
    result = [(args.svg, svg)]
    if args.steps_dir:
        check(model.get("steps"), "--steps-dir requires steps")
        for step in model["steps"]:
            name = args.steps_dir / f"{args.svg.stem}-{step['id']}.svg"
            result.append((name, render(model, step=step["id"], embed_model=args.embed_model)[0]))
    if args.png:
        result.append((args.png, at_width(svg, w, h, args.png_width) if args.png_width is not None
                       else export_png(svg, w, h, args.scale)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--png", type=Path)
    parser.add_argument("--embed-model", action="store_true", help="include a distributable JSON source")
    parser.add_argument("--extract", action="store_true", help="recover source from input.svg into output.json")
    views = parser.add_mutually_exclusive_group()
    views.add_argument("--step", help="export a named explanation step")
    views.add_argument("--steps-dir", type=Path, help="also export all static steps to this directory")
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--scale", type=int, choices=(1, 2, 3, 4), default=2)
    size.add_argument("--png-width", type=int, help="exact output width for a reading-size preview")
    args = parser.parse_args()
    try:
        result = outputs(args)
        paths = [args.model, *(name for name, _ in result)]
        check(len({p.resolve() for p in paths}) == len(paths), "use distinct input and output paths")
        for target, data in result:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            print(target)
    except (ValueError, KeyError, TypeError, ImportError, OSError, subprocess.TimeoutExpired, ET.ParseError) as e:
        parser.error(f"{args.model}: {e}")


if __name__ == "__main__":
    main()

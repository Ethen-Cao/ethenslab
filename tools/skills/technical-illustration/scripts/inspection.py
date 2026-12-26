"""Inspect the final static, untransformed text and its visible paint surfaces."""
import re
from functools import lru_cache

from drawing import check, measure
from geometry import edge_boxes


@lru_cache(maxsize=128)
def luminance(color):
    check(re.fullmatch("#[0-9a-fA-F]{6}", color or ""), f"expected solid colour: {color}")
    channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055)**2.4)
               for w, v in zip((.2126, .7152, .0722), channels))


def contrast(fg, bg):
    low, high = sorted([luminance(fg), luminance(bg)])
    return (high + .05) / (low + .05)


def font_reader():
    """An optional audit only. Never let installed fonts change SVG serialization."""
    try:
        import gi
        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo
    except (ValueError, ImportError) as exc:
        raise ValueError("--fonts needs PyGObject, Pango and PangoCairo") from exc
    context = PangoCairo.FontMap.get_default().create_context()
    if hasattr(context, "set_round_glyph_positions"):
        context.set_round_glyph_positions(False)

    def read(text, family, size, weight):
        font = Pango.FontDescription()
        font.set_family(family)
        font.set_absolute_size(size * Pango.SCALE)
        font.set_weight(Pango.Weight(weight))
        layout = Pango.Layout.new(context)
        layout.set_font_description(font)
        layout.set_text(text, -1)
        check(not layout.get_unknown_glyphs_count(), f"missing glyph: {text!r}")
        return layout.get_size()[0] / Pango.SCALE
    return read


def inspect_paint(root, fonts=False):
    """Use paint order and opaque rectangles. Defs and transformed glyphs contain no text."""
    modern = bool(root.get("data-layout"))
    read = font_reader() if fonts else None
    boxes, labels, segments = [], [], []
    x0, y0, w, h = map(float, root.get("viewBox").split())

    def surface(x, y):
        for left, top, right, bottom, fill in reversed(boxes):
            if left <= x <= right and top <= y <= bottom:
                return fill
        raise ValueError(f"missing opaque background at {x:g},{y:g}")

    def visit(n, linked=False):
        tag = n.tag.split("}")[-1]
        if tag in ("defs", "metadata") or n.get("transform"):
            return
        linked = linked or "data-from" in n.attrib
        if tag == "rect" and n.get("fill") not in ("none", None) and n.get("opacity", "1") == "1":
            x, y, width, height = (float(n.get(a, 0)) for a in ("x", "y", "width", "height"))
            if modern and {"data-value", "data-total", "data-start"}.intersection(n.attrib):
                bg = surface(x + width/2, y + height/2)
                paints = [n.get("fill")]
                if n.get("stroke") not in (None, "none"):
                    paints.append(n.get("stroke"))
                check(max(contrast(c, bg) for c in paints) >= 3, f"low-contrast bar on {bg}")
            boxes.append((x, y, x + width, y + height, n.get("fill")))
        if tag == "circle" and modern and (linked or root.get("data-layout") == "metrics"):
            bg = surface(float(n.get("cx")), float(n.get("cy")))
            paints = [c for c in (n.get("fill"), n.get("stroke")) if c not in (None, "none")]
            check(any(contrast(c, bg) >= 3 for c in paints), f"low-contrast marker on {bg}")
        if tag == "path" and modern and (linked or n.get("data-edge")):
            stroke = n.get("stroke")
            fg = n.get("fill") if stroke in ("none", None) else stroke
            for box in edge_boxes(n.get("d"), float(n.get("stroke-width", 1))/2):
                x, y, u, v = box
                bg = surface((x+u)/2, (y+v)/2)
                check(contrast(fg, bg) >= 3, f"low-contrast edge {fg} on {bg}")
                segments.append(box)
        if tag == "text":
            text = n.text or ""
            size, weight = float(n.get("font-size")), int(n.get("font-weight", 400))
            x, y = float(n.get("x")), float(n.get("y"))
            family = n.get("font-family", root.get("font-family"))
            width = (read(text, family, size, weight) if read else
                     measure(text, size, weight, "monospace" in family))
            left = x - {"start": 0, "middle": width/2, "end": width}[n.get("text-anchor", "start")]
            right = left + width
            bg = surface((left+right)/2, y-size*.35)
            check(n.get("data-bg", bg).lower() == bg.lower(), f"background differs for {text!r}")
            fg = n.get("fill")
            check(contrast(fg, bg) >= 4.5, f"low-contrast text {text!r}: {fg} on {bg}")
            if read:
                check(x0 <= left and right <= x0+w and y0 <= y-size*.9 and y+size*.22 <= y0+h,
                      f"rendered label outside viewport: {text!r}")
                check(width <= float(n.get("data-room", "inf")) + .5,
                      f"rendered label exceeds available width: {text!r}")
                check(all(surface(t, y-size*.35) == bg for t in (left, right)),
                      f"rendered label crosses background: {text!r}")
                labels.append((text, (left, y-size*.9, right, y+size*.22)))
        for child in n:
            visit(child, linked)
    visit(root)
    for i, (name, (x, y, u, v)) in enumerate(labels):
        def intersects(b):
            return x < b[2] and u > b[0] and y < b[3] and v > b[1]
        check(not any(map(intersects, segments)), f"rendered label crosses edge: {name!r}")
        for other, b in labels[:i]:
            check(not intersects(b), f"rendered labels collide: {name!r}, {other!r}")


def expected_edges(model):
    """Derive the contracts independently of graphical layout and endpoint counts."""
    mode = model.get("layout")
    if not mode or mode == "layered":
        return {tuple(edge[:2]) for edge in model["edges"]}
    if mode == "pipeline":
        ids = [n["id"] for n in model["stages"]]
        return set(zip(ids, ids[1:]))
    if mode == "references":
        table = model["table"]["id"]
        return {(model["source"]["id"], table)} | {(table, n["id"]) for n in model["targets"]}
    if mode in ("fanout", "aggregation"):
        forward = mode == "fanout"
        hub = model["hub"]["id"]
        links = {(model["input"]["id"], hub) if forward else (hub, model["output"]["id"])}
        for b in model["branches" if forward else "inputs"]:
            start, end = (hub, b["output"]["id"]) if forward else (b["id"], hub)
            if "step" in b:
                links.add((start, b["step"]["id"]))
                start = b["step"]["id"]
            links.add((start, end))
        return links
    if mode == "comparison":
        links = set()
        for prefix, s in zip(("before-", "after-"), model["states"]):
            key = s["selected"]
            a, b = (key, "output") if "sources" in model else ("source", key)
            links.update([(prefix+a, prefix+"switch"), (prefix+"switch", prefix+b)])
        return links
    return set()

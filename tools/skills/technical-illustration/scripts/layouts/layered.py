"""Lightweight bands over the existing layered model and orthogonal router."""

from drawing import Canvas, check, label, measure
from layouts.classic import ENDS, OPS, connect, layout, routes
from symbols import icon


def _bands(layers, nodes):
    """Retain the validated columns and gutters. Compact rows independently of active links."""
    y, bands = 16, []
    for i, (role, _, _, panels) in enumerate(layers):
        row = [n for n in nodes.values() if n["row"] == i]
        operators = any(n["kind"] in OPS for n in row)
        extra = 24 if any("note" in n for n in row) else 0
        height = (96 if role == "output" else 160 if operators else 120) + extra
        for n in row:
            if role == "output":
                n.update(top=y, cy=y + 28, bottom=y + height)
            elif n["kind"] in OPS:
                # The classic router computes its port offsets on a circle of radius 28.
                n.update(top=y + 52, cy=y + 80, bottom=y + height - 16)
            else:
                n.update(top=y + 48, cy=y + 76 + extra // 2, bottom=y + 104 + extra)
        bands.append((role, y, height, panels))
        y += height + 48
    return bands, y - 48


def _panel(c, left, right, y, h, title, inputs):
    c.rect(left, y, right - left, h, c.colors["surface"], r=c.tokens["radius"])
    # Vertical inputs can pass through a heading row. Use the first uninterrupted span.
    xs = [left, *sorted(x for x in inputs if left < x < right), right]
    width = measure(label(title), 18)
    start = next((a + 16 for a, b in zip(xs, xs[1:]) if b - a >= width + 32), None)
    check(start is not None, f"No room for band title {title!r}. Shorten it or realign inputs.")
    c.text(start, y + 30, title, 18, c.colors["secondary"], 500, "start")


def _link(c, a, b, focus, points):
    color = c.colors["primary"] if focus else c.colors["secondary"]
    x, y = points[-1]
    px, py = points[-2]
    dx, dy = (0, 1) if y > py else (1 if x > px else -1, 0)
    check(abs(x - px) + abs(y - py) >= 16, f"{a}->{b}: no space for arrowhead")
    u, v = x - dx * 10, y - dy * 10
    d = "M" + " L".join(f"{p} {q}" for p, q in [*points[:-1], (u, v)])
    stem = c.path(d, color, 3 if focus else 2)
    stem.set("data-from", a)
    stem.set("data-to", b)
    if not focus:
        stem.set("stroke-dasharray", "2 6")
    c.path(f"M{x} {y} L{u+5*dy} {v-5*dx} L{u-5*dy} {v+5*dx} Z", "none", fill=color)


def _node(c, n, nodes, focus):
    x, y, kind, room = n["cx"], n["cy"], n["kind"], n["room"]
    p, idle = c.colors, n.get("idle", False)
    g = c.group(id="node-" + n["id"], data_idle="true" if idle else "false")
    fg = p["secondary"] if idle else p["primaryText"] if focus else p["ink"]
    bg = p["primarySurface"] if focus else p["canvas"]
    border = p["primary"] if focus else p["border"]
    required = max(measure(n["label"], 20), measure(n.get("note", ""), 18))
    if kind in OPS or kind in ENDS:
        if kind in OPS:
            c.circle(x, y, 28, bg, border, 1.5, parent=g)
        glyph = g
        if kind == "switch" and not idle and nodes[n["outputs"][0]]["cx"] < x:
            glyph = c.group(parent=g, transform=f"translate({2*x} 0) scale(-1 1)")
        icon(c, kind, x, y, 32 if kind in OPS else 40, fg, parent=glyph)
        baseline = y + (56 if kind in OPS else 48)
    else:
        width = min(room, max(176, required + 32))
        box = c.rect(x - width / 2, n["top"], width, n["bottom"] - n["top"],
                     bg, border, c.tokens["radius"], 1.5, parent=g)
        if idle:
            box.set("stroke-dasharray", "5 5")
        room = width - 20
        baseline = y - 5 if "note" in n else y + 7
    check(required <= room, f"{n['id']}: label or note too wide for the column")
    c.text(x, baseline, n["label"], 20, fg, 600, parent=g)
    if "note" in n:
        c.text(x, baseline + 24, n["note"], 18, p["secondary"], parent=g)


def render(model, tokens):
    source = {k: v for k, v in model.items() if k != "layout"}
    source.setdefault("width", tokens["width"])
    width, _, layers, nodes = layout(source)
    bands, height = _bands(layers, nodes)
    lines = routes(connect(source["edges"], nodes), nodes, bands)
    c = Canvas(model, tokens, width, height)
    for i, (role, y, h, panels) in enumerate(bands):
        if role != "output":
            inputs = [pts[-1][0] for a, b, _, pts in lines
                      if nodes[a]["row"] < i == nodes[b]["row"]]
            for left, right, title in panels:
                _panel(c, left, right, y, h, title, inputs)
    focus = set()
    for a, b, highlighted, pts in lines:
        _link(c, a, b, highlighted, pts)
        if highlighted:
            focus.add(a)
            if nodes[b]["kind"] in ENDS:
                focus.add(b)
    for name, node in nodes.items():
        highlight = name in focus or (not focus and node["kind"] in OPS and not node.get("idle"))
        _node(c, node, nodes, highlight)
    return c.finish()

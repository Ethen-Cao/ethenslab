"""Lightweight bands over the existing layered model and orthogonal router."""

from drawing import Canvas, check, label, measure
from layouts import classic
from symbols import ENDS, icon

OPS = classic.OPS | {"merge"}


def _bands(layers, nodes, tokens):
    """Size all nodes before routing, including inactive nodes in bypass corridors."""
    y, bands = 16, []
    for i, (role, _, _, panels) in enumerate(layers):
        row = [n for n in nodes.values() if n["row"] == i]
        operators = any(n["kind"] in OPS for n in row)
        extra = tokens["note"] + 6 if any("note" in n for n in row) else 0
        height = (96 if role == "output" else 160 if operators else 120) + extra
        for n in row:
            n["span"] = max(measure(n["label"], tokens["node"], 600),
                            measure(n.get("note", ""), tokens["note"]))
            check(n["span"] <= n["room"], f"{n['id']}: label or note too wide for the column")
        card_width = max([176] + [n["span"] + 32 for n in row if n["kind"] in {"step", "tile"}])
        for n in row:
            if role == "output":
                n.update(top=y, cy=y + 28, bottom=y + height)
            elif n["kind"] in OPS:
                # Shared router computes the port offsets on a circle of radius 28.
                n.update(top=y + 52, cy=y + 80, bottom=y + height - 12)
                n["span"] = max(56, n["span"])
            else:
                n.update(top=y + 48, cy=y + 76 + extra // 2, bottom=y + 104 + extra)
                width = min(n["room"], card_width)
                check(n["span"] <= width - 20, f"{n['id']}: text needs more card padding")
                n["span"] = width
        bands.append((role, y, height, panels))
        y += height + 48
    return bands, y - 48


def _clear_bypasses(lines, nodes):
    """Routes already reject collisions between edges. Check skipped rows here."""
    for a, b, _, pts in lines:
        start, end = nodes[a]["row"], nodes[b]["row"]
        if end > start + 1:
            x = pts[0][0]
            for node in nodes.values():
                if start < node["row"] < end:
                    check(abs(node["cx"] - x) >= node["span"] / 2 + 8,
                          f"{a}->{b}: bypass blocked by {node['id']} in row {node['row']}")


def _panel(c, left, right, y, h, title, inputs):
    c.rect(left, y, right - left, h, c.colors["surface"], r=c.tokens["radius"])
    # Include bypasses as well as terminating inputs when finding a free heading span.
    xs = [left, *sorted(x for x in inputs if left < x < right), right]
    size = c.tokens["note"]
    width = measure(label(title), size, 500)
    start = next((a + 16 for a, b in zip(xs, xs[1:]) if b - a >= width + 32), None)
    check(start is not None, f"No room for band title {title!r}. Shorten it or realign inputs.")
    c.text(start, y + 30, title, size, c.colors["secondary"], 500, "start", bg=c.colors["surface"])


def _link(c, a, b, focus, points):
    color = c.colors["primary"] if focus else c.colors["secondary"]
    x, y = points[-1]
    px, py = points[-2]
    dx, dy = (0, 1) if y > py else (1 if x > px else -1, 0)
    check(abs(x - px) + abs(y - py) >= 16, f"{a}->{b}: no space for arrowhead")
    u, v = x - dx * 10, y - dy * 10
    d = "M" + " L".join(f"{p} {q}" for p, q in [*points[:-1], (u, v)])
    edge = c.group(data_from=a, data_to=b)
    stem = c.path(d, color, c.tokens["link"] + (.5 if focus else -.5), parent=edge, edge=True)
    if not focus:
        stem.set("stroke-dasharray", "2 6")
    c.path(f"M{x} {y} L{u+5*dy} {v-5*dx} L{u-5*dy} {v+5*dx} Z", "none", fill=color, parent=edge, edge=True)


def _node(c, n, nodes, focus):
    x, y, kind = n["cx"], n["cy"], n["kind"]
    p, idle = c.colors, n.get("idle", False)
    g = c.group(id="node-" + n["id"], data_idle="true" if idle else "false")
    fg = p["secondary"] if idle else p["primaryText"] if focus else p["ink"]
    bg = p["primarySurface"] if focus else p["canvas"]
    border = p["primary"] if focus else p["border"]
    gap = c.tokens["note"] + 6
    if kind in OPS or kind in ENDS:
        if kind in OPS:
            c.circle(x, y, 28, bg, border, 1.5, parent=g)
        glyph = g
        if kind == "switch" and not idle and nodes[n["outputs"][0]]["cx"] < x:
            glyph = c.group(parent=g, transform=f"translate({2*x} 0) scale(-1 1)")
        icon(c, kind, x, y, 32 if kind in OPS else 40, fg, parent=glyph)
        if kind == "merge" and len(n["inputs"]) == 3:
            c.path(f"M{x} {y-12} V{y}", fg, 2.4, parent=g)
        if kind == "split" and len(n["outputs"]) == 3:
            c.path(f"M{x} {y-5} V{y+11} m-4 -4 l4 4 4 -4", fg, 2.4, parent=g)
        baseline = y + (56 if kind in OPS else 48)
        bg = p["surface"] if kind in OPS else p["canvas"]
    else:
        width = n["span"]
        box = c.rect(x - width / 2, n["top"], width, n["bottom"] - n["top"],
                     bg, border, c.tokens["radius"], 1.5, parent=g)
        if idle:
            box.set("stroke-dasharray", "5 5")
        baseline = y + 7 - (gap // 2 if "note" in n else 0)
    c.text(x, baseline, n["label"], c.tokens["node"], fg, 600, parent=g, bg=bg)
    if "note" in n:
        c.text(x, baseline + gap, n["note"], c.tokens["note"], p["secondary"], parent=g, bg=bg)


def render(model, tokens):
    source = {k: v for k, v in model.items() if k != "layout"}
    source.setdefault("width", tokens["width"])
    width, _, layers, nodes = classic.layout(source, ops=OPS, ends=ENDS)
    bands, height = _bands(layers, nodes, tokens)
    links = classic.connect(source["edges"], nodes, ops=OPS, ends=ENDS, bypass=True)
    lines = classic.routes(links, nodes, bands, ops=OPS, ends=ENDS)
    _clear_bypasses(lines, nodes)
    c = Canvas(model, tokens, width, height)
    for i, (role, y, h, panels) in enumerate(bands):
        if role != "output":
            inputs = [pts[-1][0] for a, b, _, pts in lines
                      if nodes[a]["row"] < i <= nodes[b]["row"]]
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

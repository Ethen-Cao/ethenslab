#!/usr/bin/env python3
"""Render a small layered signal-flow model to standalone SVG, optionally PNG."""

import argparse
import json
import math
import re
import unicodedata as ud
import xml.etree.ElementTree as ET
from pathlib import Path

INK, RED, WHITE = "#202124", "#D93025", "#FFFFFF"
BANDS = {
    "source": ("#3367C7", "#E8F0FE"),
    "process": ("#218344", "#B9E4C5"),
    "device": ("#5F6368", "#F1F3F4"),
}
OPS = {"mix", "split", "switch"}
ENDS = {"headphones", "speaker", "screen", "output"}
ID = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]*")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def fields(obj, allowed):
    check(isinstance(obj, dict), "expected an object")
    extra = set(obj) - set(allowed.split())
    check(not extra, f"unknown fields {sorted(extra)}")


def label(value):
    check(
        isinstance(value, str)
        and value.strip()
        and not any(ud.category(c) in ("Cc", "Cs") for c in value),
        f"invalid label {value!r}",
    )
    return value


def element(parent, tag, **params):
    attrs = {k.replace("_", "-"): str(v) for k, v in params.items()}
    return ET.SubElement(parent, tag, attrs)


def rect(g, x, y, w, h, color):
    return element(g, "rect", x=x, y=y, width=w, height=h, fill=color)


def path(g, d, color, thickness=3):
    return element(
        g,
        "path",
        d=d,
        fill="none",
        stroke=color,
        stroke_width=thickness,
        stroke_linejoin="round",
        stroke_linecap="round",
    )


def measure(s, size):
    return math.ceil(
        size
        * sum(
            1
            if ud.east_asian_width(c) in "WF"
            else 0.32
            if c in " ijltI.,:·|/"
            else 0.9
            if c in "MW@%mw"
            else 0.72
            if c.isupper()
            else 0.59
            for c in s
        )
    )


def text(g, x, y, s, color, size, room, bold=False, left=False):
    check(measure(s, size) <= room, f"Label too wide: {s!r}. Shorten it or widen the layout.")
    element(
        g,
        "text",
        x=x,
        y=y,
        fill=color,
        font_size=size,
        font_weight=700 if bold else 400,
        text_anchor="start" if left else "middle",
    ).text = s


def layout(model):
    fields(model, "title description columns width rows edges")
    label(model["title"])
    label(model["description"])
    cols, width = model.get("columns", 4), model.get("width", 1120)
    check(
        type(cols) is int and 1 <= cols <= 12 and type(width) is int and 480 <= width <= 3200,
        "columns 1..12, width 480..3200",
    )
    rows = model["rows"]
    check(isinstance(rows, list) and 2 <= len(rows) <= 12, "need 2..12 rows")
    nodes, layers, y = {}, [], 16
    for i, row in enumerate(rows):
        fields(row, "role groups label nodes")
        role = row["role"]
        check(role in (*BANDS, "output"), f"unknown role {role}")
        check(
            (role == "source") == (i == 0) and (role == "output") == (i == len(rows) - 1),
            "use one source row first, one output row last",
        )
        headers = row.get("groups", [row.get("label")]) if role != "output" else [None]
        check(not ("groups" in row and "label" in row), "use groups OR label")
        check(role != "output" or not {"label", "groups"}.intersection(row), "outputs have no band")
        check(isinstance(headers, list) and 0 < len(headers) <= cols, "invalid group count")
        check(isinstance(row["nodes"], list) and row["nodes"], "empty row")
        check(all(isinstance(n, dict) for n in row["nodes"]), "nodes must be objects")
        tall = any("note" in n for n in row["nodes"])
        h = (
            (168 if tall else 138)
            if role == "source"
            else (128 if tall else 98)
            if role == "output"
            else (202 if tall else 174)
        )
        band_w = (width - 40) / len(headers)
        bounds = []
        for j, title in enumerate(headers):
            x1 = round(20 + j * band_w) + (10 if j else 0)
            x2 = round(20 + (j + 1) * band_w) - (10 if j < len(headers) - 1 else 0)
            bounds.append((x1, x2, title))
        layers.append((role, y, h, bounds))
        prev = -1
        for item in row["nodes"]:
            fields(item, "id x label note kind idle")
            name, x = item["id"], item["x"]
            check(ID.fullmatch(name) and name not in nodes, f"invalid or duplicate id {name}")
            check(
                type(x) in (int, float) and prev < x < cols and x > 0,
                f"{name}: x must increase left to right in (0,{cols})",
            )
            prev = x
            kind = item.get("kind", {"source": "tile", "output": "output"}.get(role, "step"))
            allowed = {"tile"} if role == "source" else ENDS if role == "output" else OPS | {"step"}
            check(kind in allowed, f"{name}: invalid {role} kind {kind}")
            check(type(item.get("idle", False)) is bool, f"{name}: idle must be boolean")
            label(item["label"])
            if "note" in item:
                label(item["note"])
            cx = round(20 + (width - 40) * x / cols)
            top, bottom = (
                (y + 64, y + h - 16)
                if kind == "tile"
                else (y + 6, y + h)
                if kind in ENDS
                else ((y + 71, y + h - 2) if kind in OPS else (y + 69, y + h - 21))
            )
            band = next(((x1, x2) for x1, x2, _ in bounds if x1 < cx < x2), None)
            check(band, f"{name}: center in a gutter")
            nodes[name] = dict(
                item,
                kind=kind,
                cx=cx,
                cy=y + 99,
                top=top,
                bottom=bottom,
                row=i,
                band=band,
                inputs=[],
                outputs=[],
            )
        for a, b, t in bounds:
            group = [n for n in nodes.values() if n["row"] == i and n["band"] == (a, b)]
            check(group, f"empty group {t}")
            for n in group:
                x = n["cx"]
                room = min(
                    [2 * (x - a) - 28, 2 * (b - x) - 28]
                    + [abs(x - p["cx"]) - 18 for p in group if p != n]
                )
                check(room >= 78, f"{n['id']}: insufficient room inside group")
                n["room"] = room
        # Layout is computed independently of which routes are active.
        y += h + (64 if i + 1 < len(rows) - 1 else 46)
    return width, y - 30, layers, nodes


def connect(edges, nodes):
    check(isinstance(edges, list) and edges, "need a signal path")
    links = []
    for e in edges:
        check(
            isinstance(e, list) and len(e) in (2, 3) and (len(e) == 2 or e[2] == "focus"),
            f"invalid edge {e}",
        )
        a, b = e[:2]
        check(a in nodes and b in nodes and a != b, f"unknown node or self loop {e}")
        src, dst = nodes[a], nodes[b]
        check(b not in src["outputs"], f"duplicate edge {e}")
        delta = dst["row"] - src["row"]
        if delta == 0:
            check(src["band"] == dst["band"], f"{e}: same-row operators must share a band")
            lo, hi = sorted([src["cx"], dst["cx"]])
            check(
                src["kind"] in OPS
                and dst["kind"] in OPS
                and not any(n["row"] == src["row"] and lo < n["cx"] < hi for n in nodes.values()),
                f"{e}: same-row edges require adjacent operators",
            )
        else:
            check(delta == 1, f"{e}: connect successive rows")
        src["outputs"].append(b)
        dst["inputs"].append(a)
        links.append((a, b, len(e) == 3))
    for k, n in nodes.items():
        a, b = len(n["inputs"]), len(n["outputs"])
        kind = n["kind"]
        if n.get("idle"):
            check(not a and not b, f"{k}: idle node has active edges")
            continue
        check((a or kind == "tile") and (b or kind in ENDS), f"{k}: broken signal path")
        if kind == "mix":
            check(a >= 2 and b == 1, f"{k}: mix needs multiple inputs and one output")
        elif kind == "split":
            check(a == 1 and b >= 2, f"{k}: split needs one input and multiple outputs")
        else:
            check(a <= 1 and b <= 1, f"{k}: use explicit mix/split, switch selects one route")
    reached = set()
    queue = [k for k, n in nodes.items() if not n["inputs"]]
    while queue:
        k = queue.pop()
        if k in reached:
            continue
        reached.add(k)
        queue.extend(j for j in nodes[k]["outputs"] if set(nodes[j]["inputs"]) <= reached)
    check(len(reached) == len(nodes), "cycle in routes")
    return links


def port(n, peer, key, nodes):
    ids = sorted((k for k in n[key] if nodes[k]["row"] != n["row"]), key=lambda k: nodes[k]["cx"])
    check(len(ids) <= 3, "more than three ports on the same side")
    # A vertically aligned signal stays straight. Give the second input its own port.
    if len(ids) == 2 and any(nodes[k]["cx"] == n["cx"] for k in ids):
        dx = 18 * ((nodes[peer]["cx"] > n["cx"]) - (nodes[peer]["cx"] < n["cx"]))
    else:
        dx = round((ids.index(peer) - (len(ids) - 1) / 2) * 16)
    y = (
        n["bottom"]
        if key == "outputs"
        else n["top"] + (round(28 - math.sqrt(28**2 - dx**2)) if dx and n["kind"] in OPS else 0)
    )
    return n["cx"] + dx, y


def routes(links, nodes, layers):
    lines = []
    for a, b, focus in links:
        n, m = nodes[a], nodes[b]
        if n["row"] == m["row"]:
            sign = 1 if m["cx"] > n["cx"] else -1
            pts = [(n["cx"] + 28 * sign, n["cy"]), (m["cx"] - 28 * sign, m["cy"])]
        else:
            x, y = port(n, b, "outputs", nodes)
            u, v = port(m, a, "inputs", nodes)
            turn = layers[m["row"]][1] - (22 if m["kind"] in ENDS else 32)
            pts = [(x, y)] + ([] if x == u else [(x, turn), (u, turn)]) + [(u, v)]
        lines.append((a, b, focus, pts))
    # Open crossings in this compact layout are ambiguous. Reject them before export.
    segments = []
    for a, b, _, points in lines:
        for p, q in zip(points, points[1:]):
            s = (min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
            for other, t in segments:
                if other == (a, b):
                    continue
                if s[0] <= t[2] + 5 and t[0] <= s[2] + 5 and s[1] <= t[3] + 5 and t[1] <= s[3] + 5:
                    raise ValueError(
                        f"Routes {a}->{b} and {other} intersect. Realign columns or separate views."
                    )
            segments.append(((a, b), s))
    return lines


def draw_link(g, points, focus):
    col = RED if focus else INK
    x, y = points[-1]
    px, py = points[-2]
    dx, dy = (0, 1) if y > py else (1 if px < x else -1, 0)
    check(abs(x - px) + abs(y - py) >= 18, "not enough space for an arrow")
    u, v = x - dx * 13, y - dy * 13
    shaft = path(
        g, "M" + " L".join(f"{a} {b}" for a, b in [*points[:-1], (u, v)]), col, 4 if focus else 3
    )
    if not focus:
        shaft.set("stroke-dasharray", "1 8")
    element(
        g, "polygon", points=f"{x},{y} {u + 7 * dy},{v - 7 * dx} {u - 7 * dy},{v + 7 * dx}", fill=col
    )


def glyph(g, kind, x, y, idle, flip):
    c = "#697580" if idle else RED if kind in OPS else INK
    icon = element(g, "g", transform=f"translate({x} {y})")
    element(icon, "circle", cx=0, cy=0, r=28, fill=WHITE if kind in OPS else "#EDF1F5")
    shapes = {
        "mix": "M-11 0 H11 M0 -11 V11",
        "split": "M0 -14 V-3 M-13 11 V-3 H13 V11 M-18 6 L-13 11 L-8 6 M8 6 L13 11 L18 6",
        "switch": "M0 -15 V-6 L13 8 M-13 12 V15 M13 12 V15",
        "screen": "M-16 -12 H16 V9 H-16 Z M0 9 V15 M-8 15 H8",
        "speaker": "M-15 -6 H-9 L0 -14 V14 L-9 6 H-15 Z M6 -6 Q12 0 6 6 M11 -12 Q22 0 11 12",
        "headphones": "M-16 7 V0 A16 16 0 0 1 16 0 V7 M-16 2 H-9 V14 H-16 Z M16 2 H9 V14 H16 Z",
        "output": "M0 -11 A11 11 0 1 1 0 11 A11 11 0 1 1 0 -11 Z",
    }
    if flip:
        icon.set("transform", f"translate({x} {y}) scale(-1 1)")
    path(icon, shapes[kind], c, 6 if kind == "mix" else 3.5 if kind in OPS else 3)


def draw_node(root, n, nodes):
    x, y, k, w = n["cx"], n["cy"], n["kind"], n["room"]
    a, b = n["top"], n["bottom"]
    idle = n.get("idle", False)
    fg = "#566474" if idle else INK
    g = element(root, "g", id="node-" + n["id"])
    if k == "tile":
        w = min(w, 540)
        half = w // 2
        rect(g, x - half, a, 2 * half, b - a, "#E1E6ED" if idle else "#1967D2")
        rect(g, x - half, a, 2 * half, 44 if "note" in n else b - a, "#5C6B7A" if idle else "#174EA6")
        text(g, x, a + 30 if "note" in n else (a + b) // 2 + 8, n["label"], WHITE, 23, w - 18, True)
        if "note" in n:
            text(g, x, a + 75, n["note"], fg if idle else WHITE, 21, w - 16)
    elif k == "step":
        w = min(w, 260)
        rect(g, x - w // 2, a, w, b - a, WHITE)
        text(g, x, (a + b) // 2 + (-8 if "note" in n else 8), n["label"], fg, 23, w - 14, True)
        if "note" in n:
            text(g, x, (a + b) // 2 + 24, n["note"], fg, 21, w - 14)
    else:
        y = y if k in OPS else a + 28
        flip = k == "switch" and not idle and nodes[n["outputs"][0]]["cx"] < x
        glyph(g, k, x, y, idle, flip)
        text(g, x, y + 59, n["label"], fg, 22, w, True)
        if "note" in n:
            text(g, x, y + 88, n["note"], fg, 21, w)


def render(model):
    width, height, layers, nodes = layout(model)
    lines = routes(connect(model["edges"], nodes), nodes, layers)
    svg = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "width": str(width),
            "height": str(height),
            "viewBox": f"0 0 {width} {height}",
            "font-family": "Arial, Noto Sans CJK SC, Microsoft YaHei, sans-serif",
            "role": "img",
        },
    )
    element(svg, "title").text = model["title"]
    element(svg, "desc").text = model["description"]
    rect(svg, 0, 0, width, height, WHITE)
    for i, (role, y, h, panels) in enumerate(layers):
        if role == "output":
            continue
        header, bg = BANDS[role]
        for left, right, title in panels:
            rect(svg, left, y, right - left, h, bg)
            rect(svg, left, y, right - left, 48, header)
            ports = sorted(
                pts[-1][0]
                for a, b, _, pts in lines
                if nodes[b]["row"] == i and nodes[a]["row"] < i and left < pts[-1][0] < right
            )
            gaps = [(p + 14, q - 14) for p, q in zip([left] + ports, ports + [right])]
            pos = next(((p, q) for p, q in gaps if q - p >= measure(label(title), 24)), None)
            check(pos, f"No space for band title {title!r}. Shorten it or rearrange inputs.")
            text(svg, pos[0], y + 33, title, WHITE, 24, pos[1] - pos[0], True, True)
    for a, b, focus, pts in lines:
        dst = nodes[b]
        if nodes[a]["row"] < dst["row"] and dst["kind"] not in ENDS:
            bar_y = layers[dst["row"]][1]
            rect(svg, pts[-1][0] - 4, bar_y, 8, 48, WHITE).set("opacity", "0.5")
        draw_link(element(svg, "g", data_from=a, data_to=b), pts, focus)
    for n in nodes.values():
        draw_node(svg, n, nodes)
    ET.indent(svg)
    return ET.tostring(svg, encoding="utf-8") + b"\n", width, height


def export_png(data, w, h, scale):
    import io

    import gi

    gi.require_version("Rsvg", "2.0")
    import cairo
    from gi.repository import Rsvg

    check(w * h * scale**2 <= 40_000_000, "PNG too large, lower --scale")
    vp = Rsvg.Rectangle()
    vp.width = w * scale
    vp.height = h * scale
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * scale, h * scale)
    Rsvg.Handle.new_from_data(data).render_document(cairo.Context(surface), vp)
    stream = io.BytesIO()
    surface.write_to_png(stream)
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--png", type=Path)
    parser.add_argument("--scale", type=int, choices=(1, 2, 3, 4), default=2)
    args = parser.parse_args()
    try:
        check(
            args.svg.suffix.lower() == ".svg" and (not args.png or args.png.suffix.lower() == ".png"),
            "use .svg and .png file extensions",
        )
        targets = [args.model, args.svg] + ([args.png] if args.png else [])
        check(len({f.resolve() for f in targets}) == len(targets), "use distinct input and output paths")
        svg, w, h = render(json.loads(args.model.read_text(encoding="utf-8")))
        outputs = [(args.svg, svg)]
        if args.png:
            outputs.append((args.png, export_png(svg, w, h, args.scale)))
        for target, data in outputs:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            print(target)
    except (ValueError, KeyError, TypeError, ImportError, OSError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()

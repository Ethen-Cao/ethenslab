"""Ordered branches and stages. Derive every visible edge from the topology."""

import re

from drawing import Canvas, check, fields, label, measure
from symbols import ICONS, icon, parking

ENDS = set(ICONS) - {"split", "mix", "switch"}
COMMON = "layout title description "


def validate(model):
    mode = model["layout"]
    required = COMMON + {"fanout": "input hub branches", "aggregation": "inputs hub output",
                         "pipeline": "stages focus"}[mode]
    fields(model, required, required)
    ids = set()

    def node(n, kinds=ENDS, views=()):
        fields(n, "id kind label note" + (" view" if views else ""), "id kind label")
        key = label(n["id"])
        check(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", key) and key not in ids,
              f"invalid or duplicate id {key}")
        ids.add(key)
        check(label(n["kind"]) in kinds, f"{key}: unexpected kind {n['kind']} for {mode}")
        label(n["label"])
        if "note" in n:
            label(n["note"])
        if "view" in n:
            check(n["view"] in views, f"{key}: invalid scene variant")

    if mode == "pipeline":
        stages = model["stages"]
        check(isinstance(stages, list) and 2 <= len(stages) <= 5, "pipeline needs 2..5 stages")
        for stage in stages:
            node(stage)
        check(label(model["focus"]) in ids, "focus must name a stage")
        return
    many = model["branches" if mode == "fanout" else "inputs"]
    check(isinstance(many, list) and 2 <= len(many) <= 6, "use 2..6 parallel branches")
    if mode == "aggregation":
        node(model["hub"], {"mix", "merge"})
        node(model["output"])
        for source in many:
            node(source)
        return
    node(model["hub"], {"split"})
    source = model["input"]
    node(source, views=("original",))
    for branch in many:
        fields(branch, "step output", "output")
        check(("step" in branch) == ("step" in many[0]), "align branches with the same depth")
        if "step" in branch:
            node(branch["step"])
        out = branch["output"]
        node(out, views=("crop", "guides", "original"))
        if "view" in out:
            check("view" in source and out["kind"] == "screen" and source["kind"] == "camera",
                  "parking scene needs a camera input and screen outputs")
            expected = branch.get("step", {}).get("kind", "original")
            check(expected == out["view"], "output image must match its processing step")
    check(("view" in source) == all("view" in b["output"] for b in many),
          "show both original and processed scenes")


def _caption(c, n, x, y, room, group, focus=False):
    p, t = c.colors, c.tokens
    size = t["focus" if focus else "node"]
    color = p["primaryText" if focus else "ink"]
    check(measure(n["label"], size) <= room, f"{n['id']}: shorten the label")
    c.text(x, y, n["label"], size, color, 700 if focus else 500, parent=group)
    if "note" in n:
        check(measure(n["note"], t["note"]) <= room, f"{n['id']}: shorten the note")
        c.text(x, y + 28, n["note"], t["note"], p["secondary"], parent=group)


def _station(c, n, x, y, room, focus=False, baseline=None):
    p, t = c.colors, c.tokens
    g = c.group("node-" + n["id"])
    if "view" in n:
        parking(c, n["view"], x, y, g)
    else:
        kind = {"split": "fanout", "merge": "fanout"}.get(n["kind"], n["kind"])
        if focus:
            c.rect(x-48, y-48, 96, 96, p["primarySurface"], r=t["focusRadius"], parent=g)
        glyph = g
        if n["kind"] == "merge":
            glyph = c.group(parent=g, transform=f"translate({2*x} 0) scale(-1 1)")
        icon(c, kind, x, y, 56 if focus else 44, p["primaryText"], glyph)
    _caption(c, n, x, baseline or y + 88, room, g, focus)


def _arrow(c, a, b, x1, x2, y, primary=False):
    color = c.colors["primary" if primary else "secondary"]
    g = c.group(data_from=a["id"], data_to=b["id"])
    c.path(f"M{x1} {y}H{x2}m-9 -7l9 7-9 7", color, c.tokens["link"], parent=g)


def _curve(c, a, b, x, y, u, v, reverse):
    # All lanes share one horizontal interval and preserve endpoint order.
    g = c.group(data_from=a["id"], data_to=b["id"])
    c.branch(x, y, u, v, g)
    cx, cy = (x, y) if reverse else (u, v)
    c.circle(cx, cy, c.tokens["endpoint"], c.colors["primary"], parent=g)


def _pipeline(model, tokens):
    stages = model["stages"]
    pitch = (tokens["width"] - 32) / len(stages)
    c = Canvas(model, tokens, tokens["width"], 248 if any("note" in s for s in stages) else 216)
    for i, stage in enumerate(stages):
        x = round(16 + (i + .5) * pitch)
        _station(c, stage, x, 88, pitch - 24, stage["id"] == model["focus"])
        if i:
            _arrow(c, stages[i-1], stage, round(x-pitch)+64, x-64, 88, stage["id"] == model["focus"])
    return c.finish()


def _hub(model, tokens):
    reverse = model["layout"] == "aggregation"
    items = model["inputs" if reverse else "branches"]
    single, hub = model["output" if reverse else "input"], model["hub"]
    detail = not reverse and "step" in items[0]
    scene = "view" in single
    # One common pitch keeps curves, card centres and output captions aligned.
    pitch = 192 if scene else 144 if detail else 104
    height = max(328, pitch * len(items) + (48 if scene or detail else 32))
    c = Canvas(model, tokens, tokens["width"], height)
    cy = height // 2 - (24 if scene or detail else 0)
    if detail or scene:
        _station(c, single, 128, cy, 208)
        _station(c, hub, 360, cy, 208, True)
        _arrow(c, single, hub, 240 if scene else 192, 304, cy, True)
        for i, b in enumerate(items):
            y = cy + (2*i - len(items) + 1) * pitch // 2
            out = b["output"]
            if detail:
                step = b["step"]
                _curve(c, hub, step, 408, cy, 512, y, False)
                _station(c, step, 576, y, 184, baseline=y + 56)
                _arrow(c, step, out, 640, 720, y)
            else:
                _curve(c, hub, out, 408, cy, 728, y, False)
            _station(c, out, 832, y, 208, baseline=y + (88 if scene else 56))
        return c.finish()

    p = c.colors
    x, hub_x, edge = (816, 544, 320) if reverse else (144, 416, 640)
    _station(c, single, x, cy, 224)
    _station(c, hub, hub_x, cy, 240, True)
    if reverse:
        _arrow(c, hub, single, 608, 752, cy, True)
    else:
        _arrow(c, single, hub, 208, 352, cy, True)
    for i, item in enumerate(items):
        n = item if reverse else item["output"]
        y = cy + (2*i - len(items) + 1) * pitch // 2
        if reverse:
            _curve(c, n, hub, edge + 8, y, hub_x - 48, cy, True)
        else:
            _curve(c, hub, n, hub_x + 48, cy, edge - 8, y, False)
        left = 24 if reverse else edge
        g = c.group("node-" + n["id"])
        c.rect(left, y-40, 296, 80, p["surface"], p["border"], tokens["radius"], parent=g)
        icon(c, n["kind"], left+40, y, 32, p["primaryText"], g)
        for key, size, offset in [("label", tokens["node"], -4 if "note" in n else 7),
                                  ("note", tokens["note"], 23)]:
            if key in n:
                check(measure(n[key], size) <= 200, f"{n['id']}: shorten {key}")
                c.text(left+72, y+offset, n[key], size, p["ink" if key == "label" else "secondary"],
                       500 if key == "label" else 400, "start", g)
    return c.finish()


def render(model, tokens):
    validate(model)
    return (_pipeline if model["layout"] == "pipeline" else _hub)(model, tokens)

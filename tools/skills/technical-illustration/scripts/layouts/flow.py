"""Ordered branches and stages. Derive every visible edge from the topology."""

import re

from drawing import Canvas, check, fields, label, measure
from symbols import ENDS, SCENES, frame, icon

COMMON = "layout title description "


def validate(model):
    mode = model["layout"]
    required = COMMON + {"fanout": "input hub branches", "aggregation": "inputs hub output",
                         "pipeline": "stages"}[mode]
    option = {"fanout": " scene", "aggregation": "", "pipeline": " focus"}[mode]
    fields(model, required + option, required)
    ids = set()

    def node(n, kinds=ENDS, views=(), allow_step=False):
        allowed = "id kind label note mono" + (" view" if views else "") + (" step" if allow_step else "")
        fields(n, allowed, "id kind label")
        key = label(n["id"])
        check(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", key) and key not in ids,
              f"invalid or duplicate id {key}")
        ids.add(key)
        check(label(n["kind"]) in kinds, f"{key}: unexpected kind {n['kind']} for {mode}")
        label(n["label"])
        check(type(n.get("mono", False)) is bool, f"{key}.mono: expected true or false")
        if "note" in n:
            label(n["note"])
        if "view" in n:
            check(label(n["view"]) in views, f"{key}: invalid scene variant")

    if mode == "pipeline":
        stages = model["stages"]
        check(isinstance(stages, list) and 2 <= len(stages) <= 5, "pipeline needs 2..5 stages")
        for stage in stages:
            node(stage)
        if "focus" in model:
            check(label(model["focus"]) in ids, "focus must name a stage")
        return
    many = model["branches" if mode == "fanout" else "inputs"]
    check(isinstance(many, list) and 2 <= len(many) <= 6, "use 2..6 parallel branches")
    if mode == "aggregation":
        node(model["hub"], {"mix", "merge"})
        node(model["output"])
        for source in many:
            node(source, allow_step=True)
            if "step" in source:
                node(source["step"])
        return
    node(model["hub"], {"split"})
    source = model["input"]
    node(source, views=("original",))
    scene_key = label(model.get("scene", "parking"))
    check(scene_key in SCENES, f"unknown scene {scene_key}")
    scene = SCENES[scene_key]
    check("scene" not in model or "view" in source, "scene requires an input view")
    for branch in many:
        fields(branch, "step output", "output")
        if "step" in branch:
            node(branch["step"])
        out = branch["output"]
        node(out, views=scene["views"])
        check(("view" in source) == ("view" in out), "supply both input and output views")
        if "view" in out:
            check(source["kind"] == scene["input"] and out["view"] in scene["outputs"].get(out["kind"], ()),
                  f"{scene_key}: input or output icon does not match scene")
            expected = branch.get("step", {}).get("kind", "original")
            check(expected == out["view"], "output image must match its processing step")
    return scene if "view" in source else None


def _caption(c, n, x, y, room, group, focus=False):
    p, t = c.colors, c.tokens
    size = t["focus" if focus else "node"]
    color = p["primaryText" if focus else "ink"]
    mono = n.get("mono", False)
    check(measure(n["label"], size, 700 if focus else 500, mono) <= room, f"{n['id']}: shorten the label")
    c.text(x, y, n["label"], size, color, 700 if focus else 500, parent=group, room=room, mono=mono)
    if "note" in n:
        check(measure(n["note"], t["note"]) <= room, f"{n['id']}: shorten the note")
        c.text(x, y + 28, n["note"], t["note"], p["secondary"], parent=group, room=room)


def _station(c, n, x, y, room, focus=False, baseline=None, scene=None):
    p, t = c.colors, c.tokens
    g = c.group("node-" + n["id"])
    if "view" in n:
        frame(c, scene, n["view"], x, y, g)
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
    c.path(f"M{x1} {y}H{x2} M{x2-9} {y-7}L{x2} {y}L{x2-9} {y+7}",
           color, c.tokens["link"], parent=g, edge=True)


def _curve(c, a, b, x, y, u, v, reverse, extension=None):
    # All lanes share one horizontal interval and preserve endpoint order.
    g = c.group(data_from=a["id"], data_to=b["id"])
    c.branch(x, y, u, v, g)
    cx, cy = (x, y) if reverse else (u, v)
    if extension is not None:
        left, right = (extension, cx) if reverse else (cx, extension)
        c.path(f"M{left} {cy}H{right}", c.colors["connector"], c.tokens["link"], parent=g, edge=True)
        cx = extension
    c.circle(cx, cy, c.tokens["endpoint"], c.colors["primary"], parent=g)


def _pipeline(model, tokens):
    stages = model["stages"]
    pitch = (tokens["width"] - 32) / len(stages)
    focus = model.get("focus")
    # Equal-weight stages do not need the additional space for a focus plate.
    center, baseline, clearance = (88, 176, 64) if focus else (64, 128, 48)
    height = baseline + 40 + (32 if any("note" in s for s in stages) else 0)
    c = Canvas(model, tokens, tokens["width"], height)
    for i, stage in enumerate(stages):
        x = round(16 + (i + .5) * pitch)
        emphasized = stage["id"] == focus
        _station(c, stage, x, center, pitch - 24, emphasized, baseline=baseline)
        if i:
            _arrow(c, stages[i-1], stage, round(x-pitch)+clearance, x-clearance, center, emphasized)
    return c.finish()


def _hub(model, tokens, scene=None):
    reverse = model["layout"] == "aggregation"
    items = model["inputs" if reverse else "branches"]
    single, hub = model["output" if reverse else "input"], model["hub"]
    detail = any("step" in b for b in items)
    # One common pitch keeps curves, card centres and output captions aligned.
    pitch = 192 if scene else 144 if detail else 104
    height = max(328, pitch * len(items) + (48 if scene or detail else 32))
    c = Canvas(model, tokens, tokens["width"], height)
    cy = height // 2 - (24 if scene or detail else 0)
    if detail or scene:
        # Mirror station positions, but preserve left-to-right flow on every edge.
        # Direct routes extend the common curve horizontally. Longer curves for
        # skipped stations would cross their neighbours at different depths.
        if reverse:
            _station(c, single, 832, cy, 208)
            _station(c, hub, 600, cy, 208, True)
            _arrow(c, hub, single, 656, 768, cy, True)
        else:
            _station(c, single, 128, cy, 208, scene=scene)
            _station(c, hub, 360, cy, 208, True)
            _arrow(c, single, hub, 240 if scene else 192, 304, cy, True)
        for i, b in enumerate(items):
            y = cy + (2*i - len(items) + 1) * pitch // 2
            endpoint = b if reverse else b["output"]
            step = b.get("step")
            _station(c, endpoint, 128 if reverse else 832, y, 208,
                     baseline=y + (88 if scene else 56), scene=scene)
            if step:
                _station(c, step, 384 if reverse else 576, y, 184, baseline=y + 56)
            if reverse:
                _curve(c, step or endpoint, hub, 448, y, 552, cy, True,
                       extension=None if step else 176)
                if step:
                    _arrow(c, endpoint, step, 176, 320, y)
            else:
                end = 728 if scene else 784
                _curve(c, hub, step or endpoint, 408, cy, 512 if detail else end, y, False,
                       extension=end if detail and not step else None)
                if step:
                    _arrow(c, step, endpoint, 640, end-8, y)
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
                mono = key == "label" and n.get("mono", False)
                check(measure(n[key], size, 500 if key == "label" else 400, mono) <= 200, f"{n['id']}: shorten {key}")
                c.text(left+72, y+offset, n[key], size, p["ink" if key == "label" else "secondary"],
                       500 if key == "label" else 400, "start", g, bg=p["surface"], room=200, mono=mono)
    return c.finish()


def render(model, tokens):
    scene = validate(model)
    if model["layout"] == "pipeline":
        return _pipeline(model, tokens)
    return _hub(model, tokens, scene)

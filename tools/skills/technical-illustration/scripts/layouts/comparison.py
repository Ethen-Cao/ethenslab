"""Show two stable states of one exclusive output selector at identical scale."""

import re

from drawing import Canvas, check, fields, label, measure
from symbols import ICONS, icon


def _validate(model):
    keys = "layout title description source selector outputs states activeLabel idleLabel"
    fields(model, keys, keys)
    outputs, states = model["outputs"], model["states"]
    for pair in (outputs, states):
        check(isinstance(pair, list) and len(pair) == 2, "comparison needs two outputs and two states")

    def fits(s, size, room):
        check(measure(label(s), size) <= room, f"comparison label too wide: {s!r}")

    names = set()
    for item in outputs:
        fields(item, "id kind label", "id kind label")
        name = label(item["id"])
        check(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", name) and name not in names | {"source", "switch"},
              f"invalid or duplicate output id {name}")
        names.add(name)
        fits(item["label"], 20, 152)
    fields(model["source"], "kind label", "kind label")
    for item in [model["source"], *outputs]:
        kind = label(item["kind"])
        check(kind in ICONS and kind not in {"switch", "split", "mix"}, f"invalid endpoint icon {kind}")
    for state in states:
        fields(state, "label selected", "label selected")
        fits(state["label"], 26, 384)
        check(label(state["selected"]) in names, "unknown output in comparison")
    for pair in (outputs, states):
        check(pair[0]["label"].strip() != pair[1]["label"].strip(), "use distinct comparison labels")
    check(states[0]["selected"] != states[1]["selected"], "comparison must change the selected output")
    fits(model["source"]["label"], 20, 336)
    fits(model["selector"], 20, 112)
    for key in ("activeLabel", "idleLabel"):
        fits(model[key], 18, 152)
    check(model["activeLabel"].strip() != model["idleLabel"].strip(), "distinguish active and idle states")


def _row(c, group, x, y, kind, text, reverse=False):
    left = x - (44 + measure(text, 20)) // 2
    cx = left + 16
    glyph = c.group(parent=group)
    if reverse:
        glyph.set("transform", f"translate({2 * cx} 0) scale(-1 1)")
    icon(c, kind, cx, y, 32, c.colors["ink"], parent=glyph)
    c.text(left + 44, y + 7, text, 20, anchor="start", parent=group)


def _arrow(c, start, end, path, x, y, color):
    edge = c.path(path, color, c.tokens["link"])
    edge.set("data-from", start)
    edge.set("data-to", end)
    c.path(f"M{x-6} {y-8} l6 8 6 -8", color, c.tokens["link"])


def render(model, tokens):
    _validate(model)
    c = Canvas(model, tokens, tokens["width"], 456)
    p = c.colors
    c.path("M480 24 V432", p["border"], 1)
    for prefix, x, state in zip(("before", "after"), (240, 720), model["states"]):
        c.text(x, 48, state["label"], 26, weight=700)
        source, switch = prefix + "-source", prefix + "-switch"
        _row(c, c.group(id=source), x, 104, model["source"]["kind"], model["source"]["label"])
        _arrow(c, source, switch, f"M{x} 136 V168", x, 168, p["secondary"])
        group = c.group(id=switch)
        c.rect(x - 96, 176, 192, 56, p["surface"], p["border"], tokens["radius"], parent=group)
        left = state["selected"] == model["outputs"][0]["id"]
        _row(c, group, x, 204, "switch", model["selector"], reverse=left)

        # Position is a property of the endpoint, never of its current state.
        for cx, output in zip((x - 104, x + 104), model["outputs"]):
            selected = output["id"] == state["selected"]
            name = prefix + "-" + output["id"]
            group = c.group(id=name)
            group.set("data-idle", "false" if selected else "true")
            color = p["primaryText"] if selected else p["secondary"]
            if selected:
                curve = f"M{x} 232 C{x} 260 {cx} 248 {cx} 278 V288"
                _arrow(c, switch, name, curve, cx, 288, p["primary"])
            c.rect(cx - 92, 296, 184, 136, p["primarySurface"] if selected else p["canvas"],
                   p["primary"] if selected else p["border"], tokens["radius"], 1.5, parent=group)
            icon(c, output["kind"], cx, 330, 40, color, parent=group)
            c.text(cx, 380, output["label"], 20, p["ink"] if selected else color, 600, parent=group)
            c.text(cx, 410, model["activeLabel" if selected else "idleLabel"], 18, color, parent=group)
    return c.finish()

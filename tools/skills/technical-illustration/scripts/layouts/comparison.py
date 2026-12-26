"""Two stable states of an exclusive selector. Endpoints retain their coordinates."""

import re

from drawing import Canvas, check, fields, label, measure
from symbols import ENDS, icon, selector_icon


def _validate(model, tokens):
    inputs = "sources" in model
    one, many = ("output", "sources") if inputs else ("source", "outputs")
    keys = f"layout title description {one} selector {many} states activeLabel idleLabel"
    fields(model, keys + " note", keys)
    choices, states = model[many], model["states"]
    check(isinstance(choices, list) and 2 <= len(choices) <= 3, f"{many}: supply 2..3 choices")
    check(isinstance(states, list) and len(states) == 2, "comparison needs two states")

    def fits(s, size, room, weight=400):
        check(measure(label(s), size, weight) <= room, f"comparison label too wide: {s!r}")

    size, note = tokens["node"], tokens["note"]
    pitch, width = (208, 184) if len(choices) == 2 else (144, 132)
    room = width - (32 if len(choices) == 2 else 24)
    names = set()
    for i, item in enumerate(choices):
        fields(item, "id kind label", "id kind label")
        name = label(item["id"])
        check(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", name) and name not in names | {one, "switch"},
              f"{many}[{i}].id: invalid or duplicate id {name}")
        names.add(name)
        fits(item["label"], size, room, 600)
    fields(model[one], "kind label", "kind label")
    for item in [model[one], *choices]:
        kind = label(item["kind"])
        check(kind in ENDS, f"invalid endpoint icon {kind}")
    for i, state in enumerate(states):
        fields(state, "label selected note", "label selected")
        fits(state["label"], tokens["focus"] + 4, 384, 700)
        check(label(state["selected"]) in names, f"states[{i}].selected: unknown choice")
        if "note" in state:
            fits(state["note"], note, 424)
    for group in (choices, states):
        check(len({item["label"].strip() for item in group}) == len(group),
              "use distinct comparison labels")
    check(states[0]["selected"] != states[1]["selected"], "comparison must change the selection")
    fits(model[one]["label"], size, 336)
    fits(model["selector"], size, 112)
    for key in ("activeLabel", "idleLabel"):
        fits(model[key], note, room)
    check(model["activeLabel"].strip() != model["idleLabel"].strip(), "distinguish active and idle states")
    if "note" in model:
        fits(model["note"], note, tokens["width"] - 64)
    return one, choices, pitch, width


def _row(c, group, x, y, kind, text, poles=None):
    size = c.tokens["node"]
    left = x - (44 + measure(text, size)) // 2
    if poles:
        selector_icon(c, group, left + 16, y, *poles)
    else:
        icon(c, kind, left + 16, y, 32, c.colors["ink"], parent=group)
    c.text(left + 44, y + 7, text, size, anchor="start", parent=group,
           bg=c.colors["surface" if poles else "canvas"])


def _arrow(c, start, end, x, y, u, v, color):
    # All active edges point down. Leave a straight approach for the arrowhead.
    if x == u:
        path = f"M{x} {y}V{v}"
    else:
        mid = (y + v) // 2
        path = f"M{x} {y}C{x} {mid} {u} {mid} {u} {v-10}V{v}"
    g = c.group(data_from=start, data_to=end)
    c.path(path, color, c.tokens["link"], parent=g, edge=True)
    c.path(f"M{u-6} {v-8}l6 8 6 -8", color, c.tokens["link"], parent=g, edge=True)


def _card(c, name, x, y, width, item, selected, caption):
    p, t = c.colors, c.tokens
    group = c.group(id=name, data_idle="false" if selected else "true")
    color = p["primaryText" if selected else "secondary"]
    bg = p["primarySurface" if selected else "canvas"]
    edge = p["primary" if selected else "border"]
    card = c.rect(x-width/2, y, width, 136, bg, edge, t["radius"], 1.5, parent=group)
    if selected:
        icon(c, "check", x+width/2-21, y+21, 20, color, parent=group)
    else:
        card.set("stroke-dasharray", "5 5")
    icon(c, item["kind"], x, y+34, 40, color, parent=group)
    c.text(x, y+84, item["label"], t["node"], p["ink"] if selected else color,
           600, parent=group, bg=bg, room=width - (32 if width == 184 else 24))
    c.text(x, y+114, caption, t["note"], color, parent=group, bg=bg)


def render(model, tokens):
    one, choices, pitch, width = _validate(model, tokens)
    inputs = one == "output"
    offset = 32 if any("note" in s for s in model["states"]) else 0
    height = 456 + offset
    c = Canvas(model, tokens, tokens["width"], height + (48 if "note" in model else 0))
    p, center = c.colors, c.w // 2
    c.path(f"M{center} 24V{height-24}", p["border"], 1)
    single_y = offset + (400 if inputs else 104)
    switch_y = offset + (276 if inputs else 204)
    cards_y = offset + (72 if inputs else 296)
    for i, (prefix, state) in enumerate(zip(("before", "after"), model["states"])):
        x = center//2 + center*i
        c.text(x, 48, state["label"], tokens["focus"] + 4, weight=700)
        if "note" in state:
            c.text(x, 77, state["note"], tokens["note"], p["secondary"])
        single, switch = f"{prefix}-{one}", f"{prefix}-switch"
        _row(c, c.group(id=single), x, single_y, model[one]["kind"], model[one]["label"])
        if inputs:
            _arrow(c, switch, single, x, switch_y+28, x, single_y-32, p["secondary"])
        else:
            _arrow(c, single, switch, x, single_y+32, x, switch_y-36, p["secondary"])
        group = c.group(id=switch)
        c.rect(x-96, switch_y-28, 192, 56, p["surface"], p["border"], tokens["radius"], parent=group)
        choice = next(k for k, item in enumerate(choices) if state["selected"] == item["id"])
        _row(c, group, x, switch_y, "switch", model["selector"], (len(choices), choice, inputs))

        for k, item in enumerate(choices):
            cx = x + (2*k - len(choices) + 1)*pitch//2
            selected = k == choice
            name = prefix + "-" + item["id"]
            if selected:
                if inputs:
                    _arrow(c, name, switch, cx, cards_y+136, x, switch_y-36, p["primary"])
                else:
                    _arrow(c, switch, name, x, switch_y+28, cx, cards_y-8, p["primary"])
            _card(c, name, cx, cards_y, width, item, selected,
                  model["activeLabel" if selected else "idleLabel"])
    if "note" in model:
        c.path(f"M24 {height}H{c.w-24}", p["border"], 1)
        c.text(center, height+32, model["note"], tokens["note"], p["secondary"])
    return c.finish()

"""A field references a descriptor table. Each entry references one mapped object."""
import re

from drawing import Canvas, check, fields, label
from symbols import ENDS, icon


def render(model, tokens):
    keys = "layout title description source table targets targetLabel note"
    fields(model, keys, keys)
    source, table, rows = model["source"], model["table"], model["targets"]
    fields(source, "id label field note", "id label field note")
    fields(table, "id label", "id label")
    check(isinstance(rows, list) and 1 <= len(rows) <= 5, "targets: supply 1..5 referenced objects")
    for item in rows:
        fields(item, "id kind label via detail note", "id kind label via detail note")
    names = set()
    for item in (source, table, *rows):
        name = label(item["id"])
        check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name) and name not in names, f"invalid or duplicate id: {name}")
        names.add(name)
    t, p = tokens, tokens["colors"]
    end = 104 + len(rows) * 126
    c = Canvas(model, tokens, tokens["width"], end + 76)

    def link(a, b, x, u, y):
        g = c.group(data_from=a["id"], data_to=b["id"])
        c.circle(x, y, 4, p["primary"], parent=g)
        c.path(f"M{x} {y}H{u}m-9 -7l9 7-9 7", p["primaryText"], t["link"], parent=g, edge=True)

    for x, kind, name, room in [(24, "message", source["label"], 180),
                                (316, "log", table["label"], 240),
                                (648, "layers", model["targetLabel"], 234)]:
        icon(c, kind, x+16, 44, 30, p["primaryText"])
        c.text(x+42, 52, name, t["focus"], weight=700, anchor="start", room=room)
    y = 74 + len(rows)*63
    request = c.group("node-" + source["id"])
    c.rect(24, y-36, 222, 108, p["surface"], p["border"], t["radius"], parent=request)
    c.rect(36, y-24, 198, 48, p["primarySurface"], r=10, parent=request)
    c.text(135, y+8, label(source["field"]), t["focus"], p["primaryText"], 700, parent=request,
           bg=p["primarySurface"], mono=True, room=182)
    c.text(135, y+54, source["note"], t["note"], p["secondary"], parent=request, room=204)
    link(source, table, 246, 309, y)
    entries = c.group("node-" + table["id"])
    c.rect(316, 72, 266, len(rows)*126 + 4, p["surface"], p["border"], t["radius"], parent=entries)
    for i, item in enumerate(rows):
        check(item["kind"] in ENDS, f"targets[{i}].kind: expected a terminal icon")
        cy = 137 + i*126
        entry = c.group(parent=entries, data_ref=item["id"])
        c.rect(326, cy-54, 246, 108, p["primarySurface"], r=12, parent=entry)
        c.text(449, cy-7, label(item["via"]), t["node"], p["primaryText"], 600, parent=entry, room=226)
        c.text(449, cy+27, label(item["detail"]), t["note"], p["secondary"], parent=entry, room=226)
        link(table, item, 582, 641, cy)
        target = c.group("node-" + item["id"])
        c.rect(648, cy-57, 288, 114, p["canvas"], p["border"], t["radius"], parent=target)
        icon(c, item["kind"], 688, cy, 48, p["primaryText"], target)
        c.text(726, cy-7, item["label"], t["node"], weight=700, anchor="start", parent=target, room=198)
        c.text(726, cy+27, item["note"], t["note"], anchor="start", parent=target, room=198)
    c.path(f"M24 {end-4}H936", p["border"], 1)
    c.path(f"M26 {end+30}h46m-9 -7l9 7-9 7", p["primaryText"], t["link"], edge=True)
    c.text(86, end+37, "地址引用", t["note"], p["primaryText"], 700, "start")
    c.text(192, end+37, model["note"], t["note"], p["secondary"], anchor="start", room=742)
    return c.finish()

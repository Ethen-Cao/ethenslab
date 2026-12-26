"""Rebuild the offline editor schema. Topology, numeric relations and geometry stay in Python."""

import argparse
import json
from pathlib import Path

from layouts import classic, layered, metrics
from steps import FLOW_LAYOUTS
from symbols import ENDS, SCENES

TARGET = Path(__file__).resolve().parents[1] / "assets" / "schema.json"


def ref(name):
    return {"$ref": "#/definitions/" + name}


def enum(items):
    return {"type": "string", "enum": sorted(items)}


def obj(required, **optional):
    return {"type": "object", "properties": {**required, **optional},
            "required": list(required), "additionalProperties": False}


def array(items, minimum=1, maximum=None):
    result = {"type": "array", "items": items, "minItems": minimum}
    if maximum is not None:
        result["maxItems"] = maximum
    return result


TEXT, ID, KIND = ref("text"), ref("id"), ref("icon")
BOOL = {"type": "boolean"}
POS = {"type": "number", "exclusiveMinimum": 0}
NUMBER = {"type": "number", "minimum": 0}


def layout(name, required, **optional):
    header = {"title": TEXT, "description": TEXT}
    if name:
        header["layout"] = {"const": name}
    if name in FLOW_LAYOUTS:
        optional["steps"] = ref("steps")
    return obj({**header, **required}, **{"$schema": TEXT}, **optional)


def flow_node(kind=KIND, **extra):
    return obj({"id": ID, "kind": kind, "label": TEXT}, note=TEXT, mono=BOOL, **extra)


def view_requirement(required):
    field = {"required": ["view"]}
    output = {"properties": {"output": field if required else {"not": field}}}
    return {"properties": {"branches": {"items": output}}}


def bands(name, ops, ends):
    def row(roles, kinds, titled=True):
        node = obj({"id": ID, "label": TEXT, "x": {**POS, "exclusiveMaximum": 12}},
                   kind=enum(kinds), note=TEXT, idle=BOOL)
        required = {"role": enum(roles), "nodes": array(node)}
        if not titled:
            return obj(required)
        result = obj(required, label=TEXT, groups=array(TEXT, 1, 12))
        result["oneOf"] = [{"required": ["label"]}, {"required": ["groups"]}]
        return result

    rows = array({"oneOf": [row(["source"], ["tile"]), row(["process", "device"], ops | {"step"}),
                            row(["output"], ends, False)]}, 2, 12)
    edge = array([ID, ID, {"const": "focus"}], 2, 3)
    return layout(name, {"rows": rows, "edges": array(edge)},
                  columns={"type": "integer", "minimum": 1, "maximum": 12, "default": 4},
                  width={"type": "integer", "minimum": 480, "maximum": 3200})


def comparison():
    endpoint = obj({"kind": KIND, "label": TEXT})
    choices = array(obj({"id": ID, "kind": KIND, "label": TEXT}), 2, 3)
    state = obj({"label": TEXT, "selected": ID}, note=TEXT)
    common = {"selector": TEXT, "states": array(state, 2, 2), "activeLabel": TEXT, "idleLabel": TEXT}
    alternatives = [{"source": endpoint, "outputs": choices}, {"sources": choices, "output": endpoint}]
    return {"oneOf": [layout("comparison", {**common, **side}, note=TEXT) for side in alternatives]}


def chart(name, required, **optional):
    common = {"basis": enum(metrics.BASIS["zh"]), "scope": TEXT, "label": TEXT,
              "unit": ref("timeUnit") if name == "intervals" else TEXT}
    return layout(name, {**common, **required}, language=enum(metrics.BASIS), **optional)


def schema():
    views = set().union(*(scene["views"] for scene in SCENES.values()))
    defs = {
        "text": {"type": "string", "pattern": r"\S", "not": {"pattern": r"[\u0000-\u001f\u007f-\u009f]"}},
        "id": {"type": "string", "pattern": "^[a-zA-Z][a-zA-Z0-9_-]*$"},
        "icon": enum(ENDS), "timeUnit": enum(metrics.TIME_UNITS),
        "node": flow_node(),
        "steps": array(obj({"id": ID, "label": TEXT, "path": array(ID, 2)}), 1, 12),
    }
    branch = obj({"output": flow_node(view=enum(views))}, step=ref("node"))
    fanout = layout("fanout", {"input": flow_node(view={"const": "original"}),
                               "hub": flow_node({"const": "split"}), "branches": array(branch, 2, 6)},
                    scene=enum(SCENES))
    # Editor hints enforce scene completeness. The renderer cross-checks the
    # operation, scene-specific endpoint and transformed view for each branch.
    fanout["if"] = {"properties": {"input": {"required": ["view"]}}}
    fanout["then"] = view_requirement(True)
    fanout["else"] = {"not": {"required": ["scene"]}, **view_requirement(False)}
    parts = array(obj({"label": TEXT, "value": POS}, note=TEXT), 2, 6)
    timeline = array(obj({"label": TEXT, "at": NUMBER}), 3, 7)
    additive = chart("metrics", {"total": POS, "parts": parts}, budget=POS, timeline=timeline)
    additive.update({"if": {"required": ["timeline"]}, "then": {"properties": {"unit": ref("timeUnit")}}})
    span = obj({"label": TEXT, "start": NUMBER, "end": POS}, resource=TEXT)
    lane = obj({"label": TEXT, "spans": array(span, 1, 12)})
    group = obj({"label": TEXT, "lanes": array(lane, 1, 6)})
    pair = obj({"label": TEXT, "before": NUMBER, "after": NUMBER})
    target = obj({"id": ID, "kind": KIND, "label": TEXT, "via": TEXT, "detail": TEXT, "note": TEXT})
    layouts = {
        "classic": bands(None, classic.OPS, classic.ENDS),
        "layered": bands("layered", layered.OPS, ENDS),
        "fanout": fanout,
        "aggregation": layout("aggregation", {
            "inputs": array(flow_node(step=ref("node")), 2, 6),
            "hub": flow_node(enum(["merge", "mix"])), "output": ref("node")}),
        "pipeline": layout("pipeline", {"stages": array(ref("node"), 2, 5)}, focus=ID),
        "comparison": comparison(),
        "metrics": additive,
        "intervals": chart("intervals", {"groups": array(group, 1, 4)}, ticks=array(NUMBER, 2, 9)),
        "paired": chart("paired", {"beforeLabel": TEXT, "afterLabel": TEXT,
                                   "direction": enum(["lower", "higher"]), "pairs": array(pair, 1, 6)}),
        "references": layout("references", {
            "source": obj({"id": ID, "label": TEXT, "field": TEXT, "note": TEXT}),
            "table": obj({"id": ID, "label": TEXT}), "targets": array(target, 1, 5),
            "targetLabel": TEXT, "note": TEXT}),
    }
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": "技术原理示意图",
        "description": "省略 layout 使用经典分层。使用 validate.py 检查路径、数量关系和版面。",
        "type": "object", "oneOf": [ref(name) for name in layouts],
        "definitions": {**defs, **layouts},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="only verify the bundled schema")
    args = parser.parse_args()
    formatted = json.dumps(schema(), ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if not TARGET.is_file() or TARGET.read_text(encoding="utf-8") != formatted:
            parser.error("stale schema, run python3 -B scripts/schema.py")
    else:
        TARGET.write_text(formatted, encoding="utf-8")

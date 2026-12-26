"""One immutable graph, one optional active reading path per exported static figure."""
import re
import xml.etree.ElementTree as ET

from drawing import check, fields, label, measure

NS = "http://www.w3.org/2000/svg"
FLOW_LAYOUTS = ("fanout", "aggregation", "pipeline", "layered", "references")


def explain(result, steps, selected, tokens):
    svg, w, h = result
    root = ET.fromstring(svg)
    check(root.get("data-layout") in FLOW_LAYOUTS, "steps require a flow, reference or light layered layout")
    check(isinstance(steps, list) and 1 <= len(steps) <= 12, "use 1..12 explanation steps")
    edges = {(n.get("data-from"), n.get("data-to")): n for n in root.iter() if "data-from" in n.attrib}
    by_id = {}
    for i, step in enumerate(steps):
        fields(step, "id label path", "id label path")
        key, path = label(step["id"]), step["path"]
        where = f"$.steps[{i}]"
        check(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", key) and key not in by_id,
              f"{where}.id: invalid or duplicate step")
        check(isinstance(path, list) and len(path) >= 2 and all(isinstance(n, str) for n in path),
              f"{where}.path: supply at least two node IDs")
        for a, b in zip(path, path[1:]):
            check((a, b) in edges, f"{where}.path: no active edge {a} → {b}")
        check(measure(label(step["label"]), tokens["focus"], 700) <= w-168, f"{where}.label: shorten the caption")
        by_id[key] = step
    colors = tokens["colors"]
    if selected is None:
        caption = root.find("{*}title").text
        badge = "全貌" if re.search("[一-鿿]", caption) else "Overview"
        check(measure(caption, tokens["focus"], 700) <= w-168, "shorten the overview title")
    else:
        check(selected in by_id, f"unknown step {selected}")
        step = by_id[selected]
        badge = f"{list(by_id).index(selected)+1} / {len(steps)}"
        caption = step["label"]
        root.set("data-step", selected)
        root.find("{*}title").text += " · " + caption
        root.find("{*}desc").text += " " + caption
        highlight(root, edges, step["path"], colors)
    # Extend the viewport above the drawing. No node, route or label is repositioned.
    root.set("height", str(h+64))
    root.set("viewBox", f"0 -64 {w} {h+64}")
    ET.SubElement(root, "rect", x="0", y="-64", width=str(w), height="64", fill=colors["canvas"])
    ET.SubElement(root, "rect", x="24", y="-52", width="104", height="40", rx="20", fill=colors["primarySurface"])
    for x, text, size, anchor in [(76, badge, tokens["node"], "middle"),
                                  (148, caption, tokens["focus"], "start")]:
        ET.SubElement(root, "text", {"x": str(x), "y": "-24", "font-size": str(size),
                      "text-anchor": anchor, "fill": colors["primaryText"], "font-weight": "700"}).text = text
    ET.register_namespace("", NS)
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8") + b"\n", w, h+64


def highlight(root, edges, path, colors):
    for pair in zip(path, path[1:]):
        node = edges[pair]
        node.set("data-emphasis", "true")
        for part in node.iter():
            if part.tag.endswith(("}circle", "}path")) and part.get("fill") not in (None, "none"):
                part.set("fill", colors["primaryText"])
            if part.tag.endswith("}path") and part.get("stroke") not in (None, "none"):
                part.set("stroke", colors["primaryText"])
                part.set("stroke-width", str(float(part.get("stroke-width", "2")) + 2))
    for entry in root.findall(".//*[@data-ref]"):
        if entry.get("data-ref") in path:
            entry.find("{*}rect").attrib.update({"stroke": colors["primaryText"], "stroke-width": "2"})
        else:
            entry.find("{*}rect").set("fill", colors["canvas"])
            entry.find("{*}text").set("fill", colors["secondary"])
    for key in path:
        node = root.find(f".//*[@id='node-{key}']")
        check(node is not None, f"missing node {key}")
        rect = node.find("{*}rect")
        if rect is not None and root.get("data-layout") == "references" and key == path[-1]:
            rect.attrib.update({"stroke": colors["primaryText"], "stroke-width": "2"})
        for t in node.findall("{*}text")[:1]:
            t.set("fill", colors["primaryText"])
            t.set("font-weight", "700")

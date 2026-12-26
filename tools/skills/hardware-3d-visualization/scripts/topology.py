#!/usr/bin/env python3
"""Read-only draw.io topology review and native export of small hardware chains."""

import argparse
import base64
from collections import defaultdict
import html
import json
from pathlib import Path
import sys
import unicodedata
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import zlib


SIGNALS = {"video", "audio", "communication", "control", "power", "rf"}
DIRECTIONS = {"forward": "single", "reverse": "single", "both": "bidirectional", "none": "physical"}
BASES = {"requirement": "Required", "proposal": "Proposed", "verified": "Verified"}
MAX_XML = 32 * 1024 * 1024


def _text(value, where):
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.strip() != value
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError(f"{where}: expected nonempty single-line text")
    return value


def _records(owner, field, keys):
    rows = owner.get(field)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{field}: expected a nonempty list")
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"{field}[{i}]: expected an object")
        for key in keys:
            _text(row.get(key), f"{field}[{i}].{key}")
        yield row


def _unique(index, key, value, what):
    if key in index:
        raise ValueError(f"duplicate {what} {key!r}: {index[key]!r} and {value!r}")
    index[key] = value


def _model(model, name):
    if not isinstance(model, dict) or type(model.get("version")) is not int or model["version"] != 1:
        raise ValueError(f"{name}.version: expected 1")
    _text(model.get("variant"), f"{name}.variant")


def _system(system):
    _model(system, "system")
    for key in ("title", "page"):
        _text(system.get(key), f"system.{key}")
    ids, nodes, links, channels = {}, {}, {}, {}
    for node in _records(system, "nodes", ("id", "label")):
        _unique(ids, node["id"], "node", "cell id")
        if type(node.get("column")) is not int or node["column"] < 0:
            raise ValueError(f"{node['id']}.column: expected a nonnegative integer")
        nodes[node["id"]] = node
    for item in _records(system, "links", ("id", "source", "target", "channel", "label", "basis")):
        key = item["id"]
        _unique(ids, key, "edge", "cell id")
        _unique(channels, item["channel"], key, "channel")
        for field in ("source", "target"):
            if item[field] not in nodes:
                raise ValueError(f"{key}.{field}: unknown node {item[field]!r}")
        if item["source"] == item["target"]:
            raise ValueError(f"{key}: source and target must differ")
        link = {"signal": "video", "direction": "forward", **item}
        link.setdefault(
            "lineRole",
            "primary" if link["signal"] in ("video", "audio", "communication") else "secondary",
        )
        for field, options in (
            ("signal", SIGNALS),
            ("direction", DIRECTIONS),
            ("basis", BASES),
            ("lineRole", ("primary", "secondary")),
        ):
            if not isinstance(link[field], str) or link[field] not in options:
                raise ValueError(f"{key}.{field}: expected one of {sorted(options)}")
        links[key] = link
    return nodes, links


def _mapping(mapping, system, links, parts):
    _model(mapping, "mapping")
    if mapping["variant"] != system["variant"]:
        raise ValueError("mapping.variant differs from system.variant")
    if mapping.get("channels") == []:
        return {}
    channels, contacts, objects, streams, hubs = {}, {}, {}, {}, set()
    used_edges = set()
    fields = ("channel", "edge", "connector", "contact", "part")
    for row in _records(mapping, "channels", fields):
        channel, edge, connector, contact, part = (row[f] for f in fields)
        _unique(channels, channel, row, "mapping channel")
        _unique(contacts, (connector, contact), channel, "contact")
        _unique(objects, part, channel, "selectable part")
        if parts is not None and part not in parts:
            raise ValueError(f"{channel}: unknown assembly part {part!r}")
        if edge not in links:
            raise ValueError(f"{channel}: unknown edge {edge!r}")
        if links[edge]["channel"] != channel:
            raise ValueError(f"{edge}.channel: system={links[edge]['channel']} mapping={channel}")
        services = row.get("services", [])
        if not isinstance(services, list) or not all(
            isinstance(item, str) and item in links for item in services
        ):
            raise ValueError(f"{channel}: invalid service edges")
        for key in [edge, *services]:
            if key in used_edges:
                raise ValueError(f"{channel}: duplicate mapped edge {key}")
            if {links[edge]["source"], links[edge]["target"]}.isdisjoint(
                {links[key]["source"], links[key]["target"]}
            ):
                raise ValueError(f"{channel}: disconnected service edge {key}")
            used_edges.add(key)
        if "output" not in row and "vc" not in row:
            continue
        output = _text(row.get("output"), f"{channel}.output")
        if type(row.get("vc")) is not int or row["vc"] < 0:
            raise ValueError(f"{channel}.vc: expected a nonnegative virtual channel index")
        _unique(streams, (output, row["vc"]), channel, "output / VC")
        if output not in links:
            raise ValueError(f"{channel}: unknown output edge {output!r}")
        if edge == output or links[edge]["target"] != links[output]["source"]:
            raise ValueError(f"{channel}: discontinuous path {edge!r} → {output!r}")
        for name in (edge, output):
            if links[name]["signal"] != "video" or links[name]["direction"] not in ("forward", "both"):
                raise ValueError(f"{channel}: edge {name} must carry video toward the receiver")
        hubs.add(links[edge]["target"])
    for item in links.values():
        if (
            item["target"] in hubs
            and item["signal"] == "video"
            and "output" not in channels.get(item["channel"], {})
        ):
            raise ValueError(f"missing mapping for {item['id']}: {item['channel']}")
    return channels


def _changes(old, new, group, fields):
    for key in sorted(old.keys() | new.keys()):
        if key not in old or key not in new:
            yield f"{group}.{key}: baseline={old.get(key)} current={new.get(key)}"
            continue
        for field in fields:
            a, b = old[key].get(field), new[key].get(field)
            if a != b:
                yield f"{group}.{key}.{field}: baseline={a!r} current={b!r}"


def _components(mapping, nodes):
    groups = mapping.get("components", {})
    if not isinstance(groups, dict):
        raise ValueError("mapping.components: expected node id → part id list")
    for node, parts in groups.items():
        if (
            node not in nodes
            or not isinstance(parts, list)
            or not parts
            or not all(isinstance(key, str) and key for key in parts)
            or len(set(parts)) != len(parts)
        ):
            raise ValueError(f"mapping.components.{node}: invalid node or part list")
    return {node: sorted(parts) for node, parts in groups.items()}


def _directory(mapping):
    directory = {}
    entries = mapping.get("interfaces", [])
    if not isinstance(entries, list):
        raise ValueError("mapping.interfaces: expected array")
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("mapping.interfaces: expected object")
        key = _text(item.get("ref"), "interface.ref")
        _text(item.get("part"), "interface.part")
        _unique(directory, key, item, "interface reference")
    return directory


def validate(system, mapping, part_ids, baseline=None):
    """Check one profile and, when supplied, its independent connection schedule."""
    nodes, links = _system(system)
    parts = set(part_ids)
    rows = _mapping(mapping, system, links, parts)
    groups = _components(mapping, nodes)
    for node, targets in groups.items():
        if not set(targets) <= parts:
            raise ValueError(f"mapping.components.{node}: unknown part {sorted(set(targets) - parts)}")
    warnings = [] if rows else ["No physical channels mapped. Mechanical mockup only."]
    if baseline is None:
        return warnings + ["No independent baseline. Channel or contact swaps cannot be ruled out."]
    if not isinstance(baseline, dict):
        raise ValueError("baseline: expected system and mapping objects")
    old = baseline.get("system")
    old_nodes, old_links = _system(old)
    old_rows = _mapping(baseline.get("mapping"), old, old_links, None)
    old_groups = _components(baseline["mapping"], old_nodes)
    if old["variant"] != system["variant"] or old["page"] != system["page"]:
        raise ValueError("baseline variant or page differs from system")
    changes = [
        *_changes(old_nodes, nodes, "node", ("label", "parent")),
        *_changes(
            old_links,
            links,
            "edge",
            ("source", "target", "channel", "signal", "direction", "label", "basis", "lineRole"),
        ),
        *_changes(
            old_rows,
            rows,
            "mapping",
            ("edge", "connector", "contact", "part", "output", "vc", "services"),
        ),
        *_changes(
            _directory(baseline["mapping"]),
            _directory(mapping),
            "interfaces",
            (
                "part",
                "spec",
                "role",
                "sourceRef",
                "protocol",
                "peer",
                "mark",
                "markPanel",
                "route",
                "aggregate",
            ),
        ),
        *(
            f"components.{key}: baseline={old_groups.get(key)} current={groups.get(key)}"
            for key in sorted(old_groups.keys() | groups.keys())
            if old_groups.get(key) != groups.get(key)
        ),
    ]
    if changes:
        raise ValueError("independent baseline mismatch:\n" + "\n".join(changes))
    return warnings


def _xml(data):
    if len(data) > MAX_XML:
        raise ValueError("XML exceeds size limit")
    source = data.decode("utf-8-sig")
    if "<!DOCTYPE" in source.upper() or "<!ENTITY" in source.upper() or "\0" in source:
        raise ValueError("draw.io requires UTF-8 XML without DTD or entities")
    try:
        return ET.fromstring(source)
    except ET.ParseError as exc:
        raise ValueError(f"invalid draw.io XML: {exc}") from exc


def page_model(page):
    """Return the validated model plus expanded XML (including comments) for encoded pages."""
    expanded = None
    if len(page.findall("mxGraphModel")) > 1:
        raise ValueError(f"{page.get('id')}: multiple graphs on one page")
    graph = page.find("mxGraphModel")
    if graph is None:
        payload = (page.text or "").strip()
        if not payload.startswith("<"):
            try:
                compressed = base64.b64decode("".join(payload.split()), validate=True)
                stream = zlib.decompressobj(-15)
                raw = stream.decompress(compressed, MAX_XML + 1)
                if not stream.eof or stream.unused_data or len(raw) > MAX_XML:
                    raise ValueError("invalid or oversized compressed page")
                payload = raw.decode()
                if not payload.lstrip().startswith("<"):
                    payload = unquote(payload, errors="strict")
            except (ValueError, zlib.error) as exc:
                raise ValueError(f"invalid compressed page {page.get('id')}: {exc}") from exc
        expanded = payload.encode()
        graph = _xml(expanded)
    if graph.tag != "mxGraphModel" or len(graph.findall("root")) != 1:
        raise ValueError(f"{page.get('id')}: missing or ambiguous graph root")
    return graph, expanded


def _graph(page):
    graph, _ = page_model(page)
    return graph.find("root")


def _cells(root):
    cells = {}
    for obj in root:
        key = _text(obj.get("id"), "draw.io cell id")
        if key in cells:
            raise ValueError(f"duplicate draw.io cell id {key!r}")
        if obj.tag == "mxCell":
            cell = obj
        elif obj.tag in ("object", "UserObject") and len(obj.findall("mxCell")) == 1:
            cell = obj.find("mxCell")
            for prop in ("id", "channelKey", "signalClass", "basis"):
                if prop in cell.attrib and prop in obj.attrib and cell.get(prop) != obj.get(prop):
                    raise ValueError(f"{key}: inconsistent wrapper and cell {prop}")
        else:
            raise ValueError(f"{key}: unsupported cell wrapper or ambiguous mxCell")
        cells[key] = (cell, {**cell.attrib, **obj.attrib})
    return cells


def _styles(style):
    return dict(segment.split("=", 1) for segment in style.split(";") if "=" in segment)


def _direction(style):
    props = _styles(style)
    if not (props.get("startArrow") and props.get("endArrow")):
        return None
    return {
        (False, False): "none",
        (True, False): "reverse",
        (False, True): "forward",
        (True, True): "both",
    }[props["startArrow"] != "none", props["endArrow"] != "none"]


def _lineage(cells, key):
    """Walk real parents, never infer ownership from the position of an icon."""
    path = []
    seen = set()
    while key in cells:
        if key in seen:
            return []  # A cyclic parent chain cannot prove continuity.
        path.append(key)
        seen.add(key)
        key = cells[key][0].get("parent")
    return path


def _terminal(cells, ports, plug, endpoint, edge, role):
    """A strip can connect to a terminal directly or to its housing at the row centre."""
    cell, meta = cells[plug]
    if endpoint != plug:
        return endpoint if endpoint in ports[plug] else None
    if meta.get("layoutClass") != "port-strip" and not ports[plug]:
        return plug
    axis = {"left": "Y", "right": "Y", "top": "X", "bottom": "X"}.get(meta.get("panelSide"))
    if not axis:
        return None
    span = "width" if axis == "X" else "height"
    prefix = "exit" if role == "source" else "entry"
    try:
        pos = float(_styles(edge.get("style", ""))[prefix + axis])
        extent = float(cell.find("mxGeometry").get(span))
        if not (0 <= pos <= 1 and extent > 0):
            return None
        matches = []
        for key in ports[plug]:
            geometry = cells[key][0].find("mxGeometry")
            if geometry.get("relative") == "1":
                return None
            center = float(geometry.get(axis.lower(), 0)) + float(geometry.get(span)) / 2
            if abs(center - pos * extent) <= 0.01:
                matches.append(key)
        return matches[0] if len(matches) == 1 else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _continuity_error(cells, ports, links):
    """Every repeated key must form one path joined only by passive terminals."""
    families = {link["signal"] for link in links}
    if len(families) != 1 or not families <= SIGNALS:
        return "missing or inconsistent signal family"
    joints = defaultdict(list)
    active_ends = set()
    for link in links:
        direction = link["direction"]
        if direction is None:
            return "unknown direction"
        edge = cells[link["id"]][0]
        ends = {role: _lineage(cells, link[role]) for role in ("source", "target")}
        for role, peer in (("source", "target"), ("target", "source")):
            path = ends[role]
            if not path or cells[path[0]][0].get("vertex") != "1":
                return "invalid endpoint or parent chain"
            plug = next(
                (k for k in path if cells[k][1].get("layoutClass") in {"connector", "port-strip"}), None
            )
            if not plug:
                if path[0] in active_ends:
                    return f"reused active endpoint {path[0]}"
                active_ends.add(path[0])
                continue
            if plug in ends[peer]:
                return "both ends on the same connector"
            owner = next(
                (
                    k
                    for k in path[path.index(plug) + 1 :]
                    if cells[k][1].get("kind") in {"board", "physical-enclosure"}
                ),
                None,
            )
            if not owner and "panelSide" in cells[plug][1]:
                return f"{plug} has no physical owner"
            side = owner in ends[peer] if owner else None
            pin = _terminal(cells, ports, plug, path[0], edge, role)
            # XML source/target can be reversed while preserving the electrical direction.
            flow = direction
            if direction in ("forward", "reverse"):
                flow = "out" if (role == "source") == (direction == "forward") else "in"
            joints[plug].append((link["id"], pin, side, flow))

    # A middle cable can join two connectors. Reject branches, cycles and
    # disconnected runs even when each individual connector looks consistent.
    adjacent = defaultdict(set)
    joins = 0
    for plug, legs in joints.items():
        if len(legs) == 1:
            continue
        if len(legs) != 2:
            return f"branch at {plug}"
        (a, pin, side, flow), (b, other, opposite, reverse) = legs
        if pin is None or pin != other:
            return f"unresolved or mismatched terminal at {plug}"
        if side is not None and side == opposite:
            return f"same enclosure side at {plug}"
        if {"in": "out", "out": "in", "both": "both", "none": "none"}[flow] != reverse:
            return f"inconsistent direction at {plug}"
        adjacent[a].add(b)
        adjacent[b].add(a)
        joins += 1
    todo = [links[0]["id"]]
    seen = set()
    while todo:
        key = todo.pop()
        if key not in seen:
            seen.add(key)
            todo.extend(adjacent[key] - seen)
    if len(seen) != len(links) or joins != len(links) - 1:
        return "no single passive path"
    return None


def _channel_issues(cells, links, compact):
    channels = defaultdict(list)
    for link in links:
        if link["channel"]:
            channels[link["channel"].strip()].append(link)
    ports = defaultdict(list)
    for key, (cell, meta) in cells.items():
        if cell.get("vertex") == "1" and meta.get("kind") in {"interface-port", "soc-port", "mcu-port"}:
            ports[cell.get("parent")].append(key)
    for channel, group in channels.items():
        if len(group) > 1:
            reason = "flat overview" if compact else _continuity_error(cells, ports, group)
            if reason:
                keys = ", ".join(link["id"] for link in group)
                yield f"duplicate channel {channel}: {keys} ({reason})"


def _snapshot(page_id, root):
    cells = _cells(root)

    def caption(owner, child):
        item = cells.get(child)
        if item and item[0].get("parent") == owner:
            return item[1].get("label", item[0].get("value"))

    vertices = {key for key, (cell, _) in cells.items() if cell.get("vertex") == "1"}
    nodes = {
        key
        for key in vertices
        if cells[key][1].get("layoutClass") or cells[key][1].get("kind") == "interface-port"
    }
    links, issues = [], []
    for key, (cell, meta) in cells.items():
        if cell.get("edge") != "1":
            continue
        source, target = cell.get("source"), cell.get("target")
        if (
            not source
            and not target
            and (
                meta.get("kind") in {"decoration", "icon-stroke", "legend-sample", "legend"}
                or key.startswith("legend-")
            )
        ):
            continue
        for endpoint in (source, target):
            if endpoint not in vertices:
                issues.append(f"{key}: missing or invalid endpoint {endpoint!r}")
            else:
                nodes.add(endpoint)
        channel = meta.get("channelKey") or None
        if not channel or not channel.strip():
            issues.append(f"{key}: missing channelKey")
        elif channel != channel.strip():
            issues.append(f"{key}: channelKey contains surrounding whitespace")
        links.append(
            {
                "id": key,
                "source": source,
                "target": target,
                "channel": channel,
                "signal": meta.get("signalClass"),
                "direction": _direction(cell.get("style", "")),
                "basis": meta.get("basis"),
                "lineRole": meta.get("lineRole"),
                "caption": caption(key, key + "-label"),
            }
        )
    records = [
        {
            "id": key,
            "parent": cells[key][0].get("parent"),
            "canonicalName": cells[key][1].get("canonicalName"),
            "layoutClass": cells[key][1].get("layoutClass"),
            "caption": caption(key, key + "-name"),
        }
        for key in sorted(nodes)
    ]
    if links and all(link["basis"] for link in links):
        for item in records:
            if item["canonicalName"] and item["caption"] != item["canonicalName"]:
                issues.append(f"{item['id']}: name and canonicalName differ")
    snapshot = {"page": page_id, "nodes": records, "links": links, "issues": issues}
    # Older compact exports predate the explicit marker. A generic plain page
    # contract alone must never impose the overview's flat hierarchy on an ECU.
    legacy = (
        "font-mono" in cells
        and nodes
        and links
        and all(link["basis"] for link in links)
        and all(
            meta.get("layoutClass") == meta.get("symbolType") == "device"
            and meta.get("nodeStyle") == "plain"
            and meta.get("columnKey", "").isdigit()
            for meta in (cells[key][1] for key in nodes)
        )
    )
    if legacy or ("title" in cells and cells["title"][1].get("hardwareView") == "compact-v1"):
        snapshot["headings"] = {
            key: html.unescape(caption("1", key) or "") for key in ("title", "subtitle")
        }
    issues.extend(_channel_issues(cells, links, "headings" in snapshot))
    return snapshot


def _headings(system, links):
    bases = {link["basis"] for link in links.values()}
    caption = BASES[next(iter(bases))] + " links" if len(bases) == 1 else "Basis shown on each link"
    return {"title": system["title"], "subtitle": system["variant"] + "  /  " + caption}


def extract(path, page=None):
    """Return a review projection only. Never serialize the original document back."""
    with Path(path).open("rb") as source:
        doc = _xml(source.read(MAX_XML + 1))
    if doc.tag == "mxGraphModel":
        wrapper = ET.Element("diagram", id="graph")
        wrapper.append(doc)
        pages = [wrapper]
    elif doc.tag == "mxfile":
        pages = doc.findall("diagram")
    else:
        raise ValueError("expected draw.io mxfile or mxGraphModel")
    selected, seen = [], set()
    for index, item in enumerate(pages, 1):
        identifier = item.get("id") or f"page-{index}"
        if identifier in seen:
            raise ValueError(f"duplicate draw.io page id {identifier!r}")
        seen.add(identifier)
        if page is None or identifier == page:
            result = _snapshot(identifier, _graph(item))
            if not item.get("id"):
                result["issues"].append("missing stable page id")
            selected.append(result)
    if not selected:
        raise ValueError(f"no matching draw.io page for {page!r}")
    return selected


def diff(system, path, baseline=None):
    """Three-way report. No acceptance, coordinate transfer, or write-back."""
    nodes, links = _system(system)
    snapshot = extract(path, system["page"])[0]
    old = system
    old_nodes, old_links, bindings, groups = nodes, links, [], {}
    routed = defaultdict(set)
    if baseline is not None:
        if not isinstance(baseline, dict):
            raise ValueError("expected baseline object")
        old = baseline.get("system")
        old_nodes, old_links = _system(old)
        if old["page"] != system["page"] or old["variant"] != system["variant"]:
            raise ValueError("baseline page or variant differs from system")
        bindings = _mapping(baseline.get("mapping"), old, old_links, None).values()
        groups = _components(baseline["mapping"], old_nodes)
        # A port can be tied to several edges in the reference drawing.
        # Only report the impacted instances. The source record stays private.
        for row in _directory(baseline["mapping"]).values():
            route = row.get("route", [])
            if not isinstance(route, list) or any(
                not isinstance(e, str) or e not in old_links for e in route
            ):
                raise ValueError("baseline.mapping.interfaces: invalid route")
            for edge in route:
                routed[edge].add(row["part"])
                for side in ("source", "target"):
                    routed[old_links[edge][side]].add(row["part"])

    changes = []
    drawn = {item["id"]: item for item in snapshot["links"]}

    def compare(identity, field, base, current, drawing):
        if base == current == drawing:
            return
        status = (
            "drawing"
            if current == base
            else "system"
            if drawing == base
            else "both"
            if current == drawing
            else "conflict"
        )
        endpoints = {
            group[identity][side]
            for group in (old_links, links, drawn)
            if identity in group
            for side in ("source", "target")
        }
        rows = [r for r in bindings if identity in (r["edge"], r.get("output"), *r.get("services", []))]
        affected = {part for node in endpoints | {identity} for part in groups.get(node, [])}
        affected.update(routed[identity])
        changes.append(
            {
                "id": identity,
                "field": field,
                "baseline": base,
                "system": current,
                "drawing": drawing,
                "status": status,
                "affected": rows,
                "affectedParts": sorted(affected | {r["part"] for r in rows}),
            }
        )

    compact = "headings" in snapshot
    if compact:
        previous = _headings(old, old_links)
        for field, value in _headings(system, links).items():
            compare(system["page"], field, previous[field], value, snapshot["headings"][field])

    drawn_nodes = {item["id"]: item for item in snapshot["nodes"]}
    for key in sorted(old_nodes.keys() | nodes.keys() | drawn_nodes.keys()):
        compare(key, "node", key in old_nodes, key in nodes, key in drawn_nodes)
        if key in drawn_nodes and key in old_nodes and key in nodes:
            compare(
                key,
                "label",
                old_nodes[key]["label"],
                nodes[key]["label"],
                drawn_nodes[key]["canonicalName"],
            )
            if compact or "parent" in nodes[key] or "parent" in old_nodes[key]:
                default = "1" if compact else None
                compare(
                    key,
                    "parent",
                    old_nodes[key].get("parent", default),
                    nodes[key].get("parent", default),
                    drawn_nodes[key]["parent"],
                )
    old_mixed = len({item["basis"] for item in old_links.values()}) > 1
    mixed = len({item["basis"] for item in links.values()}) > 1
    for key in sorted(old_links.keys() | links.keys() | drawn.keys()):
        for field in ("source", "target", "channel", "signal", "direction", "basis", "lineRole"):
            compare(
                key,
                field,
                old_links.get(key, {}).get(field),
                links.get(key, {}).get(field),
                drawn.get(key, {}).get(field),
            )
        if key in drawn and key in old_links and key in links and drawn[key]["basis"]:
            compare(
                key,
                "caption",
                _line_label(old_links[key], old_mixed),
                _line_label(links[key], mixed),
                drawn[key]["caption"],
            )
    return {
        "page": snapshot["page"],
        "independentBaseline": baseline is not None,
        "issues": snapshot["issues"],
        "changes": changes,
    }


def check_drawio(system, path):
    report = diff(system, path)
    if report["issues"] or report["changes"]:
        raise ValueError("draw.io topology mismatch: " + json.dumps(report, ensure_ascii=False))


def _width(value, size):
    return sum(size if unicodedata.east_asian_width(ch) in "WF" else size * 0.68 for ch in value)


def _line_label(link, mixed):
    parts = [link["channel"], link["label"]]
    if mixed:
        parts.append(BASES[link["basis"]])
    return " · ".join(dict.fromkeys(parts))


def _layout(nodes, links, mixed):
    columns = defaultdict(list)
    for key, node in nodes.items():
        columns[node["column"]].append(key)
    sizes = {
        c: 16 * (1 + int(max(144, *(_width(nodes[k]["label"], 14) + 24 for k in keys)) / 16))
        for c, keys in columns.items()
    }
    gap, order = defaultdict(int), sorted(columns)
    for link in links.values():
        left, right = (nodes[link[k]]["column"] for k in ("source", "target"))
        if order.index(right) != order.index(left) + 1:
            raise ValueError(f"{link['id']}: compact preview expects adjacent left-to-right columns")
        gap[left] = max(gap[left], int(_width(_line_label(link, mixed), 13)) + 112)
    count = max(map(len, columns.values()))
    positions, x = {}, 40
    for column in order:
        rows = columns[column]
        for i, key in enumerate(rows):
            positions[key] = (x, 152 + (count - len(rows)) * 52 + i * 104, sizes[column])
        x += sizes[column] + max(112, gap[column])
    return positions, x - max(112, gap[order[-1]]) + 40, 224 + count * 104


def _route(root, link, position, peers, sample, label, links):
    key, source, target = (link[f] for f in ("id", "source", "target"))
    sx, sy, width = position[source]
    tx, ty, _ = position[target]
    sx += width
    left, right = peers[source, "out"], peers[target, "in"]
    a = (left.index(key) + 0.5) / len(left)
    b = (right.index(key) + 0.5) / len(right)
    sy, ty = sy + 64 * (a - 0.5), ty + 64 * (b - 0.5)
    direction = link["direction"]
    start = "blockThin" if direction in ("reverse", "both") else "none"
    end = "blockThin" if direction in ("forward", "both") else "none"
    route = "orthogonalEdgeStyle" if sy == ty else "segmentEdgeStyle"
    weight = 2.4 if link["lineRole"] == "primary" else 1.5
    style = (
        f"edgeStyle={route};jettySize=16;rounded=1;arcSize=5;jumpStyle=arc;jumpSize=10;"
        f"strokeColor={sample['strokeColor']};strokeWidth={weight};"
        f"startArrow={start};endArrow={end};startFill=1;endFill=1;startSize=5;endSize=5;"
        f"exitX=1;exitY={a};exitPerimeter=0;entryX=0;entryY={b};entryPerimeter=0;"
    )
    obj = ET.SubElement(
        root,
        "object",
        id=key,
        label="",
        channelKey=link["channel"],
        signalClass=link["signal"],
        basis=link["basis"],
        lineRole=link["lineRole"],
    )
    edge = ET.SubElement(obj, "mxCell", edge="1", parent="1", source=source, target=target, style=style)
    geom = ET.SubElement(edge, "mxGeometry", relative="1", **{"as": "geometry"})
    at = 0
    if sy != ty:
        # Keep a long horizontal label area on the less crowded side.
        inbound = len(right) >= len(left)
        # Lay out from the outermost peer towards the axis. If two outlets
        # both turn upwards, symmetric |offset| routing merges their trunks.
        group, field, centre = (right, "source", ty) if inbound else (left, "target", sy)
        ordinate = position[link[field]][1]
        above = ordinate < centre
        side = [k for k in group if (position[links[k][field]][1] < centre) == above]
        if not above:
            side.reverse()
        if len(side) > 1:
            distance_from_edge = 32 + 16 * side.index(key)
        else:
            anchor = b if inbound else a
            distance_from_edge = 32 + 16 * int(4 * min(anchor, 1 - anchor))
        turn = tx - distance_from_edge if inbound else sx + distance_from_edge
        points = ET.SubElement(geom, "Array", {"as": "points"})
        for y in (sy, ty):
            ET.SubElement(points, "mxPoint", x=str(turn), y=str(y))
        distance = tx - sx + abs(ty - sy)
        at = (turn - sx) / distance - 1 if inbound else 1 - (tx - turn) / distance
    # For a single straight branch in a fan the label fits above the line.
    # Only tightly spaced parallel lines between the same pair need a knockout.
    dense = sy == ty and len(set(left).intersection(right)) > 2
    style = (
        "shape=text;edgeLabel=1;align=center;verticalAlign=middle;strokeColor=none;"
        "html=0;whiteSpace=nowrap;fontColor=#263445;fontFamily=Roboto Mono;fontSize=12;"
        + ("labelBackgroundColor=#FFFFFF;" if dense else "fillColor=none;")
    )
    cell = ET.SubElement(
        root,
        "mxCell",
        id=key + "-label",
        value=label,
        style=style,
        vertex="1",
        parent=key,
        connectable="0",
    )
    geo = ET.SubElement(cell, "mxGeometry", x=str(at), relative="1", **{"as": "geometry"})
    ET.SubElement(geo, "mxPoint", x="0", y="0" if dense else "-14", **{"as": "offset"})


def export_drawio(system, path):
    """Create a new editable overview. Reuse the sibling's offline plain template."""
    nodes, links = _system(system)
    if any(node.get("parent", "1") != "1" for node in nodes.values()):
        raise ValueError(
            "compact preview expects flat nodes; use a native diagram for nested components"
        )
    bases = {e["basis"] for e in links.values()}
    position, width, height = _layout(nodes, links, len(bases) > 1)
    template = (
        Path(__file__).resolve().parents[2]
        / "cockpit-system-diagram/assets/cockpit-hardware-blocks.drawio"
    )
    doc = ET.parse(template).getroot()
    model = doc.find("diagram[@id='visual-grammar']/mxGraphModel")
    if model is None or model.get("nodeStyle") != "plain":
        raise ValueError("missing compatible cockpit-system-diagram plain template")
    assets = {item.get("id"): item for item in model.find("root")}
    needed = {e["signal"] for e in links.values()} | {DIRECTIONS[e["direction"]] for e in links.values()}
    legends = {
        obj.get("signalClass") or obj.get("legendValue"): obj
        for obj in assets.values()
        if obj.get("kind") == "legend-entry"
    }
    width = max(width, 80 + len(needed) * 196)
    variables = json.loads(doc.get("vars"))
    keep = {key: variables[key] for key in ("fontLicense", "fontVersions", "nodeStyle")}
    drawing = ET.Element("mxfile", host="Electron", compressed="false", vars=json.dumps(keep))
    page = ET.SubElement(drawing, "diagram", id=system["page"], name=system["title"])
    graph = ET.SubElement(
        page,
        "mxGraphModel",
        {
            **model.attrib,
            "pageWidth": str(width),
            "pageHeight": str(height),
            "dx": str(width),
            "dy": str(height),
        },
    )
    root = ET.SubElement(graph, "root")
    for key in ("0", "1", "title", "subtitle", "font-mono"):
        root.append(assets[key])
    assets["title"].set("hardwareView", "compact-v1")
    for key, value in _headings(system, links).items():
        assets[key].set("label", html.escape(value))
        assets[key].find("mxCell/mxGeometry").set("width", str(width - 80))
    samples, x = {}, 40
    for name, entry in legends.items():
        if name not in needed:
            continue
        key = entry.get("id")
        entry.find("mxCell").set("parent", "1")
        entry.find("mxCell/mxGeometry").attrib.update(x=str(x), y=str(height - 60), width="196")
        assets[key + "-label"].find("mxCell/mxGeometry").set("width", "148")
        root.extend([entry, assets[key + "-sample"], assets[key + "-label"]])
        style = assets[key + "-sample"].find("mxCell").get("style")
        samples[name] = dict(s.split("=", 1) for s in style.split(";") if "=" in s)
        if name in SIGNALS:
            role = next(link["lineRole"] for link in links.values() if link["signal"] == name)
            weight = "2.4" if role == "primary" else "1.5"
            new_style = style.replace(
                "strokeWidth=" + samples[name]["strokeWidth"], "strokeWidth=" + weight
            )
            assets[key + "-sample"].find("mxCell").set("style", new_style)
        x += 196
    for key, node in nodes.items():
        x, center, w = position[key]
        obj = ET.SubElement(
            root,
            "object",
            id=key,
            label="",
            nodeStyle="plain",
            symbolType="device",
            layoutClass="device",
            canonicalName=node["label"],
            columnKey=str(node["column"]),
        )
        style = (
            "rounded=1;absoluteArcSize=1;arcSize=8;strokeColor=#91A7BC;strokeWidth=1.2;"
            "fillColor=#E8EFF5;container=1;recursiveResize=0;collapsible=0;"
        )
        cell = ET.SubElement(obj, "mxCell", vertex="1", style=style, parent="1")
        ET.SubElement(
            cell,
            "mxGeometry",
            x=str(x),
            y=str(center - 32),
            width=str(w),
            height="64",
            **{"as": "geometry"},
        )
        style = (
            "shape=text;align=center;verticalAlign=middle;fontSize=14;fontStyle=1;fontFamily=Roboto;"
            "html=0;strokeColor=none;fillColor=none;fontColor=#263445;spacing=0;"
        )
        text = ET.SubElement(
            root,
            "mxCell",
            id=key + "-name",
            vertex="1",
            connectable="0",
            style=style,
            parent=key,
            value=node["label"],
        )
        ET.SubElement(
            text, "mxGeometry", x="12", y="23", width=str(w - 24), height="18", **{"as": "geometry"}
        )
    peers = defaultdict(list)
    for key, link in links.items():
        peers[link["source"], "out"].append(key)
        peers[link["target"], "in"].append(key)
    for (_, side), group in peers.items():
        if len(group) > 4:
            raise ValueError("more than four lanes on one side: use an expanded port diagram")
        end = "source" if side == "in" else "target"
        group.sort(key=lambda k: position[links[k][end]][1])
    for link in links.values():
        _route(
            root,
            link,
            position,
            peers,
            samples[link["signal"]],
            _line_label(link, len(bases) > 1),
            links,
        )
    _cells(root)  # reject collisions with generated label, title or legend IDs
    ET.indent(drawing)
    with Path(path).open("xb") as output:
        ET.ElementTree(drawing).write(output, encoding="utf-8", xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    read = commands.add_parser("extract", help="print selected page or all pages as review JSON")
    read.add_argument("drawing", type=Path)
    read.add_argument("--page")
    for name in ("diff", "export"):
        action = commands.add_parser(name)
        action.add_argument("system", type=Path)
        action.add_argument("drawing", type=Path)
        if name == "diff":
            action.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    try:
        status = 0
        if args.action == "extract":
            result = extract(args.drawing, args.page)
        else:
            system = json.loads(args.system.read_text(encoding="utf-8"))
            if args.action == "export":
                export_drawio(system, args.drawing)
                return 0
            base = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
            result = diff(system, args.drawing, base)
            status = int(bool(result["issues"] or result["changes"]))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return status
    except (OSError, ValueError, ET.ParseError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())

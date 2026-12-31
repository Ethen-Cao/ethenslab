"""Resolve a public panel directory from assembly instances and reviewed source records."""

from collections import Counter, defaultdict

import catalog
import mounting
import panel_lint
from kit import need


def _face(part):
    return "rear" if mounting.settings(part).get("rear") else "front"


def _label(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 120
        and value.strip() == value
        and value.isprintable()
    )


def presentation(options, parts):
    """The group close-up is a camera target, not another physical assembly."""
    need(options.get("language", "en") in ("en", "zh-CN"), "presentation.language: expected en or zh-CN")
    if "detailParts" not in options:
        return
    names = options["detailParts"]
    need(
        isinstance(names, list)
        and 2 <= len(names) <= 32
        and all(isinstance(n, str) and n in parts for n in names)
        and len(set(names)) == len(names)
        and options.get("studio", {}).get("macro") == names[0],
        "presentation.detailParts: list 2..32 distinct instances starting with studio.macro",
    )
    first = parts[names[0]]
    for name in names:
        item = parts[name]
        need(
            (mounting.is_mount(item) or item["shape"].get("profile") == "mini")
            and _face(item) == _face(first)
            and item["group"] == first["group"]
            and item.get("mount") not in names,
            f"presentation.detailParts: {name} must be a separate target on the same face and group",
        )


def _trace(route, links, where):
    """Retain ordered connectivity. Bidirectional links can be followed either way."""
    need(
        isinstance(route, list)
        and 1 <= len(route) <= 32
        and all(isinstance(s, str) and s in links for s in route)
        and len(set(route)) == len(route),
        f"{where}.route: expected 1..32 distinct system links",
    )
    paths = [[]]
    for key in route:
        link = links[key]
        a, b = link["source"], link["target"]
        direction = link.get("direction", "forward")
        choices = [(b, a)] if direction == "reverse" else [(a, b)]
        if direction in ("both", "none"):
            choices.append((b, a))
        paths = [
            [*path, dst] if path else [src, dst]
            for path in paths
            for src, dst in choices
            if not path or (src == path[-1] and dst not in path)
        ]
        need(paths, f"{where}.route: disconnected, cyclic or reversed at {key}")
    return paths[0]


def _legend(entry, item, panels, cutouts, ranges, where, *, verified=False):
    if "mark" not in entry:
        need("markPanel" not in entry, f"{where}.markPanel needs mark")
        return
    panel = entry.get("markPanel", cutouts.get(item.get("mount", item["id"])))
    need(
        isinstance(panel, str) and panel in panels and _face(panels[panel]) == _face(item),
        f"{where}.markPanel: missing panel or wrong side",
    )
    mark = entry["mark"]
    plate = panels[panel]
    shape = plate["shape"]
    if shape.keys() & {"portLabels", "labelGroups"}:
        import panel_ink

        labels = panel_ink.labels(shape)
    else:
        labels = shape.get("legends", [])
    legends = [r for r in labels if r[2] == mark]
    need(legends, f"{where}.mark: not printed on {panel}")
    # Captions may be shared across adjacent jacks or printed on the cover
    # above the cutout. Locate them in assembled X, before the rear ink flip.
    x = mounting.position(item)[0] - plate["at"][0]
    label_x = min(legends, key=lambda r: abs(r[0] - x))[0]
    half = mounting.description(item)["cutout"][0] / 2
    ranges[panel, mark, label_x].append((x - half, x + half, where))
    panel_lint.check_mark_layers(entry["spec"], mark, where, verified=verified)


def _pin_capacity(entry, item):
    if "mountSpec" in item:
        return None
    _, spec = catalog.lookup(entry["spec"])
    params = spec.get("parameters", {})
    if "signalPins" in params:
        return params["signalPins"]
    if "pins" in params:
        return params["pins"]
    return None


def channel_budgets(files):
    """Aggregate optional interface channel allocations by bus and source node."""
    entries = files["mapping"].get("interfaces", [])
    if not entries:
        return {}
    totals = defaultdict(lambda: defaultdict(lambda: dict(active=0, reserved=0, pins=0)))
    found = False
    for row in entries:
        for alloc in row.get("allocations", []):
            found = True
            bucket = totals[alloc["bus"]][alloc["source"]]
            bucket["active"] += alloc["count"]
            bucket["reserved"] += alloc.get("reserved", 0)
            bucket["pins"] += alloc.get("pins", 0)
    if not found:
        return {}
    return {
        bus: {
            "totalActive": sum(v["active"] for v in by_src.values()),
            "totalReserved": sum(v["reserved"] for v in by_src.values()),
            "bySource": dict(by_src),
        }
        for bus, by_src in sorted(totals.items())
    }


def resolve(files, parts, sources):
    """Validate the opt-in mapping and emit only the fields required by the offline viewer."""
    mapping, requirements = files["mapping"], files["requirements"]
    if "interfaces" not in mapping and "interfaceCounts" not in requirements:
        return None
    panels = {k: p for k, p in parts.items() if p["shape"].get("kind") == "panel"}
    cutouts = {
        o["mate"]: k for k, p in panels.items() for o in p["shape"].get("openings", []) if "mate" in o
    }
    sockets = {
        k: p
        for k, p in parts.items()
        if mounting.is_catalog(p)
        and p["shape"].get("_section") != 0
        and catalog.lookup(p["shape"]["spec"])[0] != "mechanical_features"
    }
    for name, item in sockets.items():
        spec = catalog.lookup(item["shape"]["spec"])[1]
        need(
            item.get("mount") or len(spec.get("ports", [])) <= 1,
            f"{name}: declare ports on the shared housing before counting its interfaces",
        )
    sockets.update((k, p) for k, p in parts.items() if "mountSpec" in p and "ports" not in p)
    if "interfaceCounts" in requirements:
        counts = requirements["interfaceCounts"]
        need(
            isinstance(counts, dict)
            and counts
            and all(type(n) is int and n > 0 for n in counts.values()),
            "requirements.interfaceCounts: expected positive integer totals by spec",
        )
        actual = Counter(mounting.settings(p)["spec"] for p in sockets.values())
        need(
            actual == counts,
            f"requirements.interfaceCounts: assembled selectable counts {dict(actual)} differ",
        )
    if "interfaces" not in mapping:
        return None
    need(mapping["interfaces"], "mapping.interfaces: empty interface directory")
    nodes = {n["id"]: n["label"] for n in files["system"]["nodes"]}
    links = {e["id"]: e for e in files["system"]["links"]}
    channels = {c["part"]: c for c in mapping["channels"]}
    refs, assigned = set(), set()
    uses = defaultdict(list)
    ranges = defaultdict(list)
    public = []
    for index, entry in enumerate(mapping["interfaces"]):
        where = f"mapping.interfaces[{index}]"
        name, ref, src = (entry[k] for k in ("part", "ref", "sourceRef"))
        need(
            isinstance(name, str) and name in sockets and name not in assigned,
            f"{where}.part: expected a unique catalog or STEP port, not a split housing",
        )
        item = sockets[name]
        assigned.add(name)
        need(_label(ref) and ref.casefold() not in refs, f"{where}.ref: invalid or duplicate reference")
        refs.add(ref.casefold())
        need(
            mounting.settings(item)["spec"] == entry["spec"],
            f"{where}.spec: wrong physical connector for {name}",
        )
        need(
            isinstance(src, str) and src in sources and sources[src]["review"] != "rejected",
            f"{where}.sourceRef: missing or rejected source",
        )
        need(type(entry.get("aggregate", False)) is bool, f"{where}.aggregate: expected boolean")
        need(type(entry.get("reserved", False)) is bool, f"{where}.reserved: expected boolean")
        for field in ("role", "protocol", "peer", "mark"):
            if field in entry:
                need(
                    _label(entry[field]),
                    f"{where}.{field}: expected a printable label up to 120 characters",
                )
        src_verified = sources[src]["basis"] == "verified" and sources[src]["review"] == "accepted"
        _legend(entry, item, panels, cutouts, ranges, where, verified=src_verified)
        need(not ("route" in entry and "routes" in entry), f"{where}: specify route or routes, not both")
        route = entry.get("route")
        routes = entry.get("routes")
        if name in channels:
            c = channels[name]
            expected = [c["edge"]] + ([c["output"]] if "output" in c else [])
            need(
                routes is None and entry.get("route", expected) == expected,
                f"{where}.route: differs from mapped channel",
            )
            route = expected
        fields = {k: entry[k] for k in ("part", "ref", "role", "mark", "protocol", "peer") if k in entry}
        if entry.get("reserved"):
            fields["reserved"] = True
        bases = []
        source_ids = [src, item["source"]]
        if "sourceRef" in item.get("mountSpec", {}):
            source_ids.append(item["mountSpec"]["sourceRef"])
        for source_id in source_ids:
            source = sources[source_id]
            need(source["review"] != "rejected", f"{where}: rejected connector source")
            need(
                source["basis"] != "verified" or source["review"] == "accepted",
                f"{where}.sourceRef: verified entry needs accepted evidence",
            )
            bases.append(source["basis"])
        traced_nodes = set()
        if routes is not None:
            need(
                isinstance(routes, list) and 1 <= len(routes) <= 16,
                f"{where}.routes: expected 1..16 routes",
            )
            paths = []
            for r_idx, r in enumerate(routes):
                p = _trace(r, links, f"{where}.routes[{r_idx}]")
                traced_nodes.update(p)
                for edge in r:
                    evidence = links[edge].get("sourceRef")
                    need(
                        not evidence or sources[evidence]["review"] != "rejected",
                        f"{where}.routes[{r_idx}]: rejected source on {edge}",
                    )
                bases.extend(links[k]["basis"] for k in r)
                paths.append([nodes[n] for n in p])
                uses[min(tuple(r), tuple(reversed(r)))].append(entry)
            fields["paths"] = paths
        elif route is not None:
            path = _trace(route, links, where)
            traced_nodes.update(path)
            for edge in route:
                evidence = links[edge].get("sourceRef")
                need(
                    not evidence or sources[evidence]["review"] != "rejected",
                    f"{where}.route: rejected source on {edge}",
                )
            fields["path"] = [nodes[n] for n in path]
            bases.extend(links[k]["basis"] for k in route)
            # Traversing a bidirectional path backwards still uses the same links.
            uses[min(tuple(route), tuple(reversed(route)))].append(entry)
        else:
            need(
                "route" not in entry and "routes" not in entry and "aggregate" not in entry,
                f"{where}.route: missing or null",
            )
        if "allocations" in entry:
            allocs = entry["allocations"]
            need(isinstance(allocs, list) and allocs, f"{where}.allocations: expected nonempty list")
            used_pins = 0
            for a_idx, alloc in enumerate(allocs):
                awhere = f"{where}.allocations[{a_idx}]"
                src_node, bus, count = alloc["source"], alloc["bus"], alloc["count"]
                res_count = alloc.get("reserved", 0)
                need(isinstance(src_node, str) and src_node in nodes, f"{awhere}.source: unknown node")
                if traced_nodes:
                    need(
                        src_node in traced_nodes,
                        f"{awhere}.source: {src_node} is not on the interface route(s)",
                    )
                need(_label(bus), f"{awhere}.bus: expected printable bus name")
                need(
                    type(count) is int
                    and type(res_count) is int
                    and count >= 0
                    and res_count >= 0
                    and (count + res_count) > 0,
                    f"{awhere}.count: expected non-negative channel counts with positive total",
                )
                if "pins" in alloc:
                    pins = alloc["pins"]
                    need(type(pins) is int and pins > 0, f"{awhere}.pins: expected positive integer")
                    used_pins += pins
            cap = _pin_capacity(entry, item)
            if cap is not None and used_pins:
                need(
                    used_pins <= cap,
                    f"{where}.allocations: {used_pins} allocated pins exceed {entry['spec']} capacity ({cap})",
                )
            fields["allocations"] = allocs
        # A proposal anywhere along the displayed route prevents a confirmed label.
        fields["status"] = next((b for b in ("proposal", "requirement") if b in bases), "confirmed")
        fields["face"] = _face(item)
        fields["form"] = (
            item["mountSpec"].get("label", entry["spec"])
            if "mountSpec" in item
            else catalog.lookup(entry["spec"])[1]["label"]
        )
        public.append(fields)
    for (_, _, x), spans in ranges.items():
        left, right, _ = zip(*spans)
        # A group caption belongs over the bank centre, not one of its far ends.
        need(
            min(left) + max(left) <= 2 * x <= min(right) + max(right),
            f"{spans[0][2]}.mark: legend centre outside its connector or bank",
        )
    shared_parts = {r["part"] for rows in uses.values() if len(rows) > 1 for r in rows}
    for route, rows in uses.items():
        need(
            all(r.get("aggregate", False) == (r["part"] in shared_parts) for r in rows),
            f"mapping.interfaces: aggregate must match shared route {route}",
        )
    need(
        assigned == sockets.keys(),
        f"mapping.interfaces: missing physical ports {sorted(sockets.keys() - assigned)}",
    )
    return public

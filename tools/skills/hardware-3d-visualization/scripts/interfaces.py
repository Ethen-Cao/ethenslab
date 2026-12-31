"""Resolve a public panel directory from assembly instances and reviewed source records."""

from collections import Counter, defaultdict
import re

import catalog
import mounting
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


def _legend(entry, item, panels, cutouts, ranges, where):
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
    # A service name alone can be mistaken for the shape of the vehicle-side socket.
    token = re.sub("[^A-Z0-9]", "", mark.upper())
    if entry["spec"].startswith("rj45"):
        need(
            not ("J1962" in token or "OBD" in token) or "RJ45" in token or "ETH" in token,
            f"{where}.mark: distinguish RJ45 from the vehicle diagnostic socket",
        )
    if entry["spec"] == "obd16_socket":
        need("RJ45" not in token, f"{where}.mark: RJ45 conflicts with the 16-position socket")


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
        for field in ("role", "protocol", "peer", "mark"):
            if field in entry:
                need(
                    _label(entry[field]),
                    f"{where}.{field}: expected a printable label up to 120 characters",
                )
        _legend(entry, item, panels, cutouts, ranges, where)
        route = entry.get("route")
        if name in channels:
            c = channels[name]
            expected = [c["edge"]] + ([c["output"]] if "output" in c else [])
            need(entry.get("route", expected) == expected, f"{where}.route: differs from mapped channel")
            route = expected
        fields = {k: entry[k] for k in ("part", "ref", "role", "mark", "protocol", "peer") if k in entry}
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
        if route is not None:
            path = _trace(route, links, where)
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
            need("route" not in entry and "aggregate" not in entry, f"{where}.route: missing or null")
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
    for route, rows in uses.items():
        need(
            all(r.get("aggregate", False) == (len(rows) > 1) for r in rows),
            f"mapping.interfaces: aggregate must match shared route {route}",
        )
    need(
        assigned == sockets.keys(),
        f"mapping.interfaces: missing physical ports {sorted(sockets.keys() - assigned)}",
    )
    return public

"""Mounting-plane and contact expansion for the optional version 1 catalog."""

from functools import lru_cache
import json
import math

import catalog
from contracts import vec
from kit import need


def is_catalog(p):
    return p.get("shape", {}).get("kind") == "catalog"


def full_shape(p):
    return {k: v for k, v in p["shape"].items() if k != "_section"}


def prepare(assembly):
    from project import read, keyed

    catalog._index.cache_clear()
    items = keyed(assembly["parts"], "part")
    specs = {}
    for name, item in items.items():
        shape = item.get("shape", assembly.get("defaults", {}).get("shape", {}))
        if shape.get("kind") == "catalog":
            specs[name] = catalog.describe(shape)
            need(
                "repeat" not in item and "repeat" not in assembly.get("defaults", {}),
                f"{name}: assign a unique id to each panel mount",
            )
    if not specs:
        return
    _measure.cache_clear()
    need(assembly.get("palette") == "industrial", "catalog requires the industrial palette")
    assembly["materials"] = {
        **assembly["materials"],
        **{k: v for k, v in read(catalog.COLORS).items() if k not in assembly["materials"]},
    }
    for panel in items.values():
        face = panel.get("shape", {})
        if face.get("kind") != "panel":
            continue
        more = []
        for opening in face.get("openings", []):
            mate = opening.get("mate")
            if not isinstance(mate, str) or mate not in specs:
                continue
            info = specs[mate]
            target = items[mate]
            at = target.get("at", assembly.get("defaults", {}).get("at"))
            origin = panel.get("at", assembly.get("defaults", {}).get("at"))
            need(vec(at) and vec(origin), f"{mate}: missing panel or mount position")
            x, z = at[0] - origin[0], at[2] - origin[2]
            opening.setdefault("cut", [x, z, *info["cutout"]])
            for u, v, d in info["holes"]:
                more.append(dict(feature="mount", cut=[x + u, z + v, d]))
        face["openings"].extend(more)


def expand_ports(parts, groups):
    from project import ident, text

    result = []
    taken = set(groups) | {p["id"] for p in parts}
    for p in parts:
        result.append(p)
        if "ports" not in p:
            continue
        name = p["id"]
        need(
            is_catalog(p) and "connector" not in p and "contact" not in p,
            f"{name}: ports need an unmapped catalog housing",
        )
        spec = catalog.describe(p["shape"])
        ports = p.pop("ports")
        need(
            isinstance(ports, list) and 2 <= len(ports) == len(spec["ports"]),
            f"{name}: incorrect port count",
        )
        p["shape"] = dict(p["shape"], _section=0)
        for index, port in enumerate(ports, 1):
            uid = port["id"]
            need(
                ident(uid) and uid not in taken and text(port.get("label", uid)),
                f"{name}: invalid port id or label",
            )
            taken.add(uid)
            child = {k: v for k, v in p.items() if k not in ("label", "shape", "mating")}
            result.append({**child, **port, "shape": dict(p["shape"], _section=index), "mount": name})
    need(len(result) <= 10000, "too many expanded ports")
    return result


@lru_cache(maxsize=256)
def _measure(recipe, thickness, lod):
    return catalog.measure(json.loads(recipe), thickness, lod)


def aperture(panel, unit, opening):
    shape = full_shape(unit)
    spec = catalog.describe(shape)
    rear = shape.get("rear", False)
    face = panel["shape"]
    name = unit["id"]
    need(
        not unit.get("mount") and unit["group"] == panel["group"] and face.get("rear", False) == rear,
        f"{name}: panel group or orientation mismatch",
    )
    x, y, z = unit["at"]
    u, v, w = panel["at"]
    thickness = face["size"][1]
    need(
        abs(y - (v + (1 if rear else -1) * thickness / 2)) < 1e-5,
        f"{name}: flange not on mounting plane",
    )
    cut = opening["cut"]
    need(
        len(cut) == len(spec["cutout"]) + 2 and math.dist(cut, [x - u, z - w, *spec["cutout"]]) < 1e-5,
        f"{name}: mounting cutout differs from specification",
    )
    for hx, hz, d in spec["holes"]:
        need(
            any(
                r.get("feature") == "mount"
                and len(r["cut"]) == 3
                and math.dist(r["cut"], [x - u + hx, z - w + hz, d]) < 1e-5
                for r in face["openings"]
            ),
            f"{name}: missing fastener hole",
        )
    values = _measure(json.dumps(shape, sort_keys=True), thickness, unit.get("lod", 2))
    return dict(
        type="aperture",
        part=name,
        panel=panel["id"],
        spec=shape["spec"],
        face="rear" if rear else "front",
        termination=spec["termination"],
        holes=len(spec["holes"]),
        cutout=cut,
        **values,
        result="section and plane only",
    )


def check_mounts(parts, bounds, rows):
    mounts = {p["id"]: p for p in parts if is_catalog(p) and not p.get("mount")}
    if not mounts:
        return
    used = [row["part"] for row in rows if row["type"] == "aperture" and row["part"] in mounts]
    need(
        set(used) == set(mounts) and len(used) == len(mounts),
        "each catalog mount needs exactly one panel opening",
    )
    groups = {name: [name] for name in mounts}
    for p in parts:
        if p.get("mount"):
            groups[p["mount"]].append(p["id"])

    def box(items):
        return [
            [op(bounds[i][side][axis] for i in items) for axis in range(3)]
            for side, op in enumerate((min, max))
        ]

    boxes = {k: box(v) for k, v in groups.items()}
    plugs = {}
    for i, (a, (lo, hi)) in enumerate(boxes.items()):
        for b in list(boxes)[:i]:
            other, end = boxes[b]
            need(
                any(min(hi[k], end[k]) - max(lo[k], other[k]) <= 1e-6 for k in range(3)),
                f"{a} and {b}: overlapping catalog envelopes",
            )
        p = mounts[a]
        if "mating" not in p:
            continue
        size = p["mating"]
        need(vec(size) and min(size) > 0, f"{a}: invalid mating envelope")
        x, _, z = p["at"]
        y = hi[1] if p["shape"].get("rear") else lo[1]
        target = y + (1 if p["shape"].get("rear") else -1) * size[1]
        area = [
            [x - size[0] / 2, min(target, y), z - size[2] / 2],
            [x + size[0] / 2, max(target, y), z + size[2] / 2],
        ]
        for k, (lower, upper) in plugs.items():
            need(
                any(min(area[1][j], upper[j]) - max(area[0][j], lower[j]) <= 1e-6 for j in range(3)),
                f"{a} and {k}: overlapping mating envelopes",
            )
        plugs[a] = area
        for k, (lower, upper) in bounds.items():
            if k in groups[a]:
                continue
            need(
                any(min(area[1][j], upper[j]) - max(area[0][j], lower[j]) <= 1e-6 for j in range(3)),
                f"{a}: blocked mating envelope at {k}",
            )
        rows.append(dict(type="mating", part=a, bounds=area, result="declared envelope only"))

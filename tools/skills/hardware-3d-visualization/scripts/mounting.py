"""Panel openings, contact expansion and mating reservations for catalog and STEP mounts."""

from functools import lru_cache
import json
import math

import catalog
import step_mount
from contracts import vec
from kit import need


def is_catalog(p):
    return p.get("shape", {}).get("kind") == "catalog"


def is_mount(p):
    return is_catalog(p) or "mountSpec" in p


def settings(p):
    return p.get("mountSpec", p["shape"])


def position(p):
    return step_mount.origin(p) if "mountSpec" in p else p["at"]


def description(p):
    if "mountSpec" in p:
        return {"holes": [], "termination": "panel", **p["mountSpec"]}
    return catalog.describe(full_shape(p))


def full_shape(p):
    return {k: v for k, v in p["shape"].items() if k != "_section"}


def prepare(assembly):
    from project import read, keyed

    catalog._index.cache_clear()
    items = keyed(assembly["parts"], "part")
    specs = {}
    has_catalog = False
    materials = {"terminalGreen", "safetyYellow", "codeBlack", "codeWhite", "codeBlue", "codeViolet"}
    for name, item in items.items():
        shape = item.get("shape", assembly.get("defaults", {}).get("shape", {}))
        if shape.get("kind") == "catalog":
            has_catalog = True
            specs[name] = catalog.describe(shape)
            # The six legacy names are public defaults. Load additional finishes
            # only for the families that actually use them.
            family, spec = catalog.lookup(shape["spec"])
            if family == "vehicle_io":
                materials.update((spec["parameters"]["shell"], "insulator", "contactSleeve"))
            elif family == "vehicle_headers" and "finish" in spec["parameters"]:
                materials.add(spec["parameters"]["finish"])
            elif family == "amp_headers":
                materials.update(("shellWhite", "shellBlack"))
        elif "mountSpec" in item:
            step_mount.validate({**assembly.get("defaults", {}), **item})
            specs[name] = description(item)
        if name in specs:
            need(
                "repeat" not in item and "repeat" not in assembly.get("defaults", {}),
                f"{name}: assign a unique id to each panel mount",
            )
    if not specs:
        return
    _measure.cache_clear()
    if has_catalog:
        for item in items.values():
            shape = item.get("shape", {})
            if shape.get("kind") in ("ampPlug", "vehiclePlug"):
                materials.update(("shellBlack", "shellWhite"))
            materials.add(item.get("material", assembly.get("defaults", {}).get("material")))
        need(assembly.get("palette") == "industrial", "catalog requires the industrial palette")
        assembly["materials"] = {
            **assembly["materials"],
            **{
                k: v
                for k, v in read(catalog.COLORS).items()
                if k in materials and k not in assembly["materials"]
            },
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
            at = position(dict(target, at=at))
            x, z = at[0] - origin[0], at[2] - origin[2]
            opening.setdefault("cut", [x, z, *info["cutout"]])
            if "contour" in info:
                opening["_contour"] = info["contour"]
            for u, v, d in info["holes"]:
                more.append(dict(feature="mount", cut=[x + u, z + v, d]))
        face["openings"].extend(more)


def expand_ports(parts, groups):
    from project import ident, text

    result = []
    taken = set(groups) | {p["id"] for p in parts}
    for p in parts:
        result.append(p)
        if "ports" not in p or "mountSpec" in p:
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


def aperture(panel, unit, opening, streams=None):
    spec = description(unit)
    rear = settings(unit).get("rear", False)
    face = panel["shape"]
    name = unit["id"]
    board_step = "mountSpec" in unit and spec["termination"] == "board"
    need(
        not unit.get("mount")
        and (board_step or unit["group"] == panel["group"])
        and face.get("rear", False) == rear,
        f"{name}: panel group or orientation mismatch",
    )
    x, y, z = position(unit)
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
    need(opening.get("_contour") == spec.get("contour"), f"{name}: wrong keyed profile")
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
    if "mountSpec" in unit:
        need(streams is not None, f"{name}: missing STEP mesh")
        values = step_mount.measure(unit, thickness, streams)
    else:
        values = _measure(json.dumps(full_shape(unit), sort_keys=True), thickness, unit.get("lod", 2))
    return dict(
        type="aperture",
        part=name,
        panel=panel["id"],
        spec=settings(unit)["spec"],
        face="rear" if rear else "front",
        termination=spec["termination"],
        holes=len(spec["holes"]),
        cutout=cut,
        **(dict(panelGroup=panel["group"], partGroup=unit["group"]) if board_step else {}),
        **values,
        result="STEP mesh section and plane only" if "mountSpec" in unit else "section and plane only",
    )


def check_mounts(parts, bounds, rows):
    mounts = {p["id"]: p for p in parts if is_mount(p) and not p.get("mount")}
    if not mounts:
        return
    used = [row["part"] for row in rows if row["type"] == "aperture" and row["part"] in mounts]
    need(
        set(used) == set(mounts) and len(used) == len(mounts),
        "each catalog or STEP mount needs exactly one panel opening",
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
                f"{a} and {b}: overlapping connector envelopes",
            )
        p = mounts[a]
        if "mating" not in p:
            continue
        size = p["mating"]
        need(vec(size) and min(size) > 0, f"{a}: invalid mating envelope")
        x, _, z = position(p)
        rear = settings(p).get("rear")
        y = hi[1] if rear else lo[1]
        target = y + (1 if rear else -1) * size[1]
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


_NON_CARRIER_KINDS = {
    "panel",
    "extrudedEnclosure",
    "casePlate",
    "caseWall",
    "caseRail",
    "caseScrew",
    "crossScrew",
    "crossSeat",
    "screw",
    "standoff",
    "indicator",
    "fin",
    "silkscreen",
    "coolingRib",
    "mountWing",
    "identityPlate",
    "profilePlate",
    "keyholePlate",
    "vehicleLug",
    "coolantStub",
    "vehicleCover",
    "ampCover",
    "caseLug",
    "coolantPort",
    "axialFan",
    "airDuct",
}


def check_board_support(assembly, parts, bounds, rows):
    """Detect board-termination mounts lacking a contacting PCB, carrier, or edgeLink."""
    board_mounts = {
        p["id"]: p
        for p in parts
        if is_mount(p) and not p.get("mount") and description(p).get("termination") == "board"
    }
    if not board_mounts:
        return None
    linked = {c["socket"] for c in assembly.get("checks", []) if c["type"] == "edgeLink"}
    panels = {
        o["mate"]: p
        for p in parts
        if p["shape"].get("kind") == "panel"
        for o in p["shape"].get("openings", [])
        if "mate" in o
    }
    carriers = {}
    for p in parts:
        uid = p["id"]
        if uid in board_mounts or p.get("mount") or is_mount(p):
            continue
        shape = p["shape"]
        if shape.get("kind") in _NON_CARRIER_KINDS:
            continue
        if p.get("material") == "rubber" or shape.get("type") == "cylinder":
            continue
        if uid in bounds:
            carriers[uid] = bounds[uid]

    groups = {name: [name] for name in board_mounts}
    for p in parts:
        if p.get("mount") in groups:
            groups[p["mount"]].append(p["id"])

    supported, unsupported = {}, []
    tol = 0.5
    for uid, part in sorted(board_mounts.items()):
        if uid in linked:
            supported[uid] = "edgeLink"
            continue
        panel = panels.get(uid)
        if not panel or panel["id"] not in bounds:
            unsupported.append(uid)
            continue
        rear = settings(part).get("rear", False)
        p_lo, p_hi = bounds[panel["id"]]
        inner_y = p_lo[1] if rear else p_hi[1]
        ids = groups[uid]
        m_lo = [min(bounds[i][0][ax] for i in ids) for ax in range(3)]
        m_hi = [max(bounds[i][1][ax] for i in ids) for ax in range(3)]
        # Internal tail zone behind the panel inner surface.
        tail_lo = [m_lo[0] - tol, (m_lo[1] - tol) if rear else (inner_y - tol), m_lo[2] - tol]
        tail_hi = [m_hi[0] + tol, (inner_y + tol) if rear else (m_hi[1] + tol), m_hi[2] + tol]
        hit = None
        for cid, (c_lo, c_hi) in carriers.items():
            # Carrier must lie on the interior side of the panel, not outside it.
            if rear and c_lo[1] >= inner_y + tol:
                continue
            if not rear and c_hi[1] <= inner_y - tol:
                continue
            if all(min(tail_hi[ax], c_hi[ax]) - max(tail_lo[ax], c_lo[ax]) > 0 for ax in range(3)):
                hit = cid
                break
        if hit is not None:
            supported[uid] = hit
        else:
            unsupported.append(uid)

    summary = dict(
        type="boardSupport",
        supported=supported,
        unsupported=unsupported,
        result="bounding-box tail support check",
    )
    rows.append(summary)
    return summary


def check_cutout_bleed(parts, bounds, rows):
    """Flag non-mated standoffs or cylinders visible through an unrelated panel cutout."""
    standoff_ids = {
        p["id"]: p
        for p in parts
        if not is_mount(p)
        and not p.get("mount")
        and (
            p["shape"].get("type") == "cylinder"
            or p["shape"].get("kind") in ("standoff", "screw", "crossScrew", "crossSeat")
        )
        and p["id"] in bounds
    }
    if not standoff_ids:
        return []
    findings = []
    for panel in parts:
        if panel["shape"].get("kind") != "panel" or panel["id"] not in bounds:
            continue
        p_lo, p_hi = bounds[panel["id"]]
        rear = panel["shape"].get("rear", False)
        inner_y = p_lo[1] if rear else p_hi[1]
        for opening in panel["shape"].get("openings", []):
            if "feature" in opening:
                continue
            mate = opening["mate"]
            cut = opening["cut"]
            cx = panel["at"][0] + cut[0]
            cz = panel["at"][2] + cut[1]
            if len(cut) == 4:
                hw, hh = cut[2] / 2.0, cut[3] / 2.0
            else:
                hw = hh = cut[2] / 2.0
            for sid, sp in standoff_ids.items():
                if sid == mate or sp.get("group") != panel["group"]:
                    continue
                slo, shi = bounds[sid]
                # Only check hardware sitting immediately behind the panel inner face (<= 6 mm).
                if rear:
                    if shi[1] > inner_y + 0.1 or slo[1] < inner_y - 6.0:
                        continue
                else:
                    if slo[1] < inner_y - 0.1 or shi[1] > inner_y + 6.0:
                        continue
                ox = min(cx + hw, shi[0]) - max(cx - hw, slo[0])
                oz = min(cz + hh, shi[2]) - max(cz - hh, slo[2])
                if ox > 0.05 and oz > 0.05:
                    finding = dict(
                        type="cutoutBleed",
                        panel=panel["id"],
                        cutoutMate=mate,
                        part=sid,
                        overlapMM=[round(ox, 4), round(oz, 4)],
                        result="behind-panel projection check",
                    )
                    rows.append(finding)
                    findings.append(finding)
    return findings

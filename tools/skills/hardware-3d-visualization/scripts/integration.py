"""Local packaging checks. The edge couplers represent envelopes, not verified pinouts."""

import math

from geometry import shape_mesh
from kit import component, need


def _distance(x, y, width, depth, radius=0):
    """Signed distance to a rounded rectangle centred at the origin."""
    u, v = abs(x) - width / 2 + radius, abs(y) - depth / 2 + radius
    return math.hypot(max(0, u), max(0, v)) + min(max(u, v), 0) - radius


def _under_shield(shield, other, low, high):
    # The lower rim has a 15.54 x 6.74 mm, R0.49 opening. Reserve 0.05 mm on each wall.
    if other["shape"].get("kind") != "package" and other["shape"].get("type") != "box":
        return False
    x, y, z = shield["at"]
    return (
        abs(low[2] - z) < 1e-5
        and high[2] <= z + 2.28 - 0.05
        and all(
            _distance(a - x, b - y, 15.54, 6.74, 0.49) <= -0.05
            for a in (low[0], high[0])
            for b in (low[1], high[1])
        )
    )


def _cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _face(part, axis, plane, material=None):
    """Convex contact outline in the nominated plane. Internal drills are handled separately."""
    shape = part["shape"]
    if shape["type"] == "box":
        groups = [(part["material"], *shape_mesh(shape, None))]
    else:
        groups = component(shape, 0).meshes(include_ink=False)
    # Use the bearing face, never the projected body or an isolated tangency point.
    points = set()
    for name, verts, tris in groups:
        if material and name != material:
            continue
        flat = {
            i: tuple(round(a + x, 8) for k, (a, x) in enumerate(zip(v, part["at"])) if k != axis)
            for i, v in enumerate(verts)
            if abs(v[axis] + part["at"][axis] - plane) < 1e-5
        }
        for tri in tris:
            if all(i in flat for i in tri):
                points.update(flat[i] for i in tri)

    def half(seq):
        chain = []
        for pt in seq:
            while len(chain) > 1 and _cross(chain[-2], chain[-1], pt) <= 1e-10:
                chain.pop()
            chain.append(pt)
        return chain[:-1]

    points = sorted(points)
    hull = half(points) + half(reversed(points))
    need(len(hull) >= 3, f"{part['id']}: missing bearing face")
    return hull


def _contains(outer, inner):
    return all(_cross(a, b, p) >= -1e-6 for a, b in zip(outer, outer[1:] + outer[:1]) for p in inner)


def _distance_to_face(p, hull):
    if _contains(hull, [p]):
        return 0
    answer = math.inf
    for a, b in zip(hull, hull[1:] + hull[:1]):
        u, v = b[0] - a[0], b[1] - a[1]
        t = max(0, min(1, ((p[0] - a[0]) * u + (p[1] - a[1]) * v) / (u * u + v * v)))
        answer = min(answer, math.hypot(p[0] - a[0] - t * u, p[1] - a[1] - t * v))
    return answer


def _support(part, footprint, plane, top, label):
    shape = part["shape"]
    kind = shape.get("kind", shape["type"])
    need(
        kind in ("pcb", "casePlate", "spreader", "box", "heatCap"),
        f"{label}: unsupported bearing surface",
    )
    outline = _face(part, 2, plane)
    need(_contains(outline, footprint), f"{label} overhang beyond {part['id']}")
    # Plated holes lose 0.1 mm on each side. Blind taps are open only under the lid.
    holes = [(x, y, d - 0.2) for x, y, d in shape.get("holes", [])]
    holes.extend(shape.get("through", []))
    if not top:
        holes.extend(row[:3] for row in shape.get("taps", []))
    for x, y, diameter in holes:
        center = (part["at"][0] + x, part["at"][1] + y)
        need(
            _distance_to_face(center, footprint) > diameter / 2,
            f"{label}: contact crosses hole in {part['id']}",
        )


def edge(rule, ids, bounds):
    keys = ("socket", "adapter", "receiver", "pcb")
    s, a, r, p = [ids[rule[k]] for k in keys]
    (sl, sh), (al, ah), (rl, rh), (pl, ph) = [bounds[rule[k]] for k in keys]
    rear = s["shape"].get("rear", False)
    label = f"{s['id']} to {p['id']}"
    need(
        s["shape"].get("kind") in ("power", "quad", "rj45", "usb_a", "usb_c", "hdmi")
        and a["shape"].get("kind") == "edgeAdapter"
        and r["shape"].get("kind") == "edgeReceiver"
        and p["shape"].get("kind") == "pcb",
        label + ": invalid edgeLink roles",
    )
    need(
        s["group"] == a["group"]
        and r["group"] == p["group"]
        and all(part["shape"]["rear"] == rear for part in (a, r)),
        label + ": wrong edgeLink orientation or group",
    )
    gaps = (
        (sl[1] - ah[1], al[1] - rh[1], rh[1] - ph[1])
        if rear
        else (al[1] - sh[1], rl[1] - ah[1], rl[1] - pl[1])
    )
    need(
        max(map(abs, (*gaps, rl[2] - ph[2], a["at"][0] - r["at"][0], a["at"][2] - r["at"][2]))) < 1e-5,
        label + ": adapter or receiver off datum",
    )
    need(
        a["shape"]["width"] == r["shape"]["width"]
        and min(sh[0] - ah[0], al[0] - sl[0], rh[1] - pl[1], ph[1] - rl[1], rl[0] - pl[0], ph[0] - rh[0])
        >= -1e-5
        and min(sh[2], ah[2]) - max(sl[2], al[2]) > 0.4,
        label + ": unsupported adapter",
    )
    # The rear plate on a shielded socket, or the circular barrel on a power socket,
    # is smaller than its flange. Require full coverage of the adapter's flat shoe.
    tail_y = sl[1] if rear else sh[1]
    body = s["shape"]["kind"]
    backing = {"quad": "resin", "power": None}.get(body, "dark")
    need(
        _contains(_face(s, 1, tail_y, backing), _face(a, 1, tail_y, "resin")),
        label + ": tail misses housing",
    )
    # Contact at the PCB end uses the common flat area of two slightly different bevels.
    edge_y = rh[1] if rear else rl[1]
    shoe = _face(a, 1, edge_y, "black")
    receiver = _face(r, 1, edge_y, "resin")
    for axis in (0, 1):
        low = min(v[axis] for v in shoe)
        high = max(v[axis] for v in shoe)
        other_low = min(v[axis] for v in receiver)
        other_high = max(v[axis] for v in receiver)
        need(
            abs(low + high - other_low - other_high) < 1e-5
            and min(high, other_high) - max(low, other_low)
            >= min(high - low, other_high - other_low) - 1e-5,
            label + ": off-centre edge contact",
        )
    _support(p, _face(r, 2, ph[2], "solder"), ph[2], True, label)
    return dict(
        type="edgeLink",
        socket=s["id"],
        adapter=a["id"],
        receiver=r["id"],
        pcb=p["id"],
        result="packaging only",
    )


def thermal(rule, ids, bounds):
    keys = rule["parts"]
    need(len(keys) >= 3 and len(set(keys)) == len(keys), "thermalStack needs distinct parts")
    contacts = []
    for lower, upper in zip(keys, keys[1:]):
        (a, b), (c, d) = bounds[lower], bounds[upper]
        widths = [min(b[i], d[i]) - max(a[i], c[i]) for i in (0, 1)]
        need(
            abs(b[2] - c[2]) < 1e-5 and min(widths) > 0, f"{lower} to {upper}: interrupted thermal path"
        )
        pads = [key for key in (lower, upper) if ids[key]["material"] == "thermal"]
        need(
            len(pads) == 1 and ids[pads[0]]["shape"]["type"] == "box",
            f"{lower} to {upper}: expected one thermal pad",
        )
        pad = pads[0]
        base = upper if pad == lower else lower
        _support(ids[base], _face(ids[pad], 2, b[2]), b[2], base == lower, pad + ": pad")
        contacts.append(round(b[2], 4))
    return dict(
        type="thermalStack",
        parts=keys,
        planesMM=contacts,
        result="nominal footprints; compression unverified",
    )


def checks(assembly, parts, bounds):
    ids = {p["id"]: p for p in parts}
    rows = []
    seen = set()
    for rule in assembly.get("checks", []):
        if rule["type"] == "edgeLink":
            for key in ("socket", "adapter", "receiver"):
                name = rule[key]
                need(name not in seen, f"{name}: duplicate edgeLink")
                seen.add(name)
            rows.append(edge(rule, ids, bounds))
        if rule["type"] == "thermalStack":
            rows.append(thermal(rule, ids, bounds))
    required = {p["id"] for p in parts if p["shape"].get("kind") in ("edgeAdapter", "edgeReceiver")}
    if required or seen:
        sockets = {
            cut["mate"]
            for p in parts
            if p["shape"].get("kind") == "panel"
            for cut in p["shape"]["openings"]
        }
        need(seen == required | sockets, "edgeLink coverage incomplete for panel mates")
    # Check newly installed devices against *other* devices on that same board.
    for part in parts:
        kind = part["shape"].get("kind")
        if kind not in ("shield", "xtal", "edgeReceiver", "edgeAdapter"):
            continue
        a, b = bounds[part["id"]]
        for other in parts:
            if other["group"] != part["group"] or part is other:
                continue
            c, d = bounds[other["id"]]
            if kind == "shield" and _under_shield(part, other, c, d):
                continue
            need(
                any(min(y, w) - max(x, z) <= 1e-5 for x, y, z, w in zip(a, b, c, d)),
                f"{part['id']}: interferes with {other['id']}",
            )
    return rows

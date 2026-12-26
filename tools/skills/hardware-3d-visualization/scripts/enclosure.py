"""Shared XY shell outlines and auditable straight-bore fastener stacks in mm."""

import math

from contracts import number, vec
from kit import circle, need, rect

KINDS = {"casePlate", "caseWall", "caseRail", "caseScrew"}
EPS = 1e-5


def _drills(records, count, width, depth, radius=0):
    """Check the widest cut against a rounded rectangle and neighboring cuts."""
    used = []
    need(isinstance(records, list), "expected drill list")
    for drill in records:
        need(vec(drill, count) and min(drill[2:]) > 0, "invalid drill")
        x, y, diameter = drill[:3]
        if count == 5:
            need(drill[3] > diameter, "counterbore must exceed clearance diameter")
            diameter = drill[3]
        dx = abs(x) - width / 2 + radius
        dy = abs(y) - depth / 2 + radius
        gap = radius - math.hypot(max(dx, 0), max(dy, 0)) - min(0, max(dx, dy))
        need(gap > diameter / 2 + 0.05, "drill crosses edge")
        need(
            all(math.hypot(x - u, y - v) > (diameter + d) / 2 + 0.05 for u, v, d in used),
            "overlapping drills",
        )
        used.append((x, y, diameter))
    return used


def _holes(records):
    return [circle(d, 32, x, y) for x, y, d in records]


def _seats(records, width, depth, height, radius=0):
    widest = _drills(records, 5, width, depth, radius)
    need(
        bool(records) and all(row[-1] == records[0][-1] < height for row in records),
        "invalid seat depth",
    )
    return _holes(widest), _holes([row[:3] for row in records]), records[0][-1]


def _reveal(s):
    gap = s.get("reveal", 0)
    need(number(gap) and 0 <= gap < min(1, min(s["size"]) / 4), "invalid edge reveal")
    return gap


def panel_body(b, s, cuts, boxes):
    """A panel's through cuts are XZ; its outer return corners are XY, about Z."""
    w, depth, height = s["size"]
    r = s.get("returnRadius", 0)
    face_r = s.get("faceRadius", 0)
    rear = s.get("rear", False)
    gap = _reveal(s)
    need(
        type(rear) is bool
        and number(r)
        and number(face_r)
        and 0 <= r < min(w / 2, depth)
        and 0 <= face_r < min(w, height) / 2
        and not (face_r and r),
        "invalid panel corner",
    )
    need(not gap or r > gap, "reveal requires return radius")
    skin = w - 2 * r
    for x, z, width, h in boxes:
        need(
            abs(x) + width / 2 < skin / 2 and z + h / 2 < height / 2 - gap,
            "aperture crosses panel return",
        )
        if face_r:
            dx, dz = abs(x) + width / 2 - skin / 2 + face_r, abs(z) + h / 2 - height / 2 + face_r
            need(math.hypot(max(dx, 0), max(dz, 0)) < face_r, "aperture crosses face radius")
    material = s["finish"]
    center = [rect(skin, height - gap, 0, -gap / 2, face_r)] + cuts[1:]
    if "seats" in s:
        need(not rear and not face_r, "seats require front panel")
        outer, through, seat = _seats(s["seats"], skin, height, depth)
        for x, z, _, hd, _ in s["seats"]:
            need(
                z + hd / 2 < height / 2 - gap
                and all(abs(x - u) > (hd + a) / 2 or abs(z - v) > (hd + c) / 2 for u, v, a, c in boxes),
                "counterbore clashes with panel opening",
            )
            boxes.append((x, z, hd, hd))
        b.extrude(material, (0, (seat - depth) / 2, 0), center + outer, seat)
        b.extrude(material, (0, seat / 2, 0), center + through, depth - seat)
    else:
        b.extrude(material, (0, 0, 0), center, depth)
    if r:
        # The arc centre stays fixed across the recess and the mating lid/tray.
        front = 1 if rear else -1
        for sign in (-1, 1):
            x, y = sign * skin / 2, front * (depth / 2 - r)
            points = [(x, -front * depth / 2), (sign * w / 2, -front * depth / 2)]
            for i in range(9):
                t = math.pi * i / 16
                points.append((x + sign * r * math.cos(t), y + front * r * math.sin(t)))
            b.extrude(material, (0, 0, -gap / 2), [points], height - gap, "z")
        if gap:
            points = [(w / 2 - gap, -front * depth / 2), (-w / 2 + gap, -front * depth / 2)]
            arcs = []
            for sign in (-1, 1):
                for i in range(9) if sign == -1 else range(8, -1, -1):
                    t = math.pi * i / 16
                    arcs.append(
                        (
                            sign * (skin / 2 + (r - gap) * math.cos(t)),
                            front * (depth / 2 - r + (r - gap) * math.sin(t)),
                        )
                    )
            b.extrude("graphite", (0, 0, (height - gap) / 2), [points + arcs], gap, "z")


def _outer(b, s, outer, holes, low, high, top=True):
    """Chamfer only the exposed face. Leave the stacking face flush."""
    w, d, _ = s["size"]
    r = s["radius"]
    v = s.get("bevel", 0)
    need(number(v) and 0 <= v < min(r, high - low), "invalid stock bevel")
    if v:
        inside = rect(w - 2 * v, d - 2 * v, r=r - v)
        _drills(
            [
                row[:3] if len(row) == 3 else [*row[:2], row[3]]
                for row in s.get("through", s.get("seats", []))
            ],
            3,
            w - 2 * v,
            d - 2 * v,
            r - v,
        )
        z = high - v / 2 if top else low + v / 2
        b.rim(s["finish"], (0, 0, z), outer if top else inside, inside if top else outer, holes, v)
        if top:
            high -= v
        else:
            low += v
    b.extrude(s["finish"], (0, 0, (low + high) / 2), [outer] + holes, high - low, "z")


def _plate(b, s):
    w, d, h = s["size"]
    r = s["radius"]
    need(number(r) and 0 < r < min(w, d) / 2 and s["face"] in ("top", "bottom"), "invalid case plate")
    rim = s["rim"]
    need(
        isinstance(rim, list)
        and len(rim) == 4
        and all(isinstance(k, str) for k in rim)
        and len(set(rim)) == 4,
        "invalid rim references",
    )
    through = _drills(s["through"], 3, w, d, r)
    taps = _drills(s["taps"], 4, w, d, r)
    _drills([list(row) for row in through + taps], 3, w, d, r)
    depth = s["taps"][0][3] if taps else 0
    need(
        not taps or (s["face"] == "top" and all(row[3] == depth < h for row in s["taps"])),
        "invalid plate tap depth",
    )
    profile = [rect(w, d, r=r)] + _holes(through)
    if depth:
        b.extrude(s["finish"], (0, 0, (depth - h) / 2), profile + _holes(taps), depth, "z")
    _outer(b, s, profile[0], profile[1:], depth - h / 2, h / 2, s["face"] == "top")


def _wall(b, s):
    w, d, h = s["size"]
    gap = _reveal(s)
    sign = s["side"]
    need(type(sign) is int and abs(sign) == 1, "expected left or right side")
    mat = s["finish"]
    if "through" in s:
        need(not gap, "reveal only on lower wall")
        b.extrude(mat, (0, 0, 0), [rect(w, d)] + _holes(_drills(s["through"], 3, w, d)), h, "z")
        return
    front = _drills(s["frontTaps"], 4, w, h)
    top = _drills(s["topTaps"], 4, w, d)
    need(bool(front and top), "expected wall taps")
    fd = s["frontTaps"][0][3]
    td = s["topTaps"][0][3]
    need(
        all(row[3] == fd < d for row in s["frontTaps"])
        and all(row[3] == td < h for row in s["topTaps"]),
        "invalid wall tap depth",
    )
    split = h / 2 - td
    need(all(z + diam / 2 + 0.10 < split for _, z, diam in front), "front and top tap regions overlap")
    need(
        td > gap and all(abs(x) + diam / 2 + gap < w / 2 for x, _, diam in top),
        "wall tap crosses reveal",
    )
    low = [rect(w, h - td, 0, -td / 2)]
    b.extrude(mat, (0, (fd - d) / 2, 0), low + _holes(front), fd)
    b.extrude(mat, (0, fd / 2, 0), low, d - fd)
    b.extrude(mat, (0, 0, (h - td - gap) / 2), [rect(w, d)] + _holes(top), td - gap, "z")
    if gap:
        b.extrude(
            "graphite",
            (0, 0, (h - gap) / 2),
            [rect(w - gap, d, -sign * gap / 2, 0)] + _holes(top),
            gap,
            "z",
        )


def _rail(b, s):
    w, d, h = s["size"]
    r = s["radius"]
    need(number(r) and 0 < r < min(w, d) / 2, "invalid rail radius")
    outer, through, t = _seats(s["seats"], w, d, h, r)
    profile = [rect(w, d, r=r)]
    b.extrude(s["finish"], (0, 0, -t / 2), profile + through, h - t, "z")
    _outer(b, s, profile[0], outer, h / 2 - t, h / 2)


def _screw(b, s):
    axis = s["axis"]
    path = s["path"]
    need(
        axis in ("y", "z", "down")
        and isinstance(path, list)
        and len(path) >= 2
        and all(isinstance(k, str) and k for k in path)
        and len(set(path)) == len(path),
        "invalid fastener path",
    )
    d, hd, h, length = (s[k] for k in ("diameter", "head", "height", "length"))
    need(
        all(number(v) and v > 0 for v in (d, hd, h, length)) and 1.25 * d < hd and length > d,
        "invalid fastener",
    )
    direction = "y" if axis == "y" else "z"
    sign = -1 if axis == "down" else 1

    def at(t):
        return (0, -t, 0) if axis == "y" else (0, 0, sign * t)

    b.cyl("blackSteel", at(-length / 2), d, length, direction, sides=32)
    b.cyl("blackSteel", at(h * 0.20), hd, h * 0.40, direction, sides=32)
    b.extrude("blackSteel", at(h * 0.70), [circle(hd, 32), circle(hd * 0.49, 6)], h * 0.60, direction)


def build(b, s):
    kind = s["kind"]
    keys = s.keys() - {"kind", "type"}
    if kind == "caseScrew":
        need(
            keys == {"axis", "diameter", "head", "height", "length", "path"}, "invalid case screw fields"
        )
        _screw(b, s)
        return
    need(
        {"size", "finish"} <= keys
        and vec(s["size"])
        and min(s["size"]) > 0
        and isinstance(s["finish"], str)
        and s["finish"],
        "invalid case stock",
    )
    extras = keys - {"size", "finish"}
    if kind == "casePlate":
        need(
            extras - {"bevel"} == {"face", "rim", "radius", "through", "taps"},
            "invalid case plate fields",
        )
        _plate(b, s)
    elif kind == "caseWall":
        need(
            extras in ({"side", "through"}, {"side", "frontTaps", "topTaps", "reveal"}),
            "invalid wall fields",
        )
        _wall(b, s)
    else:
        need(extras - {"bevel"} == {"radius", "seats"}, "invalid rail fields")
        _rail(b, s)


def _part(index, uid, owner):
    need(uid in index, f"{owner}: missing case part {uid}")
    return index[uid]


def _profile(plate, index):
    s = plate["shape"]
    w, d, h = s["size"]
    x, y, z = plate["at"]
    sign = 1 if s["face"] == "bottom" else -1
    panels = [_part(index, uid, plate["id"]) for uid in s["rim"]]
    need(
        all(
            p["shape"].get("kind") == kind and p["group"] == plate["group"]
            for p, kind in zip(panels, ("panel", "panel", "caseWall", "caseWall"))
        ),
        f"{plate['id']}: invalid shell stack",
    )
    front, rear, left, right = panels
    height = front["shape"]["size"][2]
    middle = z + sign * (h + height) / 2
    reveal = _reveal(front["shape"])
    for member in panels:
        stock = member["shape"]
        mw, md, mh = stock["size"]
        if stock["kind"] == "panel":
            back = member is rear
            need(
                stock.get("rear", False) == back
                and stock.get("returnRadius") == s["radius"]
                and mw == w,
                f"{member['id']}: XY return mismatch",
            )
            cx, cy = x, y + (1 if back else -1) * (d - md) / 2
        else:
            side = 1 if member is right else -1
            a, b = front["shape"]["size"][1], rear["shape"]["size"][1]
            need(
                stock["side"] == side and abs(md + a + b - d) < EPS,
                f"{member['id']}: side length mismatch",
            )
            cx, cy = x + side * (w - mw) / 2, y + (a - b) / 2
        need(
            math.dist(member["at"], [cx, cy, middle]) < EPS
            and mh == height
            and _reveal(stock) == reveal,
            f"{member['id']}: shell joint mismatch",
        )
    return dict(
        type="caseProfile",
        part=plate["id"],
        members=s["rim"],
        radius=s["radius"],
        reveal=reveal,
        result="nominal perimeter and split line",
    )


def _kind(item):
    s = item.get("shape", {})
    return s.get("kind", s.get("type"))


# Layers are ordered from the head bearing face toward the blind receiving hole.
STACKS = {
    "z": (
        ("caseRail", "seats"),
        ("casePlate", "through"),
        ("caseWall", "through"),
        ("caseWall", "topTaps"),
    ),
    "y": (("panel", "seats"), ("caseWall", "frontTaps")),
    "down": (("spreader", "holes"), ("cylinder", "bore"), ("casePlate", "taps")),
}


def _bound(part, bounds, faces):
    uid = part["id"]
    need(
        uid in bounds
        and all(
            math.dist(actual, expected) < EPS
            for actual, expected in zip(bounds[uid], faces, strict=True)
        ),
        f"{uid}: contradictory fastener envelope",
    )


def _verify_screw(screw, bounds, depth, direction):
    """Do not infer a moving clearance from nominal drill data alone."""
    s = screw["shape"]
    halves = [s["head"] / 2] * 3
    halves[depth] = (s["length"] + s["height"]) / 2
    center = list(screw["at"])
    center[depth] += direction * (s["length"] - s["height"]) / 2
    _bound(screw, bounds, [[x + side * r for x, r in zip(center, halves)] for side in (-1, 1)])


def _fastener(screw, index, bounds, occupied, pairs):
    uid, stock, origin = screw["id"], screw["shape"], screw["at"]
    axis = stock["axis"]
    depth = 1 if axis == "y" else 2
    direction = -1 if axis == "z" else 1
    path = stock["path"]
    need(len(path) == len(STACKS[axis]), f"{uid}: incomplete fastener path")
    contact = origin[depth] * direction
    cursor = contact
    diameter = stock["diameter"]
    clearance = math.inf
    for key, (expected, field) in zip(path, STACKS[axis]):
        part = _part(index, key, uid)
        target = part["shape"]
        last = key == path[-1]
        need(_kind(part) == expected and field in target, f"{uid}: wrong bore type on {key}")
        center = part["at"]
        if field == "bore":
            need(target.get("axis", "z") == "z", "incorrect sleeve orientation")
            holes = [[0, 0, target["bore"]]]
            thickness = target["height"]
        else:
            holes = target[field]
            thickness = target["size"][depth]
        at = [origin[k] - center[k] for k in range(3) if k != depth]
        hits = [(i, row) for i, row in enumerate(holes) if math.dist(row[:2], at) < EPS]
        need(len(hits) == 1, f"{uid}: missing coaxial {field} on {key}")
        i, row = hits[0]
        slot = (key, field, i)
        need(slot not in occupied, f"{uid}: shared bore {key}")
        occupied.add(slot)
        # The copper plate has a plated bore with 0.1 mm of metal on both sides.
        bore = row[2] - (0.2 if field == "holes" else 0)
        gap = (bore - diameter) / 2
        need(gap >= 0.04 and (not last or gap <= 0.15), f"{uid}: shaft clearance on {key}")
        clearance = min(clearance, gap)
        start = center[depth] * direction - thickness / 2
        if field == "seats":
            need(
                row[3] >= stock["head"] + 0.1 and row[4] >= stock["height"], f"{uid}: head outside seat"
            )
            need(stock["head"] >= bore + 0.2, f"{uid}: insufficient bearing surface")
            cursor -= row[4]
        elif field == "holes":
            need(stock["head"] >= row[2] + 0.2, f"{uid}: insufficient head support")
        need(abs(cursor - start) < EPS, f"{uid}: unsupported axial gap at {key}")
        if not last:
            need(part["group"] == screw["group"], f"{uid}: non-captive guide {key}")
            cursor += thickness
            continue
        engaged = contact + stock["length"] - start
        bottom = row[3] - engaged
        need(
            engaged >= diameter and bottom >= 0.10 - EPS,
            f"{uid}: insufficient engagement or blind depth",
        )
        if part["group"] != screw["group"]:
            need(depth == 2, f"{uid}: horizontal fastener crosses motion groups")
            # Verify the observed two solids agree with the declared axial overlap
            # before narrowing the travel test for this one bore pair.
            lower, upper = (key, uid) if direction < 0 else (uid, key)
            _bound(
                part,
                bounds,
                [[x + side * w / 2 for x, w in zip(center, target["size"])] for side in (-1, 1)],
            )
            need(uid in bounds, f"{uid}: missing fastener envelope")
            overlap = bounds[lower][1][2] - bounds[upper][0][2]
            need(abs(overlap - engaged) < EPS, f"{uid}: unexpected fastener envelope")
            pairs[frozenset((key, uid))] = (lower, upper, engaged)
    _verify_screw(screw, bounds, depth, direction)
    return dict(
        type="caseFastener",
        part=uid,
        path=path,
        radialClearance=round(clearance, 5),
        engagement=round(engaged, 5),
        tipClearance=round(bottom, 5),
        result="smooth bore proxy",
    )


def fastener_checks(parts, bounds):
    index = {p["id"]: p for p in parts}
    occupied = set()
    pairs = {}
    rows = []
    for p in parts:
        if _kind(p) == "caseScrew":
            rows.append(_fastener(p, index, bounds, occupied, pairs))
            a, b = bounds[p["id"]]
            for other in parts:
                if other is p or other["id"] in p["shape"]["path"] or other["group"] != p["group"]:
                    continue
                c, d = bounds[other["id"]]
                need(
                    any(min(y, w) - max(x, z) <= EPS for x, y, z, w in zip(a, b, c, d)),
                    f"{p['id']}: fastener obstruction {other['id']}",
                )
    for p in parts:
        if _kind(p) not in {"casePlate", "caseWall", "caseRail", "panel"}:
            continue
        for field in ("seats", "through", "topTaps", "frontTaps", "taps"):
            for i in range(len(p["shape"].get(field, []))):
                need((p["id"], field, i) in occupied, f"{p['id']}: unused {field}[{i}]")
    return rows, pairs


def checks(parts, bounds):
    index = {p["id"]: p for p in parts}
    profiles = [_profile(p, index) for p in parts if _kind(p) == "casePlate"]
    return profiles + fastener_checks(parts, bounds)[0]

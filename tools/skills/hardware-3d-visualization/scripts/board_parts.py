"""Parametric PCB display parts in local millimetres, Z up. No inferred nets."""

import math
import re

_FIELDS = {
    "pcb": ("size", "radius", "holes", "finish"),
    "spreader": ("size", "radius", "holes"),
    "package": ("size", "style", "mark"),
    "passive_bank": ("style", "axis", "count", "pitch"),
    "land_bank": ("axis", "count", "pitch"),
    "mezzanine": ("face", "height", "count", "pitch"),
    "standoff": ("height",),
    "silkscreen": ("text", "height"),
    "board_screw": (),
    "electrolytic": (),
    "inductor": (),
    "xtal": (),
    "shield": (),
    "heatCap": ("size",),
    "edgeReceiver": ("width", "rear"),
    "edgeAdapter": ("width", "depth", "rise", "rear"),
}
KINDS = set(_FIELDS)


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def _xyz(v):
    return isinstance(v, list) and len(v) == 3 and all(map(_number, v))


def _label(v):
    return isinstance(v, str) and re.fullmatch(r"[A-Z0-9./-]{1,24}", v)


def _centres(n, pitch):
    return [(i - (n - 1) / 2) * pitch for i in range(n)]


def _lining(b, s, material, centre, diameter, h, bore=0):
    # Drilled plates use 32-sided cutouts. Match their boundary in STEP too.
    if s.get("matchedDrills"):
        from kit import circle

        loops = [circle(diameter, 32)]
        if bore:
            loops.append(circle(bore, 32))
        b.extrude(material, centre, loops, h, "z")
    else:
        b.cyl(material, centre, diameter, h, bore=bore, sides=32)


def _gap(a, b, c, d):
    """Distance between two XY segments; the second can also be a drill centre."""

    def project(p, q, x):
        u = q - p
        if not u:
            return abs(x - p)
        t = (x - p) / u
        return abs((x - p) - u * max(0, min(1, t.real)))

    def straddles(p, q, x, y):
        v = (q - p).conjugate()
        return ((x - p) * v).imag * ((y - p) * v).imag < 0

    if straddles(a, b, c, d) and straddles(c, d, a, b):
        return 0
    return min(project(a, b, c), project(a, b, d), project(c, d, a), project(c, d, b))


def _trace_mask(b, s, holes, z):
    """Split the top mask into flush colour regions without adding a copper stack."""
    from kit import circle, rect

    traces = s["traces"]
    _require(isinstance(traces, list) and 1 <= len(traces) <= 64, "invalid PCB traces")
    outline = rect(*s["size"][:2], r=s["radius"])
    hull = [complex(x, y) for x, y in outline]
    # The custom extrusion also needs the drill/window check normally in Builder.box.
    for i in range(len(s["holes"]), len(holes)):
        x, y, d = holes[i]
        _require(
            all(math.hypot(x - a, y - c) > (d + bore) / 2 for a, c, bore in holes[:i]),
            "overlapping drills",
        )
    loops = [outline] + [circle(d, 32, x, y) for x, y, d in holes]
    occupied = [(complex(x, y), complex(x, y), d / 2) for x, y, d in holes]
    for trace in traces:
        _require(
            isinstance(trace, dict) and trace.keys() == {"path", "width", "finish"},
            "invalid trace fields",
        )
        path, width, finish = trace["path"], trace["width"], trace["finish"]
        _require(_number(width) and 0.05 <= width <= 4, "invalid trace width")
        _require(finish in ("maskDetail", "copper", "gold"), "invalid trace finish")
        _require(
            isinstance(path, list)
            and 2 <= len(path) <= 16
            and all(isinstance(p, list) and len(p) == 2 and all(map(_number, p)) for p in path),
            "invalid trace path",
        )
        points = [complex(x, y) for x, y in path]
        # A mitred turn of up to 90 degrees fits within this radius.
        radius = width / math.sqrt(2)
        normals = []
        for p in points:
            for a, c in zip(hull, hull[1:] + hull[:1]):
                _require(((p - a) / (c - a)).imag * abs(c - a) > radius + 0.05, "trace crosses edge")
        for a, c in zip(points, points[1:]):
            u = c - a
            _require(abs(u) > width + 0.05, "short trace segment")
            # Only the immediately preceding segment shares the new joint.
            for p, q, r in occupied[:-1] if normals else occupied:
                _require(_gap(a, c, p, q) > radius + r + 0.05, "trace clearance")
            occupied.append((a, c, radius))
            normals.append(1j * u / abs(u))
        offsets = [normals[0] * (width / 2)]
        for n, m in zip(normals, normals[1:]):
            dot = (n * m.conjugate()).real
            _require(dot >= -1e-9, "trace turn exceeds 90 degrees")
            offsets.append((n + m) * (width / 2) / (1 + dot))
        offsets.append(normals[-1] * (width / 2))
        edges = [p - n for p, n in zip(points, offsets)] + [p + n for p, n in zip(points, offsets)][::-1]
        loop = [(p.real, p.imag) for p in edges]
        loops.append(loop)
        b.extrude(finish, (0, 0, z), [loop], 0.12, "z")
    b.extrude(s["finish"], (0, 0, z), loops, 0.12, "z")


def _plate(b, s, lod):
    board = s["kind"] == "pcb"
    w, d, h = s["size"]
    r, holes = s["radius"], s["holes"]
    _require(_number(r) and 0 <= r < min(w, d) / 2 and h >= 0.5, "invalid slab dimensions")
    _require(isinstance(holes, list) and len(holes) <= 48, "invalid holes")
    for i, hole in enumerate(holes):
        _require(_xyz(hole) and hole[2] > 0.5, "invalid hole")
        x, y, dia = hole
        # Signed distance to a rounded rectangle, negative on the inside.
        dx, dy = abs(x) - w / 2 + r, abs(y) - d / 2 + r
        edge = math.hypot(max(dx, 0), max(dy, 0)) + min(0, max(dx, dy)) - r
        _require(edge + dia / 2 < -0.05, "hole crosses edge")
        for a, c, diameter in holes[:i]:
            _require(math.hypot(a - x, c - y) > (diameter + dia) / 2 + 0.05, "holes overlap")
    if board:
        _require(s["finish"] in ("pcb", "blue"), "unsupported solder mask")
        b.box("laminate", (0, 0, 0), (w, d, h - 0.24), radius=r, holes=holes)
        for sign in (-1, 1):
            mask = list(holes)
            if sign == 1 and s.get("fiducials"):
                mask.extend(_fiducials(b, s))
            if sign == 1 and "traces" in s:
                _trace_mask(b, s, mask, h / 2 - 0.06)
                continue
            b.box(s["finish"], (0, 0, sign * (h / 2 - 0.06)), (w, d, 0.12), radius=r, holes=mask)
    else:
        b.box("copper", (0, 0, 0), (w, d, h), radius=r, holes=holes)
    for x, y, dia in holes:
        _lining(b, s, "gold" if board else "nickel", (x, y, 0), dia, h, bore=dia - 0.2)


def _package(b, s, lod):
    w, d, h = s["size"]
    style = s["style"]
    _require(
        style in ("bga", "qfn", "qfp") and min(w, d) >= 6 and max(w, d) <= 65 and h >= 0.85,
        "invalid package",
    )
    mark = s.get("mark")
    if "mark" in s:
        _require(_label(mark), "invalid package legend")
    base = -h / 2
    # Top marking stays inside the declared envelope at every LOD.
    top = h / 2 - (0.016 if lod and mark else 0)
    inset = {"bga": 0.52, "qfn": 0.31, "qfp": 1.3}[style]
    body_z = base + 0.35
    # The placement outline clears the physical footprint on all four sides.
    for a in (-1, 1):
        for c in (-1, 1):
            x, y = a * (w / 2 + 0.42), c * (d / 2 + 0.42)
            b.box("ink", (x - a * 1.11, y, base + 0.017), (2.46, 0.24, 0.034))
            b.box("ink", (x, y - c * 1.04, base + 0.017), (0.24, 1.84, 0.034))
    if style == "bga":
        b.box("dark", (0, 0, base + 0.085), (w - 1.2, d - 1.2, 0.17))
        b.box("substrate", (0, 0, base + 0.26), (w, d, 0.18), radius=0.28 if lod else 0)
        if lod:
            b.cyl("gold", (-w / 2 + 0.27, -d / 2 + 0.27, body_z + 0.02), 0.31, 0.04, sides=12)
    else:
        b.box("dark", (0, 0, base + 0.175), (w - 2 * inset - 0.45, d - 2 * inset - 0.45, 0.35))
        # Flat QFN terminations or raised lead heels on four sides of a QFP.
        for swap, span, cross in [(False, w, d), (True, d, w)]:
            n = max(2, int((span - 2 * inset - 0.6) / 1.04)) if lod else 1
            step = (span - 2 * inset - 0.6) / n
            for sign in (-1, 1):
                for u in _centres(n, step):

                    def lead(offset, length, z, thick):
                        p, q = sign * (cross / 2 - offset), step * (0.5 if lod else 1)
                        x, y, a, c = (p, u, length, q) if swap else (u, p, q, length)
                        b.box("solder", (x, y, base + z), (a, c, thick))

                    if style == "qfp" and lod >= 2:
                        lead(0.54, 1.08, 0.10, 0.20)
                        lead(0.88, 0.40, 0.345, 0.29)
                        lead(0.99, 0.62, 0.575, 0.17)
                    else:
                        lead((inset + 0.2) / 2, inset + 0.2, 0.175, 0.35)
    b.box(
        "resin",
        (0, 0, (body_z + top) / 2),
        (w - 2 * inset, d - 2 * inset, top - body_z),
        radius=0.42 if lod else 0,
        bevel=0.14 if lod else 0,
    )
    if lod and mark:
        size = min(1.5, (w - 2 * inset - 1.25) / (0.82 * len(mark)))
        b.text("mark", mark, (0, 0, top + 0.0085), size, face="top")
        b.cyl("mark", (-w / 2 + inset + 0.83, -d / 2 + inset + 0.83, top + 0.008), 0.65, 0.016, sides=16)


def _bank(b, s, lod):
    lands = s["kind"] == "land_bank"
    cap = s.get("style") == "mlcc"
    _require(s["axis"] in ("x", "y"), "invalid row axis")
    _require(lands or s["style"] in ("resistor", "mlcc"), "invalid passive type")
    _require(s["pitch"] >= (1.3 if lands else 1.6), "insufficient pad pitch")
    for pos in _centres(s["count"], s["pitch"]):
        x, y = (pos, 0) if s["axis"] == "x" else (0, pos)
        if lands:
            b.cyl("gold", (x, y, 0), 1.17, 0.06, sides=(8, 12, 16)[lod])
            continue

        # Terminations run perpendicular to the direction of the row.
        def put(m, u, w, d, z, h):
            point = (pos, u, z) if s["axis"] == "x" else (u, pos, z)
            dims = (w, d, h) if s["axis"] == "x" else (d, w, h)
            b.box(m, point, dims)

        mat = "mlcc" if cap else "resin"
        h = 0.84 if cap else 0.58
        if not lod:
            put(mat, 0, 1.42, 2.86, 0, h)
            continue
        put(mat, 0, 1.14, 1.48, 0.06, h - 0.12)
        for sign in (-1, 1):
            put("solder", 1.02 * sign, 1.42, 0.82, -h / 2 + 0.06, 0.12)
            put("nickel", 0.96 * sign, 1.2, 0.44, 0.06, h - 0.12)


def _mezzanine(b, s, lod):
    h, n, p = s["height"], s["count"], s["pitch"]
    _require(s["face"] in ("up", "down") and h >= 2.8 and 1 <= p <= 4, "invalid mezzanine")
    male = s["face"] == "up"
    k = 1 if male else -1
    width = (n - 1) * p + 6

    def box(m, x, y, z, w, d, t):
        b.box(m, (x, y, k * (z - h / 2)), (w, d, t))

    # Each mating face ends exactly at the contact plane. The receptacle
    # descends from the upper board, with all solder tails next to that board.
    box("dark", 0, 0, (h - 1) / 2 + 0.20, width, 5.1, h - 1)
    for sign in (-1, 1):
        box("resin", sign * (width / 2 - 0.7), 0, h - 0.4, 1.4, 5.1, 0.8)
        if not male:
            box("resin", 0, sign * 2.17, h - 0.4, width - 2.8, 0.76, 0.8)
        for x in _centres(n, p):
            box("solder", x, sign * 2.66, 0.1, p * 0.44, 1.44, 0.2)
            if lod == 2:
                box("solder", x, sign * 2.63, 0.46, p * 0.4, 0.16, 0.52)
    if male and lod:
        box("resin", 0, 0, h - 0.48, width - 3.2, 1.6, 0.64)
    for x in _centres(n, p):
        if male and lod:
            box("gold", x, 0, h - 0.08, p * 0.43, 2.9, 0.16)
            for sign in (-1, 1):
                box("gold", x, sign * 1.125, h - 0.48, p * 0.43, 0.65, 0.64)
        else:
            box("gold", x, 0, h - 0.4, p * 0.43 if male else p * 0.65, 2.9 if male else 3.4, 0.8)


def _mount(b, s, lod):
    stand = s["kind"] == "standoff"
    h = s["height"] if stand else 1.6
    _require(h >= 1.6, "mount too short")
    n = (12, 20, 32)[lod]
    z = -h / 2
    b.cyl("gold", (0, 0, z + 0.06), 6, 0.12, bore=2.5, sides=n)
    b.cyl("nickel", (0, 0, z + 0.32), 5.4, 0.4, bore=2.0, sides=n)
    if stand:
        b.cyl("nickel", (0, 0, 0.04), 5.1, h - 0.96, bore=2, sides=6)
        b.cyl("steel", (0, 0, h / 2 - 0.22), 4.7, 0.44, bore=2, sides=n)
    else:
        b.cyl("steel", (0, 0, z + 0.8), 4.4, 0.56, sides=n)
        b.cyl("nickel", (0, 0, z + 1.34), 4.08, 0.52, bore=2, sides=n)
        b.cyl("dark", (0, 0, z + 1.11), 1.98, 0.06, sides=n)


def _discrete(b, s, lod):
    coil = s["kind"] == "inductor"
    base = -1.9 if coil else -3.2
    for sign in (-1, 1):
        b.box("solder", (sign * 2.9, 0, base + 0.12), (1.2, 2.15, 0.24))
    if coil:
        b.box(
            "ceramic",
            (0, 0, 0.12),
            (6.44, 6.44, 3.56),
            radius=0.65 if lod else 0,
            bevel=0.27 if lod else 0,
        )
    else:
        n = (12, 20, 32)[lod]
        b.box("dark", (0, 0, -2.69), (6, 6, 0.54), radius=0.46 if lod else 0)
        b.cyl("solder", (0, 0, -1.96), 5.38, 0.92, sides=n)
        b.cyl("steel", (0, 0, -1.34), 5.08, 0.32, sides=n)
        b.cyl("solder", (0, 0, 0.98), 5.38, 4.32, sides=n)
        b.cyl("resin", (0, 0, 3.17), 4.64, 0.06, bore=3.94, sides=n)
        if lod:
            b.box("mark", (0, 0, 3.17), (3.32, 0.19, 0.06))
            for sign in (-1, 1):
                b.box("mark", (0, sign * 0.88, 3.17), (0.19, 1.57, 0.06))


def build(b, s, lod):
    """Emit validated local geometry. All three detail tiers retain mounting planes."""
    k = s.get("kind")
    _require(type(lod) is int and 0 <= lod <= 2, "invalid board detail")
    _require(isinstance(k, str) and k in KINDS and s.get("type") == "component", "unknown board part")
    fields = set(_FIELDS[k]) | {"kind", "type"}
    if k == "edgeAdapter" and "joint" in s:
        _require(s["joint"] == "flush", "invalid panel joint")
        fields.add("joint")
    if k in ("pcb", "spreader") and "matchedDrills" in s:
        _require(type(s["matchedDrills"]) is bool, "invalid drilled lining option")
        fields.add("matchedDrills")
    if k == "pcb" and "fiducials" in s:
        _require(type(s["fiducials"]) is bool, "invalid fiducial option")
        fields.add("fiducials")
    if k == "pcb" and "traces" in s:
        fields.add("traces")
    if k in ("pcb", "silkscreen", "package") and "printStyle" in s:
        _require(s["printStyle"] == "outline", "invalid print style")
        fields.add("printStyle")
    _require(fields - {"mark"} <= s.keys() <= fields, f"{k}: unknown or missing fields")
    if "height" in s:
        _require(_number(s["height"]) and s["height"] > 0, "invalid height")
    if "size" in s:
        _require(_xyz(s["size"]) and min(s["size"]) > 0, "invalid dimensions")
    if "count" in s:
        _require(
            type(s["count"]) is int and 1 <= s["count"] <= 96 and _number(s["pitch"]), "invalid row"
        )
    if k in ("edgeAdapter", "edgeReceiver", "heatCap", "xtal", "shield"):
        _detail(b, s, lod)
    elif k in ("pcb", "spreader"):
        _plate(b, s, lod)
    elif k == "package":
        _package(b, s, lod)
    elif k in ("passive_bank", "land_bank"):
        _bank(b, s, lod)
    elif k == "mezzanine":
        _mezzanine(b, s, lod)
    elif k in ("standoff", "board_screw"):
        _mount(b, s, lod)
    elif k == "silkscreen":
        h = s["height"]
        _require(_label(s["text"]) and 0.5 <= h <= 8, "invalid silkscreen")
        b.text("ink", s["text"], (0, 0, 0), h, face="top")
        b.box("ink", (0, -0.77 * h, 0), (0.84 * h * len(s["text"]), 0.24, 0.04))
    else:
        _discrete(b, s, lod)


def check_contact(lower, upper):
    """Extra mating constraints for a declared contact, independent of bounding boxes."""
    lo, hi = lower["shape"], upper["shape"]
    if lo.get("kind") == hi.get("kind") == "mezzanine":
        _require(
            lo["face"] == "up"
            and hi["face"] == "down"
            and lo["count"] == hi["count"]
            and lo["pitch"] == hi["pitch"]
            and math.dist(lower["at"][:2], upper["at"][:2]) <= 0.01,
            f"{lower['id']}, {upper['id']}: mismatched mezzanine contacts",
        )
    for pcb, other, face in ((lower, upper, "up"), (upper, lower, "down")):
        if pcb["shape"].get("kind") != "pcb":
            continue
        s = other["shape"]
        if s.get("kind") == "mezzanine":
            _require(s["face"] == face, f"{other['id']}: wrong mezzanine face")
        pillar = s["type"] == "cylinder" and s.get("axis", "z") == "z" and s.get("bore", 0) > 0
        if pillar or s.get("kind") in ("board_screw", "standoff"):
            x, y = (a - b for a, b in zip(other["at"][:2], pcb["at"][:2]))
            outer = s["diameter"] if pillar else (4.7 if face == "down" else 6)
            _require(
                any(
                    math.hypot(x - a, y - b) <= 0.01 and dia - 0.2 < outer
                    for a, b, dia in pcb["shape"]["holes"]
                ),
                f"{other['id']}: no matching mounting hole in {pcb['id']}",
            )


def _edge(b, s, lod):
    """Mating envelopes, never a claim about pin count or electrical routing."""
    w = s["width"]
    _require(_number(w) and 3.2 <= w <= 60 and type(s["rear"]) is bool, "bad edge width or orientation")
    b.reverse = s["rear"]
    if s["kind"] == "edgeAdapter":
        d, rise = s["depth"], s["rise"]
        _require(
            _number(d) and 2.1 <= d <= 32 and _number(rise) and abs(rise) < d, "bad adapter dimensions"
        )
        # The two shoes face the panel and PCB. A sloped bar joins their centre planes.
        b.box("resin", (0, -d / 2 + 0.55, rise), (w, 1.1, 2.1), 0.13, 0.06)
        b.box("black", (0, d / 2 - 0.48, 0), (w, 0.96, 1.84), 0.1, 0.04)
        if s.get("joint") == "flush":
            # The ends of the web are normal to Y, independent of slope.
            y0, y1 = -d / 2 + 1.1, d / 2 - 0.96
            profile = [(y0, rise - 0.34), (y1, -0.34), (y1, 0.34), (y0, rise + 0.34)]
            b.extrude("dark", (0, 0, 0), [[(-z, y) for y, z in profile]], w - 0.9, "x")
        else:
            run = d - 1.54
            _require(run > 0, "adapter too short")
            b.box(
                "dark",
                (0, -0.02, rise / 2),
                (w - 0.9, math.hypot(run, rise), 0.68),
                0.11,
                0.04,
                tilt=-math.atan2(rise, run),
            )
        b.box("satin", (0, d / 2 - 0.48, 0.97), (w - 0.4, 0.7, 0.1))
        for k in (-1, 1):
            b.box(
                "resin", (k * (w / 2 - 0.34), -d / 2 + 0.56, rise + 1.18), (0.42, 0.72, 0.26), 0.08, 0.03
            )
    else:
        b.box("resin", (0, 0, 0), (w, 2, 1.9), 0.14, 0.06)
        b.box("dark", (0, 0, -1.03), (w - 0.7, 1.42, 0.16))
        b.box("solder", (0, 0, -1.155), (w - 0.4, 1.67, 0.09))
        b.box("nickel", (0, 0.22, 1.00), (w - 0.44, 1.16, 0.10), 0.09, 0.02)
        for k in (-1, 1):
            b.box("gold", (k * (w / 2 - 0.78), 0.17, 1.08), (0.53, 0.91, 0.06))


def _detail(b, s, lod):
    from kit import rect

    kind = s["kind"]
    if kind in ("edgeAdapter", "edgeReceiver"):
        _edge(b, s, lod)
    elif kind == "heatCap":
        w, d, h = s["size"]
        _require(min(w, d) >= 8 and h >= 0.45, "invalid heat cap")
        b.box("nickel", (0, 0, -0.14), (w, d, h - 0.28), 0.63, 0.06)
        b.box("satin", (0, 0, (h - 0.28) / 2), (w - 1.6, d - 1.6, 0.28), 0.45, 0.09)
    elif kind == "shield":
        # Formed enclosure with an open underside and pierced top. No solid volume filling the cavity.
        b.extrude("nickel", (0, 0, 1.14), [rect(16, 7.2, r=0.72), rect(15.54, 6.74, r=0.49)], 2.28, "z")
        vents = [(x, y, 0.92) for x in (-5, -2.5, 0, 2.5, 5) for y in (-1.28, 1.28)] if lod else []
        b.box("satin", (0, 0, 2.4), (16, 7.2, 0.24), 0.72, holes=vents)
        for x in (-6.8, 6.8):
            b.box("nickel", (x, 0, 2.57), (0.44, 4.8, 0.10), 0.2, 0.035)
    elif kind == "xtal":
        b.box("dark", (0, 0, 0.24), (4.8, 3.25, 0.48), 0.23, 0.08)
        b.box("nickel", (0, 0, 0.57), (5, 3.42, 0.18), 0.49, 0.05)
        b.box("satin", (0, 0, 0.93), (4.48, 2.98, 0.54), 0.54, 0.17)
        b.cyl("mark", (-1.58, -0.71, 1.21), 0.29, 0.02, sides=16)


def _fiducials(b, s):
    # Registration lands are flush with the upper mask and do not change board height.
    w, d, h = s["size"]
    _require(min(w, d) >= 50 and s["radius"] <= 6, "fiducials need corner space")
    holes = []
    for sign in (-1, 1):
        x, y = sign * (w / 2 - 3.3), sign * (d / 2 - 3.3)
        holes.append([x, y, 2.35])
        _lining(b, s, "dark", (x, y, h / 2 - 0.06), 2.35, 0.12, bore=1.2)
        _lining(b, s, "gold", (x, y, h / 2 - 0.06), 1.2, 0.12)
    return holes

"""Material-aware mechanical primitives in local mm. Mesh and STEP share the recipe."""

from collections import defaultdict
from functools import lru_cache
import math
import geometry as geo


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def circle(d, n=48, x=0, y=0):
    return [
        (x + d * 0.5 * math.cos(i * math.tau / n), y + d * 0.5 * math.sin(i * math.tau / n))
        for i in range(n)
    ]


def rect(w, h, x=0, y=0, r=0):
    return [(x + a, y + b) for a, b, _ in geo.profile((w, h), r, 0)]


def prism(loops, height):
    """Triangulate cap strips between contour X events. Inner loops are true through cuts."""
    pts, faces = [], []
    half = height / 2
    edges = []
    for i, loop in enumerate(loops):
        area = sum(a * d - b * c for (a, b), (c, d) in zip(loop, loop[1:] + loop[:1]))
        need(abs(area) > 1e-8, "degenerate contour")
        if (area < 0) != bool(i):
            loop = list(reversed(loop))
        n = len(pts)
        pts.extend((x, y, z) for x, y in loop for z in (-half, half))
        for j, ((x, y), (u, v)) in enumerate(zip(loop, loop[1:] + loop[:1])):
            a, b = n + 2 * j, n + 2 * ((j + 1) % len(loop))
            faces.extend([(a, b, b + 1), (a, b + 1, a + 1)])
            if abs(x - u) > 1e-9:
                edges.append((x, y, u, v))
    xs = sorted(set(round(x, 10) for x, _, _ in pts))
    for x, u in zip(xs, xs[1:]):
        cuts = []
        for a, b, c, d in edges:
            if min(a, c) < (x + u) / 2 < max(a, c):
                slope = (d - b) / (c - a)
                cuts.append((b + slope * (x - a), b + slope * (u - a)))
        cuts.sort(key=sum)
        need(len(cuts) % 2 == 0, "open contour")
        for (y, v), (top, end) in zip(cuts[::2], cuts[1::2]):
            k = len(pts)
            pts.extend((i, j, z) for z in (-half, half) for i, j in ((x, y), (u, v), (u, end), (x, top)))
            faces.extend(
                [(k, k + 2, k + 1), (k, k + 3, k + 2), (k + 4, k + 5, k + 6), (k + 4, k + 6, k + 7)]
            )
    return pts, faces


def rim_mesh(low, high, holes, height):
    """Ruled outer bevel around straight holes, with each cap triangulated at its own width."""
    pts, faces = [], []
    for i, loop in enumerate((low, *holes)):
        other = loop if i else high
        if i:
            loop, other = loop[::-1], other[::-1]
        n, base = len(loop), len(pts)
        for sign, profile in ((-1, loop), (1, other)):
            pts.extend((x, y, sign * height / 2) for x, y in profile)
        for j in range(n):
            a, b = base + j, base + (j + 1) % n
            faces.extend([(a, b, b + n), (a, b + n, a + n)])
    for sign, outline in ((-1, low), (1, high)):
        vertices, triangles = prism((outline, *holes), height)
        mapped = {}
        for tri in triangles:
            if all(vertices[i][2] * sign > 0 for i in tri):
                for i in tri:
                    if i not in mapped:
                        mapped[i] = len(pts)
                        pts.append(vertices[i])
                faces.append(tuple(mapped[i] for i in tri))
    return pts, faces


def transform(v, axis, tilt):
    x, y, z = geo.axis(v, axis)
    if tilt:
        c, s = math.cos(tilt), math.sin(tilt)
        return x, y * c - z * s, y * s + z * c
    return x, y, z


@lru_cache(maxsize=512)
def solid(kind, params):
    import cadquery as cq

    if kind == "wire":
        import wire_sweep

        return wire_sweep.solid(*params[:2])
    if kind == "box":
        size, r, b = params
        return geo.cad_shape(dict(type="box", size=size, radius=r, bevel=b), None)
    if kind == "rim":
        low, high, holes, h = params
        obj = (
            cq.Workplane("XY", origin=(0, 0, -h / 2))
            .polyline(low)
            .close()
            .workplane(offset=h)
            .polyline(high)
            .close()
            .loft(ruled=True)
        )
        if holes:
            tools = cq.Workplane("XY", origin=(0, 0, -h))
            for loop in holes:
                tools = tools.polyline(loop).close()
            obj = obj.cut(tools.extrude(2 * h))
        return obj.val()
    if kind == "revolve":
        return cq.Workplane("XZ").polyline([(d / 2, z) for d, z in params]).close().revolve().val()
    loops, h = params
    plane = cq.Workplane("XY", origin=(0, 0, -h / 2))
    for loop in loops:
        plane = plane.polyline(list(loop)).close()
    return plane.extrude(h).val()


def _streams(material, kind, params):
    """A single structural primitive may carry several visible materials."""
    if kind == "wire":
        import wire_sweep

        yield from wire_sweep.meshes(material, *params)
        return
    if kind == "box":
        s, r, b = params
        pts, tris = geo.shape_mesh(dict(type="box", size=s, radius=r, bevel=b), None)
    elif kind == "rim":
        pts, tris = rim_mesh(*params)
    elif kind in ("decal", "decal90"):
        from markings import decal

        pts, tris = decal(params)
        if kind == "decal90":
            pts = [(-y, x, z) for x, y, z in pts]
    elif kind == "turn":
        prof, n = params
        rings = [[(x, y, z) for x, y in circle(d, n)] for d, z in prof if d]
        pts, tris = geo.loft(rings, all(d for d, z in prof))
    else:
        pts, tris = prism(*params)
    yield material, pts, tris


class Builder:
    def __init__(self):
        self.ops = []
        self.port = None
        self.port_ids = []
        self.roll = 0
        self.ink = False
        self.flat_ink = False
        self.reverse_ink = False
        self.reverse = False

    def add(self, m, c, kind, params, axis="z", tilt=0):
        need(
            len(c) == 3 and all(map(math.isfinite, c)) and axis in ("x", "y", "z"), "invalid part frame"
        )
        self.ops.append((m, c, kind, params, axis, tilt, self.ink))
        self.port_ids.append(self.port)

    def box(self, m, c, size, radius=0, bevel=0, holes=(), tilt=0):
        w, h, d = size
        need(
            min(size) > 0
            and 0 <= 2 * radius < min(w, h)
            and 0 <= 2 * bevel < min(size)
            and (not radius or bevel < radius),
            "box relief",
        )
        if holes:
            need(not bevel, "use a separate edge relief for drilled plates")
            loops = [rect(w, h, r=radius)]
            for i, (x, y, diam) in enumerate(holes):
                need(
                    diam > 0 and abs(x) + diam / 2 < w / 2 and abs(y) + diam / 2 < h / 2,
                    "hole outside plate",
                )
                need(
                    math.hypot(max(0, abs(x) - w / 2 + radius), max(0, abs(y) - h / 2 + radius))
                    + diam / 2
                    < radius
                    or abs(x) <= w / 2 - radius
                    or abs(y) <= h / 2 - radius,
                    "hole clips corner",
                )
                need(
                    all(math.hypot(x - a, y - b) > (diam + dd) / 2 for a, b, dd in holes[:i]),
                    "overlapping drills",
                )
                loops.append(circle(diam, 32, x, y))
            self.extrude(m, c, loops, d, "z")
        else:
            self.add(m, c, "box", (tuple(size), radius, bevel), tilt=tilt)

    def cyl(self, m, c, diameter, height, axis="z", bore=0, sides=32):
        need(0 <= bore < diameter and height > 0 and 3 <= sides <= 128, "invalid turned part")
        z = height * 0.5
        if sides < 16:
            loops = [circle(diameter, sides)]
            if bore:
                loops.append(circle(bore, sides))
            self.extrude(m, c, loops, height, axis)
        else:
            self.turn(m, c, [(diameter, -z), (diameter, z), (bore, z), (bore, -z)], axis, sides)

    def turn(self, m, c, profile, axis="y", sides=48):
        self.add(m, c, "turn", (tuple(profile), sides), axis)

    def rim(self, m, c, low, high, holes, height):
        need(height > 0 and len(low) == len(high) >= 3, "invalid bevel")
        self.add(m, c, "rim", (tuple(low), tuple(high), tuple(map(tuple, holes)), height))

    def extrude(self, m, c, loops, height, axis="y"):
        need(height > 0, "invalid extrusion")
        self.add(m, c, "prism", (tuple(tuple(row) for row in loops), height), axis)

    def text(self, m, value, c, height, face="top"):
        from markings import print_text, outline

        if self.flat_ink:
            need(face in ("front", "top") and height > 0, "invalid legend")
            self.ink = True
            self.add(m, c, "decal", outline(value, height), "y" if face == "front" else "z")
            self.ink = False
            return
        self.ink = True
        print_text(self, m, value, c, height, face)
        self.ink = False

    def meshes(self, include_ink=True):
        buckets = defaultdict(lambda: ([], []))
        for m, c, kind, params, axis, tilt, ink in self.ops:
            if ink and not include_ink:
                continue
            for material, pts, tris in _streams(m, kind, params):
                dest, inds = buckets[material]
                start = len(dest)
                flip = self.reverse != (ink and self.reverse_ink)
                for v in pts:
                    x, y, z = transform(v, axis, tilt)
                    x, y, z = x + c[0], y + c[1], z + c[2]
                    for _ in range(self.roll // 90):
                        x, z = z, -x
                    dest.append((-x, -y, z) if flip else (x, y, z))
                inds.extend((i + start, j + start, k + start) for i, j, k in tris)
        for m, (pts, tris) in buckets.items():
            yield m, pts, tris

    def entities(self):
        for op in self.ops:
            m, c, kind, params, axis, tilt, ink = op
            if ink:
                continue
            obj = solid("revolve", params[0]) if kind == "turn" else solid(kind, params)
            if axis == "y":
                obj = obj.rotate((0, 0, 0), (1, 0, 0), 90)
            if axis == "x":
                obj = obj.rotate((0, 0, 0), (0, 1, 0), 90)
            if tilt:
                obj = obj.rotate((0, 0, 0), (1, 0, 0), math.degrees(tilt))
            yield op, obj.translate(tuple(c))

    def cad(self):
        import cadquery as cq

        objects = [obj for _, obj in self.entities()]
        need(objects, "no structural solids")
        obj = cq.Compound.makeCompound(objects)
        if self.roll:
            obj = obj.rotate((0, 0, 0), (0, 1, 0), self.roll)
        if self.reverse:
            obj = obj.rotate((0, 0, 0), (0, 0, 1), 180)
        need(obj.isValid() and obj.Solids(), "invalid component solid")
        # Non-symmetric features can face the wrong direction with identical dimensions.
        # Compare signed coordinates before assembly, omitting only printed strokes.
        bb = obj.BoundingBox()
        expected = geo.extents(v for _, pts, _ in self.meshes(include_ink=False) for v in pts)
        corners = ((bb.xmin, bb.ymin, bb.zmin), (bb.xmax, bb.ymax, bb.zmax))
        error = max(abs(a - b) for p, q in zip(corners, expected) for a, b in zip(p, q))
        need(error < 0.02, f"solid/mesh datum mismatch {error:.5f} mm")
        return obj


def component(shape, lod):
    import board_parts
    import industrial

    b = Builder()
    b.flat_ink = shape.get("detail") == "industrial" or shape.get("printStyle") == "outline"
    if shape["kind"] == "catalog":
        import catalog

        catalog.build(b, shape, lod)
    elif shape["kind"] in ("keyholePlate", "crossSeat", "crossScrew"):
        import ipc_mounting

        ipc_mounting.build(b, shape, lod)
    elif shape["kind"] == "extrudedEnclosure":
        import extrusion

        extrusion.build(b, shape, lod)
    elif shape["kind"] in ("caseLug", "coolantPort"):
        import case_fittings

        case_fittings.build(b, shape, lod)
    elif shape["kind"] in ("axialFan", "airDuct"):
        import air_cooling

        air_cooling.build(b, shape, lod)
    elif shape["kind"] == "profilePlate":
        import profile_plate

        profile_plate.build(b, shape, lod)
    elif shape["kind"] in ("vehicleLug", "coolantStub", "vehicleCover"):
        import vehicle_case

        vehicle_case.build(b, shape, lod)
    elif shape["kind"] == "ampCover":
        import amp_case

        amp_case.build(b, shape, lod)
    elif shape["kind"] == "ampPlug":
        from components import amp_headers

        amp_headers.build_plug(b, shape, lod)
    elif shape["kind"] == "wireRun":
        import wire_sweep

        wire_sweep.build(b, shape, lod)
    elif shape["kind"] in ("ampClip", "loomWrap"):
        import amp_harness

        amp_harness.build(b, shape, lod)
    elif shape["kind"] == "vehiclePlug":
        import vehicle_harness

        vehicle_harness.build(b, shape, lod)
    elif shape["kind"] in ("mountWing", "coolingRib"):
        import machining

        machining.build(b, shape, lod)
    elif shape["kind"] == "identityPlate":
        import installation

        installation.badge(b, shape, lod)
    elif shape["kind"] in board_parts.KINDS:
        board_parts.build(b, shape, lod)
    else:
        industrial.build(b, shape, lod)
    need(b.ops, "empty component")
    return b

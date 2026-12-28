"""Box electronics geometry. CAD space is right handed, Z up, in mm."""

import json
import math
import struct


def axis(v, name):
    x, y, z = v
    return {"z": (x, y, z), "y": (x, -z, y), "x": (z, y, -x)}[name]


def profile(size, r, z, inset=0):
    w, h = size[0] / 2, size[1] / 2
    for i, (a, b) in enumerate(((1, -1), (1, 1), (-1, 1), (-1, -1))):
        for j in range(9 if r else 1):
            t = (i - 1 + j / 8) * math.pi / 2
            if r:
                yield (
                    a * (w - r) + (r - inset) * math.cos(t),
                    b * (h - r) + (r - inset) * math.sin(t),
                    z,
                )
            else:
                yield (a * (w - inset), b * (h - inset), z)


def loft(rings, closed):
    n = len(rings[0])
    vertices = sum(rings, [])
    triangles = []
    for i in range(len(rings) if closed else len(rings) - 1):
        u = n * i
        v = (u + n) % len(vertices)
        for a in range(n):
            b = (a + 1) % n
            triangles.extend([(u + a, u + b, v + b), (u + a, v + b, v + a)])
    if not closed:
        u = len(vertices) - n
        for i in range(1, n - 1):
            triangles.extend([(0, i + 1, i), (u, u + i, u + i + 1)])
    return vertices, triangles


def shape_mesh(s, root):
    if s["type"] == "step":
        obj = cad_shape(s, root)
        vertices, triangles = obj.tessellate(0.05, 0.18)
        return [v.toTuple() for v in vertices], triangles
    if s["type"] == "box":
        r, b, h = s.get("radius", 0), s.get("bevel", 0), s["size"][2] / 2
        heights = [(-h, b), (-h + b, 0), (h - b, 0), (h, b)] if b else [(-h, 0), (h, 0)]
        return loft([list(profile(s["size"], r, z, inset)) for z, inset in heights], False)
    if s["type"] == "frame":
        depth = s["size"][1] / 2
        outer = s["size"][::2]
        points = [(outer, -depth), (outer, depth), (s["opening"], depth), (s["opening"], -depth)]
        return loft([[axis(v, "y") for v in profile(dims, 0, z)] for dims, z in points], True)
    h, d, bore = s["height"] / 2, s["diameter"], s.get("bore", 0)
    radii = [(d, -h), (d, h)] + ([(bore, h), (bore, -h)] if bore else [])
    angles = [i * math.tau / 48 for i in range(48)]
    return loft(
        [
            [
                axis((diam * math.cos(a) / 2, diam * math.sin(a) / 2, z), s.get("axis", "z"))
                for a in angles
            ]
            for diam, z in radii
        ],
        bool(bore),
    )


def cad_shape(s, root):
    import cadquery as cq

    if s["type"] == "step":
        objects = cq.importers.importStep(str(root / s["file"])).vals()
        obj = objects[0] if len(objects) == 1 else cq.Compound.makeCompound(objects)
        if not obj or not obj.isValid() or not obj.Solids():
            raise ValueError("STEP must contain a valid solid")
        # OCCT already converts STEP length units to millimetres. Retain its origin.
        for a, angle in zip(((1, 0, 0), (0, 1, 0), (0, 0, 1)), s.get("rotate", [0] * 3)):
            if angle:
                obj = obj.rotate((0, 0, 0), a, angle)
        return obj
    if s["type"] == "box":
        p = cq.Workplane().box(*s["size"])
        if s.get("radius"):
            p = p.edges("|Z").fillet(s["radius"])
        if s.get("bevel"):
            p = p.faces(">Z or <Z").edges().chamfer(s["bevel"])
        return p.val()
    if s["type"] == "frame":
        w, h = s["opening"]
        return cq.Workplane().box(*s["size"]).cut(cq.Workplane().box(w, s["size"][1] * 2, h)).val()
    p = cq.Workplane(origin=(0, 0, -s["height"] / 2)).circle(s["diameter"] / 2)
    if s.get("bore"):
        p = p.circle(s["bore"] / 2)
    obj = p.extrude(s["height"]).val()
    return {
        "z": lambda: obj,
        "y": lambda: obj.rotate((0, 0, 0), (1, 0, 0), -90),
        "x": lambda: obj.rotate((0, 0, 0), (0, 1, 0), 90),
    }[s.get("axis", "z")]()


def step(parts, materials, root, path):
    import cadquery as cq
    import kit

    assembly = cq.Assembly(name="product")
    shapes, groups = {}, {}
    for p in parts:
        key = (json.dumps(p["shape"], sort_keys=True), p.get("lod"))
        if key not in shapes:
            if p["shape"]["type"] == "component":
                try:
                    shapes[key] = kit.component(p["shape"], p["lod"]).cad()
                except ValueError as error:
                    raise ValueError(f"{p['id']}: {error}") from error
            else:
                shapes[key] = cad_shape(p["shape"], root)
        if p["group"] not in groups:
            groups[p["group"]] = cq.Assembly(name=p["group"])
        color = bytes.fromhex(materials[p["material"]]["color"][1:])
        groups[p["group"]].add(
            shapes[key],
            name=p["id"],
            loc=cq.Location(cq.Vector(*p["at"])),
            color=cq.Color(*(v / 255 for v in color)),
        )
    for group in groups.values():
        assembly.add(group)
    assembly.export(str(path), exportType="STEP")


def extents(points):
    axes = list(zip(*points))
    return [[f(a) for a in axes] for f in (min, max)]


def gltf(v):
    x, y, z = v
    return (x / 1000, z / 1000, -y / 1000)


def linear(x):
    x = x / 255
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def shade(vertices, triangles):
    """Split hard edges, share the smooth normals of adjacent curved facets."""
    positions, normals, indices = [], [], []
    splits = [[] for v in vertices]
    for tri in triangles:
        x, y, z = (vertices[i] for i in tri)
        a, b, c = [p - q for p, q in zip(y, x)]
        d, e, f = [p - q for p, q in zip(z, x)]
        n = (b * f - c * e, c * d - a * f, a * e - b * d)
        length = math.hypot(*n)
        if length < 1e-16:
            continue
        normal = [v / length for v in n]
        for i in tri:
            for ref, j in splits[i]:
                if sum(u * v for u, v in zip(ref, normal)) > 0.94:
                    normals[j] = [u + v for u, v in zip(normals[j], normal)]
                    break
            else:
                j = len(positions)
                splits[i].append((normal, j))
                positions.append(vertices[i])
                normals.append(normal)
            indices.append(j)
    if not indices:
        raise ValueError("empty geometry")
    return positions, [[v / math.hypot(*n) for v in n] for n in normals], indices


def glb(parts, materials, groups, root, path, *, step_info=None, step_meshes=None):
    import kit

    binary = bytearray()
    doc = dict(
        asset={"version": "2.0", "generator": "Hardware 3D"},
        scene=0,
        scenes=[dict(nodes=list(range(len(groups))))],
        nodes=[],
        meshes=[],
        materials=[],
        bufferViews=[],
        accessors=[],
    )

    def accessor(rows, index=False):
        vals = list(rows) if index else [v for pt in rows for v in pt]
        raw = struct.pack("<%d%s" % (len(vals), "I" if index else "f"), *vals)
        record = dict(
            bufferView=len(doc["bufferViews"]),
            componentType=5125 if index else 5126,
            count=len(rows),
            type="SCALAR" if index else "VEC3",
        )
        if not index:
            record["min"], record["max"] = extents(struct.iter_unpack("<fff", raw))
        doc["bufferViews"].append(
            dict(buffer=0, byteOffset=len(binary), byteLength=len(raw), target=34963 if index else 34962)
        )
        doc["accessors"].append(record)
        binary.extend(raw)
        return len(doc["accessors"]) - 1

    mount_streams, step_stats = {}, {}
    parents, bounds, meshes, shapes = {}, {}, {}, {}
    for group in groups:
        i = group["id"]
        parents[i] = dict(name=i, children=[], extras={"instance_id": i})
        doc["nodes"].append(parents[i])
    materials = dict(materials)

    def add_material(name, m):
        color = [linear(v) for v in bytes.fromhex(m["color"][1:])] + [1.0]
        doc["materials"].append(
            dict(
                name=name,
                pbrMetallicRoughness=dict(
                    baseColorFactor=color, metallicFactor=m["metallic"], roughnessFactor=m["roughness"]
                ),
            )
        )

    for name, m in materials.items():
        add_material(name, m)

    for part in parts:
        key = (json.dumps(part["shape"], sort_keys=True), part.get("lod"))
        if key not in shapes:
            if part["shape"]["type"] == "component":
                streams = kit.component(part["shape"], part["lod"]).meshes()
            elif part["shape"]["type"] == "step" and part["shape"].get("stepColors"):
                import connector_step

                shape = part["shape"]
                streams, stats = connector_step.load(
                    root / shape["file"], shape.get("rotate", (0, 0, 0))
                )
                if step_info is not None:
                    step_stats[key] = stats
                for name, *_ in streams:
                    if name and name not in materials:
                        materials[name] = connector_step.surface(name)
                        add_material(name, materials[name])
            else:
                streams = [(None, *shape_mesh(part["shape"], root))]
            if step_meshes is not None and part["shape"]["type"] == "step":
                mount_streams[key] = streams
            prims, edges = [], []
            for name, vertices, triangles in streams:
                if name is not None and name not in materials:
                    raise ValueError(f"{part['id']}: missing material {name}")
                pts, normals, indices = shade([gltf(v) for v in vertices], triangles)
                edges.extend(extents(vertices))
                prims.append(
                    (
                        name,
                        dict(
                            attributes=dict(POSITION=accessor(pts), NORMAL=accessor(normals)),
                            indices=accessor(indices, True),
                        ),
                    )
                )
            shapes[key] = extents(edges), prims
        if key in step_stats:
            step_info[part["id"]] = step_stats[key]
        if key in mount_streams and "mountSpec" in part:
            step_meshes[part["id"]] = mount_streams[key]
        shape_bounds, prims = shapes[key]
        mesh_key = (key, part["material"])
        if mesh_key not in meshes:
            meshes[mesh_key] = len(doc["meshes"])
            doc["meshes"].append(
                dict(
                    primitives=[
                        dict(prim, material=list(materials).index(m or part["material"]))
                        for m, prim in prims
                    ]
                )
            )
        i, g = part["id"], part["group"]
        bounds[i] = [[a + b for a, b in zip(v, part["at"])] for v in shape_bounds]
        parents[g]["children"].append(len(doc["nodes"]))
        doc["nodes"].append(
            dict(name=i, mesh=meshes[mesh_key], translation=gltf(part["at"]), extras={"instance_id": i})
        )
    for group in groups:
        group["bounds"] = extents(
            pt for p in parts if p["group"] == group["id"] for pt in bounds[p["id"]]
        )
    # A v1 project using only the original palette keeps its exact GLB bytes.
    # These newly appended slots have no effect when no primitive references them.
    additions = {"blackSteel", "turned", "satin", "optic", "maskDetail", "waterBlue"}
    if {m["name"] for m in doc["materials"][-len(additions) :]} == additions:
        first = len(doc["materials"]) - len(additions)
        if all(prim["material"] < first for m in doc["meshes"] for prim in m["primitives"]):
            del doc["materials"][first:]
    doc["buffers"] = [dict(byteLength=len(binary))]
    metadata = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
    metadata += b" " * (-len(metadata) % 4)
    path.write_bytes(
        struct.pack("<4sIIII", b"glTF", 2, 28 + len(metadata) + len(binary), len(metadata), 0x4E4F534A)
        + metadata
        + struct.pack("<I4s", len(binary), b"BIN\0")
        + binary
    )
    return bounds

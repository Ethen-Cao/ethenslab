"""Optional Cycles joints and flexible spans. Pivots and bind points are assembly mm."""

from math import dist, hypot, radians

from contracts import number, vec
from project import require


def ease(progress, interval=(0, 1)):
    start, end = interval
    t = min(1, max(0, (progress - start) / (end - start)))
    return t**3 * (10 - 15 * t + 6 * t**2)


def bind(config, model, frames):
    """Expand hinges onto the shared forward/reverse assembly clock."""
    require(
        type(config.get("version")) is int
        and config["version"] == 1
        and config.keys() <= {"version", "hinges", "flex"},
        "invalid articulation schema",
    )
    hinges, spans = config.get("hinges", []), config.get("flex", [])
    require(
        isinstance(hinges, list) and isinstance(spans, list) and (hinges or spans),
        "expected hinges or flexible spans",
    )
    groups = {g["id"] for g in model["groups"]}
    parts = {p["id"] for p in model["parts"]}
    require(
        frames
        and all(number(f.get("progress")) and 0 <= f["progress"] <= 1 for f in frames)
        and frames[0]["progress"] == frames[-1]["progress"] == 0
        and frames[0]["shifts"] == frames[-1]["shifts"],
        "articulation requires a closed assembly clock",
    )
    for joint in hinges:
        require(
            isinstance(joint, dict)
            and joint.keys() <= {"group", "pivot", "axis", "degrees", "interval"}
            and isinstance(joint.get("group"), str)
            and joint["group"] in groups
            and vec(joint.get("pivot"))
            and vec(joint.get("axis"))
            and hypot(*joint["axis"]) > 1e-8
            and number(joint.get("degrees"))
            and 0 < abs(joint["degrees"]) <= 180,
            "invalid hinge",
        )
        interval = joint.get("interval", [0, 1])
        require(vec(interval, 2) and 0 <= interval[0] < interval[1] <= 1, "invalid hinge interval")
        for f in frames:
            rotations = f.setdefault("rotations", {})
            require(joint["group"] not in rotations, "multiple rotations on a group")
            rotations[joint["group"]] = dict(
                axis=joint["axis"],
                pivot=joint["pivot"],
                angle=radians(joint["degrees"]) * ease(f["progress"], interval),
            )
    for span in spans:
        require(
            isinstance(span, dict)
            and span.keys() <= {"part", "from", "to", "start", "end", "bow", "maxStrain"}
            and isinstance(span.get("part"), str)
            and span["part"] in parts
            and all(isinstance(span.get(k), str) and span[k] in groups for k in ("from", "to"))
            and span["from"] != span["to"]
            and vec(span.get("start"))
            and vec(span.get("end"))
            and dist(span["start"], span["end"]) > 0.01
            and vec(span.get("bow", [0, 0, 0]))
            and number(span.get("maxStrain", 0.05))
            and 0 < span.get("maxStrain", 0.05) <= 0.25,
            "invalid or duplicate flexible span",
        )
        parts.remove(span["part"])
    return spans


class Span:
    """Blend rigid end poses from undeformed vertices. Never accumulate frame deltas."""

    def __init__(self, spec, parts, groups):
        from mathutils import Vector

        self.obj = obj = parts[spec["part"]]
        require(
            obj.type == "MESH" and not obj.data.shape_keys and not obj.modifiers,
            "flex requires an unmodified mesh",
        )
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        mesh = obj.data
        if mesh.has_custom_normals:
            mesh.normals_split_custom_set([(0, 0, 0)] * len(mesh.loops))
        self.a, self.b = (groups[spec[k]] for k in ("from", "to"))
        self.bow = Vector(spec.get("bow", [0, 0, 0])) * 0.001
        self.limit = spec.get("maxStrain", 0.05)
        self.worst = 0.0
        start, end = (Vector(spec[k]) * 0.001 for k in ("start", "end"))
        axis = end - start
        self.rest = [obj.matrix_world @ vertex.co for vertex in mesh.vertices]
        require(
            len(self.rest) >= 5 and axis.length > 1e-5 and mesh.edges, "missing flexible mesh geometry"
        )
        t = [min(1, max(0, (p - start).dot(axis) / axis.length_squared)) for p in self.rest]
        require(
            min(t) < 1e-4 and max(t) > 1 - 1e-4 and any(0.25 < x < 0.75 for x in t),
            "span must reach both bindings with interior vertices",
        )
        # Snap single-precision errors at the end planes to a fully rigid anchor.
        t = [0 if v < 1e-4 else 1 if v > 1 - 1e-4 else v for v in t]
        self.weights = [(ease(v), 16 * v * v * (1 - v) ** 2) for v in t]
        self.edges = []
        for edge in mesh.edges:
            i, j = edge.vertices
            length = (self.rest[i] - self.rest[j]).length
            require(
                length > 1e-9 and abs(t[i] - t[j]) <= 0.34,
                "degenerate or insufficiently subdivided flexible mesh",
            )
            self.edges.append((i, j, length))

    def pose(self, progress):
        a, b = self.a.matrix_world, self.b.matrix_world
        bow = self.bow * ease(progress)
        world = [
            (a @ p).lerp(b @ p, w) + bow * k for p, (w, k) in zip(self.rest, self.weights, strict=True)
        ]
        strain = max(abs((world[i] - world[j]).length / rest - 1) for i, j, rest in self.edges)
        require(strain <= self.limit, f"flex mesh strain {strain:.2%} exceeds {self.limit:.2%}")
        self.worst = max(self.worst, strain)
        inv = self.obj.matrix_world.inverted()
        for vertex, point in zip(self.obj.data.vertices, world, strict=True):
            vertex.co = inv @ point
        self.obj.data.update()

"""Round insulated leads in local millimetres. Stripes partition the outer surface."""

from functools import lru_cache
import math

from contracts import number, vec
from kit import need


def _dot(u, v):
    return sum(a * b for a, b in zip(u, v))


def _cross(u, v):
    a, b, c = u
    x, y, z = v
    return b * z - c * y, c * x - a * z, a * y - b * x


def _unit(v):
    length = math.hypot(*v)
    need(math.isfinite(length) and length > 1e-8, "repeated wire point or reversed path")
    return tuple(a / length for a in v)


def _project(seed, tangent):
    along = _dot(seed, tangent)
    return _unit(tuple(a - along * b for a, b in zip(seed, tangent)))


def frames(points):
    """Parallel-transport the first radial vector across the path's unit tangents."""
    return _frames(tuple(map(tuple, points)))


@lru_cache(maxsize=128)
def _frames(points):
    result = []
    legs = [_unit(tuple(b - a for a, b in zip(p, q))) for p, q in zip(points, points[1:])]
    interior = [_unit(tuple(a + b for a, b in zip(p, q))) for p, q in zip(legs, legs[1:])]
    previous = legs[0]
    # Prefer an upward-facing stripe at a horizontal connector.
    x = _project((0, 0, 1) if abs(previous[2]) < 0.9 else (1, 0, 0), previous)
    for t in (previous, *interior, legs[-1]):
        # Minimal rotation, stable for zero curvature and inflections.
        axis = _cross(previous, t)
        c = _dot(previous, t)
        need(c > -0.99999, "wire requires a smoother turn")
        scale = _dot(axis, x) / (1 + c)
        x = _project(tuple(c * a + b + scale * d for a, b, d in zip(x, _cross(axis, x), axis)), t)
        result.append((t, x, _cross(t, x)))
        previous = t
    return tuple(result)


def add(b, points, diameter, material, lod, stripe=None):
    """Append one capped tube. Optional tracer uses two opposite longitudinal sectors."""
    need(type(lod) is int and 0 <= lod <= 2, "invalid wire detail")
    need(number(diameter) and diameter > 0, "invalid wire diameter")
    need(isinstance(material, str) and material, "wire material required")
    need(stripe is None or (isinstance(stripe, str) and stripe), "invalid stripe material")
    need(isinstance(points, (tuple, list)) and len(points) >= 2, "wire requires two or more points")
    need(
        all(isinstance(p, (tuple, list)) and len(p) == 3 and all(map(number, p)) for p in points),
        "invalid wire point",
    )
    path = tuple(tuple(p) for p in points)
    # Reject collapsed sections and exact reversals before publishing a recipe.
    frames(path)
    # Bound the radial tessellation error below the assembly datum tolerance.
    min_sides = 4 * math.ceil(math.pi / 8 * math.sqrt(diameter / 0.016))
    sides = max((24, 32, 40)[lod], min_sides)
    need(sides <= 256, "wire diameter exceeds the supported range")
    b.add(material, (0, 0, 0), "wire", (path, diameter, sides, stripe if stripe != material else None))


def meshes(material, points, diameter, sides, stripe):
    """Emit one common jacket plus optional stripe faces. No overlapping decal geometry."""
    radius = diameter * 0.5
    angles = [math.tau * i / sides for i in range(sides)]
    unit = [(radius * math.cos(a), radius * math.sin(a)) for a in angles]
    vertices = []
    for p, (_, u, v) in zip(points, frames(points)):
        vertices.extend(tuple(a + c * x + s * y for a, x, y in zip(p, u, v)) for c, s in unit)
    main, trace = [], []
    span = max(1, round(sides / 18))
    end = len(vertices) - sides
    for i in range(sides):
        j = (i + 1) % sides
        faces = trace if stripe and (i + span) % (sides // 2) < span * 2 else main
        for k in range(0, end, sides):
            a, b = k + i, k + j
            faces.extend(((a, b, b + sides), (a, b + sides, a + sides)))
    for i in range(1, sides - 1):
        main.extend(((0, i + 1, i), (end, end + i, end + i + 1)))
    yield material, vertices, main
    if trace:
        # Each GLB primitive has its own indices; pack only used stripe vertices.
        used = dict.fromkeys(i for face in trace for i in face)
        index = {n: i for i, n in enumerate(used)}
        yield stripe, [vertices[i] for i in used], [tuple(index[i] for i in face) for face in trace]


def solid(points, diameter):
    """A single ruled circular solid, using the same ring origins and normals as the mesh."""
    import cadquery as cq

    rings = [
        cq.Workplane(cq.Plane(origin=p, xDir=x, normal=t)).circle(diameter / 2).val()
        for p, (t, x, _) in zip(points, frames(points))
    ]
    return cq.Solid.makeLoft(rings, ruled=True)


def build(b, s, lod):
    """Construct a wire from a generic centreline, independent of any harness recipe."""
    key = s["kind"]
    base = {"type", "kind"}
    need(
        key == "wireRun" and s.keys() == base | {"diameter", "points", "jacket", "stripe"},
        "invalid wire recipe",
    )
    need(
        isinstance(s["points"], list)
        and 2 <= len(s["points"]) <= 1024
        and all(vec(p) for p in s["points"]),
        "invalid wire centreline",
    )
    add(b, s["points"], s["diameter"], s["jacket"], lod, s["stripe"])

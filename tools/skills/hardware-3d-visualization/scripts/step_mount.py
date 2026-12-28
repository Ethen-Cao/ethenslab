"""Installation datums, clearance and logical pick regions for an unmodified STEP."""

from functools import lru_cache
import math
import re

import catalog
from contracts import vec
from kit import need


EPS = 1e-7


def _validate_contour(key, cutout, points):
    need(
        len(cutout) == 2
        and isinstance(points, list)
        and 3 <= len(points) <= 128
        and all(vec(p, 2) for p in points),
        f"{key}: STEP contour requires a rectangular envelope and 3..128 XZ points",
    )
    need(
        all(abs(x) <= cutout[0] / 2 + EPS and abs(z) <= cutout[1] / 2 + EPS for x, z in points),
        f"{key}: STEP contour outside cutout envelope",
    )
    # Every directed edge must have every other vertex on the interior side.
    # Checking only consecutive turns would also accept self-intersecting stars.
    sense = None
    for i, (x, z) in enumerate(points):
        j = (i + 1) % len(points)
        u, v = points[j]
        dx, dz = u - x, v - z
        length = math.hypot(dx, dz)
        need(length > EPS, f"{key}: repeated STEP contour point")
        to_origin = dz * x - dx * z
        if sense is None:
            sense = 1 if to_origin > 0 else -1
        need(
            sense * to_origin > EPS * length
            and all(
                sense * (dx * (b - z) - dz * (a - x)) > EPS * length
                for k, (a, b) in enumerate(points)
                if k != i and k != j
            ),
            f"{key}: STEP contour must be strictly convex and contain its datum",
        )


def validate(part):
    from project import text

    spec = part["mountSpec"]
    key = part["id"]
    cutout = spec["cutout"]
    need(
        isinstance(spec["spec"], str)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.()-]{0,79}", spec["spec"])
        and text(spec.get("label", spec["spec"]))
        and len(spec.get("label", "")) <= 120
        and vec(spec["datum"])
        and (vec(cutout, 1) or vec(cutout, 2))
        and min(cutout) > 0
        and type(spec.get("rear", False)) is bool
        and spec.get("termination", "panel") in ("panel", "board", "harness"),
        f"{key}: invalid STEP mountSpec",
    )
    if "contour" in spec:
        _validate_contour(key, cutout, spec["contour"])
    holes = spec.get("holes", [])
    need(
        isinstance(holes, list) and len(holes) <= 64 and all(vec(h) and h[2] > 0 for h in holes),
        f"{key}: invalid STEP mounting holes",
    )
    if "ports" not in part:
        return
    ports = part["ports"]
    need(
        isinstance(ports, list)
        and 2 <= len(ports) <= 64
        and "connector" not in part
        and "contact" not in part,
        f"{key}: assign contacts to 2..64 STEP ports, not the housing",
    )
    assigned = []
    for port in ports:
        pick = port["pick"]
        need(vec(pick, 4) and min(pick[2:]) > 0, f"{key}: invalid STEP port pick rectangle")
        x, z, w, h = pick
        need(_clearance(spec, x, z) > 0, f"{key}: pick centre outside aperture")
        need(
            all(abs(x - u) * 2 >= w + a or abs(z - v) * 2 >= h + b for u, v, a, b in assigned),
            f"{key}: overlapping STEP pick rectangles",
        )
        assigned.append(pick)


def targets(parts, groups):
    """Return mapping-only records. They never become physical parts in CAD, GLB or fit checks."""
    from project import ident, text

    taken = set(groups) | {p["id"] for p in parts}
    result = {}
    for p in parts:
        if "mountSpec" not in p:
            continue
        for port in p.get("ports", []):
            uid = port["id"]
            need(
                ident(uid) and uid not in taken and text(port.get("label", uid)),
                f"{p['id']}: invalid or duplicate STEP port id",
            )
            taken.add(uid)
            base = {k: p[k] for k in ("shape", "at", "group", "source", "precision", "mountSpec")}
            result[uid] = dict(base, **port, mount=p["id"])
    need(len(result) + len(parts) <= 10000, "too many selectable ports")
    return result


def origin(part):
    """Panel datum in assembly space. The STEP origin and shape transform remain untouched."""
    return [a + b for a, b in zip(part["at"], part["mountSpec"]["datum"], strict=True)]


def scene_ports(parts, bounds):
    picks = []
    for p in parts:
        if "mountSpec" not in p or "ports" not in p:
            continue
        lo, hi = bounds[p["id"]]
        spec = p["mountSpec"]
        x, _, z = origin(p)
        for port in p["ports"]:
            u, v, w, h = port["pick"]
            key = port["id"]
            need(
                lo[0] <= x + u <= hi[0] and lo[2] <= z + v <= hi[2],
                f"{key}: pick centre outside STEP housing",
            )
            picks.append(
                dict(
                    id=key,
                    label=port.get("label", key),
                    housing=p["id"],
                    group=p["group"],
                    face="rear" if spec.get("rear") else "front",
                    spec=spec["spec"],
                    precision=p["precision"],
                    bounds=[
                        [max(lo[0], x + u - w / 2), lo[1], max(lo[2], z + v - h / 2)],
                        [min(hi[0], x + u + w / 2), hi[1], min(hi[2], z + v + h / 2)],
                    ],
                )
            )
    return picks


def _clearance(spec, x, z):
    if "contour" in spec:
        return catalog._profile_gap(spec["contour"], x, z)
    cutout = spec["cutout"]
    if len(cutout) == 2:
        return min(cutout[0] / 2 - abs(x), cutout[1] / 2 - abs(z))
    # Match the 48-sided aperture cut by industrial.panel, including its orientation.
    angle = math.pi / 48
    normal = math.atan2(z, x) % (2 * angle) - angle
    return cutout[0] / 2 * math.cos(angle) - math.hypot(x, z) * math.cos(normal)


def meshes(parts, root, streams):
    """Use the same rotated mm vertices as GLB. Standalone callers may supply a project root."""
    import geometry

    items = {}
    for p in parts:
        if "mountSpec" not in p:
            continue
        uid = p["id"]
        if streams is not None and uid in streams:
            items[uid] = streams[uid]
        else:
            need(root is not None, f"{uid}: STEP aperture check needs project root or mesh")
            shape = p["shape"]
            if shape.get("stepColors"):
                import connector_step

                items[uid], _ = connector_step.load(root / shape["file"], shape.get("rotate", (0, 0, 0)))
            else:
                items[uid] = [(None, *geometry.shape_mesh(shape, root))]
    return items


def measure(unit, thickness, streams):
    """Clip every triangle to the open slab and check the closure against a convex aperture."""
    spec = unit["mountSpec"]
    key = unit["id"]
    dx, dy, dz = spec["datum"]
    sign = -1 if spec.get("rear") else 1
    gap = math.inf
    intervals = []
    low, high = math.inf, -math.inf

    @lru_cache(maxsize=4096)
    def clearance(x, z):
        return _clearance(spec, x, z)

    for _, vertices, triangles in streams:
        points = [(x - dx, sign * (y - dy), z - dz) for x, y, z in vertices]
        ys = [v[1] for v in points]
        low, high = min(low, min(ys)), max(high, max(ys))
        for tri in triangles:
            face = [points[k] for k in tri]
            near, far = min(p[1] for p in face), max(p[1] for p in face)
            # Flanges or tails resting flush against either panel surface do not enter its volume.
            if far <= EPS or near >= thickness - EPS:
                continue
            intervals.append((near, far))
            for i, (x, y, z) in enumerate(face):
                if 0 <= y <= thickness:
                    gap = min(gap, clearance(x, z))
                u, v, w = face[i - 1]
                for edge in (0, thickness):
                    if (y < edge < v) or (v < edge < y):
                        t = (edge - y) / (v - y)
                        gap = min(gap, clearance(x + t * (u - x), z + t * (w - z)))
    # Disconnected geometry lying either side of the panel must not count as a through part.
    end = 0
    for near, far in sorted(intervals):
        if near > end + EPS:
            break
        end = max(end, far)
        if end >= thickness - EPS:
            break
    need(end >= thickness - EPS and math.isfinite(gap), f"{key}: STEP does not span panel thickness")
    need(gap >= -1e-6, f"{key}: STEP section exceeds cutout ({gap:.4f} mm)")
    return dict(
        minEdge=round(gap, 5),
        actualDepth=[round(-low, 5), round(high, 5)],
        **({"contour": spec["contour"]} if "contour" in spec else {}),
    )

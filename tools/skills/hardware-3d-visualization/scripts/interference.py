"""CAD volume checks. A shared face has zero volume; ink never enters a solid."""

from math import isfinite
from kit import need

# mm³. Numerical slivers below this threshold do not indicate usable clearance.
VOLUME_TOLERANCE = 1e-7


def _box(shape):
    bb = shape.BoundingBox()
    return ((bb.xmin, bb.xmax), (bb.ymin, bb.ymax), (bb.zmin, bb.zmax))


def _pairs(items, epsilon=1e-8):
    # Sweep the long direction on banks of contacts. Touching faces are valid.
    active = []
    for key, solid, bounds in sorted(items, key=lambda s: s[2][0][0]):
        active = [other for other in active if other[2][0][1] > bounds[0][0] + epsilon]
        for label, body, bb in active:
            if all(min(u[1], v[1]) - max(u[0], v[0]) > epsilon for u, v in zip(bounds, bb)):
                yield label, body, key, solid
        active.append((key, solid, bounds))


def _volume(a, b):
    """Non-destructive OCCT common. An empty compound is valid, a failed build is not."""
    import cadquery as cq
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopTools import TopTools_ListOfShape

    left, right = TopTools_ListOfShape(), TopTools_ListOfShape()
    left.Append(a.wrapped)
    right.Append(b.wrapped)
    op = BRepAlgoAPI_Common()
    op.SetArguments(left)
    op.SetTools(right)
    op.SetNonDestructive(True)
    op.SetRunParallel(False)
    op.Build()
    need(op.IsDone() and not op.Shape().IsNull(), "CAD intersection failed")
    common = cq.Shape.cast(op.Shape())
    need(common.isValid(), "invalid intersection")
    volume = sum(abs(solid.Volume()) for solid in common.Solids())
    need(isfinite(volume), "invalid intersection volume")
    return volume


def compare(items):
    checks = 0
    conflicts = []
    for left, a, right, b in _pairs(items):
        checks += 1
        try:
            volume = _volume(a, b)
        except Exception as exc:
            raise ValueError(f"intersection failed for {left} and {right}") from exc
        if volume > VOLUME_TOLERANCE:
            conflicts.append(dict(first=left, second=right, volumeMM3=round(volume, 9)))
    return dict(solids=len(items), candidates=checks, overlaps=conflicts)


def inspect_component(builder):
    """Return all positive-volume pairs, including overlaps of the same material."""
    items = []
    for index, (op, obj) in enumerate(builder.entities()):
        for n, solid in enumerate(obj.Solids()):
            need(solid.isValid() and solid.Volume() > 0, f"invalid solid in {op[0]} #{index}")
            items.append((f"{index}.{n}/{op[0]}", solid, _box(solid)))
    need(items, "no structural solids")
    result = compare(items)
    result["ok"] = not result["overlaps"]
    return result


def check_internals(part):
    """Which families opt in to the component-level CAD check by default."""
    from mounting import is_catalog

    shape = part["shape"]
    return (
        is_catalog(part)
        or shape.get("kind")
        in (
            "keyholePlate",
            "crossScrew",
            "crossSeat",
            "extrudedEnclosure",
            "caseLug",
            "coolantPort",
            "axialFan",
            "airDuct",
            "profilePlate",
            "vehicleLug",
            "coolantStub",
            "vehicleCover",
            "vehiclePlug",
            "ampPlug",
            "ampCover",
            "ampClip",
            "loomWrap",
        )
        or (shape.get("kind") == "panel" and ("split" in shape or "endProfile" in shape))
        or shape.get("matchedDrills")
        or shape.get("joint") == "flush"
    )


def inspect_assembly(parts, include_legacy=False):
    """Test unsplit component recipes once per LOD, including all port sections."""
    import json
    import kit
    import mounting
    from industrial import PORTS

    seen = {}
    for p in parts:
        shape = mounting.full_shape(p)
        if p.get("mount") or not (check_internals(p) or include_legacy and shape.get("kind") in PORTS):
            continue
        key = json.dumps([shape, p["lod"]], sort_keys=True)
        if key in seen:
            seen[key]["parts"].append(p["id"])
            continue
        result = inspect_component(kit.component(shape, p["lod"]))
        need(result["ok"], f"{p['id']}: internal interference: {result['overlaps'][:3]}")
        seen[key] = dict(parts=[p["id"]], **result)
    return dict(volumeToleranceMM3=VOLUME_TOLERANCE, recipes=list(seen.values()))


def _bodies(parts, root):
    """Instantiate local STEP recipes once per build, retaining each assembly ID."""
    import json

    import cadquery as cq
    import geometry
    import kit

    cache = {}
    seen = set()
    items = []
    for part in parts:
        name = part["id"]
        need(name not in seen, f"duplicate instance {name}")
        seen.add(name)
        try:
            shape = part["shape"]
            key = (json.dumps(shape, sort_keys=True), part.get("lod"))
            if key not in cache:
                if shape["type"] == "component":
                    # cad() applies roll/rear after selecting the original section.
                    obj = kit.component(shape, part["lod"]).cad()
                else:
                    obj = geometry.cad_shape(shape, root)
                local = obj.Solids()
                need(local, "missing solid")
                for body in local:
                    volume = body.Volume()
                    need(body.isValid() and isfinite(volume) and volume > 0, "invalid solid")
                cache[key] = local
            location = cq.Location(cq.Vector(*part["at"]))
            for i, solid in enumerate(cache[key]):
                placed = solid.moved(location)
                bounds = _box(placed)
                need(all(isfinite(a) and isfinite(b) and a < b for a, b in bounds), "invalid bounds")
                items.append(((name, i), placed, bounds))
        except Exception as exc:
            # Keep imported file names and CAD exception payloads out of reports.
            raise ValueError(f"{name}: failed to prepare assembly-fit solids") from exc
    need(items, "no assembly solids")
    return items


def _extruded_voids(parts):
    """Exact empty rectangular through-voids for extrudedEnclosure parts (world X and Z)."""
    import extrusion

    voids = {}
    for part in parts:
        shape = part["shape"]
        if shape.get("kind") != "extrudedEnclosure":
            continue
        holes = extrusion._hollow(shape)
        loop = holes[0]
        vx = min(abs(x) for x, _ in loop)
        vz_lo = min(z for _, z in loop)
        vz_hi = max(z for _, z in loop)
        # Prove no longitudinal bore or inner wall edge enters (-vx, +vx) x (vz_lo, vz_hi).
        if not all(min(abs(x) for x, _ in hole) > vx for hole in holes[1:]):
            continue
        if not all(
            (x * x1 >= 0 and min(abs(x), abs(x1)) >= vx) or (z == z1 and z in (vz_lo, vz_hi))
            for (x, z), (x1, z1) in zip(loop, loop[1:] + loop[:1])
        ):
            continue
        cx, _, cz = part["at"]
        voids[part["id"]] = (cx - vx, cx + vx, cz + vz_lo, cz + vz_hi)
    return voids


def inspect_fit(parts, root):
    """Test distinct instances in their assembled pose, including siblings and split ports."""
    items = _bodies(parts, root)
    bounds_by_key = {(name, i): bb for (name, i), _, bb in items}
    voids = _extruded_voids(parts)
    # A ruled side between circular sections lies inside the capsule around
    # the corresponding centre segment. Positive clearance between every
    # pair of capsules excludes cross-wire solids, even at a twist. Keep
    # borderline cases and all contacts with other parts for exact CAD.
    wire_ids = {p["id"] for p in parts if p["shape"].get("kind") == "wireRun"}
    if len(wire_ids) > 1:
        from wire_clearance import check

        if check(parts)["minGapMM"] <= 1e-4:
            wire_ids.clear()
    screened = 0
    void_pruned = 0
    pairs = set()
    candidates = 0
    conflicts = []
    for (first, i), a, (second, j), b in _pairs(items, epsilon=0):
        if first == second:
            continue
        if first in wire_ids and second in wire_ids:
            screened += 1
            continue
        if first in voids or second in voids:
            shell_id, other_key = (first, (second, j)) if first in voids else (second, (first, i))
            vx0, vx1, vz0, vz1 = voids[shell_id]
            obb = bounds_by_key[other_key]
            if obb[0][0] >= vx0 and obb[0][1] <= vx1 and obb[2][0] >= vz0 and obb[2][1] <= vz1:
                void_pruned += 1
                continue
        pairs.add(tuple(sorted((first, second))))
        candidates += 1
        try:
            volume = _volume(a, b)
        except Exception as exc:
            raise ValueError(
                f"assembly-fit intersection failed: {first}[{i}] and {second}[{j}]"
            ) from exc
        if volume > VOLUME_TOLERANCE:
            conflicts.append(
                dict(
                    first=first, firstSolid=i, second=second, secondSolid=j, volumeMM3=round(volume, 12)
                )
            )
    return dict(
        ok=not conflicts,
        instances=len(parts),
        solids=len(items),
        candidates=candidates,
        instancePairs=len(pairs),
        **({"separatedWirePairs": screened} if screened else {}),
        **({"prunedVoidPairs": void_pruned} if void_pruned else {}),
        volumeToleranceMM3=VOLUME_TOLERANCE,
        overlaps=conflicts,
    )

"""Measure equal, parallel spans in final camera pixels (model coordinates in mm)."""

from math import dist, isfinite, prod

MIN_GAIN = 0.01
MAX_IMBALANCE = 0.02


def _datum(model, opened):
    groups = model["groups"]
    shifts = {g["id"]: g["offset"] if opened else (0, 0, 0) for g in groups}
    if "projectionDatum" in model:
        datum = model["projectionDatum"]
        (x0, y0, z0), (x1, y1, z1) = datum["bounds"]
        dx, dy, dz = shifts[datum["group"]]
        ends = [y + shifts[group][1] for group, y in datum["ends"]] if opened else []
        if ends and not ends[0] <= y0 + dy < y1 + dy <= ends[1]:
            raise ValueError("exploded: panel offsets reverse the front / shell / rear order")
        source = "fins"
    else:
        # A virtual ruler on one rigid body. Do not compare the widths of
        # unrelated parts or use the inflated height of a separated stack.
        def volume(group):
            return prod(b - a for a, b in zip(*group["bounds"]))

        body = max(groups, key=volume)
        (x0, y0, z0), (x1, y1, z1) = body["bounds"]
        dx, dy, dz = shifts[body["id"]]
        margin = (x1 - x0) * 0.1
        x0, x1, z0 = x0 + margin, x1 - margin, z1 - 0.15 * (z1 - z0)
        ends = [
            g["bounds"][int(shift > dy)][1] + shift
            for g in groups
            if (shift := shifts[g["id"]][1]) != dy
        ]
        source = "bounds"
    front, back = y0 + dy, y1 + dy
    if x0 >= x1 or front >= back or z0 >= z1:
        raise ValueError("degenerate camera reference bounds")
    # Treat shoulders within 1 mm of the reference plane as coplanar.
    planes = [front, back]
    if ends and min(ends) < front - 1:
        planes.insert(0, min(ends))
    if ends and max(ends) > back + 1:
        planes.append(max(ends))
    return source, planes, (x0 + dx, x1 + dx), front, z0 + dz, z1 + dz


def measure(model, framing, projection, forward, project):
    """project(point_mm) uses the active camera, returning (x_px, y_px)."""
    panel = framing in ("front", "rear")
    if projection != ("ORTHO" if panel else "PERSP"):
        raise ValueError(f"{framing}: expected {'orthographic' if panel else 'perspective'} camera")
    if panel:
        normal = (0, -1 if framing == "rear" else 1, 0)
        if dist(forward, normal) > 1e-4:
            raise ValueError(f"{framing}: align camera with the panel normal (pitch 0)")
    elif framing == "rear_oblique":
        if forward[1] >= 0:
            raise ValueError(f"{framing}: camera must face the product from the +Y side")
    elif framing == "oblique":
        if abs(forward[1]) <= 1e-4:
            raise ValueError(f"{framing}: camera must face the product from the -Y or +Y side")
    elif forward[1] <= 0:
        raise ValueError(f"{framing}: camera must face the product from the -Y side")

    source, planes, xs, front, base, top = _datum(model, framing == "exploded")
    rear_view = not panel and forward[1] < 0
    if rear_view:
        planes = list(reversed(planes))
        near_y = planes[0]
    else:
        near_y = front

    def segment(a, b):
        p, q = project(a), project(b)
        length = dist(p, q)
        if not isfinite(length) or length <= 0:
            raise ValueError(f"{framing}: invalid projected reference length")
        return length, q[0] - p[0]

    spans = [segment((xs[0], y, top), (xs[1], y, top)) for y in planes]
    widths, horizontal = zip(*spans)
    if panel:
        horizontal = tuple(abs(px) for px in horizontal)
        if max(widths) / min(widths) > 1.0001:
            raise ValueError(f"{framing}: unequal orthographic scale at front and rear")
    else:
        if rear_view:
            horizontal = tuple(-px for px in horizontal)
        for lengths in (widths, horizontal):
            if (
                lengths[-1] <= 0
                or any(a <= b for a, b in zip(lengths, lengths[1:]))
                or lengths[0] < (1 + MIN_GAIN) * lengths[-1]
            ):
                raise ValueError(
                    f"{framing}: front-to-rear spans must decrease (at least {MIN_GAIN:.0%} overall), "
                    f"got {[round(v, 2) for v in lengths]} px. Reduce yaw or adjust camera distance and target."
                )
    heights = [segment((x, near_y, base), (x, near_y, top))[0] for x in xs]
    imbalance = max(heights) / min(heights) - 1
    if framing == "assembly" and imbalance > MAX_IMBALANCE:
        raise ValueError(
            f"assembly: left/right height difference {imbalance:.2%} exceeds {MAX_IMBALANCE:.0%} "
            f"({heights[0]:.2f} vs {heights[1]:.2f} px). Centre the camera, set yaw to 0 and use pitch."
        )
    return dict(
        framing=framing,
        reference=source,
        planesYmm=planes,
        spanPx=widths,
        horizontalPx=horizontal,
        frontRearRatio=widths[0] / widths[-1],
        leftRightPx=heights,
        imbalance=imbalance,
    )

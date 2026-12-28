"""Diagnostic edge incidence on the delivered connector GLB. Never repair or weld the file."""

from collections import Counter
from itertools import product
import json
from math import dist, floor, isfinite
import struct

import audit
from project import require

TOLERANCE_MM = 1e-5


def _weld(points, tolerance):
    """Connected components under Euclidean proximity, including pairs across grid boundaries."""
    require(isfinite(tolerance) and tolerance > 0, "invalid weld tolerance")
    parents = list(range(len(points)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    buckets = {}
    for i, p in enumerate(points):
        x, y, z = (floor(c / tolerance) for c in p)
        for key in product((x - 1, x, x + 1), (y - 1, y, y + 1), (z - 1, z, z + 1)):
            for j in buckets.get(key, ()):
                if dist(p, points[j]) <= tolerance:
                    parents[root(i)] = root(j)
        buckets.setdefault((x, y, z), []).append(i)
    return [root(i) for i in range(len(points))]


def incidence(streams, tolerance=TOLERANCE_MM):
    """Count only by coordinates across materials. Counts cannot establish visible gap width."""
    unique, triangles = {}, []
    for points, indices in streams:
        remap = [unique.setdefault(p, len(unique)) for p in points]
        faces = iter(indices)
        triangles.extend(
            (remap[a], remap[b], remap[c]) for a, b, c in zip(faces, faces, faces, strict=True)
        )
    welded = _weld(list(unique), tolerance)
    edges = Counter()
    collapsed = 0
    for i, j, k in triangles:
        a, b, c = welded[i], welded[j], welded[k]
        if a == b or b == c or a == c:
            collapsed += 1
            continue
        for u, v in ((a, b), (b, c), (c, a)):
            edges[(u, v) if u < v else (v, u)] += 1
    boundary = sum(n == 1 for n in edges.values())
    multiple = sum(n > 2 for n in edges.values())
    return dict(
        weldToleranceMM=tolerance,
        triangles=len(triangles),
        collapsedTriangles=collapsed,
        singleSidedEdges=boundary,
        overSubscribedEdges=multiple,
        reviewSuggested=bool(boundary or multiple or collapsed),
    )


def measure(path):
    """Read one already-audited connector mesh. glTF positions are in metres."""
    raw = path.read_bytes()
    length = struct.unpack_from("<I", raw, 12)[0]
    gl = json.loads(raw[20 : 20 + length])
    data = memoryview(raw)[28 + length :]
    require(len(gl["meshes"]) == 1, "expected a single connector mesh")

    def streams():
        for p in gl["meshes"][0]["primitives"]:
            _, pts = audit._array(gl, data, p["attributes"]["POSITION"], "position")
            _, ids = audit._array(gl, data, p["indices"], "indices")
            yield ((x * 1000, y * 1000, z * 1000) for x, y, z in pts), (i for (i,) in ids)

    return incidence(streams())

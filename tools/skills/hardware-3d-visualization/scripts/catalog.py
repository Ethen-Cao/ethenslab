"""Opt-in named panel components. Files are local trusted resources, never project paths."""

import argparse
from copy import deepcopy
from functools import lru_cache
from importlib import import_module
import json
import math
from pathlib import Path
import re

from contracts import vec
import geometry
import kit
from kit import need

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "assets/catalog"
COLORS = ROOT / "assets/catalog-materials.json"
FAMILIES = (
    "shrouded_io",
    "circular_io",
    "shielded_io",
    "multipin_io",
    "terminal_power",
    "cage_storage",
    "panel_controls",
    "mechanical_features",
    "vehicle_io",
    "vehicle_headers",
    "amp_headers",
)


def _validate(key, spec):
    need(re.fullmatch(r"[a-z][a-z0-9_]{0,47}", key), "invalid catalog id")
    required = {"label", "precision", "termination", "cutout", "depth", "parameters"}
    need(
        isinstance(spec, dict) and required <= spec.keys() <= required | {"ports", "holes"},
        f"{key}: unexpected specification fields",
    )
    need(
        isinstance(spec["label"], str)
        and spec["label"].isprintable()
        and spec["label"].strip()
        and spec["precision"] == "proxy"
        and spec["termination"] in ("board", "harness", "mechanical")
        and isinstance(spec["parameters"], dict),
        f"{key}: invalid part description",
    )
    aperture = spec["cutout"]
    need(
        (vec(aperture, 1) or vec(aperture, 2))
        and min(aperture) > 0
        and vec(spec["depth"], 2)
        and min(spec["depth"]) >= 0
        and spec["depth"][1] > 0,
        f"{key}: invalid mounting dimensions",
    )
    for name, n in (("ports", 2), ("holes", 3)):
        rows = spec.get(name, [])
        need(
            isinstance(rows, list)
            and all(vec(r, n) for r in rows)
            and len({tuple(r[:2]) for r in rows}) == len(rows),
            f"{key}: invalid {name}",
        )
    need(all(h[2] > 0 for h in spec.get("holes", [])), f"{key}: invalid mounting drill")


@lru_cache(maxsize=1)
def _index():
    from project import read

    items = {}
    for family in FAMILIES:
        records = read(TABLES / (family + ".json"))
        need(records, f"{family}: empty catalog")
        for key, spec in records.items():
            need(key not in items, f"duplicate catalog id {key}")
            _validate(key, spec)
            items[key] = (family, spec)
    return items


def lookup(key):
    need(isinstance(key, str) and key in _index(), "unknown catalog specification")
    return deepcopy(_index()[key])


def resolve(s):
    need(
        s.keys() <= {"type", "kind", "spec", "rear", "roll"}
        and s.get("type") == "component"
        and s.get("kind") == "catalog"
        and type(s.get("rear", False)) is bool
        and type(s.get("roll", 0)) is int
        and s.get("roll", 0) in (0, 90, 180, 270),
        "invalid catalog shape or orientation",
    )
    return lookup(s.get("spec"))


def build(b, shape, lod):
    # _section is created by mounting.expand_ports, never accepted in source JSON.
    section = shape.get("_section")
    family, spec = resolve({k: v for k, v in shape.items() if k != "_section"})
    need(type(lod) is int and lod in (0, 1, 2), "invalid catalog LOD")
    b.flat_ink = True
    import_module("components." + family).build(b, spec, lod)
    b.reverse = shape.get("rear", False)
    b.roll = shape.get("roll", 0)
    if section is not None:
        count = len(spec.get("ports", []))
        need(
            type(section) is int
            and 0 <= section <= count
            and count >= 2
            and set(b.port_ids) == {None, *range(1, count + 1)},
            "invalid catalog port partition",
        )
        b.ops = [op for op, index in zip(b.ops, b.port_ids) if (index or 0) == section]
        b.port_ids = [section or None] * len(b.ops)


def describe(s):
    family, spec = resolve(s)

    def orient(row):
        x, z, *tail = row
        for _ in range(s.get("roll", 0) // 90):
            x, z = z, -x
        return [(-x if s.get("rear") else x), z, *tail]

    if s.get("roll", 0) % 180:
        spec["cutout"].reverse()
    spec["ports"] = [orient(row) for row in spec.get("ports", [[0, 0]])]
    spec["holes"] = [orient(row) for row in spec.get("holes", [])]
    if family == "vehicle_io":
        from components.vehicle_io import outline

        spec["contour"] = [orient(row) for row in outline(spec["parameters"]["style"], 0.30)]
    return dict(family=family, **spec)


def _profile_gap(contour, x, z):
    """Signed distance from a section vertex to a simple, possibly concave cutout."""
    inside = False
    gap = math.inf
    for i, (u, v) in enumerate(contour):
        a, b = contour[i - 1]
        dx, dz = u - a, v - b
        if (b > z) != (v > z) and x < a + (z - b) * dx / dz:
            inside = not inside
        t = ((x - a) * dx + (z - b) * dz) / (dx * dx + dz * dz)
        t = max(0, min(1, t))
        gap = min(gap, math.hypot(x - a - t * dx, z - b - t * dz))
    return gap if inside else -gap


def measure(shape, thickness, lod):
    """Check vertices behind the flange, including any section crossing the panel."""
    spec = describe(shape)
    key = shape["spec"]
    d = 1 if not shape.get("rear") else -1
    opening = spec["cutout"]
    gap = math.inf
    ys = []

    @lru_cache(maxsize=512)
    def clearance(x, z):
        if "contour" in spec:
            return _profile_gap(spec["contour"], x, z)
        if len(opening) == 2:
            return min(opening[0] / 2 - abs(x), opening[1] / 2 - abs(z))
        # Circle apertures and STEP are polygons with 48 sides.
        return opening[0] / 2 * math.cos(math.pi / 48) - math.hypot(x, z)

    for _, pts, faces in kit.component(shape, lod).meshes(False):
        ys.extend(d * y for _, y, _ in pts)
        for tri in faces:
            points = [pts[i] for i in tri]
            depths = [v[1] * d for v in points]
            if max(depths) < 1e-7 or min(depths) > thickness + 1e-7:
                continue
            for i, (x, y, z) in enumerate(points):
                a = depths[i]
                if 1e-7 < a < thickness + 1e-7:
                    gap = min(gap, clearance(x, z))
                u, _, w = points[i - 1]
                b = depths[i - 1]
                if abs(b - a) < 1e-10:
                    continue
                for boundary in (0, thickness):
                    t = (boundary - a) / (b - a)
                    if 0 <= t <= 1 and max(a, b) > 1e-7:
                        gap = min(gap, clearance(x + t * (u - x), z + t * (w - z)))
    out, inside = spec["depth"]
    need(math.isfinite(gap) and gap >= -1e-6, f"{key}: section exceeds cutout ({gap:.4f} mm)")
    need(max(ys) >= thickness - 1e-6 and min(ys) <= 1e-6, f"{key}: does not span panel")
    need(-min(ys) <= out + 0.02 and max(ys) <= inside + 0.02, f"{key}: depth exceeds declared envelope")
    return dict(minEdge=round(gap, 5), actualDepth=[round(-min(ys), 5), round(max(ys), 5)])


def check_one(key, cad=False):
    family, rec = lookup(key)
    row = {"id": key, "family": family, "checkedPoses": 0}
    for lod in range(3):
        shape = dict(type="component", kind="catalog", spec=key)
        b = kit.component(shape, lod)
        lo, hi = geometry.extents(v for _, vertices, _ in b.meshes(False) for v in vertices)
        back = kit.component(dict(shape, rear=True), lod)
        bl, bh = geometry.extents(v for _, vertices, _ in back.meshes(False) for v in vertices)
        need(
            max(abs(a - b) for a, b in zip([*bl, *bh], [-hi[0], -hi[1], lo[2], -lo[0], -lo[1], hi[2]]))
            < 1e-5,
            f"{key}: reversal",
        )
        # The cutout follows the clocking of the connector. Both panel clearance
        # and signed depth must stay invariant, including for asymmetric tails.
        ref = measure(shape, 3, lod)
        for rear in (False, True):
            for roll in (0, 90, 180, 270):
                if rear or roll:
                    mounted = dict(shape, rear=rear, roll=roll)
                    need(
                        measure(mounted, 3, lod) == ref,
                        f"{key}: inconsistent mounting at LOD {lod}, rear={rear}, roll={roll}",
                    )
                row["checkedPoses"] += 1
        row.update(ref)
        if len(rec.get("ports", [])) > 1:
            for k in range(len(rec["ports"]) + 1):
                kit.component(dict(shape, _section=k), lod)
    if cad:
        from interference import inspect_component

        row["cad"] = inspect_component(b)
        b.cad()
        back.cad()
        need(row["cad"]["ok"], f"{key}: {row['cad']['overlaps'][:4]}")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "check", "show"))
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--cad", action="store_true", help="check solids with CadQuery at LOD 2")
    args = parser.parse_intermixed_args()
    if args.cad and args.action != "check":
        parser.error("--cad requires check")
    errors = 0
    for key in args.ids or sorted(_index()):
        try:
            family, spec = lookup(key)
            if args.action == "list":
                print(f"{key:22} {family:21} {spec['label']}")
            elif args.action == "show":
                print(json.dumps(dict(id=key, family=family, **spec), ensure_ascii=False))
            else:
                print(json.dumps(check_one(key, args.cad)), flush=True)
        except (ValueError, KeyError, TypeError) as e:
            errors += 1
            print(f"{key}: {e}", flush=True)
    return int(errors != 0)


if __name__ == "__main__":
    raise SystemExit(main())

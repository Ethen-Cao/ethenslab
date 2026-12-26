"""Coded housing, feedthrough and contact geometry checks."""

from importlib.util import find_spec
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402
import geometry  # noqa: E402
import kit  # noqa: E402
from components import circular_io, shrouded_io  # noqa: E402

NAMES = tuple(
    key
    for name in ("shrouded_io", "circular_io")
    for key in json.loads((ROOT / "assets/catalog" / (name + ".json")).read_text(encoding="utf-8"))
)


def shape(key, **extra):
    return dict(type="component", kind="catalog", spec=key, **extra)


class PortProfileTests(unittest.TestCase):
    def test_depth_and_cutout(self):
        for key in NAMES:
            for turn in (0, 90):
                for rear in (True, False):
                    s = shape(key, rear=rear, roll=turn)
                    with self.subTest(key=key, turn=turn, rear=rear):
                        report = catalog.measure(s, 3, 2)
                        self.assertEqual(catalog.describe(s)["depth"], report["actualDepth"])
                        self.assertGreater(report["minEdge"], 0)

    def test_retention_and_socket_position(self):
        for key in ("mini_twin_b", "mini_row4_c", "mini_quad_z"):
            for lod in range(3):
                for rear in (True, False):
                    s = shape(key, rear=rear, roll=90)
                    meta = catalog.describe(s)
                    for i, (x, z) in enumerate(meta["ports"], 1):
                        b = kit.component(dict(s, _section=i), lod)
                        lo, hi = geometry.extents(
                            v for m, pts, _ in b.meshes() if m == "gold" for v in pts
                        )
                        self.assertAlmostEqual((lo[0] + hi[0]) / 2, x)
                        self.assertAlmostEqual((lo[2] + hi[2]) / 2, z)
                        self.assertAlmostEqual(meta["depth"][0] - (hi[1] if rear else -lo[1]), 1.83)
                        lip = max(
                            v[1] * (1 if rear else -1)
                            for m, pts, _ in b.meshes()
                            if m == "satin"
                            for v in pts
                        )
                        self.assertAlmostEqual(meta["depth"][0] - lip, 1.65)

    def test_single_ports_are_not_contact_counts(self):
        for key, count in [
            ("fakra_c", 1),
            ("fakra_z", 1),
            ("hsd_a", 4),
            ("diff_pair_a", 2),
            ("diff_pair_b", 2),
            ("m12_d", 4),
            ("m12_x", 8),
            ("m8_a", 3),
        ]:
            s = shape(key)
            self.assertEqual(catalog.describe(s)["ports"], [[0, 0]])
            b = kit.component(s, 2)
            self.assertEqual(sum(op[0] == "gold" for op in b.ops), count)

    def test_code_changes_key_geometry(self):
        _, s = catalog.lookup("mini_single_a")
        profiles = set()
        for code, (material, *_) in shrouded_io.CODES.items():
            b = kit.Builder()
            s["parameters"]["coding"] = code
            shrouded_io.build(b, s, 2)
            keys = tuple(c for m, c, k, *_ in b.ops if m == material and k == "box" and abs(c[2]) < 2)
            self.assertEqual(len(keys), 2)
            profiles.add(keys)
        self.assertEqual(len(profiles), 5)

    def test_reject_inconsistent_catalogue(self):
        for name, params in [
            ("power_4", dict(pins=True)),
            ("power_4", dict(diameter=8)),
            ("m12_x", dict(pins=4)),
            ("m8_a", dict(coding="X")),
            ("mini_quad_z", dict(grid=[1, 4])),
            ("hsd_a", dict(coding="bad")),
            ("fakra_d", dict(grid=[True, 1])),
        ]:
            _, s = catalog.lookup(name)
            s["parameters"].update(params)
            family = shrouded_io if "grid" in s["parameters"] else circular_io
            with self.subTest(name=name), self.assertRaises(ValueError):
                family.build(kit.Builder(), s, 0)

    def test_key_inside_shell_and_nut_clears_barrel(self):
        b = kit.component(shape("power_4"), 2)
        ring = next(params[0][1] for _, _, kind, params, *_ in b.ops if kind == "prism")
        self.assertGreater(min(math.hypot(*a) for a in ring) * math.cos(math.pi / len(ring)), 6.5)
        _, (_, y, z), _, ((w, d, h), _, _), *_ = next(op for op in b.ops if op[2] == "box")
        self.assertLess(math.hypot(w / 2, abs(z) + h / 2), 10.34 / 2)
        self.assertAlmostEqual(y + d / 2, -8.3 * 0.34)

    @unittest.skipUnless(find_spec("cadquery"), "Requires CadQuery")
    def test_solid_intersections(self):
        for key in NAMES:
            with self.subTest(key=key):
                result = catalog.check_one(key, cad=True)
                self.assertEqual(result["checkedPoses"], 24)
                self.assertFalse(result["cad"]["overlaps"])


if __name__ == "__main__":
    unittest.main()

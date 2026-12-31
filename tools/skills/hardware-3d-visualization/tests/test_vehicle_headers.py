"""Mating geometry of the single-port automotive board headers."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402
import kit  # noqa: E402
from components import vehicle_headers  # noqa: E402

HEADERS = (
    "keyed_8_blue",
    "keyed_8_black",
    "keyed_8_berry",
    "ecu_12_stacked",
    "shielded_keyed_gray",
    "ecu_12_mixed",
    "ecu_40_dual",
    "auto_usb_black",
    "auto_usb_gray",
    "auto_recess_white",
    "auto_recess_black",
)


def _shape(key, **pose):
    return dict(type="component", kind="catalog", spec=key, **pose)


class VehicleHeaders(unittest.TestCase):
    def test_keyed_eight_recess_and_polarising_rib(self):
        variants = (("blue", -3.5), ("black", 0), ("berry", 3.5))
        for name, k in variants:
            key = f"keyed_8_{name}"
            for lod in range(3):
                with self.subTest(key=key, lod=lod):
                    model = kit.component(_shape(key), lod)
                    pins = [op for op in model.ops if op[0] == "satin"]
                    self.assertEqual(len(pins), 8)
                    for _, (_, y, _), _, (dims, *_), *_ in pins:
                        self.assertAlmostEqual(y - dims[1] / 2 + 6, 2.5)
                    rib_x = {
                        round(x, 2)
                        for mat, vertices, _ in model.meshes(False)
                        if mat == "shell" + name.title()
                        for x, y, z in vertices
                        if abs(y + 6) < 1e-6 and abs(z + 5.85) < 1e-6
                    }
                    self.assertEqual((min(rib_x), max(rib_x)), (k - 1, k + 1))

    def test_single_receptacle_cutout_and_mating_datum(self):
        for key in HEADERS:
            family, part = catalog.lookup(key)
            self.assertEqual(family, "vehicle_headers")
            rotated = catalog.describe(_shape(key, rear=True, roll=90))
            self.assertEqual(rotated["ports"], [[0, 0]])
            self.assertEqual(rotated["cutout"], part["cutout"][::-1])
            for lod in range(3):
                with self.subTest(key=key, lod=lod):
                    result = catalog.measure(_shape(key), 3, lod)
                    self.assertEqual(result["actualDepth"], part["depth"])
                    self.assertAlmostEqual(result["minEdge"], 0.2)

    def test_mixed_terminal_sections_and_dual_row_reach(self):
        for lod in range(3):
            mixed = kit.component(_shape("ecu_12_mixed"), lod)
            pins = [op for op in mixed.ops if op[0] == "gold"]
            blades = [op for op in mixed.ops if op[0] == "satin"]
            self.assertEqual((len(pins), len(blades)), (8, 4))
            self.assertTrue(all(op[1][0] < 0 and op[3][0][0] > 2 for op in blades))
            self.assertTrue(all(op[1][0] > 0 for op in pins))
            dual = kit.component(_shape("ecu_40_dual"), lod)
            terminals = [op for op in dual.ops if op[0] == "gold"]
            self.assertEqual(len(terminals), 40)
            sites = {(round(x, 1), z) for _, (x, _, z), *_ in terminals}
            expected = {(x / 10, z) for x in range(-228, 229, 24) for z in (0.6, -2.6)}
            self.assertEqual(sites, expected)
            # The plug nose can extend 2.5 mm into the mouth before reaching a terminal.
            for _, (_, y, _), _, (dims, *_), *_ in terminals:
                self.assertAlmostEqual(y - dims[1] / 2 + 8, 2.5)

    def test_shield_jacket_and_recess_are_distinct(self):
        for key, finish in (("auto_usb_gray", "codeGray"), ("auto_usb_black", "codeBlack")):
            ops = kit.component(_shape(key), 2).ops
            self.assertTrue(any(op[0] == finish for op in ops))
            self.assertEqual(sum(op[0] == "turned" for op in ops), 4)
            straps = [op for op in ops if op[0] == "silver"]
            self.assertEqual(len(straps), 2)
            self.assertTrue(all(len(op[3][0]) == 3 for op in straps))
        for key in ("auto_recess_white", "auto_recess_black"):
            model = kit.component(_shape(key), 2)
            surfaces = {mat: min(y for _, y, _ in pts) for mat, pts, _ in model.meshes(False)}
            self.assertAlmostEqual(min(surfaces.values()), -8)
            self.assertGreater(surfaces["satin"], -5)
            self.assertGreater(surfaces["black"], surfaces["satin"])

    def test_stacked_proxy_and_offset_guide(self):
        for lod in range(3):
            stacked = kit.component(_shape("ecu_12_stacked"), lod)
            pins = [p[1] for p in stacked.ops if p[0] == "gold"]
            blades = [p[1] for p in stacked.ops if p[0] == "satin"]
            self.assertEqual((len(pins), len(blades)), (8, 4))
            self.assertLess(max(p[2] for p in blades), min(p[2] for p in pins))
            guide = kit.component(_shape("shielded_keyed_gray"), lod)
            self.assertEqual(sum(p[0] == "turned" for p in guide.ops), 4)
            self.assertNotEqual(guide.ops, kit.component(_shape("auto_usb_gray"), lod).ops)

    def test_proxy_constraints(self):
        for key in HEADERS:
            _, spec = catalog.lookup(key)
            for changes in (
                {"parameters": {**spec["parameters"], "finish": "gold"}},
                {"ports": [[0, 0], [2, 0]]},
                {"depth": [8, 1]},
                {"cutout": [13, 10]},
            ):
                with self.subTest(key=key, edits=changes), self.assertRaisesRegex(ValueError, "header"):
                    vehicle_headers.build(kit.Builder(), {**spec, **changes}, 2)

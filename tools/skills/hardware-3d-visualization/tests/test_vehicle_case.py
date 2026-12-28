"""Closed dimensions, vertical travel and optional STEP checks for the vehicle shell."""

import importlib.util
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import geometry  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402
import travel  # noqa: E402
import vehicle_case  # noqa: E402


def assembly(lod):
    settings = dict(
        unit="mm",
        palette="industrial",
        defaults=dict(source="proxy", revision="A"),
        materials=vehicle_case.materials(),
        parts=vehicle_case.parts(),
        checks=vehicle_case.checks(),
    )
    groups = [
        dict(id=key, interval=[0, 1], offset=[0, 0, 24 * i])
        for i, key in enumerate(("base", "main", "aux", "lid"))
    ]
    project.expand(ROOT, settings)
    parts = project.instances(settings, {g["id"] for g in groups}, {"proxy": {}}, ROOT)
    return settings, groups, [dict(p, lod=lod) for p in parts]


class VehicleCaseTests(unittest.TestCase):
    def test_board_levels_and_thermal_stack(self):
        with TemporaryDirectory() as temp:
            for lod in (0, 1, 2):
                spec, groups, parts = assembly(lod)
                bounds = geometry.glb(parts, spec["materials"], groups, ROOT, Path(temp) / "case.glb")
                self.assertEqual(bounds["mainBoard"], [[-101, 9, 2], [101, 139, 4]])
                self.assertEqual(bounds["auxBoard"], [[-101, 9, 30], [101, 139, 32]])
                self.assertEqual(bounds["coldPlate"], [[-105, 9, 41], [105, 145, 53]])
                self.assertEqual(bounds["lug00"][0][0], -122)
                self.assertAlmostEqual(bounds["stub0"][1][0], 128.6)
                self.assertGreater(travel.vertical(groups, parts, bounds)["pairs"], 0)
                rows = project.checks(spec, parts, bounds)
                self.assertEqual(
                    [r["planesMM"] for r in rows if r["type"] == "thermalStack"], [[8, 9], [36, 37]]
                )
                bounds["auxSpreader"][0][2] += 0.25
                with self.assertRaisesRegex(ValueError, "thermal path"):
                    project.checks(spec, parts, bounds)

    def test_strict_shape_fields_and_open_stub(self):
        for s in (
            dict(kind="vehicleCover", logo="x"),
            dict(kind="coolantStub", capped=1),
            dict(kind="vehicleLug", side=True),
            dict(kind="vehicleLug", side=0),
        ):
            with self.assertRaises(ValueError):
                kit.component(dict(type="component", **s), 2)
        for capped in (True, False):
            stub = next(p["shape"] for p in vehicle_case.parts(capped=capped) if p["id"] == "stub0")
            self.assertEqual("capRed" in {m for m, *_ in kit.component(stub, 2).meshes()}, capped)

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "CadQuery unavailable")
    def test_assembly_and_cast_solids(self):
        _, _, parts = assembly(2)
        for key in ("lug00", "lug10", "stub0", "castCover"):
            shape = next(p["shape"] for p in parts if p["id"] == key)
            recipe = kit.component(shape, 2)
            report = interference.inspect_component(recipe)
            self.assertTrue(report["ok"], report)
        report = interference.inspect_fit(parts, ROOT)
        self.assertTrue(report["ok"], report)


if __name__ == "__main__":
    unittest.main()

"""Mounting, swept blades, open bores and optional OCCT overlap checks."""

from importlib.util import find_spec
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402


DUCT = dict(
    type="component", kind="airDuct", width=40, height=16, bore=37, boltPitch=32, boltDiameter=3.6
)
FAN = dict(DUCT, kind="axialFan", height=10, blades=7)


class AirCoolingTests(unittest.TestCase):
    def test_opening_and_matching_patterns(self):
        for lod in range(3):
            duct = kit.component(DUCT, lod)
            fan = kit.component(FAN, lod)
            self.assertEqual(duct.ops[0][3][0], fan.ops[0][3][0])
            for shape, recipe in ((DUCT, duct), (FAN, fan)):
                bounds = geometry.extents(v for _, pts, _ in recipe.meshes() for v in pts)
                for side, sign in zip(bounds, (-1, 1)):
                    self.assertEqual(side[:2], [sign * 20, sign * 20])
                    self.assertAlmostEqual(side[2], sign * shape["height"] / 2)
                self.assertTrue(interference.check_internals({"shape": shape}))
            rings = duct.ops[0][3][0]
            self.assertEqual(len(rings), 6)
            self.assertTrue(all(abs(math.hypot(x, y) - 18.5) < 1e-6 for x, y in rings[-1]))

    def test_swept_blades_clear_the_inlet(self):
        for n in range(4, 13):
            recipe = kit.component(dict(FAN, blades=n), 0)
            blades = [p for _, _, kind, p, *_ in recipe.ops if kind == "rim"]
            self.assertEqual(len(blades), n)
            for low, high, _, _ in blades:
                self.assertNotEqual(low, high)
                self.assertLess(
                    max(math.hypot(x, y) for x, y in low + high),
                    FAN["bore"] / 2 * math.cos(math.pi / 32),
                )

    def test_invalid_aperture_and_mount_dimensions(self):
        for edit in (
            dict(width=True),
            dict(blades=False),
            dict(blades=13),
            dict(height=0),
            dict(bore=40),
            dict(boltDiameter=8),
            dict(boltPitch=28),
            dict(bore=float("nan")),
            dict(rpm=2000),
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                kit.component(dict(FAN, **edit), 1)
        with self.assertRaises(ValueError):
            kit.component(dict(DUCT, blades=7), 1)

    @unittest.skipUnless(find_spec("cadquery"), "CadQuery unavailable")
    def test_cad_clearance_and_open_duct(self):
        import cadquery as cq

        for n in (4, 7, 12):
            fan = kit.component(dict(FAN, blades=n), 1)
            self.assertTrue(interference.inspect_component(fan)["ok"])
        duct = kit.component(DUCT, 1).cad()
        gauge = cq.Solid.makeCylinder(18, 20, cq.Vector(0, 0, -10))
        self.assertFalse(duct.intersect(gauge).Solids())
        parts = [
            dict(id="fan", shape=FAN, at=[0, 0, 0], lod=1),
            dict(id="duct", shape=DUCT, at=[0, 0, 13], lod=1),
        ]
        self.assertTrue(interference.inspect_fit(parts, ROOT)["ok"])
        parts[1]["at"][2] -= 0.1
        self.assertFalse(interference.inspect_fit(parts, ROOT)["ok"])


if __name__ == "__main__":
    unittest.main()

"""Mounting datums, countersink fit and keyhole gauge checks."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402


def shape(kind, **opts):
    return dict(type="component", kind=kind, **opts)


class IPCMountingTests(unittest.TestCase):
    def test_lod_and_outer_datums(self):
        for spec, dimensions in (
            (shape("keyholePlate"), [[-110, -75, -1], [110, 75, 1]]),
            (shape("keyholePlate", size=[228, 160, 8], thickness=2), [[-114, -80, -4], [114, 80, 4]]),
            (shape("crossScrew", length=7), [[-2.8, 0, -2.8], [2.8, 7, 2.8]]),
            (shape("crossScrew", rear=True), [[-2.8, -8, -2.8], [2.8, 0, 2.8]]),
            (shape("crossSeat", depth=2.5), [[-2.98, 0, -2.98], [2.98, 2.5, 2.98]]),
            (shape("crossSeat", rear=True), [[-2.98, -3, -2.98], [2.98, 0, 2.98]]),
        ):
            n = 0
            for lod in range(3):
                with self.subTest(spec=spec, lod=lod):
                    obj = kit.component(spec, lod)
                    pts = [p for _, vs, _ in obj.meshes() for p in vs]
                    self.assertEqual(geometry.extents(pts), dimensions)
                    self.assertGreater(len(pts), n)
                    n = len(pts)

    def test_infeasible_combinations(self):
        for invalid in (
            shape("keyholePlate", pitch=8),
            shape("keyholePlate", pitch=138),
            shape("keyholePlate", slot=[8, 8, 6]),
            shape("keyholePlate", slot=[8, 4.5, 3]),
            shape("keyholePlate", wing=7),
            shape("keyholePlate", size=[220, 150, 6], thickness=3),
            shape("keyholePlate", size=[220, 150, 10], thickness=3),
            shape("keyholePlate", slot=[8, 4.5, float("inf")]),
            shape("crossSeat", depth=1.3),
            shape("crossSeat", rear=1),
            shape("crossScrew", length=True),
            shape("crossScrew", length=1),
            shape("crossScrew", head=9),
            shape("crossScrew", finish=""),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                kit.component(invalid, 1)

    @unittest.skipUnless(find_spec("cadquery"), "Requires CadQuery")
    def test_keyholes_through_plate_and_bent_sides(self):
        for h in (2, 8):
            builder = kit.component(shape("keyholePlate", size=[220, 150, h], thickness=2), 1)
            self.assertTrue(interference.inspect_component(builder)["ok"])
            solids = builder.cad().Solids()

            def metal(x, y, z):
                return any(s.isInside((x, y, z)) for s in solids)

            for x in (-101, 101):
                for y in (-55, 55):
                    for z in (-h / 2 + 0.1, -h / 2 + 1.9):
                        self.assertFalse(metal(x + 3, y - 3, z))
                        self.assertFalse(metal(x, y + 3, z))
                        self.assertFalse(metal(x, y, z))
                        self.assertTrue(metal(x + 3, y + 3, z))
            if h > 2:
                self.assertTrue(metal(109, 0, 2))
                self.assertTrue(metal(-109, 0, 2))
                self.assertFalse(metal(0, 0, 2))

    @unittest.skipUnless(find_spec("cadquery"), "Requires CadQuery")
    def test_cross_recess_and_countersink_contact_on_both_faces(self):
        for rear in (False, True):
            direction = -1 if rear else 1
            seat = kit.component(shape("crossSeat", rear=rear), 1)
            screw = kit.component(shape("crossScrew", rear=rear), 1)
            self.assertTrue(interference.inspect_component(screw)["ok"])
            solids = screw.cad().Solids()

            def metal(x, depth, z):
                return any(s.isInside((x, direction * depth, z)) for s in solids)

            self.assertFalse(metal(1.2, 0.35, 0))
            self.assertTrue(metal(1.2, 0.55, 0))
            self.assertFalse(metal(0, 0.35, 1.2))
            self.assertTrue(metal(0, 0.55, 1.2))
            self.assertFalse(metal(0, 0.70, 0))
            self.assertTrue(metal(0.9, 0.55, 0.9))
            self.assertTrue(metal(0, 0.8, 0))
            self.assertAlmostEqual(seat.cad().distance(screw.cad()), 0)
            parts = [
                dict(
                    id="plate",
                    shape=shape(
                        "panel",
                        size=[24, 3, 16],
                        rear=rear,
                        finish="alloy",
                        openings=[dict(feature="mount", cut=[0, 0, 6])],
                    ),
                    at=[0, direction * 1.5, 0],
                    lod=1,
                ),
                *[
                    dict(id=k, shape=shape(k, rear=rear), at=[0, 0, 0], lod=1)
                    for k in ("crossSeat", "crossScrew")
                ],
            ]
            self.assertTrue(interference.inspect_fit(parts, ROOT)["ok"])
            parts[-1]["at"][1] = direction * 0.12
            self.assertFalse(interference.inspect_fit(parts, ROOT)["ok"])

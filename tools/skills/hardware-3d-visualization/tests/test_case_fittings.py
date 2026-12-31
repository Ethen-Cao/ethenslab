"""Mechanical features on the four faces of a vehicle housing."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import geometry  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402


LUG = dict(type="component", kind="caseLug", face="right")
PORT = dict(type="component", kind="coolantPort", face="right")
DIRECTIONS = {"right": (1, 0), "front": (0, -1), "left": (-1, 0), "rear": (0, 1)}


class FittingTests(unittest.TestCase):
    def test_face_planes_and_detail(self):
        for name, (nx, ny) in DIRECTIONS.items():
            for spec, box in (
                (LUG, [[0, -14, 0], [22, 14, 11.5]]),
                (PORT, [[0, -8.5, -8.5], [22, 8.5, 8.5]]),
                (
                    dict(LUG, reach=19, corner=0, width=24, thickness=4, ribHeight=6),
                    [[0, -12, 0], [19, 12, 10]],
                ),
                (dict(PORT, length=18, seat=15), [[0, -7.5, -7.5], [18, 7.5, 7.5]]),
            ):
                count = 0
                for lod in range(3):
                    with self.subTest(spec=spec, face=name, lod=lod):
                        mesh = list(kit.component(dict(spec, face=name), lod).meshes())
                        points = [
                            (nx * x + ny * y, nx * y - ny * x, z) for _, vs, _ in mesh for x, y, z in vs
                        ]
                        self.assertEqual(geometry.extents(points), box)
                        self.assertGreater(len(points), count)
                        count = len(points)

    def test_reject_infeasible_or_unknown_fields(self):
        for spec in (
            dict(LUG, face="top"),
            dict(LUG, offset=18),
            dict(LUG, offset=4),
            dict(LUG, width=12),
            dict(LUG, corner=10),
            dict(LUG, thickness=True),
            dict(LUG, ribHeight=0),
            dict(LUG, bead=12),
            dict(PORT, bore=12),
            dict(PORT, seat=10),
            dict(PORT, bead=11),
            dict(PORT, length=8),
            dict(PORT, beadWidth=0),
            dict(PORT, length=float("inf")),
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                kit.component(spec, 1)
        with self.assertRaises(ValueError):
            kit.component(PORT, True)

    @unittest.skipUnless(find_spec("cadquery"), "requires CadQuery")
    def test_openings_and_gussets(self):
        for face, (nx, ny) in DIRECTIONS.items():

            def inside(along, lateral, z):
                p = (nx * along - ny * lateral, ny * along + nx * lateral, z)
                return any(s.isInside(p) for s in solids)

            for spec in (dict(LUG, offset=11), PORT):
                with self.subTest(spec=spec, face=face):
                    builder = kit.component(dict(spec, face=face), 1)
                    self.assertTrue(interference.inspect_component(builder)["ok"])
                    solids = builder.cad().Solids()
                    if spec["kind"] == "caseLug":
                        for z in (0.1, 3.4):
                            self.assertFalse(inside(11, 0, z))
                            self.assertTrue(inside(11, 5, z))
                        for y in (-9, 9):
                            self.assertTrue(inside(1, y, 9))
                            self.assertFalse(inside(12, y, 9))
                    else:
                        for x in (0.1, 8, 17.5, 21.9):
                            self.assertFalse(inside(x, 0, 0))
                            self.assertTrue(inside(x, 0, 5))
                        self.assertTrue(inside(17.5, 0, 6.9))
                        self.assertFalse(inside(8, 0, 6.9))


if __name__ == "__main__":
    unittest.main()

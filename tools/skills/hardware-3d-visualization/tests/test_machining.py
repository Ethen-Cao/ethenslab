"""Check stock, aperture relief and signed volumes through the public part dispatcher."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402

WING = dict(
    type="component",
    kind="mountWing",
    size=[18, 90, 4],
    pitch=62,
    slot=[9, 5.6],
    side=1,
    finish="graphite",
)
RIB = dict(type="component", kind="coolingRib", size=[3.1, 98, 9], finish="alloy")


def mesh_volume(vertices, faces):
    result = 0
    for i, j, k in faces:
        x, y, z = vertices[i]
        a, b, c = vertices[j]
        d, e, f = vertices[k]
        result += x * (b * f - c * e) - y * (a * f - c * d) + z * (a * e - b * d)
    return result / 6


class MachiningTests(unittest.TestCase):
    def test_datum_and_lod(self):
        for shape, limits in (
            (RIB, [[-1.55, -49, 0], [1.55, 49, 9]]),
            (dict(RIB, size=[2, 70, 6]), [[-1, -35, 0], [1, 35, 6]]),
            (WING, [[-9, -45, -2], [9, 45, 2]]),
            (
                dict(WING, side=-1, size=[15, 64, 3], slot=[7, 4.3], pitch=42),
                [[-7.5, -32, -1.5], [7.5, 32, 1.5]],
            ),
        ):
            last = 0
            for lod in range(3):
                with self.subTest(shape=shape, lod=lod):
                    ((material, points, faces),) = kit.component(shape, lod).meshes()
                    self.assertEqual(material, shape["finish"])
                    self.assertEqual(geometry.extents(points), limits)
                    self.assertGreater(len(faces), last)
                    self.assertGreater(mesh_volume(points, faces), 0)
                    last = len(faces)

    def test_left_right_joint_faces_and_open_slots(self):
        for side in (-1, 1):
            _, points, _ = next(kit.component(dict(WING, side=side), 2).meshes())
            for y in (-45, 45):
                for z in (-2, 2):
                    self.assertIn((-side * 9, y, z), points)
                    self.assertNotIn((side * 9, y, z), points)
            # The straight throat and both upper chamfers must be present.
            for y in (-31, 31):

                def nearest(z):
                    return min(abs(x) for x, v, h in points if abs(v - y) < 1e-6 and abs(h - z) < 1e-6)

                self.assertAlmostEqual(nearest(-2), 4.5)
                self.assertAlmostEqual(nearest(2), 4.82)

    def test_crest_and_heel(self):
        for lod in range(3):
            _, points, _ = next(kit.component(RIB, lod).meshes())
            xs = {round(abs(x), 6) for x, y, z in points if abs(z - 9) < 1e-6}
            self.assertIn(round(0.12 * 3.1, 6), xs)
            for sign in (-1, 1):
                end = [(abs(x), z) for x, y, z in points if abs(y - 49 * sign) < 1e-6]
                self.assertAlmostEqual(min(z for x, z in end), 0)
                self.assertAlmostEqual(max(z for x, z in end), 9 - 0.07 * 3.1)
                self.assertLess(max(x for x, z in end), 1.55)

    def test_impossible_or_ambiguous_input(self):
        for shape in (
            dict(RIB, size=[-1, 30, 6]),
            dict(RIB, size=[True, 30, 6]),
            dict(RIB, size=[1, 30, float("inf")]),
            dict(RIB, size=[3, 30, 1]),
            dict(RIB, finish="../file"),
            dict(RIB, pitch=9),
            dict(WING, side=0),
            dict(WING, side=True),
            dict(WING, pitch=4),
            dict(WING, pitch=80),
            dict(WING, slot=[9, 9]),
            dict(WING, slot=[17, 5]),
            dict(WING, slot=[6, False]),
        ):
            with self.subTest(shape=shape), self.assertRaises(ValueError):
                kit.component(shape, 2)

    @unittest.skipUnless(find_spec("cadquery"), "requires CadQuery")
    def test_assembled_cad(self):
        for shape in (RIB, WING, dict(WING, side=-1)):
            for lod in range(3):
                with self.subTest(shape=shape, lod=lod):
                    b = kit.component(shape, lod)
                    self.assertTrue(interference.inspect_component(b)["ok"])
                    obj = b.cad()
                    _, points, faces = next(b.meshes(False))
                    self.assertAlmostEqual(obj.Volume(), mesh_volume(points, faces), places=6)
                    if shape["kind"] == "mountWing":
                        for y in (-31, 31):
                            for z in (-1.7, 0, 1.85):
                                self.assertFalse(any(body.isInside((0, y, z)) for body in obj.Solids()))
                                self.assertTrue(any(body.isInside((5, y, z)) for body in obj.Solids()))

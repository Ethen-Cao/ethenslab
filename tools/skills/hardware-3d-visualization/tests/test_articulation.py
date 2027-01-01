"""Closed-clock hinge motion and an optional Cycles mesh binding check."""

from importlib.util import find_spec
from math import pi
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import articulation  # noqa: E402

MODEL = dict(groups=[dict(id="board"), dict(id="lid")], parts=[dict(id="ffc")])
HINGE = dict(group="lid", pivot=[4, 0, 0], axis=[0, 1, 0], degrees=90, interval=[0.1, 0.9])
FLEX = {
    "part": "ffc",
    "from": "board",
    "to": "lid",
    "start": [0, 0, 0],
    "end": [40, 0, 0],
    "bow": [0, 0, 2],
}


def timeline():
    return [
        dict(progress=p, shifts={"board": [0, 0, 0], "lid": [0, 0, p]})
        for p in (0, 0.1, 0.5, 1, 0.5, 0.1, 0)
    ]


class JointTests(unittest.TestCase):
    def test_eased_forward_and_reverse(self):
        frames = timeline()
        spec = dict(version=1, hinges=[HINGE], flex=[FLEX])
        self.assertEqual(articulation.bind(spec, MODEL, frames), [FLEX])
        angles = [f["rotations"]["lid"]["angle"] for f in frames]
        for value, expected in zip(angles, [0, 0, pi / 4, pi / 2, pi / 4, 0, 0], strict=True):
            self.assertAlmostEqual(value, expected)

    def test_invalid_bindings(self):
        for change in (
            dict(hinges=[HINGE, HINGE]),
            dict(hinges=[dict(HINGE, group="bad")]),
            dict(hinges=[dict(HINGE, axis=[0, 0, 0])]),
            dict(hinges=[dict(HINGE, interval=[0.7, 0.3])]),
            dict(flex=[FLEX, FLEX]),
            dict(flex=[dict(FLEX, to="board")]),
            dict(flex=[dict(FLEX, part="bad")]),
            dict(flex=[dict(FLEX, end=[0, 0, 0])]),
            dict(flex=[dict(FLEX, maxStrain=5)]),
            dict(version=True, hinges=[HINGE]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                articulation.bind({"version": 1, **change}, MODEL, timeline())
        with self.assertRaisesRegex(ValueError, "closed"):
            articulation.bind(dict(version=1, hinges=[HINGE]), MODEL, timeline()[:-1])

    @unittest.skipUnless(find_spec("bpy"), "requires bpy for live mesh deformation")
    def test_existing_ribbon_follows_both_ends_without_drift(self):
        import bpy
        from mathutils import Matrix

        mesh = bpy.data.meshes.new("Ribbon")
        self.addCleanup(bpy.data.meshes.remove, mesh)
        mesh.from_pydata(
            [(i / 100, y, 0) for i in range(5) for y in (-0.001, 0.001)],
            [],
            [(i, i + 1, i + 3, i + 2) for i in range(0, 8, 2)],
        )
        mesh.update()
        obj = bpy.data.objects.new("FFC", mesh)
        first = bpy.data.objects.new("Board", None)
        last = bpy.data.objects.new("Lid", None)
        for item in (first, last, obj):
            self.addCleanup(bpy.data.objects.remove, item)
        parts, groups = {"ffc": obj}, {"board": first, "lid": last}
        with self.assertRaisesRegex(ValueError, "reach"):
            articulation.Span(dict(FLEX, end=[150, 0, 0]), parts, groups)
        span = articulation.Span(FLEX, parts, groups)
        last.matrix_world = Matrix.Translation((0, 0, 0.002))
        first.matrix_world = obj.matrix_world = Matrix.Translation((0, 0, 0.001))

        def height(i):
            return (obj.matrix_world @ mesh.vertices[i].co).z

        for _ in range(2):
            span.pose(1)
            self.assertAlmostEqual(height(0), 0.001)
            self.assertAlmostEqual(height(4), 0.0035)
            self.assertAlmostEqual(height(8), 0.002)
        first.matrix_world = last.matrix_world = obj.matrix_world = Matrix.Identity(4)
        span.pose(0)
        self.assertAlmostEqual(height(4), 0)
        last.matrix_world = Matrix.Translation((0.1, 0, 0))
        with self.assertRaisesRegex(ValueError, "strain"):
            span.pose(1)


if __name__ == "__main__":
    unittest.main()

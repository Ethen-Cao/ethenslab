"""Shared apertures, riser clearance and mesh/solid agreement for split panels."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
import mounting  # noqa: E402


def panel(**settings):
    opts = dict(
        type="component",
        kind="panel",
        size=[100, 3, 30],
        finish="alloy",
        openings=[
            dict(mate="left", cut=[-20, 0, 12, 10]),
            dict(mate="centre", cut=[10, 4, 8, 12]),
            dict(mate="right", cut=[36, 8, 6, 6]),
        ],
        split=dict(levels=[[-50, 0], [0, 4], [22, -2]], gap=0.4),
    )
    return {**opts, **settings}


def volume(builder):
    value = 0
    for _, points, faces in builder.meshes(include_ink=False):
        for i, j, k in faces:
            x, y, z = points[i]
            a, b, c = points[j]
            d, e, f = points[k]
            value += (x + a + d) * ((b - y) * (f - z) - (c - z) * (e - y))
    return value / 6


class SplitPanel(unittest.TestCase):
    def test_two_notches_one_intact_hole_and_both_step_directions(self):
        s = panel()
        without_gap = 3 * (100 * 30 - 12 * 10 - 8 * 12 - 6 * 6)
        for lod in (0, 1, 2):
            builder = kit.component(s, lod)
            self.assertEqual(len(builder.ops), 2)
            self.assertAlmostEqual(volume(builder), without_gap - 3 * 0.4 * (100 + 4 + 6 - 12 - 8))
        del s["split"]
        self.assertAlmostEqual(volume(kit.component(s, 0)), without_gap)

    def test_single_span_and_multiple_unordered_apertures(self):
        s = panel(split=dict(levels=[[-50, 0]], gap=0.3))
        s["openings"].reverse()
        builder = kit.component(s, 0)
        self.assertAlmostEqual(
            volume(builder), 3 * (100 * 30 - 6 * 6 - 12 * 10 - 8 * 12 - 0.3 * (100 - 12 - 8))
        )

    def test_invalid_levels(self):
        for split in (
            None,
            {},
            dict(levels=[], gap=0.2),
            dict(levels=[[-50, 0]], gap=0.2, extra=0),
            *(dict(levels=[[-50, 0]], gap=gap) for gap in (0, -1, True, float("inf"), 30)),
            *(
                dict(levels=points, gap=0.2)
                for points in (
                    [[-49, 0]],
                    [[-50, False]],
                    [[-50, 0], [50, 2]],
                    [[-50, 0], [-49.9, 1]],
                    [[-50, 0], [15, 2], [5, 1]],
                    [[-50, 0], [0, 0]],
                    [[-50, 14.9]],
                )
            ),
        ):
            with self.subTest(split=split), self.assertRaisesRegex(ValueError, "split"):
                kit.component(panel(split=split), 0)

    def test_risers_and_tangent_cuts(self):
        for cut in ([0, 0, 5], [25.2, 0, 6, 6], [-10, 3, 5, 6], [10, 4, 0.3]):
            with self.subTest(cut=cut), self.assertRaisesRegex(ValueError, "split"):
                kit.component(panel(openings=[dict(mate="test", cut=cut)]), 0)
        for data in (
            dict(rear=1),
            dict(faceRadius=2),
            dict(reveal=0.2),
            dict(seats=[]),
            dict(returnRadius=3),
            dict(returnRadius=2, openings=[dict(feature="vent", cut=[47, 0, 3])]),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                kit.component(panel(**data), 0)

    def test_no_ink_on_gap_or_risers(self):
        for x, z in [(-10, 0), (0, 2), (22, 1)]:
            with self.subTest(x=x, z=z), self.assertRaisesRegex(ValueError, "mark over"):
                kit.component(panel(legends=[[x, z, "A", 1]]), 0)
        kit.component(panel(legends=[[-10, 3, "A", 1]]), 2)

    def test_catalog_and_step_housings_share_one_opening_each(self):
        plate = dict(
            id="plate",
            group="base",
            at=[0, 1.5, 0],
            shape=panel(
                openings=[dict(mate="A"), dict(mate="B")], split=dict(levels=[[-50, 0], [0, 3]], gap=0.3)
            ),
        )
        a = dict(
            id="A",
            group="base",
            at=[-20, 0, 0],
            shape=dict(type="component", kind="catalog", spec="vehicle_quad_brown"),
        )
        b = dict(
            id="B",
            group="base",
            at=[20, 0, 3],
            shape=dict(type="step", file="example.step"),
            mountSpec=dict(
                spec="Test-2",
                cutout=[12, 12],
                datum=[0, 0, 0],
                contour=[[-6, -6], [6, -6], [5, 6], [-5, 6]],
            ),
        )
        mounting.prepare(dict(parts=[plate, a, b], materials={}, palette="industrial"))
        shape = plate["shape"]
        builder = kit.component(shape, 2)
        left, right = shape["openings"]
        streams = [(None, *geometry.shape_mesh(dict(type="box", size=[8, 10, 8]), None))]
        rows = [mounting.aperture(plate, a, left), mounting.aperture(plate, b, right, streams)]
        self.assertEqual([r["part"] for r in rows], ["A", "B"])
        self.assertEqual(right["cut"], [20, 3, 12, 12])
        right["_contour"].reverse()
        self.assertAlmostEqual(volume(builder), volume(kit.component(shape, 2)))
        self.assertEqual(len(builder.ops), 2)

    @unittest.skipUnless(find_spec("cadquery"), "requires CadQuery")
    def test_full_depth_holes_and_gap(self):
        builder = kit.component(panel(), 2)
        obj = builder.cad()
        self.assertEqual(len(obj.Solids()), 2)
        self.assertAlmostEqual(volume(builder), obj.Volume())
        for y in (-1.49, 0, 1.49):
            for x, z, inside in [
                (-20, 4, False),
                (-20, -4, False),
                (-20, 6, True),
                (36, 8, False),
                (-12, 0, False),
                (0, 2, False),
                (0.3, 2, True),
                (22, 0, False),
                (21.7, 0, True),
            ]:
                with self.subTest(x=x, y=y, z=z):
                    self.assertEqual(any(p.isInside((x, y, z)) for p in obj.Solids()), inside)

    @unittest.skipUnless(find_spec("cadquery"), "requires CadQuery")
    def test_curved_returns_and_round_cuts(self):
        for rear in (False, True):
            s = panel(
                returnRadius=2,
                rear=rear,
                openings=[dict(mate="coax", cut=[-20, 1, 8]), dict(feature="mount", cut=[-32, -5, 3])],
            )
            builder = kit.component(s, 2)
            self.assertAlmostEqual(volume(builder), builder.cad().Volume(), places=5)
            self.assertTrue(interference.inspect_component(builder)["ok"])


if __name__ == "__main__":
    unittest.main()

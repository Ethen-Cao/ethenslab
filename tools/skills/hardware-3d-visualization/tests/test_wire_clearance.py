"""Finite-segment checks for routed cable samples."""

from itertools import combinations
import math
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from wire_clearance import check, _distance  # noqa: E402


def lead(name, points, diameter=1, origin=(0, 0, 0)):
    return dict(id=name, at=origin, shape=dict(kind="wireRun", points=points, diameter=diameter))


class WireClearanceTests(unittest.TestCase):
    def test_finite_segments(self):
        # Crossing, skew, endpoint, antiparallel and disjoint collinear segments.
        axis = ((0, 0, 0), (10, 0, 0))
        for p, v, expected in (
            ((4, -1, 0), (0, 3, 0), 0),
            ((5, -1, 3), (0, 3, 0), 3),
            ((-4, 3, 0), (0, 3, 0), 5),
            ((14, 3, 0), (0, 3, 0), 5),
            ((3, 1, 0), (-6, 0, 0), 1),
            ((-7, 0, 0), (3, 0, 0), 4),
            ((2, -1e-9, 0), (6, 2e-9, 0), 0),
        ):
            self.assertAlmostEqual(_distance(*axis, p, v), expected, places=10)
            self.assertAlmostEqual(_distance(p, v, *axis), expected, places=10)

    def test_lengths_radius_and_self_exclusion(self):
        report = check([dict(shape=dict(kind="ampPlug"))])
        self.assertEqual(report["wires"], 0)
        self.assertIsNone(report["minGapMM"])
        self.assertIsNone(report["minRadiusMM"])
        arc = lead("arc", [(5, 0, 0), (0, 5, 0), (-5, 0, 0)])
        report = check([arc])
        self.assertAlmostEqual(report["minRadiusMM"], 5)
        self.assertAlmostEqual(report["totalLengthMM"], 10 * math.sqrt(2), places=6)
        self.assertIsNone(report["minGapMM"])
        self.assertEqual(report["overlaps"], [])

    def test_world_placement_and_multiple_collisions(self):
        pts = [(0, 0, 0), (0, 5, 0), (0, 9, 0)]
        first = lead("one", pts, 3)
        second = lead("two", pts, 1, (2, 0, 0))
        tangent = check([first, second])
        self.assertEqual(tangent["minGapMM"], 0)
        self.assertIsNone(tangent["minRadiusMM"])
        self.assertFalse(tangent["overlaps"])
        third = lead("three", [(0, 1, 0), (1, 4, 0), (2, 7, 0)])
        report = check([first, second, third])
        self.assertEqual(report["minGapMM"], -2)
        self.assertEqual(report["closest"], ["one", "three"])
        self.assertEqual(len(report["overlaps"]), 2)
        self.assertEqual({p["gapMM"] for p in report["overlaps"]}, {-2, -1})

    def test_pruning_matches_unpruned_non_monotonic_paths(self):
        rng = random.Random(903)
        paths = {
            f"w{i}": [tuple(rng.uniform(-5, 5) for _ in range(3)) for _ in range(7)] for i in range(7)
        }
        leads = [lead(name, pts, 0.2) for name, pts in paths.items()]

        def segments(pts):
            return [(a, tuple(y - x for x, y in zip(a, b))) for a, b in zip(pts, pts[1:])]

        expected = {
            (a, b): min(_distance(*u, *v) for u in segments(paths[a]) for v in segments(paths[b])) - 0.2
            for a, b in combinations(paths, 2)
        }
        report = check(leads)
        found = {(r["first"], r["second"]): r["gapMM"] for r in report["overlaps"]}
        self.assertEqual(found, {k: round(v, 8) for k, v in expected.items() if v < 0})
        self.assertAlmostEqual(report["minGapMM"], min(expected.values()))

    def test_invalid_geometry(self):
        valid = [(0, 0, 0), (1, 2, 3)]
        for leads in (
            [lead("a", valid), lead("a", valid)],
            [lead("a", valid, -1)],
            [lead("a", valid, 1, (0, False, 0))],
            [lead("a", valid + [valid[1]])],
            [lead("a", valid + [valid[0]])],
        ):
            with self.assertRaises(ValueError):
                check(leads)

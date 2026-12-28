"""Insulated-wire geometry, jacket continuity, terminal alignment and CAD parity."""

from collections import Counter
from importlib.util import find_spec
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import geometry  # noqa: E402
import kit  # noqa: E402
import wire_sweep  # noqa: E402


def path():
    return [(0.9 * math.sin(i / 3), -1.7 * i, 0.9 * math.cos(i / 3)) for i in range(28)]


class WireSweepTests(unittest.TestCase):
    def test_transport_across_inflection(self):
        points = [(x, 0, math.sin(x / 5)) for x in range(36)]
        for t, x, y in wire_sweep.frames(points):
            for v in (t, x, y):
                self.assertAlmostEqual(math.hypot(*v), 1)
            self.assertAlmostEqual(sum(a * b for a, b in zip(t, x)), 0)
            self.assertGreater(x[2], 0.96)
            self.assertAlmostEqual(y[1], -1)
        # At a vertical terminal the fallback axis is non-degenerate.
        frame = wire_sweep.frames([[0, 0, 0], [0, 0, 4]])[0]
        self.assertEqual(frame, ((0, 0, 1), (1, 0, 0), (0, 1, 0)))

    def test_stripe_is_closed_without_duplicate_faces(self):
        for lod in range(3):
            plain, stripe = kit.Builder(), kit.Builder()
            wire_sweep.add(plain, path(), 2, "black", lod)
            wire_sweep.add(stripe, path(), 2, "black", lod, "gold")
            self.assertEqual(len(stripe.ops), 1)
            streams = list(stripe.meshes())
            self.assertEqual([s[0] for s in streams], ["black", "gold"])
            self.assertEqual(sum(len(s[2]) for s in streams), len(next(plain.meshes())[2]))
            edges = Counter()
            for _, pts, faces in streams:
                for tri in faces:
                    for i in range(3):
                        edges[pts[tri[i - 1]], pts[tri[i]]] += 1
            self.assertEqual(set(edges.values()), {1})
            self.assertTrue(all((b, a) in edges for a, b in edges))

    def test_material_buckets_and_transformed_endpoints(self):
        b = kit.Builder()
        wire_sweep.add(b, [(1, 3, 7), (1, -9, 7)], 2, "black", 2, stripe="black")
        b.reverse = True
        b.roll = 90
        streams = list(b.meshes())
        self.assertEqual(len(streams), 1)
        points = streams[0][1]
        self.assertEqual(geometry.extents(points), [[-8, -3, -2], [-6, 9, 0]])

    def test_malformed_centrelines(self):
        valid = [(0, 0, 0), (1, 1, 1)]
        for args in (
            ([], 1, "wire", 1),
            (valid, 0, "wire", 1),
            (valid, True, "wire", 1),
            (valid, 1, "wire", 3),
            (valid, 1, "wire", 1, 0),
            (valid + [(math.inf, 1, 0)], 1, "wire", 1),
            (valid + [valid[0]], 1, "wire", 1),
            (valid + [valid[-1]], 1, "wire", 1),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                wire_sweep.add(kit.Builder(), *args)

    @unittest.skipUnless(find_spec("cadquery"), "Requires CadQuery")
    def test_single_solid_and_mesh_bounds(self):
        for lod in range(3):
            b = kit.Builder()
            wire_sweep.add(b, path(), 1.8, "teal", lod, "gold")
            b.reverse = True
            b.roll = 90
            solid = b.cad()
            self.assertEqual(len(solid.Solids()), 1)
            self.assertTrue(solid.isValid())
            area = math.pi * 0.9**2
            length = sum(math.dist(a, b) for a, b in zip(path(), path()[1:]))
            self.assertAlmostEqual(solid.Volume() / (area * length), 1, delta=0.002)

"""Position, contact selection and solid regressions for removable cable proxies."""

from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import interference  # noqa: E402
import kit  # noqa: E402
from vehicle_harness import harness_parts, STYLES  # noqa: E402


def bank(key, count, **pose):
    part = dict(
        id="bank",
        at=[21, 5, 18],
        lod=2,
        shape=dict(type="component", kind="catalog", spec=key, **pose),
    )
    if count > 1:
        part["ports"] = [dict(id=f"p{i}") for i in range(count)]
    return [part]


class HarnessTests(unittest.TestCase):
    def test_partial_full_detached(self):
        parts = bank("vehicle_quad_berry", 4)
        original = deepcopy(parts)
        self.assertEqual(harness_parts(parts, []), [])
        closed = harness_parts(parts, ["p0", "p3"])
        self.assertEqual([p["id"] for p in closed], ["plug_p0", "plug_p3"])
        self.assertEqual([p["at"][::2] for p in closed], [[18.2, 20.8], [23.8, 15.2]])
        single = harness_parts(parts, ["p3"], gap=14)[0]
        self.assertAlmostEqual(single["at"][1], closed[1]["at"][1] - 14)
        self.assertEqual(parts, original)

    def test_mount_orientation_applies_once(self):
        for rear in (True, False):
            d = -1 if rear else 1
            for angle, (u, v) in enumerate([(-5, -1), (-1, 5), (5, 1), (1, -5)]):
                parts = bank("vehicle_pair_dual", 2, rear=rear, roll=90 * angle)
                plug = harness_parts(parts, ["p0"], gap=10)[0]
                self.assertEqual(plug["at"], [21 + d * u, 5 - d * 15.5, 18 + v])
                b = kit.component(plug["shape"], 2)
                self.assertEqual((b.reverse, b.roll), (rear, 90 * angle))
                self.assertAlmostEqual(max(d * y for _, pts, _ in b.meshes() for _, y, _ in pts), 0)

    def test_invalid_selection(self):
        parts = bank("vehicle_quad_berry", 4)
        for ids in [["p0", "p0"], ["unknown"], ["bank"], "p0", [None]]:
            with self.assertRaises(ValueError):
                harness_parts(parts, ids)
        for gap in [-1, float("inf"), True]:
            with self.assertRaises(ValueError):
                harness_parts(parts, ["p1"], gap=gap)
        with self.assertRaises(ValueError):
            harness_parts(parts + harness_parts(parts, ["p1"]), ["p1"])
        with self.assertRaises(ValueError):
            harness_parts(bank("mini_quad_z", 4), ["p0"])
        parts[0]["mating"] = [10] * 3
        with self.assertRaisesRegex(ValueError, "keepout"):
            harness_parts(parts, ["p0"])

    def test_extended_datum_and_shape(self):
        cases = [("vehicle_quad_brown", 4), ("vehicle_pair_dual", 2)]
        cases.extend((key, 1) for key in STYLES if key != "vehicle_pair_dual")
        for key, count in cases:
            mounts = bank(key, count, rear=True, roll=90)
            ids = ["bank" if count == 1 else "p0"]
            plug = harness_parts(mounts, ids, extended=True, gap=12)[0]
            short = harness_parts(mounts, ids, gap=12)[0]
            self.assertEqual(plug["at"], short["at"])
            for lod in (0, 1, 2):
                long_mesh = kit.component(plug["shape"], lod).meshes(False)
                tail = max(v[1] for _, pts, _ in long_mesh for v in pts)
                self.assertAlmostEqual(tail + plug["at"][1], 5 + 165 + 12)
        with self.assertRaises(ValueError):
            harness_parts(mounts, ids, extended=1)

    def test_shape_and_detail(self):
        shape = harness_parts(bank("vehicle_pair_dual", 2), ["p1"])[0]["shape"]
        for bad in [
            dict(rear=1),
            dict(roll=91),
            dict(unknown=True),
            dict(style="unknown"),
            dict(extended=1),
        ]:
            with self.assertRaises(ValueError):
                kit.component({**shape, **bad}, 2)
        self.assertFalse(any(op[-1] for op in kit.component(shape, 0).ops))
        self.assertTrue(any(op[-1] for op in kit.component(shape, 2).ops))

    @unittest.skipUnless(find_spec("cadquery"), "needs CadQuery")
    def test_full_mating_no_overlap(self):
        cases = [("vehicle_quad_blue", 4), ("vehicle_pair_dual", 2)]
        cases.extend((spec, 1) for spec in STYLES if STYLES[spec] != "pair")
        for key, count in cases:
            with self.subTest(key=key):
                mounts = bank(key, count, rear=True, roll=90)
                plugs = harness_parts(mounts, [p["id"] for p in mounts[0].get("ports", mounts)])
                self.assertEqual(len(plugs), count)
                self.assertTrue(
                    interference.inspect_component(kit.component(plugs[0]["shape"], 2))["ok"]
                )
                fit = interference.inspect_fit(mounts + [dict(p, lod=2) for p in plugs], ROOT)
                self.assertTrue(fit["ok"], fit["overlaps"])

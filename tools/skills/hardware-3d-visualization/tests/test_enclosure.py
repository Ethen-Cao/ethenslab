"""Rim continuity, stepped seats, blind sockets and continuous withdrawal checks."""

from copy import deepcopy
from importlib.util import find_spec
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import enclosure  # noqa: E402
import geometry  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402
import travel  # noqa: E402

STUDIO = ROOT / "assets/examples/studio"


def vertices(shape):
    if shape["type"] == "component":
        for _, points, _ in kit.component(shape, 2).meshes():
            yield from points
    else:
        yield from geometry.shape_mesh(shape, STUDIO)[0]


def volume(points, triangles):
    value = 0
    for i, j, k in triangles:
        x, y, z = points[i]
        a, b, c = points[j]
        d, e, f = points[k]
        value += x * (b * f - c * e) - y * (a * f - c * d) + z * (a * e - b * d)
    return value / 6


class EnclosureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files, parts, _ = project.load(STUDIO, strict=True)
        cls.groups = files["presentation"]["groups"]
        cls.parts = {p["id"]: p for p in parts}
        cls.bounds = {}
        for key, p in cls.parts.items():
            bounds = geometry.extents(vertices(p["shape"]))
            cls.bounds[key] = [[x + y for x, y in zip(point, p["at"])] for point in bounds]

    def test_nominal_corner_matches_both_adjacent_panels(self):
        for plate, front, rear, level in (
            ("tray", "fascia", "rear", 4),
            ("lid", "frontCover", "rearCover", 37),
        ):
            for sign, key in ((-1, front), (1, rear)):
                for uid in (plate, key):
                    part = self.parts[uid]
                    x0, y0, z0 = part["at"]
                    arc = {
                        (round(x + x0, 5), round(y + y0, 5))
                        for x, y, z in vertices(part["shape"])
                        if x + x0 >= 77 - 1e-6
                        and sign * (y + y0) >= 48 - 1e-6
                        and abs(z + z0 - level) < 1e-6
                    }
                    expected = {
                        (
                            round(77 + 3 * math.cos(i * math.pi / 16), 5),
                            round(sign * (48 + 3 * math.sin(i * math.pi / 16)), 5),
                        )
                        for i in range(9)
                    }
                    self.assertTrue(expected <= arc, (uid, expected - arc))
                    self.assertNotIn((80, 51 * sign), arc)

    def test_perimeter_and_fasteners(self):
        results = enclosure.checks(list(self.parts.values()), self.bounds)
        profiles = [r for r in results if r["type"] == "caseProfile"]
        self.assertEqual(sorted(p["reveal"] for p in profiles), [0, 0.32])
        screws = [r for r in results if r["type"] == "caseFastener"]
        self.assertEqual(len(screws), 10)
        self.assertEqual(
            {(s["engagement"], s["tipClearance"]) for s in screws}, {(5.6, 0.6), (4, 0.8), (2, 0.5)}
        )
        self.assertTrue(all(s["radialClearance"] > 0 for s in screws))

    def test_misregistered_rim_or_bad_seat(self):
        for key, data, error in (
            ("frontCover", dict(returnRadius=2), "XY return"),
            ("screw00", dict(head=4.25), "head outside seat"),
            ("bolt0", dict(length=10), "blind depth"),
            ("thermalFix00", dict(length=6), "engagement"),
            ("thermalFix01", dict(diameter=1.8), "shaft clearance"),
            ("thermalSleeve10", dict(height=2), "axial gap"),
        ):
            parts = deepcopy(self.parts)
            parts[key]["shape"].update(data)
            with self.subTest(part=key), self.assertRaisesRegex(ValueError, error):
                enclosure.checks(list(parts.values()), self.bounds)

    def test_guide_displacement_and_missing_fastener(self):
        parts = deepcopy(self.parts)
        parts["side0"]["shape"]["through"][0][0] += 0.2
        with self.assertRaisesRegex(ValueError, "coaxial"):
            enclosure.checks(list(parts.values()), self.bounds)
        items = [p for k, p in self.parts.items() if k != "thermalFix11"]
        with self.assertRaisesRegex(ValueError, "unused taps"):
            enclosure.checks(items, self.bounds)

    def test_false_clearances_and_drill_breakout(self):
        for key, data in (
            ("rail0", dict(seats=[[1.7, -39, 2.2, 4.2, 1.4]])),
            ("lid", dict(taps=[[20, 0, 1.8, 4.1]])),
            ("fascia", dict(seats=[[-53, 0, 2.2, 4.2, 1.4]])),
            ("skirt1", dict(frontTaps=[[0, 4, 1.95, 5]])),
            ("frontCover", dict(legends=[[77, 0, "A", 2]])),
            ("rail1", dict(bevel=True)),
        ):
            with self.subTest(part=key), self.assertRaises(ValueError):
                kit.component(dict(self.parts[key]["shape"], **data), 0)

    def test_exit_requires_coaxial_motion_and_clearance(self):
        items = list(self.parts.values())
        report = travel.vertical(self.groups, items, self.bounds)
        self.assertEqual(report["borePairs"], 8)
        groups = deepcopy(self.groups)
        for g in groups:
            g["offset"][2] = 0
        with self.assertRaisesRegex(ValueError, "does not withdraw"):
            travel.vertical(groups, items, self.bounds)
        bounds = deepcopy(self.bounds)
        bounds["screw00"][0][1] += 0.2
        with self.assertRaisesRegex(ValueError, "envelope"):
            travel.vertical(self.groups, items, bounds)
        parts = deepcopy(self.parts)
        parts["thermalFix00"]["at"][0] += 0.2
        with self.assertRaisesRegex(ValueError, "coaxial"):
            travel.vertical(self.groups, list(parts.values()), self.bounds)

    def test_only_the_individual_fitted_bore_can_overlap(self):
        items = list(self.parts.values()) + [dict(id="extra", group="base", shape={"type": "box"})]
        bounds = dict(self.bounds, extra=[[-78, -40, 19], [-77, -38, 20]])
        with self.assertRaisesRegex(ValueError, "travel.*extra"):
            travel.vertical(self.groups, items, bounds)
        items[-1]["group"] = "cover"
        with self.assertRaisesRegex(ValueError, "fastener obstruction"):
            enclosure.checks(items, bounds)

    def test_original_panel_stays_a_single_prism(self):
        s = dict(type="component", kind="panel", size=[80, 6, 24], openings=[], finish="alloy")
        legacy = kit.component(s, 2)
        self.assertEqual(len(legacy.ops), 1)
        self.assertAlmostEqual(sum(volume(p, t) for _, p, t in legacy.meshes()), 80 * 6 * 24)

    @unittest.skipUnless(find_spec("cadquery"), "requires CadQuery")
    def test_mesh_matches_step_including_holes_and_reveals(self):
        for key in (
            "tray",
            "lid",
            "fascia",
            "rear",
            "rail0",
            "skirt0",
            "screw00",
            "bolt0",
            "thermalFix00",
        ):
            with self.subTest(part=key):
                builder = kit.component(self.parts[key]["shape"], 2)
                numerical = sum(volume(p, t) for _, p, t in builder.meshes(include_ink=False))
                exact = builder.cad().Volume()
                # Turned parts retain smooth analytic circles in CAD and 32 facets in the mesh.
                tolerance = 0.007 if key.startswith(("screw", "bolt", "thermal")) else 1e-6
                self.assertAlmostEqual(numerical, exact, delta=exact * tolerance)


if __name__ == "__main__":
    unittest.main()

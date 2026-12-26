"""Regressions for the gateway datum planes and the optional joined solids."""

from collections import Counter
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardware  # noqa: E402
import installation  # noqa: E402
import integration  # noqa: E402
import mounting  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402


class Gateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = ROOT / "assets/examples/gateway"
        files, cls.parts, warnings = project.load(root, strict=True)
        cls.assembly = files["assembly"]
        cls.by_id = {p["id"]: p for p in cls.parts}
        report = {}
        with TemporaryDirectory() as tmp:
            scene = hardware.generate(root, files, cls.parts, warnings, Path(tmp), report)
        cls.rows = report["spatialChecks"]
        cls.bounds = {p["id"]: p["bounds"] for p in scene["parts"]}

    def test_mounts_and_mechanical_paths(self):
        counts = Counter(r["type"] for r in self.rows)
        for key, n in (
            ("mating", 6),
            ("edgeLink", 6),
            ("thermalStack", 1),
            ("installation", 25),
            ("caseFastener", 10),
        ):
            self.assertEqual(counts[key], n, key)
        self.assertEqual(
            {p["id"] for p in self.parts if p.get("mount") == "cameraBank"},
            {"jack1", "jack2", "jack3", "jack4"},
        )
        coverage = next(r for r in self.rows if r["type"] == "boardCoverage")
        self.assertEqual(len(coverage["sockets"]), 6)
        self.assertIn("serviceBank", coverage["sockets"])

    def test_rear_path_required(self):
        data = deepcopy(self.assembly)
        data["checks"] = [r for r in data["checks"] if r.get("socket") != "serviceBank"]
        with self.assertRaisesRegex(ValueError, "missing panel-to-board links.*serviceBank"):
            installation.verify(data, self.parts, self.bounds)
        data["installation"]["boardLinks"] = 1
        with self.assertRaisesRegex(ValueError, "must be boolean"):
            installation.verify(data, self.parts, self.bounds)

    def test_mount_planes_and_collision(self):
        for name, axis, shift, error in [
            ("flange0", 0, -0.1, "unsupported mounting wing"),
            ("badge", 2, 0.1, "unsupported lid feature"),
            ("bank1_01", 0, -5, "obstruction"),
            ("bank1_11", 0, 4.65, "covered through hole"),
        ]:
            with self.subTest(part=name):
                bounds = deepcopy(self.bounds)
                for end in bounds[name]:
                    end[axis] += shift
                with self.assertRaisesRegex(ValueError, error):
                    installation.verify(self.assembly, self.parts, bounds)

    def test_hollow_rim_alone_does_not_support_the_adapter(self):
        shell = self.by_id["ethernet"]
        bank = dict(shell, shape=mounting.full_shape(shell))
        plane = self.bounds["ethernet"][1][1]
        foot = integration._face(self.by_id["inner_ethernet"], 1, plane, "resin")
        self.assertTrue(integration._contains(integration._face(shell, 1, plane), foot))

        def supports(part):
            return any(integration._engages(foot, t) for t in integration._triangles(part, 1, plane))

        self.assertFalse(supports(shell))
        self.assertTrue(supports(bank))
        rectangle = [(0, 0), (4, 0), (4, 2), (0, 2)]
        self.assertFalse(integration._engages(rectangle, ((0, 0), (4, 0), (3, -1))))
        self.assertTrue(integration._engages(rectangle, ((0, 0), (4, 0), (3, 1))))

    def test_cover_must_carry_ribs(self):
        parts = deepcopy(self.parts)
        next(p for p in parts if p["id"] == "bank0_01")["group"] = "base"
        with self.assertRaisesRegex(ValueError, "mounting group mismatch"):
            installation.verify(self.assembly, parts, self.bounds)

    def test_invalid_recipe_options_at_all_detail_levels(self):
        for key, options in (
            ("badge", dict(text="TEST " * 27)),
            ("badge", dict(height=True)),
            ("badge", dict(height=12.76, text="A")),
            ("inner_service", dict(joint="press")),
            ("plate", dict(matchedDrills=1)),
        ):
            for lod in range(3):
                with self.subTest(key=key, lod=lod), self.assertRaises(ValueError):
                    kit.component(dict(self.by_id[key]["shape"], **options), lod)

    @unittest.skipUnless(find_spec("cadquery"), "CadQuery unavailable")
    def test_slope_touches_both_shoes_only_at_end_faces(self):
        for name in ("inner_serviceBank", "inner_ethernet"):
            for rise in (-1.2, 0, 1.2):
                shape = dict(self.by_id[name]["shape"], rise=rise)
                builder = kit.component(shape, 2)
                self.assertTrue(interference.inspect_component(builder)["ok"])
                a, b, web, *_ = [obj for op, obj in builder.entities()]
                for shoe in (a, b):
                    self.assertAlmostEqual(shoe.distance(web), 0)

    @unittest.skipUnless(find_spec("cadquery"), "CadQuery unavailable")
    def test_copper_sleeves_match_drills(self):
        parts = [self.by_id[k] for k in ("board0", "board1", "plate")]
        report = interference.inspect_assembly(parts)
        self.assertEqual(len(report["recipes"]), 3)
        self.assertTrue(all(r["ok"] for r in report["recipes"]))

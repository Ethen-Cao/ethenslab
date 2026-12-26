"""Turned contacts, polarised housing, legacy envelope and wide-path regressions."""

from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import kit  # noqa: E402
import privacy  # noqa: E402
import project  # noqa: E402


class ShroudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f, parts, _ = project.load(ROOT / "assets/examples/studio", strict=True)
        cls.mount = next(rule for rule in f["assembly"]["checks"] if rule["type"] == "quad")
        names = [cls.mount["part"], *cls.mount["contacts"]]
        cls.five = [next(p for p in parts if p["id"] == uid) for uid in names]

    def setUp(self):
        self.parts = deepcopy(self.five)
        self.bounds = {}

    def measure(self, lod):
        for row in self.parts:
            mesh = kit.component(row["shape"], lod).meshes()
            extents = geometry.extents(v for _, pts, _ in mesh for v in pts)
            self.bounds[row["id"]] = [[x + t for x, t in zip(q, row["at"])] for q in extents]

    def check(self, rules=None):
        return project.checks(
            {"checks": [self.mount] if rules is None else rules}, self.parts, self.bounds
        )

    def test_depth_across_lods_and_orientations(self):
        for reverse in (False, True):
            for row in self.parts:
                if reverse:
                    row["shape"]["rear"] = True
                    x, y, z = row["at"]
                    row["at"] = [-x, -y, z]
            for lod in range(3):
                self.measure(lod)
                result = self.check()[0]
                self.assertEqual(
                    (result["sleeveMm"], result["pinMm"], result["recessMm"], result["verticalGapMm"]),
                    (4.6, 0.64, 1.8, 4.4),
                )

    def test_catch_above_divider_and_gold_pin_below_lip(self):
        shell, contact = [kit.component(row["shape"], 2) for row in self.parts[:2]]
        ramp = next(op for op in shell.ops if op[4] == "x")
        carrier = kit.Builder()
        carrier.ops.append(ramp)
        lo, hi = geometry.extents(v for _, pts, _ in carrier.meshes() for v in pts)
        self.assertEqual(lo[2], 4.55)
        self.assertLess(hi[2], 8.04)
        self.assertGreater(lo[1], -7)
        self.assertLess(hi[1], -2.5)
        faces = {m: geometry.extents(pts) for m, pts, _ in contact.meshes()}
        self.assertLess(faces["turned"][0][1], faces["gold"][0][1])
        self.assertLess(faces["gold"][0][1], faces["dielectric"][0][1])
        self.assertLess(faces["dielectric"][1][0], 1.1)
        self.assertAlmostEqual(faces["gold"][1][0] * 2, 0.64)

    def test_mixed_or_unassigned_contacts_rejected(self):
        self.measure(2)
        for rules in ([], [self.mount] * 2):
            with self.assertRaisesRegex(ValueError, "quad assignment"):
                self.check(rules)
        self.parts[3]["shape"].pop("profile")
        with self.assertRaisesRegex(ValueError, "quad contact"):
            self.check()

    def test_protruding_contact_rejected(self):
        self.measure(2)
        self.bounds["jack1"][0][1] = -56.1
        with self.assertRaisesRegex(ValueError, "recessed"):
            self.check()

    def test_legacy_and_bad_profile(self):
        base = {"type": "component", "kind": "coax"}
        mesh = kit.component(base, 2).meshes()
        lo, high = geometry.extents(v for _, pts, _ in mesh for v in pts)
        self.assertEqual([round(b - a, 3) for a, b in zip(lo, high)], [8.75, 6.1, 8.75])
        for shape in [dict(base, profile="other"), dict(base, kind="rj45", profile="mini")]:
            with self.assertRaisesRegex(ValueError, "profile"):
                kit.component(shape, 2)

    @unittest.skipUnless(find_spec("cadquery"), "needs CadQuery")
    def test_brep_has_no_internal_overlap(self):
        # Distinct contacts are far apart. Verify one contact against every
        # constituent of the shroud plus all internal solid pairs.
        a, b = [kit.component(row["shape"], 2).cad() for row in self.parts[:2]]
        combined = [*a.Solids(), *b.translate((-6, -2.5, 4.5)).Solids()]
        for i, moving in enumerate(combined):
            for other in combined[:i]:
                self.assertLess(moving.intersect(other).Volume(), 1e-7)

    def test_wide_font_paths(self):
        for codec in ("utf-16le", "utf-16be"):
            for name in [
                r"C:\Users\unit-test\font.ttf",
                r"D:\example\font.ttf",
                r"\\sample\share\note.txt",
            ]:
                data = b"t" + name.encode(codec) + b"\0\0"
                self.assertTrue(privacy.markers(data, blend=True))
            self.assertFalse(privacy.markers("https://example.org/a".encode(codec), blend=True))

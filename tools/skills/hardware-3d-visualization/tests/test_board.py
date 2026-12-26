"""Model-space regression checks for the illustrative two-board stack."""

import importlib.util
from itertools import combinations
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
STUDIO = ROOT / "assets/examples/studio"
sys.path.insert(0, str(ROOT / "scripts"))
import board_parts  # noqa: E402
import enclosure  # noqa: E402
import geometry  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402


def local_meshes(part, lod):
    shape = part["shape"]
    if shape["type"] == "component":
        yield from kit.component(shape, lod).meshes()
    else:
        yield (part["material"], *geometry.shape_mesh(shape, STUDIO))


def envelopes(parts, lod):
    bounds = {}
    for uid, part in parts.items():
        local = geometry.extents(v for _, pts, _ in local_meshes(part, lod) for v in pts)
        bounds[uid] = [[round(a + b, 6) for a, b in zip(vertex, part["at"])] for vertex in local]
    return bounds


class BoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files, parts, _ = project.load(STUDIO)
        cls.assembly = files["assembly"]
        cls.all_parts = {p["id"]: p for p in parts}
        cls.items = {p["id"]: p for p in parts if p["group"] in ("capture", "compute", "thermal")}
        cls.supports = {p["id"]: p for p in parts if p["id"].startswith("post") or p["id"] == "lid"}
        cls.bounds = envelopes({**cls.items, **cls.supports}, 2)

    def test_detail_preserves_contacts_and_separation(self):
        parts = {**self.items, **self.supports}
        for lod in (0, 1, 2):
            with self.subTest(lod=lod):
                bounds = envelopes(parts, lod)
                self.assertEqual(bounds, self.bounds)
                complete = envelopes(self.all_parts, lod)
                project.checks(self.assembly, list(self.all_parts.values()), complete)
        bolts, _ = enclosure.fastener_checks(list(self.all_parts.values()), complete)
        allowed = {
            frozenset([row["part"], f])
            for row in bolts
            if row["part"] in self.items
            for f in row["path"]
        }
        self.assertEqual(len(allowed), 12)
        for (i, (a, b)), (j, (c, d)) in combinations(self.bounds.items(), 2):
            overlap = [min(v, w) - max(x, y) for x, y, v, w in zip(a, c, b, d)]
            if {i, j} == {"can", "shieldDevice"}:
                # Verify the package is inside the open-bottom vented sheet, not its walls.
                lo, hi = self.bounds["shieldDevice"]
                ca, cb = self.bounds["can"]
                self.assertGreaterEqual(lo[2], ca[2])
                self.assertLess(hi[2], ca[2] + 2.28)
                self.assertTrue(all(lo[k] > ca[k] + 0.23 and hi[k] < cb[k] - 0.23 for k in (0, 1)))
            elif frozenset([i, j]) not in allowed:
                self.assertLessEqual(min(overlap), 1e-5, f"{i} into {j}")
        self.assertEqual(self.bounds["spacer00"][0][2], 12.6)
        self.assertEqual(self.bounds["spacer00"][1][2], 25)
        self.assertEqual(self.bounds["topPad"][1][2], 37)

    def test_mating_faces(self):
        for lod in (0, 1, 2):
            for i, side in enumerate([1, 0]):
                part = self.items["header" + str(i)]
                materials = {m: geometry.extents(pts) for m, pts, _ in local_meshes(part, lod)}
                self.assertAlmostEqual(materials["gold"][side][2] + part["at"][2], 18.8)
                self.assertAlmostEqual(materials["solder"][1 - side][2] + part["at"][2], (12.6, 25)[i])

    def test_reversed_or_mismatched_connectors(self):
        a, b = self.items["header0"], self.items["header1"]
        for changes in [dict(face="up"), dict(pitch=1.9), dict(count=24)]:
            with self.assertRaisesRegex(ValueError, "mezzanine"):
                board_parts.check_contact(a, dict(b, shape=dict(b["shape"], **changes)))

    def test_shifted_drill_does_not_match_pillar(self):
        board = self.items["board0"]
        shifted = dict(board, at=[0, 1.2, 11.8])
        with self.assertRaisesRegex(ValueError, "mounting hole"):
            board_parts.check_contact(self.supports["post00"], shifted)

    def test_invalid_component_fields(self):
        examples = [
            ("board0", dict(holes=[[0, 0, 3], [1, 0, 3]])),
            ("board0", dict(holes=[[69, 36, 3.9]])),
            ("board1", dict(finish="unknown")),
            ("deserializer", dict(style="custom")),
            ("deserializer", dict(mark="!")),
            ("header0", dict(count=True)),
            ("header1", dict(face="left")),
            ("ac0", dict(pitch=0.4)),
            ("spacer00", dict(height=float("inf"))),
            ("plate", dict(unknown=1)),
        ]
        for key, fields in examples:
            with self.subTest(key=key, fields=fields), self.assertRaises(ValueError):
                kit.component(dict(self.items[key]["shape"], **fields), 1)

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "optional CadQuery environment")
    def test_drills_really_pass_through_cad(self):
        for name in ["board0", "board1", "plate"]:
            shape = self.items[name]["shape"]
            part = kit.component(shape, 2).cad()
            self.assertTrue(part.isValid())
            for x, y, d in shape["holes"]:
                for z in (0, shape["size"][2] / 2 - 0.03):
                    self.assertFalse(any(s.isInside((x, y, z)) for s in part.Solids()))
                    self.assertTrue(any(s.isInside((x + d / 2 + 0.35, y, z)) for s in part.Solids()))

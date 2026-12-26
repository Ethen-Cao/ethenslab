"""Contact surfaces, plated drill exclusions, and shield cavity regressions."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import integration  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402

STUDIO = ROOT / "assets/examples/studio"


def envelope(part):
    shape = part["shape"]
    if shape["type"] == "component":
        vertices = (v for _, pts, _ in kit.component(shape, 2).meshes() for v in pts)
    else:
        vertices = geometry.shape_mesh(shape, STUDIO)[0]
    return [[x + t for x, t in zip(point, part["at"])] for point in geometry.extents(vertices)]


class SurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files, parts, _ = project.load(STUDIO, strict=True)
        cls.assembly = files["assembly"]
        cls.original = {part["id"]: part for part in parts}
        cls.original_bounds = {k: envelope(part) for k, part in cls.original.items()}
        cls.stack = next(rule for rule in cls.assembly["checks"] if rule["type"] == "thermalStack")
        cls.links = {
            rule["socket"]: rule for rule in cls.assembly["checks"] if rule["type"] == "edgeLink"
        }

    def setUp(self):
        self.parts = deepcopy(self.original)
        self.bounds = deepcopy(self.original_bounds)

    def change(self, key, **fields):
        self.parts[key]["shape"].update(fields)
        self.bounds[key] = envelope(self.parts[key])

    def test_complete_packaging(self):
        rows = integration.checks(self.assembly, list(self.parts.values()), self.bounds)
        self.assertEqual({row["socket"] for row in rows if row["type"] == "edgeLink"}, set(self.links))
        self.assertEqual(len(self.links), 7)
        self.assertEqual(
            next(row["planesMM"] for row in rows if row["type"] == "thermalStack"),
            [30.2, 31.4, 34.4, 37],
        )

    def test_pad_overhangs_raised_landing_inside_full_cap_envelope(self):
        self.change("pad", size=[21, 21, 1.2])
        with self.assertRaisesRegex(ValueError, "pad overhang"):
            integration.thermal(self.stack, self.parts, self.bounds)

    def test_envelope_cannot_replace_real_contact_face(self):
        self.bounds["ihs"][1][2] += 0.1
        self.bounds["pad"][0][2] += 0.1
        with self.assertRaisesRegex(ValueError, "missing bearing face"):
            integration.thermal(self.stack, self.parts, self.bounds)

    def test_holes_in_contact_patch(self):
        for key, field in (("plate", "holes"), ("lid", "taps"), ("lid", "through")):
            with self.subTest(key=key, field=field):
                ids = deepcopy(self.original)
                ids[key]["shape"][field][0][:2] = [0, 0]
                with self.assertRaisesRegex(ValueError, "contact crosses hole"):
                    integration.thermal(self.stack, ids, self.bounds)

    def test_only_open_side_of_blind_bore_excludes_support(self):
        lid = self.parts["lid"]
        lid["shape"]["taps"][0][:2] = [0, 0]
        patch = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        integration._support(lid, patch, 41, True, "test")
        with self.assertRaisesRegex(ValueError, "contact crosses hole"):
            integration._support(lid, patch, 37, False, "test")

    def test_thermal_pad_role_is_required(self):
        self.parts["pad"]["material"] = "nickel"
        with self.assertRaisesRegex(ValueError, "one thermal pad"):
            integration.thermal(self.stack, self.parts, self.bounds)

    def test_tail_inside_flange_but_outside_round_barrel(self):
        for key in ("inner_power", "edge_power"):
            self.change(key, width=14)
        with self.assertRaisesRegex(ValueError, "tail misses housing"):
            integration.edge(self.links["power"], self.parts, self.bounds)

    def test_usb_tail_center_inside_but_shoe_crosses_lip(self):
        self.change("inner_usb0", rise=-1.1)
        with self.assertRaisesRegex(ValueError, "tail misses housing"):
            integration.edge(self.links["usb0"], self.parts, self.bounds)

    def test_receiver_cannot_sit_on_plated_hole(self):
        self.parts["board0"]["shape"]["holes"].append([-53, -37, 1.2])
        with self.assertRaisesRegex(ValueError, "contact crosses hole"):
            integration.edge(self.links["quad"], self.parts, self.bounds)

    def test_shielded_device_is_seated_clear_of_rim_and_roof(self):
        parts = [self.parts["can"], self.parts["shieldDevice"]]
        integration.checks({}, parts, self.bounds)
        for offset in ([3.8, 0, 0], [0, 1.5, 0], [3.7, 1.3, 0], [0, 0, 1], [0, 0, 0.2]):
            bounds = deepcopy(self.bounds)
            bounds["shieldDevice"] = [
                [a + b for a, b in zip(point, offset)] for point in self.bounds["shieldDevice"]
            ]
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "interferes"):
                integration.checks({}, parts, bounds)


if __name__ == "__main__":
    unittest.main()

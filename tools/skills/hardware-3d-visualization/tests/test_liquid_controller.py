"""Cross-check the perimeter generator, component contracts and complete demo."""

from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import geometry  # noqa: E402
import hardware  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
import liquid_demo  # noqa: E402
import mechanical_demo  # noqa: E402
import project  # noqa: E402


PLATE = dict(
    type="component",
    kind="profilePlate",
    outline=[[0, 0, 4], [50, 0, 0], [50, 20, 3], [24, 20, 3], [24, 38, 4], [0, 38, 4]],
    tiers=[[0, 5, 0.6], [1, 2, 0.3]],
)


class ProfileTests(unittest.TestCase):
    def test_concave_outline_winding_and_level_datum(self):
        for lod in range(3):
            plate = kit.component(PLATE, lod)
            self.assertEqual(
                list(plate.meshes()),
                list(kit.component(dict(PLATE, outline=PLATE["outline"][::-1]), lod).meshes()),
            )
            self.assertEqual(
                geometry.extents(p for _, vertices, _ in plate.meshes() for p in vertices),
                [[0, 0, 0], [50, 38, 7]],
            )
            self.assertEqual(len(plate.ops), 4)

    def test_bad_corners_and_tiers(self):
        for bad in (
            dict(outline=[[0, 0, 0], [6, 5, 0], [1, 6, 0], [7, 0, 0]]),
            dict(outline=[[0, 0, 0], [6, 0, 0], [6, 0, 0], [0, 5, 0]]),
            dict(outline=[[0, 0, 5], [6, 0, 4], [6, 6, 0], [0, 6, 0]]),
            dict(outline=[[0, 0, -1], [6, 0, 1], [0, 5, 0]]),
            dict(tiers=[[0, 1, 1]]),
            dict(tiers=[[1, 3, 0]]),
            dict(tiers=[[0, 1, 0.25], [0.2, 2, 0]]),
            dict(tiers=[[0, 2, 0], [3, 2, 0]]),
            dict(tiers=[[0, float("nan"), 0]]),
            dict(finish=[]),
            dict(typo=1),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kit.component(dict(PLATE, **bad), 1)

    @unittest.skipUnless(find_spec("cadquery"), "CadQuery")
    def test_cad_matches_mesh_including_reentrant_corner(self):
        builder = kit.component(PLATE, 2)
        self.assertTrue(interference.inspect_component(builder)["ok"])
        volume = 0
        for _, points, triangles in builder.meshes():
            for i, j, k in triangles:
                x, y, z = points[i]
                a, b, c = points[j]
                u, v, w = points[k]
                volume += x * (b * w - c * v) + y * (c * u - a * w) + z * (a * v - b * u)
        self.assertAlmostEqual(volume / 6, builder.cad().Volume(), places=5)


class LiquidStudyTests(unittest.TestCase):
    def test_native_project_has_no_invented_signal_assignments(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "model"
            mechanical_demo.write(root, liquid_demo.documents())
            files, parts, warnings = project.load(root, strict=True)
            report = {}
            scene = hardware.generate(root, files, parts, warnings, Path(tmp), report)
            self.assertTrue(scene["concept"])
            self.assertEqual(scene["channels"], [])
            self.assertEqual(len(scene["interfaces"]), 31)
            cuts = [c for c in report["spatialChecks"] if c["type"] == "aperture"]
            self.assertEqual(len(cuts), 13)
            self.assertTrue(all(c["minEdge"] > 0 for c in cuts))
            self.assertEqual({v["id"] for v in scene["views"]}, {"assembly", "panel", "coolant"})
            recipe = hardware.static_recipe(parts)
            self.assertTrue({"case_fittings", "profile_plate", "split_panel"} <= recipe.keys())
            self.assertNotIn("air_cooling", recipe)
            self.assertNotIn(
                "split_panel",
                hardware.static_recipe([{"shape": {"kind": "panel", "type": "component"}}]),
            )

    def test_port_seats_reach_flat_lands(self):
        items = {p["id"]: p for p in liquid_demo.documents()["assembly"]["parts"]}
        plate = items["jacket"]
        outline = plate["shape"]["outline"]
        _, h, b = plate["shape"]["tiers"][0]
        for key in ("neck1", "neck2"):
            neck = items[key]
            x, y, z = neck["at"]
            r = neck["shape"]["seat"] / 2
            base = plate["at"][2]
            self.assertLessEqual(base, z - r)
            self.assertLessEqual(z + r, base + h - b)
            self.assertEqual(neck["group"], plate["group"])
            self.assertTrue(
                any(
                    a[0] == x == c[0] and a[1] + a[2] <= y - r and y + r <= c[1] - c[2]
                    for a, c in zip(outline, outline[1:])
                )
            )

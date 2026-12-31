"""Regression checks for industrial profiles and their removable covers."""

from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import extrusion  # noqa: E402
import camera_check  # noqa: E402
import geometry  # noqa: E402
import hardware  # noqa: E402
import industrial_demo  # noqa: E402
import kit  # noqa: E402
import mechanical_demo  # noqa: E402
import project  # noqa: E402


class ExtrusionTests(unittest.TestCase):
    def setUp(self):
        self.model = industrial_demo.documents()
        self.parts = {p["id"]: p for p in self.model["assembly"]["parts"]}
        self.shape = self.parts["chassis"]["shape"]
        self.ids = self.model["assembly"]["checks"][0]["parts"]

    def test_full_profile_datum_and_straight_fins(self):
        for lod in range(3):
            for amplitude in (0, 0.32):
                profile = dict(self.shape, top=[14, 1.65, amplitude])
                body = kit.component(profile, lod)
                points = (v for _, vertices, _ in body.meshes() for v in vertices)
                self.assertEqual(geometry.extents(points), [[-99.8, -72, -25], [99.8, 72, 37]])
                self.assertEqual(len(body.ops), 1)

    def test_projection_uses_actual_outer_fins_and_panel_offsets(self):
        pres = self.model["presentation"]
        self.assertEqual(pres["camera"]["yaw"], 0)
        self.assertEqual(pres["views"][0]["yaw"], 0)
        datum = extrusion.projection_datum(self.parts, self.ids)
        lo, hi = datum["bounds"]
        self.assertAlmostEqual(hi[0], 72.5 - (72.5 - 7.1) / 28)
        self.assertEqual(lo, [-hi[0], 3, 50])
        self.assertEqual(hi[1:], [147, 62])
        model = dict(groups=pres["groups"], projectionDatum=datum)

        def camera():
            return camera_check.measure(
                model, "exploded", "PERSP", (0, 1, 0), lambda p: (p[0] / (500 + p[1]), p[2])
            )

        self.assertEqual(camera()["planesYmm"], [-70, 3, 147, 220])
        pres["groups"][1]["offset"][1] = 70
        with self.assertRaisesRegex(ValueError, "panel offsets"):
            camera()

    def test_degenerate_and_intersecting_sections_fail_before_meshing(self):
        for overrides in (
            dict(land=2),
            dict(wall=0),
            dict(top=[14, 2, 2]),
            dict(side=[32, 7.8, 0.7]),
            dict(side=[4, 0.1, 5]),
            dict(top=[True, 1, 0]),
            dict(spine=[14, 14, 1]),
            dict(endProfile=dict(rise=40, shoulder=7, flare=2)),
            dict(bores=[[86, -21, 3.2], [87, -21, 3.2]]),
            dict(bores=[[80, 19, 3.2]]),
            dict(guides=[[14, 2, 3]]),
            dict(guides=[[0, 2, 3], [5, 2, 3]]),
            dict(top=[2, 1, float("nan")]),
            dict(extra=True),
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                kit.component(dict(self.shape, **overrides), 2)

    def test_plate_pattern_profile_and_plane_are_independent_checks(self):
        self.assertEqual(extrusion.check(self.parts, self.ids)["boresPerFace"], 4)
        for key in ("frontPanel", "backPanel"):
            parts = deepcopy(self.parts)
            p = parts[key]
            p["at"][1] += 0.3
            with self.assertRaisesRegex(ValueError, "datum"):
                extrusion.check(parts, self.ids)
            p["at"][1] -= 0.3
            p["shape"]["endProfile"] = dict(self.shape["endProfile"], flare=4)
            with self.assertRaisesRegex(ValueError, "does not match"):
                extrusion.check(parts, self.ids)
            p["shape"]["endProfile"] = self.shape["endProfile"]
            p["shape"]["openings"][-1]["cut"][0] -= 0.2
            with self.assertRaisesRegex(ValueError, "screw pattern"):
                extrusion.check(parts, self.ids)
        with self.assertRaisesRegex(ValueError, "does not match"):
            extrusion.check(self.parts, [self.ids[0], *self.ids[:0:-1]])

    def test_optional_fittings_change_the_directory_only_for_sockets(self):
        for state, expected in (("empty", 7), ("capped", 7), ("sma", 11)):
            with self.subTest(state=state), TemporaryDirectory() as temp:
                root = Path(temp) / "model"
                mechanical_demo.write(
                    root, industrial_demo.documents(state, mount=state != "empty", depth=122)
                )
                files, parts, warnings = project.load(root, strict=True)
                report = {}
                scene = hardware.generate(root, files, parts, warnings, Path(temp), report)
                self.assertEqual(scene["projectionDatum"]["ends"], [["front", 0], ["back", 122]])
                self.assertTrue(scene["concept"])
                self.assertEqual(scene["channels"], [])
                self.assertEqual(len(scene["interfaces"]), expected)
                self.assertEqual(
                    [p["mark"] for p in scene["interfaces"][:7]],
                    ["SIM", "LAN1", "LAN2", "UART2", "HDMI", "DC_IN", "Type-C"],
                )
                self.assertEqual({v["id"] for v in scene["views"]}, {"assembly", "panel", "pinout"})
                self.assertEqual(report["spatialChecks"][-1]["boresPerFace"], 4)
                self.assertTrue(
                    {"extrusion", "ipc_mounting", "panel_ink"} <= hardware.static_recipe(parts).keys()
                )
                self.assertEqual("mountPlate" in {p["id"] for p in parts}, state != "empty")
                panel = next(p["shape"] for p in parts if p["id"] == "frontPanel")
                cuts = [
                    o["cut"]
                    for o in panel["openings"]
                    if o.get("feature") == "reserved" or o.get("mate", "").startswith("rf")
                ]
                self.assertEqual(cuts, [[x, -10, 6.5] for x in (46.5, 59.2, 72, 84.5)])

    @unittest.skipUnless(find_spec("cadquery"), "CadQuery")
    def test_one_hollow_solid_with_through_bores_and_board_guides(self):
        body = kit.component(self.shape, 1).cad()
        self.assertEqual(len(body.Solids()), 1)
        solid = body.Solids()[0]
        for y in [-71, 0, 71]:
            for x, z in ((0, 0), (86, 20), (-86, -21), (88, -1), (88, 8)):
                self.assertFalse(solid.isInside((x, y, z)))
            for x, z in ((87, -3), (87, 6), (-87, 22), (0, 30), (0, -24)):
                self.assertTrue(solid.isInside((x, y, z)))

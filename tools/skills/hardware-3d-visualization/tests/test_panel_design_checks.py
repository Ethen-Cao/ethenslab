"""Tests for v2.3 panel design lint, board support, envelopes, keyed headers and rear oblique checks."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import camera_check  # noqa: E402
import catalog  # noqa: E402
import interference  # noqa: E402
import interfaces  # noqa: E402
import mounting  # noqa: E402
import panel_lint  # noqa: E402
import project  # noqa: E402
from view_config import framing  # noqa: E402


class PanelLintAndAllocationsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.parts, _ = project.load(ROOT / "assets/examples/gateway", strict=True)
        cls.ids = {p["id"]: p for p in cls.parts}

    def setUp(self):
        self.data = deepcopy(self.files)
        self.parts = deepcopy(self.parts)
        self.ids_map = {p["id"]: p for p in self.parts}
        self.sources = {s["id"]: s for s in self.data["requirements"]["sources"]}

    def test_rejects_internal_architecture_jargon_on_external_panel(self):
        front = self.ids_map["frontCover"]
        front["shape"]["legends"].append([0, 12, "SOC / SWITCH / MCU", 2.0])
        with self.assertRaisesRegex(ValueError, "internal architecture"):
            panel_lint.audit_panels(self.data, self.parts)

    def test_rejects_internal_bus_on_external_coax_and_dp(self):
        with self.assertRaisesRegex(ValueError, "external coax"):
            panel_lint.check_mark_layers("mini_quad_z", "CAM 1-4 CSI", "test")
        with self.assertRaisesRegex(ValueError, "external display"):
            panel_lint.check_mark_layers("dp", "EDP 1.4", "test")
        # Verified source or clean external names are accepted.
        panel_lint.check_mark_layers("dp", "DP 1.4", "test")
        panel_lint.check_mark_layers("dp", "EDP 1.4", "test", verified=True)
        panel_lint.check_mark_layers("mini_quad_z", "CAM 1-4", "test")

    def test_flags_redundant_group_and_child_legends(self):
        front = self.ids_map["frontCover"]
        front["shape"]["legends"] = [
            [0, 12, "RF FAKRA RESERVED", 2.0],
            [-20, -6, "FAKRA 1", 1.8],
            [0, -6, "FAKRA 2", 1.8],
            [20, -6, "FAKRA 3", 1.8],
        ]
        findings = panel_lint.audit_panels(self.data, self.parts)
        redundant = [f for f in findings if f["kind"] == "redundantLegend"]
        self.assertEqual(len(redundant), 1)
        self.assertEqual(redundant[0]["token"], "FAKRA")

        # Removing redundant word from children clears the warning.
        front["shape"]["legends"] = [
            [0, 12, "RF FAKRA RESERVED", 2.0],
            [-20, -6, "1", 1.8],
            [0, -6, "2", 1.8],
            [20, -6, "3", 1.8],
        ]
        findings = panel_lint.audit_panels(self.data, self.parts)
        self.assertFalse([f for f in findings if f["kind"] == "redundantLegend"])

    def test_flags_internal_silkscreen_conflict_with_open_items(self):
        self.data["requirements"]["openItems"].append("Confirm camera protocol (GMSL2 vs FPD-Link).")
        self.parts.append(
            dict(
                id="legacySilk",
                group="capture",
                at=[0, 0, 10],
                shape=dict(type="component", kind="silkscreen", text="GMSL2 FRONT", height=2.0),
            )
        )
        findings = panel_lint.audit_panels(self.data, self.parts)
        conflicts = [f for f in findings if f["kind"] == "internalSilkscreenConflict"]
        self.assertEqual(len(conflicts), 1)
        self.assertIn("GMSL2", conflicts[0]["tokens"])

    def test_poka_yoke_warns_for_unkeyed_and_passes_for_keyed_ecu64(self):
        mock_parts = {
            "h1": dict(id="h1", shape=dict(type="component", kind="catalog", spec="ecu_64", rear=True)),
            "h2": dict(id="h2", shape=dict(type="component", kind="catalog", spec="ecu_64", rear=True)),
        }
        mock_files = dict(
            requirements=dict(openItems=[]),
            mapping=dict(
                interfaces=[
                    dict(part="h1", ref="J1", spec="ecu_64", protocol="CAN FD", role="CAN 1-17"),
                    dict(part="h2", ref="J2", spec="ecu_64", protocol="ADC / GPIO", role="Signal IO"),
                ]
            ),
        )
        findings = panel_lint._check_poka_yoke(mock_files, mock_parts, panel_lint.rules())
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["kind"], "pokaYoke")

        # Distinct keyed specs (ecu_64_a, ecu_64_b) clear the poka-yoke warning.
        mock_parts["h1"]["shape"]["spec"] = "ecu_64_a"
        mock_parts["h2"]["shape"]["spec"] = "ecu_64_b"
        mock_files["mapping"]["interfaces"][0]["spec"] = "ecu_64_a"
        mock_files["mapping"]["interfaces"][1]["spec"] = "ecu_64_b"
        self.assertEqual(panel_lint._check_poka_yoke(mock_files, mock_parts, panel_lint.rules()), [])

    def test_multi_route_allocations_and_pin_capacity(self):
        rows = self.data["mapping"]["interfaces"]
        # lan1 sits on route ["link", "net1"] -> host -> switch -> uplink
        lan1 = next(r for r in rows if r["part"] == "lan1")
        lan1["allocations"] = [dict(source="switch", bus="ETH", count=1, reserved=1)]
        svc = next(r for r in rows if r["part"] == "service")
        svc["reserved"] = True
        svc["allocations"] = [dict(source="host", bus="USB", count=1, reserved=1, pins=12)]
        resolved = interfaces.resolve(self.data, self.ids_map, self.sources)
        svc_pub = next(e for e in resolved if e["part"] == "service")
        self.assertTrue(svc_pub["reserved"])
        budgets = interfaces.channel_budgets(self.data)
        self.assertEqual(budgets["ETH"]["totalActive"], 1)
        self.assertEqual(budgets["USB"]["totalReserved"], 1)

        # Misattributed source ("des" is not on lan1's route ["link", "net1"]) must fail.
        lan1["allocations"] = [dict(source="des", bus="ETH", count=1)]
        with self.assertRaisesRegex(ValueError, "not on the interface route"):
            interfaces.resolve(self.data, self.ids_map, self.sources)
        lan1.pop("allocations")

        # Multi-route header carrying one unique route + one shared route requires aggregate=True.
        lan1["routes"] = [["link", "net1"], ["link", "net2"]]
        lan1.pop("route")
        lan1["aggregate"] = True
        lan2 = next(r for r in rows if r["part"] == "lan2")
        lan2["aggregate"] = True
        interfaces.resolve(self.data, self.ids_map, self.sources)

        # Exceeding physical pin capacity (24 pins on usb_c_24) must fail.
        svc["allocations"] = [dict(source="host", bus="USB", count=2, pins=25)]
        with self.assertRaisesRegex(ValueError, "exceed usb_c_24 capacity"):
            interfaces.resolve(self.data, self.ids_map, self.sources)

    def test_keyed_ecu64_specs_build_and_have_distinct_geometry(self):
        for spec in ("ecu_64_a", "ecu_64_b", "ecu_64_c", "ecu_64_d"):
            row = catalog.check_one(spec, cad=False)
            self.assertEqual(row["checkedPoses"], 24)
            self.assertAlmostEqual(row["minEdge"], 0.2)


class BoardSupportBleedAndEnvelopeTests(unittest.TestCase):
    def test_board_support_and_cutout_bleed_detection(self):
        parts = [
            dict(
                id="rearPlate",
                group="rear",
                at=[0, 50, 40],
                shape=dict(
                    type="component",
                    kind="panel",
                    size=[160, 4, 70],
                    rear=True,
                    finish="face",
                    openings=[dict(mate="hdr", cut=[0, 0, 46.4, 15.4])],
                ),
            ),
            dict(
                id="hdr",
                group="rear",
                at=[0, 52, 40],
                shape=dict(type="component", kind="catalog", spec="ecu_64_a", rear=True),
            ),
            dict(
                id="postBad",
                group="rear",
                at=[22, 46, 46],
                shape=dict(type="cylinder", diameter=6, height=4, axis="y"),
            ),
        ]
        bounds = {
            "rearPlate": [[-80, 48, 5], [80, 52, 75]],
            "hdr": [[-25, 43, 31], [25, 63, 49]],
            "postBad": [[19, 44, 43], [25, 48, 49]],
        }
        rows = []
        bs = mounting.check_board_support(dict(checks=[]), parts, bounds, rows)
        self.assertEqual(bs["unsupported"], ["hdr"])
        bleeds = mounting.check_cutout_bleed(parts, bounds, rows)
        self.assertEqual(len(bleeds), 1)
        self.assertEqual(bleeds[0]["part"], "postBad")

        # Add a supporting carrier PCB behind hdr and move standoff outside cutout -> both clear.
        parts.append(
            dict(id="carrier", group="rear", at=[0, 43, 40], shape=dict(type="box", size=[60, 1.6, 30]))
        )
        bounds["carrier"] = [[-30, 42.2, 25], [30, 43.8, 55]]
        bounds["postBad"] = [[28, 44, 52], [34, 48, 58]]
        rows2 = []
        bs2 = mounting.check_board_support(dict(checks=[]), parts, bounds, rows2)
        self.assertEqual(bs2["unsupported"], [])
        self.assertEqual(bs2["supported"]["hdr"], "carrier")
        self.assertEqual(mounting.check_cutout_bleed(parts, bounds, rows2), [])

        # Envelopes report body, overall (with protruding header), and mated bounds.
        rows2.append(dict(type="mating", part="hdr", bounds=[[-27.5, 63, 31], [27.5, 91, 49]]))
        env = project.envelopes(parts, bounds, rows2)
        self.assertEqual(env["bodyEnvelope"]["sizeMM"], [160.0, 4.0, 70.0])
        self.assertGreater(env["overallEnvelope"]["sizeMM"][1], env["bodyEnvelope"]["sizeMM"][1])
        self.assertGreater(env["matedEnvelope"]["sizeMM"][1], env["overallEnvelope"]["sizeMM"][1])


class RearObliqueCameraTests(unittest.TestCase):
    def setUp(self):
        self.model = dict(
            groups=[dict(id="box", bounds=[[-100, -80, 0], [100, 80, 60]], offset=[0, 0, 0])]
        )

    def test_rear_oblique_framing_and_perspective(self):
        self.assertEqual(framing(dict(id="rear_oblique")), "rear_oblique")
        self.assertEqual(framing(dict(id="rear_quarter")), "rear_oblique")
        self.assertEqual(framing(dict(id="rear_quarter", framing="oblique")), "oblique")

        # From +Y looking toward -Y, +Y (+80) is nearer (larger) and -Y (-80) is farther (smaller),
        # and screen X increases toward -X.
        def rear_pinhole(p):
            x, y, z = p
            depth = 800 - y
            return -x * 800 / depth, z * 800 / depth

        report = camera_check.measure(self.model, "rear_oblique", "PERSP", (0, -1, 0), rear_pinhole)
        self.assertEqual(report["planesYmm"], [80, -80])
        self.assertAlmostEqual(report["frontRearRatio"], 880 / 720)
        # Oblique also accepts +Y side.
        rep2 = camera_check.measure(self.model, "oblique", "PERSP", (0, -1, 0), rear_pinhole)
        self.assertEqual(rep2["planesYmm"], [80, -80])
        # rear_oblique rejects -Y facing camera.
        with self.assertRaisesRegex(ValueError, r"\+Y"):
            camera_check.measure(self.model, "rear_oblique", "PERSP", (0, 1, 0), rear_pinhole)


class ExtrudedVoidPruningTests(unittest.TestCase):
    def test_extruded_void_bounds_and_cad_fit(self):
        shell = dict(
            id="chassis",
            at=[0, 0, 40],
            shape=dict(
                type="component",
                kind="extrudedEnclosure",
                finish="anodized",
                size=[200, 120, 80],
                wall=4,
                land=12,
                endProfile=dict(rise=10, shoulder=7, flare=4),
                top=[14, 1.6, 0.3],
                side=[8, 6, 1.2],
                spine=[16, 5, 1.8],
                bores=[[-94, -34, 3.2], [-94, 34, 3.2], [94, -34, 3.2], [94, 34, 3.2]],
                guides=[[-12, 3.0, 8]],
            ),
            lod=0,
        )
        voids = interference._extruded_voids([shell])
        # 200/2 - 4 - 8 = 88; Z in [4, 76]
        self.assertEqual(voids["chassis"], (-88.0, 88.0, 4.0, 76.0))
        try:
            import cadquery  # noqa: F401
        except ModuleNotFoundError:
            self.skipTest("CadQuery optional")
        # Box strictly inside the empty void is pruned and reports ok; overlapping wall is caught.
        inside = dict(id="inner", at=[0, 0, 40], shape=dict(type="box", size=[60, 40, 10]), lod=0)
        ok_fit = interference.inspect_fit([shell, inside], ROOT)
        self.assertTrue(ok_fit["ok"])
        self.assertEqual(ok_fit.get("prunedVoidPairs"), 1)
        wall_hit = dict(id="clash", at=[98, 0, 40], shape=dict(type="box", size=[10, 20, 10]), lod=0)
        bad_fit = interference.inspect_fit([shell, wall_hit], ROOT)
        self.assertFalse(bad_fit["ok"])
        self.assertEqual(len(bad_fit["overlaps"]), 1)


if __name__ == "__main__":
    unittest.main()

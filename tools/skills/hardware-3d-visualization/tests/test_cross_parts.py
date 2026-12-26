"""Stationary assembly regressions, including a split, reversed four-port mount."""

import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import interference  # noqa: E402
import project  # noqa: E402


def block(name, at, size=(2, 2, 2)):
    return dict(id=name, group="base", material="alloy", shape=dict(type="box", size=size), at=at)


@unittest.skipUnless(importlib.util.find_spec("cadquery"), "CadQuery unavailable")
class CrossPartTests(unittest.TestCase):
    def test_identical_instances_stay_distinct(self):
        a, b, c = [block(ch, (x, 0, 0)) for ch, x in zip("abc", (0, 2, 3.5))]
        with patch.object(geometry, "cad_shape", wraps=geometry.cad_shape) as build:
            report = interference.inspect_fit([a, b, c], ROOT)
            self.assertEqual(build.call_count, 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["instances"], 3)
        self.assertEqual(report["solids"], 3)
        self.assertEqual(report["instancePairs"], 1)
        self.assertEqual(report["candidates"], 1)
        self.assertEqual(
            report["overlaps"],
            [dict(first="b", second="c", firstSolid=0, secondSolid=0, volumeMM3=2.0)],
        )
        self.assertNotIn(str(ROOT), json.dumps(report))
        c.update(group="cover", at=a["at"])
        self.assertEqual(interference.inspect_fit([a, c], ROOT)["overlaps"][0]["volumeMM3"], 8)

    def test_shaft_in_bore_and_offset(self):
        sleeve = dict(id="outer", at=[0] * 3, shape=dict(type="cylinder", diameter=5, bore=2, height=2))
        shaft = dict(id="pin", at=[0] * 3, shape=dict(type="cylinder", diameter=2, height=4))
        report = interference.inspect_fit([sleeve, shaft], ROOT)
        self.assertTrue(report["ok"])
        self.assertEqual(report["candidates"], 1)
        shaft["at"][1] = 0.3
        self.assertFalse(interference.inspect_fit([sleeve, shaft], ROOT)["ok"])

    def test_marker_and_text_do_not_become_step_solids(self):
        panel = dict(
            id="panel",
            at=[0, 0, 0],
            lod=2,
            shape=dict(
                type="component",
                kind="panel",
                size=[24, 2, 20],
                finish="face",
                openings=[],
                legends=[[0, 2, "J1", 2]],
                ticks=True,
                printStyle="outline",
            ),
        )
        other = block("onFace", (0, -2, 1))
        result = interference.inspect_fit([panel, other], ROOT)
        self.assertTrue(result["ok"])
        self.assertEqual(result["solids"], 2)
        other["at"] = (0, -1.95, 1)
        self.assertAlmostEqual(
            interference.inspect_fit([panel, other], ROOT)["overlaps"][0]["volumeMM3"], 0.2
        )

    def test_split_port_rotation_and_reversal(self):
        root = ROOT / "assets/examples/io_fixture"
        _, parts, _ = project.load(root, strict=True)
        bank = [p for p in parts if p["id"] == "coaxBank" or p.get("mount") == "coaxBank"]
        self.assertEqual(len(bank), 5)
        for part in bank:
            part["at"] = [1, 4, 8]
            part["shape"].update(roll=90, rear=True)
        # Cam2 centre (+3.5, +3.5) becomes (-3.5, -3.5) on the rear plate.
        blocker = block("probe", (-2.5, 6, 4.5), (0.16, 0.16, 0.16))
        result = interference.inspect_fit([*bank, blocker], root)
        self.assertEqual(len(result["overlaps"]), 1)
        collision = result["overlaps"][0]
        self.assertEqual({collision["first"], collision["second"]}, {"probe", "cam2"})
        self.assertAlmostEqual(collision["volumeMM3"], 0.16**3)

    def test_imported_step_transform_and_build_local_cache(self):
        import cadquery as cq

        with TemporaryDirectory() as folder:
            root = Path(folder)
            offset = dict(
                id="cad", at=[2, 3, 4], shape=dict(type="step", file="test.step", rotate=[0, 0, 90])
            )
            probe = block("probe", (2, 13, 4))
            for distance, ok in ((10, False), (20, True)):
                target = cq.Workplane().box(5, 4, 3).translate((distance, 0, 0))
                cq.exporters.export(target, str(root / "test.step"))
                result = interference.inspect_fit([offset, probe], root)
                self.assertEqual(result["ok"], ok)
                if not ok:
                    self.assertAlmostEqual(result["overlaps"][0]["volumeMM3"], 8)

    def test_invalid_or_failed_geometry_cannot_pass(self):
        a, b = block("source", (0, 0, 0)), block("target", (1, 0, 0))
        with patch.object(interference, "_volume", side_effect=RuntimeError("private detail")):
            with self.assertRaisesRegex(ValueError, r"source\[0\].+target\[0\]") as problem:
                interference.inspect_fit([a, b], ROOT)
            self.assertNotIn("private detail", str(problem.exception))
        with self.assertRaisesRegex(ValueError, "duplicate instance"):
            interference.inspect_fit([a, a], ROOT)
        with self.assertRaisesRegex(ValueError, "no assembly solids"):
            interference.inspect_fit([], ROOT)
        with patch.object(geometry, "cad_shape", side_effect=RuntimeError("private detail")):
            with self.assertRaisesRegex(ValueError, "source") as problem:
                interference.inspect_fit([a], ROOT)
            self.assertNotIn("private detail", str(problem.exception))

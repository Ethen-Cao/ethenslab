"""Perceptual regressions can pass a conventional camera-origin reprojection test."""

from math import cos, sin, radians
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import audit  # noqa: E402
from camera_check import measure  # noqa: E402
from view_config import framing  # noqa: E402


class CameraChecks(unittest.TestCase):
    def setUp(self):
        self.model = dict(
            groups=[
                dict(id="box", bounds=[[-100, -80, 0], [100, 80, 60]], offset=[0, 0, 0]),
                dict(id="drawer", bounds=[[-65, -30, 0], [65, 20, 20]], offset=[5, -300, 110]),
                dict(id="rear", bounds=[[-70, 80, 0], [70, 82, 52]], offset=[0, 220, 0]),
            ]
        )

    def check(self, project, mode="assembly", kind="PERSP", forward=(0, 1, 0)):
        return measure(self.model, mode, kind, forward, project)

    def test_normal_view_accepts_symmetric_height_and_distinct_foreground(self):
        def pinhole(p):
            x, y, z = p
            return x * 800 / (800 + y), z * 800 / (800 + y)

        report = self.check(pinhole)
        self.assertAlmostEqual(report["frontRearRatio"], 880 / 720)
        self.assertEqual(report["imbalance"], 0)
        self.assertEqual(report["planesYmm"], [-80, 80])
        opened = self.check(pinhole, "exploded")
        self.assertEqual(opened["planesYmm"], [-330, -80, 80, 302])
        self.assertEqual(sorted(opened["spanPx"], reverse=True), list(opened["spanPx"]))
        # Moving a narrow board only vertically cannot redefine the depth ruler.
        for g in self.model["groups"]:
            g["offset"][1] = 0
        self.assertEqual(self.check(pinhole, "exploded")["spanPx"], report["spanPx"])

    def test_reversed_equal_or_imperceptible_depth(self):
        for gain in (-1, 0, 0.01):
            with self.subTest(gain=gain), self.assertRaisesRegex(ValueError, "spans"):
                self.check(lambda p: (p[0] * (1 - gain * p[1] / 800), p[2]))
        with self.assertRaisesRegex(ValueError, "spans"):
            self.check(lambda p: (-p[0] / (800 + p[1]), p[2]), "oblique")
        with self.assertRaisesRegex(ValueError, "perspective"):
            self.check(lambda p: (p[0], p[2]), "exploded", "ORTHO")

    def test_bad_intermediate_plane_cannot_hide_behind_good_outer_ratio(self):
        gain = {-330: 1.3, -80: 1, 80: 1.1, 302: 0.9}
        with self.assertRaisesRegex(ValueError, "spans"):
            self.check(lambda p: (gain[p[1]] * p[0], p[2]), "exploded")

    def test_horizontal_reversal_despite_longer_screen_segment(self):
        with self.assertRaisesRegex(ValueError, "spans"):
            self.check(lambda p: (p[0] * (1 + p[1] / 800), p[2] + (p[0] if p[1] < 0 else 0)))

    def test_perfect_origin_reprojection_does_not_excuse_lopsided_fins(self):
        yaw = radians(28)
        self.model["camera"] = dict(yaw=yaw, pitch=0, fov=30)
        parts = [dict(id="core", group="box", at=[0, 0, 0])]
        shot = dict(camera_mm=[800 * sin(yaw), -800 * cos(yaw), 0], parts_px={"core": [500, 300]})
        with self.assertRaisesRegex(ValueError, "left/right"):
            audit.perspective(self.model, parts, shot, False, 1000, 600, checks={})
        self.model["camera"]["framing"] = "oblique"
        metrics = {}
        self.assertAlmostEqual(
            audit.perspective(self.model, parts, shot, False, 1000, 600, checks=metrics), 0
        )
        self.assertGreater(metrics["imbalance"], 0.02)
        self.assertGreater(metrics["frontRearRatio"], 1.01)

    def test_end_views_require_normal_orthographic_camera(self):
        def flat(p):
            return p[0], p[2]

        for name, sign in (("front", 1), ("rear", -1)):
            report = self.check(flat, name, "ORTHO", (0, sign, 0))
            self.assertEqual(report["frontRearRatio"], 1)
            with self.assertRaisesRegex(ValueError, "normal"):
                self.check(flat, name, "ORTHO", (0, -sign, 0))
            with self.assertRaisesRegex(ValueError, "orthographic"):
                self.check(flat, name, "PERSP", (0, sign, 0))
        with self.assertRaisesRegex(ValueError, "scale"):
            self.check(lambda p: (p[0] / (800 + p[1]), p[2]), "front", "ORTHO")

    def test_camera_roles(self):
        for key, mode in (
            ("hero", "assembly"),
            ("panel", "front"),
            ("exploded", "exploded"),
            ("macro", None),
        ):
            self.assertEqual(framing(dict(id=key)), mode)
        self.assertEqual(framing(dict(id="teardown", framing="exploded")), "exploded")
        self.assertEqual(framing(dict(id="assembly", framing="oblique")), "oblique")
        for key, value in (("exploded", "oblique"), ("hero", "detail"), ("rear", "front")):
            with self.assertRaisesRegex(ValueError, "framing"):
                framing(dict(id=key, framing=value))

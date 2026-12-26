"""Opt-in product finish, flat lettering, alignment and media regressions."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardware  # noqa: E402
import kit  # noqa: E402
import markings  # noqa: E402
import project  # noqa: E402
import quality  # noqa: E402


class ProductTests(unittest.TestCase):
    def test_opt_in(self):
        data = dict(studio={"photography": "engineering"})
        project.studio(data, {}, {})
        self.assertEqual(data["studio"]["closed"], "engineering")
        self.assertEqual(data["studio"]["open"], "engineering")
        for arg in [{"photography": "draft"}, {"guides": 1}, {"photography": None}]:
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                project.studio(dict(studio=arg), {}, {})

    def test_verified_axes_only(self):
        files, parts, _ = project.load(ROOT / "assets/examples/studio", strict=True)
        groups = deepcopy(files["presentation"]["groups"])
        axes = project.studio_output(files, parts, groups)["guides"]
        self.assertEqual(len(axes), 8)
        self.assertEqual(len({tuple(g["xy"]) for g in axes}), 4)
        next(g for g in groups if g["id"] == "capture")["offset"][0] = 2
        with self.assertRaisesRegex(ValueError, "vertical"):
            project.studio_output(files, parts, groups)
        files["presentation"]["studio"]["guides"] = False
        self.assertNotIn("guides", project.studio_output(files, parts, groups))

    def test_flat_ink_winding(self):
        for c in markings.GLYPHS:
            pts, tris = markings.decal(markings.outline(c, 1))
            self.assertTrue(tris, c)
            for i, j, k in tris:
                x, y, z = pts[i]
                a, b, _ = pts[j]
                u, v, _ = pts[k]
                self.assertEqual(z, 0)
                self.assertGreater((a - x) * (v - y) - (b - y) * (u - x), 0, c)
        # Crossing and duplicated strokes cover a union, not a sum of areas.
        a = [(0, 0), (2, 0), (2, 1), (0, 1)]
        b = [(0.5, -0.5), (1.5, -0.5), (1.5, 1.5), (0.5, 1.5)]
        strips = list(markings._union([a, b, a]))
        area = sum((q[1][0] - q[0][0]) * (q[2][1] + q[3][1] - q[0][1] - q[1][1]) / 2 for q in strips)
        self.assertAlmostEqual(area, 3)
        self.assertEqual(len(list(markings._union([a, a]))), 1)

    def test_ink_not_structural(self):
        s = dict(
            type="component",
            kind="panel",
            size=[50, 3, 20],
            finish="alloy",
            printStyle="outline",
            legends=[[0, 0, "CAM 1-4", 2.62]],
            openings=[],
        )
        model = kit.component(s, 2)
        self.assertNotIn("ink", [m for m, _, _ in model.meshes(include_ink=False)])
        points = next(pts for m, pts, _ in model.meshes() if m == "ink")
        self.assertEqual(len({y for x, y, z in points}), 1)

    def test_industrial_is_optional(self):
        for key in ["coax", "quad", "indicator", "power"]:
            recipe = dict(type="component", kind=key)
            if key == "indicator":
                recipe["lens"] = "led"
            initial = kit.component(recipe, 2)
            improved = kit.component(dict(recipe, detail="industrial"), 2)
            self.assertNotEqual(initial.ops, improved.ops)
            with self.assertRaises(ValueError):
                kit.component(dict(recipe, detail=True), 0)

    def test_reuse_is_bound_to_regenerated_geometry_and_shot(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "previous"
            out = Path(tmp) / "fresh"
            root.mkdir()
            out.mkdir()
            outputs = {}
            for key in (
                "product.glb",
                "system.drawio",
                "scene.json",
                "hero.png",
                "exploded.png",
                "product.blend",
                "rendered.json",
            ):
                project.save(root / key, dict(width=960, height=720, samples=16))
                outputs[key] = project.digest(root / key)
                if key in ("product.glb", "system.drawio", "scene.json"):
                    (out / key).write_bytes((root / key).read_bytes())
            args = SimpleNamespace(width=960, height=720, samples=16, step=False, reuse_stills=root)
            report = dict(toolVersion="1.3", inputs={})
            with patch(
                "hardware.audit.verify",
                return_value=dict(
                    toolVersion="1.3", staticRecipe=hardware.static_recipe(), outputs=outputs
                ),
            ):
                hardware.reuse_stills(args, out, report, {})
                self.assertEqual(len(report["reused"]), 4)
                with patch("hardware.static_recipe", return_value={"studio": "different code"}):
                    with self.assertRaisesRegex(ValueError, "generator changed"):
                        hardware.reuse_stills(args, out, report, {})
                args.width = 1280
                with self.assertRaisesRegex(ValueError, "resolution"):
                    hardware.reuse_stills(args, out, report, {})
                (out / "product.glb").write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "product.glb"):
                    hardware.reuse_stills(args, out, report, {})

    def test_photo_metrics(self):
        c = quality.picture(bytes([128]) * (quality.W * quality.H))
        self.assertEqual(c, dict(gray=128, contrast=0, gradient=0, dark=0, white=0))
        self.assertIn("gradient", quality.compare(c, dict(c, gradient=6)))

    def test_video_metrics(self):
        static = [bytes([20, 40, 90])] * 61
        result = quality.motion(iter(static), len(static))
        self.assertEqual(result["loopMAE"], 0)
        self.assertEqual(result["holdMaxMAE"], 0)
        static[40] = bytes([220, 40, 90])
        self.assertGreater(quality.motion(iter(static), len(static))["holdMaxMAE"], 1)
        with self.assertRaisesRegex(ValueError, "number"):
            quality.motion(iter(static), 21)

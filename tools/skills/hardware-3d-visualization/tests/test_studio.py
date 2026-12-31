"""Lighting invariants and an optional Cycles round trip with an installed bpy."""

from importlib.util import find_spec
from math import dist
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardware  # noqa: E402
import industrial_demo  # noqa: E402
import mechanical_demo  # noqa: E402
import project  # noqa: E402
import studio  # noqa: E402


class StudioTests(unittest.TestCase):
    def test_rig_scales_with_pose(self):
        for name in ("engineering", "studio", "exploded", "macro"):
            with self.subTest(name=name):
                small = list(studio.lights(name, 0.16))
                large = list(studio.lights(name, 0.32))
                self.assertGreaterEqual(len(small), 4)
                for first, second in zip(small, large, strict=True):
                    self.assertEqual(first[:2], second[:2])
                    self.assertEqual(tuple(2 * v for v in first[2]), second[2])
                    self.assertAlmostEqual(4 * first[3], second[3])
                    self.assertEqual(first[4], second[4])

    def test_no_studio_keeps_original_scene_schema(self):
        root = ROOT / "assets/examples/recorder"
        with TemporaryDirectory() as tmp:
            scene = hardware.generate(root, *project.load(root), Path(tmp), {})
            self.assertNotIn("studio", scene)

    def test_product_is_the_default_and_tracks_the_right_assets(self):
        root = ROOT / "assets/examples/recorder"
        files, parts, _ = project.load(root)
        self.assertNotIn("studio", files["presentation"])
        inputs = hardware.inputs(root, files, parts)
        self.assertEqual(inputs["palette/photography"], project.digest(studio.PHOTOGRAPHY))
        self.assertNotIn("palette/vehicle", inputs)
        presentation = files["presentation"]
        presentation["studio"] = {}
        finish = dict(grain=0.48, spread=0.13, depth=0.016, stretch=[1, 1, 1])
        project.studio(presentation, {"castAlloy": {"finish": finish}}, {})
        config = presentation["studio"]
        self.assertEqual(
            (config["photography"], config["closed"], config["open"]), ("product", "studio", "exploded")
        )
        self.assertEqual(
            hardware.inputs(root, files, parts)["palette/vehicle"], project.digest(studio.VEHICLE)
        )
        config["photography"] = "engineering"
        inputs = hardware.inputs(root, files, parts)
        self.assertNotIn("palette/photography", inputs)
        self.assertNotIn("palette/vehicle", inputs)
        self.assertEqual(studio.finishes(config)["castAlloy"], finish)

    def test_new_metal_finish_preserves_colour_and_has_no_blotches(self):
        keys = ("castAlloy", "railAlloy", "ampAluminum")
        base = {"finishes": {k: {"grain": 0.48, "spread": 0.13, "depth": 0.016} for k in keys}}
        self.assertEqual(studio.finishes(base), studio.finishes(dict(base, photography="product")))
        for mode in ("product", "precision", "macro"):
            recipe = studio.finishes(dict(base, photography=mode))
            for key in (*keys, "graphite", "face", "alloy"):
                with self.subTest(mode=mode, material=key):
                    self.assertNotIn("mottle", recipe[key])
                    self.assertNotIn("color", recipe[key])
                    self.assertLess(recipe[key]["depth"], 0.002)
                    self.assertLess(recipe[key]["spread"], 0.08)
        self.assertEqual(base["finishes"]["castAlloy"]["depth"], 0.016)

    def test_engineering_and_product_are_independent(self):
        finish = {"graphite": {"grain": 0.32, "depth": 0.012, "spread": 0.13}}
        config = {"finishes": finish}
        original = list(studio.lights("studio", 0.16))
        for mode in (None, "engineering"):
            self.assertEqual(studio.finishes(dict(config, photography=mode)), finish)
            self.assertEqual(list(studio.lights("studio", 0.16, mode)), original)
        for mode in ("product", "macro"):
            recipe = studio.finishes(dict(config, photography=mode))
            self.assertIn("coat", recipe["graphite"])
            self.assertIn("pitch", recipe["turned"])
            self.assertLess(recipe["graphite"]["depth"], finish["graphite"]["depth"])
            self.assertNotEqual(list(studio.lights("studio", 0.16, mode)), original)
            self.assertEqual(finish["graphite"]["grain"], 0.32)
        with self.assertRaises(ValueError):
            studio.finishes(dict(config, photography="unknown"))

    def _render(self, work, font=None, photography=None):
        # Exercise long, distinct names even when the caller uses a short /tmp path.
        src = work / "private-source-marker"
        home = work / "private-home-marker"
        out = work / "private-render-marker"
        src.mkdir()
        home.mkdir()
        root = ROOT / "assets/examples/studio"
        source = hardware.generate(root, *project.load(root), src, {})
        if photography:
            source["studio"]["photography"] = photography
            project.save(src / "scene.json", source)
        env = dict(
            os.environ,
            HOME=str(home),
            XDG_CONFIG_HOME=str(work / "config"),
            XDG_CACHE_HOME=str(work / "cache"),
        )
        env.pop("HARDWARE_3D_FONT", None)
        args = [
            sys.executable,
            "-B",
            ROOT / "scripts/blender_render.py",
            "--input",
            src,
            "--out",
            out,
            "--width",
            "480",
            "--height",
            "360",
            "--samples",
            "1",
        ]
        if font is not None:
            args.extend(["--font", font])
        subprocess.run(args, env=env, stdout=subprocess.DEVNULL, check=True)
        return out, source

    @unittest.skipUnless(find_spec("bpy"), "Run with the Blender Python environment")
    def test_review_cameras_measure_open_geometry_and_reject_unbalanced_set(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, build = root / "src", root / "build"
            docs = industrial_demo.documents()
            views = docs["presentation"]["views"]
            views.extend(
                [
                    dict(views[0], id="exploded", width=440, yaw=30, distance=2.5),
                    dict(views[0], id="tilted", framing="assembly", yaw=28),
                ]
            )
            mechanical_demo.write(src, docs)
            base = [sys.executable, "-B"]
            subprocess.run(
                [*base, ROOT / "scripts/hardware.py", "build", src, "--strict", "--out", build],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            run = [
                *base,
                ROOT / "scripts/views.py",
                "--input",
                build,
                "--width",
                "800",
                "--samples",
                "1",
            ]
            valid, invalid = root / "good", root / "bad"
            subprocess.run(
                [*run, "--out", valid, "--views", "exploded", "panel"],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            outputs = project.read(valid / "views.json")["views"]
            self.assertEqual(outputs["exploded"]["projectionCheck"]["planesYmm"], [-70, 3, 147, 220])
            self.assertAlmostEqual(outputs["panel"]["projectionCheck"]["frontRearRatio"], 1, places=5)
            failed = subprocess.run(
                [*run, "--out", invalid, "--views", "assembly", "tilted"], capture_output=True, text=True
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("left/right height difference", failed.stderr)
            self.assertFalse(invalid.exists())

    @unittest.skipUnless(find_spec("bpy") and shutil.which("zstd"), "Requires bpy and zstd")
    def test_no_paths_in_compressed_project(self):
        with TemporaryDirectory() as tmp:
            out, _ = self._render(Path(tmp))
            self._assert_private_paths_absent(out)

    def _assert_private_paths_absent(self, out):
        # Read all bytes, including NUL-terminated string tails. Never print raw
        # project data if a marker leaks.
        data = subprocess.check_output(["zstd", "-qdc", out / "product.blend"])
        self.assertTrue(data.startswith(b"BLENDER"))
        for marker in (
            "private-render-marker",
            "private-home-marker",
            "private-source-marker",
            "private-font-marker",
        ):
            self.assertFalse(marker.encode() in data, f"Unexpected path marker {marker}")

    @unittest.skipUnless(find_spec("bpy") and shutil.which("zstd"), "Requires bpy and zstd")
    def test_long_font_path_is_neutral_and_embedded(self):
        import bpy

        fixture = Path(
            os.environ.get("HARDWARE_3D_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        )
        if not fixture.is_file():
            self.skipTest("Set HARDWARE_3D_TEST_FONT to a local font licensed for embedding")
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            ext = fixture.suffix.lower()
            font = work / "private-font-marker" / ("private-font-marker" + ext)
            font.parent.mkdir()
            shutil.copyfile(fixture, font)
            out, _ = self._render(work, font)
            self._assert_private_paths_absent(out)
            font.unlink()
            bpy.ops.wm.open_mainfile(filepath=str(out / "product.blend"))
            packed = [f for f in bpy.data.fonts if f.packed_file]
            self.assertEqual(len(packed), 1)
            self.assertEqual(packed[0].filepath, "//labels" + ext)
            self.assertEqual(packed[0].packed_file.data, fixture.read_bytes())

    @unittest.skipUnless(find_spec("bpy"), "Run with the Blender Python environment")
    def test_shading_nodes_preserve_scale_and_normals(self):
        import bpy

        profiles = studio.finishes({"photography": "product"})
        palette = project.read(project.PALETTE)
        for name, recipe in profiles.items():
            with self.subTest(name=name):
                self.assertIn(name, palette)
                material = bpy.data.materials.new("Appearance test")
                try:
                    studio.finish(material, recipe)
                    nodes = material.node_tree.nodes
                    shader = nodes["Principled BSDF"]
                    if "pitch" in recipe:
                        self.assertTrue(shader.inputs["Tangent"].is_linked)
                        self.assertGreater(shader.inputs["Anisotropic"].default_value, 0)
                    if "coat" in recipe:
                        self.assertAlmostEqual(
                            shader.inputs["Coat Weight"].default_value, recipe["coat"]
                        )
                    if "depth" in recipe:
                        normal = shader.inputs["Normal"].links[0].from_node
                        self.assertEqual(normal.type, "BUMP")
                        self.assertAlmostEqual(
                            normal.inputs["Distance"].default_value * 1000, recipe["depth"]
                        )
                        if "bevel" in recipe:
                            bevel = normal.inputs["Normal"].links[0].from_node
                            self.assertEqual(bevel.type, "BEVEL")
                            self.assertEqual(bevel.samples, 4)
                            self.assertAlmostEqual(
                                bevel.inputs["Radius"].default_value * 1000, recipe["bevel"]
                            )
                finally:
                    bpy.data.materials.remove(material)

    @unittest.skipUnless(find_spec("bpy"), "Run with the Blender Python environment")
    def test_macro_focus_and_separate_artwork(self):
        import bpy

        with TemporaryDirectory() as tmp:
            out, source = self._render(Path(tmp), photography="macro")
            report = project.read(out / "rendered.json")
            bpy.ops.wm.open_mainfile(filepath=str(out / "product.blend"))
            scene = bpy.context.scene
            self.assertEqual(report["photography"], "macro")
            for frame in range(1, 4):
                scene.frame_set(frame)
                self.assertEqual(scene.camera.data.dof.use_dof, frame == 3)
            focus = report["macro"]["focus_mm"]
            self.assertGreater(focus, scene.camera.data.clip_start * 1000)
            self.assertAlmostEqual(scene.camera.data.dof.focus_distance * 1000, focus, places=4)
            self.assertEqual(scene.camera.data.dof.aperture_fstop, report["macro"]["fStop"])
            self.assertTrue(source["concept"])
            artwork = bpy.data.scenes["Concept artwork"]
            self.assertTrue(artwork.render.film_transparent)
            self.assertFalse(artwork.camera.data.dof.use_dof)
            self.assertTrue(any(o.type == "FONT" and "CONCEPT" in o.data.body for o in artwork.objects))
            nodes = scene.compositing_node_group.nodes
            self.assertTrue(any(n.type == "R_LAYERS" and n.scene == artwork for n in nodes))
            if shutil.which("zstd"):
                self._assert_private_paths_absent(out)

    @unittest.skipUnless(find_spec("bpy"), "Run with the Blender Python environment")
    def test_read_back_cycles_poses_and_anchors(self):
        import bpy
        from mathutils import Vector

        with TemporaryDirectory() as tmp:
            out, source = self._render(Path(tmp))
            report = project.read(out / "rendered.json")
            bpy.ops.wm.open_mainfile(filepath=str(out / "product.blend"))
            scene = bpy.context.scene
            self.assertEqual(scene.frame_end, 3)
            self.assertEqual(report["photography"], "product")
            for shot in ("hero", "exploded"):
                self.assertGreater(report[shot]["projectionCheck"]["frontRearRatio"], 1.01)
            self.assertNotIn("projectionCheck", report["macro"])
            self.assertNotIn("focus_mm", report["macro"])
            # Inspect a textured metal in a multi-material connector.
            material = bpy.data.materials["silver"]
            finish = source["studio"]["finishes"]["silver"]
            nodes = {n.type: n for n in material.node_tree.nodes}
            self.assertAlmostEqual(
                nodes["TEX_NOISE"].inputs["Scale"].default_value * finish["grain"], 1000, places=3
            )
            self.assertAlmostEqual(
                nodes["BUMP"].inputs["Distance"].default_value * 1000, finish["depth"]
            )
            self.assertTrue(nodes["BSDF_PRINCIPLED"].inputs["Normal"].is_linked)
            self.assertTrue(nodes["BSDF_PRINCIPLED"].inputs["Roughness"].is_linked)
            self.assertEqual(report["macro"]["part"], source["studio"]["macro"])
            self.assertGreaterEqual(report["macro"]["visibleSamples"], 4)
            masked = [obj for obj in scene.objects if obj.name.startswith("Guide / ")]
            guides = report["exploded"]["guides"]
            self.assertEqual(len(guides), 8)
            self.assertEqual(len(masked), len(guides))
            for guide in guides:
                obj = bpy.data.objects["Guide / " + guide["lower"]]
                self.assertFalse(obj.visible_shadow)
                z0, z1 = guide["gap_mm"]
                self.assertTrue(all(z0 < v.co.z * 1000 < z1 for v in obj.data.vertices))
            for frame, shot in enumerate(("hero", "exploded", "macro"), 1):
                scene.frame_set(frame)
                self.assertFalse(scene.camera.data.dof.use_dof)
                self.assertTrue(all(o.hide_render == (frame != 2) for o in masked))
                self.assertLess(dist(scene.camera.location * 1000, report[shot]["camera_mm"]), 0.01)
                lights = [o for o in scene.objects if o.type == "LIGHT" and not o.hide_render]
                self.assertEqual(len(lights), len(studio.RIGS[report[shot]["lighting"]]["lights"]))
                labels = [o for o in scene.camera.children if o.type == "FONT" and not o.hide_render]
                self.assertEqual(len(labels), 1 + (len(source["groups"]) if frame == 2 else 0))
                self.assertTrue(0 < report[shot]["image"]["meanLuminance"] < 1)
            # Recast the recorded anchor rays after hiding the vector overlay.
            scene.frame_set(2)
            for obj in scene.camera.children:
                obj.hide_set(True)
            deps = bpy.context.evaluated_depsgraph_get()
            eye = scene.camera.location
            leaders = report["exploded"]["leaders"]
            self.assertEqual(set(leaders), {g["id"] for g in source["groups"]})
            for gid, info in leaders.items():
                ray = (Vector(info["point_mm"]) * 0.001 - eye).normalized()
                hit, p, _, _, obj, _ = scene.ray_cast(deps, eye, ray)
                self.assertTrue(hit)
                self.assertEqual(obj["instance_id"], info["part"])
                self.assertEqual(obj.parent["instance_id"], gid)
                self.assertLess(dist(p * 1000, info["point_mm"]), 0.01)

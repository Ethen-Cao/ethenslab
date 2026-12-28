"""Photographic light and material invariants for the optional precision preset."""

from copy import deepcopy
from importlib.util import find_spec
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import studio  # noqa: E402


class PrecisionTests(unittest.TestCase):
    def test_isolation_and_recipe_layers(self):
        original = {"finishes": {"graphite": {"roughness": 0.6}, "custom": {"coat": 0.08}}}
        frozen = deepcopy(original)
        new = studio.finishes(dict(original, photography="precision"))
        self.assertEqual(original, frozen)
        self.assertEqual(new["custom"], original["finishes"]["custom"])
        self.assertIn("pitch", new["turned"])
        self.assertIn("brushAxis", new["graphite"])
        for style in (None, "product", "macro", "engineering"):
            old = studio.finishes(dict(original, photography=style))
            self.assertNotIn("brushAxis", old["graphite"])
            self.assertEqual(old["graphite"]["roughness"], 0.6)
            for preset in studio.RIGS:
                self.assertIs(studio.rig_for(preset, style), studio.RIGS[preset])

    def test_sized_reflections_and_axial_fill(self):
        for preset in ("studio", "macro", "exploded"):
            rig = studio.rig_for(preset, "precision")
            self.assertIsNot(rig, studio.RIGS[preset])
            small = list(studio.lights(preset, 0.14, "precision"))
            large = list(studio.lights(preset, 0.28, "precision"))
            self.assertEqual(len({v[0] for v in small}), len(small))
            self.assertGreaterEqual(len(small), 6)
            for lamp, bigger in zip(small, large, strict=True):
                self.assertEqual(lamp[:2], bigger[:2])
                self.assertEqual([2 * value for value in lamp[2]], list(bigger[2]))
                self.assertAlmostEqual(4 * lamp[3], bigger[3])
                self.assertTrue(all(0 < value <= 1 for value in lamp[4]))
            self.assertTrue(any(x[1][1] < 0 and abs(x[1][2]) < 0.25 for x in small))
            self.assertTrue(any(x[1][1] > 0 and x[1][2] > 0 for x in small))
        self.assertIs(studio.rig_for("engineering", "precision"), studio.RIGS["engineering"])

    def test_finish_scope_and_physical_units(self):
        materials = {}
        for source in ("materials.json", "catalog-materials.json"):
            materials.update(json.loads((ROOT / "assets" / source).read_text()))
        profiles = studio.finishes({"photography": "precision"})
        self.assertLessEqual(profiles.keys(), materials.keys())
        for key, recipe in profiles.items():
            with self.subTest(key=key):
                rough = recipe.get("roughness", materials[key]["roughness"])
                spread = recipe.get("spread", 0)
                self.assertTrue(0 < rough - spread <= rough + spread < 1)
                if "depth" in recipe:
                    self.assertTrue(0 < recipe["depth"] < recipe["grain"])
                if "brushAxis" in recipe:
                    self.assertNotIn("pitch", recipe)
                    self.assertEqual(math.hypot(*recipe["brushAxis"]), 1)
                    self.assertTrue(0 < recipe["anisotropy"] < 1)

    @unittest.skipUnless(find_spec("bpy"), "Requires Blender Python")
    def test_brushed_finish_end_face_falloff_and_unchanged_albedo(self):
        import bpy

        config = {
            "photography": "precision",
            "finishes": {k: {} for k in ("castAlloy", "railAlloy", "ampAluminum")},
        }
        for name, recipe in studio.finishes(config).items():
            with self.subTest(name=name):
                mat = bpy.data.materials.new("Finish test")
                try:
                    shader = mat.node_tree.nodes["Principled BSDF"]
                    color = tuple(shader.inputs["Base Color"].default_value)
                    studio.finish(mat, recipe)
                    self.assertEqual(tuple(shader.inputs["Base Color"].default_value), color)
                    self.assertFalse(shader.inputs["Base Color"].is_linked)
                    if "brushAxis" not in recipe:
                        continue
                    tangent = shader.inputs["Tangent"].links[0].from_node
                    self.assertEqual(tangent.convert_from, "OBJECT")
                    self.assertEqual(tangent.convert_to, "WORLD")
                    self.assertEqual(
                        tuple(tangent.inputs["Vector"].default_value), tuple(recipe["brushAxis"])
                    )
                    fade = shader.inputs["Anisotropic"].links[0].from_node
                    self.assertEqual(fade.operation, "MULTIPLY")
                    self.assertAlmostEqual(fade.inputs[1].default_value, recipe["anisotropy"])
                    length = fade.inputs[0].links[0].from_node
                    self.assertEqual(length.operation, "LENGTH")
                    cross = length.inputs[0].links[0].from_node
                    self.assertEqual(cross.operation, "CROSS_PRODUCT")
                    self.assertEqual(cross.inputs[1].links[0].from_socket.name, "Normal")
                    self.assertFalse(
                        mat.node_tree.nodes["Material Output"].inputs["Displacement"].is_linked
                    )
                finally:
                    bpy.data.materials.remove(mat)

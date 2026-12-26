"""Regression cases for assemblies, STEP import, visual identity and delivery."""

import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit  # noqa: E402
import geometry  # noqa: E402
import hardware  # noqa: E402
import project  # noqa: E402


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study"
        shutil.copytree(ROOT / "assets/examples/recorder", self.root)
        self.out = Path(tmp.name) / "out"

    def edit(self, file, change):
        p = self.root / (file + ".json")
        obj = project.read(p)
        change(obj)
        project.save(p, obj)

    def build(self, *options):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                ROOT / "scripts/hardware.py",
                "build",
                self.root,
                "--out",
                self.out,
                *options,
            ],
            capture_output=True,
            text=True,
        )

    def test_shared_materials_and_concept_flag(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = audit.verify(self.out)
        self.assertTrue(report["concept"])
        self.assertEqual(report["glb"]["groups"], 5)
        self.assertLess(report["glb"]["meshes"], report["glb"]["instances"])
        scene = project.read(self.out / "scene.json")
        self.assertTrue(scene["concept"])
        self.assertEqual(len({c["connector"] for c in scene["channels"]}), 1)
        self.assertEqual(len({c["part"] for c in scene["channels"]}), 4)
        self.assertEqual(len({c["output"] for c in scene["channels"]}), 2)
        self.assertNotIn("Packaging study A", (self.out / "scene.json").read_text())
        self.assertNotEqual(self.build().returncode, 0)
        self.assertEqual(audit.verify(self.out), report)

    def test_stale_inputs_and_mixed_artifacts(self):
        self.assertEqual(self.build().returncode, 0)
        self.edit("presentation", lambda x: x["camera"].update(pitch=0.7))
        files, parts, _ = project.load(self.root)
        with self.assertRaisesRegex(ValueError, "revision changed"):
            audit.verify(self.out, hardware.inputs(self.root, files, parts))
        (self.out / "product.glb").write_bytes(b"old")
        with self.assertRaisesRegex(ValueError, "product.glb"):
            audit.verify(self.out)

    def test_no_approval_from_synthetic_measurements(self):
        self.edit("assembly", lambda x: x["defaults"].update(precision="dimensioned"))
        with self.assertRaisesRegex(ValueError, "unsupported precision"):
            project.load(self.root)

    def test_variant_mismatch(self):
        self.edit("presentation", lambda x: x.update(variant="C2"))
        with self.assertRaisesRegex(ValueError, "variant"):
            project.load(self.root)

    def test_capacity_is_not_panel_quantity(self):
        self.edit("requirements", lambda x: x.update(enabled=12))
        with self.assertRaisesRegex(ValueError, "enabled"):
            project.load(self.root)

    def test_unknown_capacity_stays_unknown(self):
        self.edit("requirements", lambda x: x.update(capacity=None, target=None))
        files, _, warnings = project.load(self.root)
        self.assertIsNone(files["requirements"]["capacity"])
        self.assertIn("Unknown platform capacity", warnings)
        self.assertIn("Unknown target channel count", warnings)

    def test_unmapped_duplicate_and_orphan_contacts(self):
        def identify(connector=None):
            def revise(a):
                p = a["parts"][0]
                p["contact"] = "A"
                if connector:
                    p["connector"] = connector

            self.edit("assembly", revise)

        identify()
        with self.assertRaisesRegex(ValueError, "together"):
            project.load(self.root)
        identify("J1")
        with self.assertRaisesRegex(ValueError, "duplicate physical contact"):
            project.load(self.root)
        identify("J2")
        self.assertIn("outside mapped scope", " ".join(project.load(self.root)[2]))

    def test_verified_status_requires_accepted_source(self):
        def reject(req):
            req["sources"].append(dict(id="ref", basis="verified", reference="test", review="rejected"))

        (self.root / "baseline.json").rename(self.root / "previous.json")
        self.edit("requirements", reject)
        self.edit("system", lambda s: s["links"][0].update(basis="verified", sourceRef="ref"))
        with self.assertRaisesRegex(ValueError, "accepted evidence"):
            project.load(self.root)

    def test_invalid_geometry(self):
        self.edit("assembly", lambda x: x["parts"][0]["shape"].update(radius=100))
        with self.assertRaisesRegex(ValueError, "tray"):
            project.load(self.root)

    def test_missing_cad_no_fallback(self):
        self.edit(
            "assembly", lambda x: x["parts"][0].update(shape=dict(type="step", file="../missing.step"))
        )
        with self.assertRaisesRegex(ValueError, "STEP"):
            project.load(self.root)

    def test_bad_motion(self):
        self.edit("presentation", lambda x: x["groups"][2].update(interval=[0.6, 0.6]))
        with self.assertRaisesRegex(ValueError, "compute"):
            project.load(self.root)

    def test_contact_slot_reassigned_in_assembly(self):
        def change(a):
            next(p for p in a["parts"] if p["id"] == "jack1")["contact"] = "B"

        self.edit("assembly", change)
        with self.assertRaisesRegex(ValueError, "C1.*jack1"):
            project.load(self.root)

    def test_four_individual_connectors(self):
        def revise(a):
            for p in a["parts"]:
                if p["id"].startswith("jack"):
                    p.update(connector="J" + p["id"][-1], contact="A")

        def wire(m):
            for i, p in enumerate(m["channels"], 1):
                p.update(connector="J" + str(i), contact="A")

        self.edit("assembly", revise)
        self.edit("mapping", wire)
        with self.assertRaisesRegex(ValueError, "baseline"):
            project.load(self.root)
        (self.root / "baseline.json").rename(self.root / "previous.json")
        files, parts, warnings = project.load(self.root)
        self.assertEqual(len({c["connector"] for c in files["mapping"]["channels"]}), 4)
        self.assertIn("baseline", " ".join(warnings))

    def test_capacitor_exceeds_clearance(self):
        def move(a):
            next(p for p in a["parts"] if p["id"] == "capTop")["at"][2] += 10

        self.edit("assembly", move)
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("capTop_01 to board1", result.stderr)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            audit.verify(self.out)

    def test_keepout_violation(self):
        self.edit("assembly", lambda x: x["checks"][-1].update(bounds=[[-65, -60, 3], [-37, -45, 25]]))
        self.assertIn("quad keepout vs", self.build().stderr)

    def test_nearer_scale_is_larger(self):
        scene = dict(camera=dict(yaw=0, pitch=0, fov=90), groups=[dict(id="g")])
        parts = [dict(id="near", group="g", at=[1, -5, 0]), dict(id="far", group="g", at=[1, 0, 0])]
        record = dict(camera_mm=[0, -10, 0], parts_px=dict(near=[60, 50], far=[55, 50]))
        self.assertEqual(audit.perspective(scene, parts, record, False, 100, 100), 0)
        record["parts_px"]["near"] = [52, 50]
        with self.assertRaisesRegex(ValueError, "perspective projection"):
            audit.perspective(scene, parts, record, False, 100, 100)

    def test_projection_drift(self):
        a = dict(camera_mm=[0, -300, 30], parts_px={"P": [4, 4]}, groups_px={"G": [5, 5]})
        b = dict(a, parts_px={"P": [4, 7]})
        with self.assertRaisesRegex(ValueError, "projection delta"):
            audit.projections(a, b, 800, 400)

    def test_profile_volume_orientation(self):
        for s in (dict(type="box", size=[2, 4, 6]), dict(type="frame", size=[4, 2, 4], opening=[2, 2])):
            pts, tris = geometry.shape_mesh(s, self.root)
            volume = 0
            for tri in tris:
                (a, b, c), (d, e, f), (g, h, i) = [pts[k] for k in tri]
                volume += (a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)) / 6
            self.assertAlmostEqual(volume, 48 if s["type"] == "box" else 24)

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "optional CadQuery environment")
    def test_cad_origin_units_and_rotation(self):
        import cadquery as cq

        p = self.root / "offset.step"
        cq.exporters.export(cq.Workplane().box(4, 6, 8).translate((10, 0, 4)), str(p))
        s = dict(type="step", file=p.name, rotate=[0, 0, 90])
        pts, _ = geometry.shape_mesh(s, self.root)
        lo, hi = geometry.extents(pts)
        for a, b in zip(lo + hi, [-3, 8, 0, 3, 12, 8]):
            self.assertAlmostEqual(a, b, places=5)
        self.edit("assembly", lambda a: a["parts"][0].update(shape=s))
        files, parts, _ = project.load(self.root)
        self.assertIn("STEP/tray", hardware.inputs(self.root, files, parts))

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "optional CadQuery environment")
    def test_step_export_and_reimport(self):
        import cadquery as cq

        files, parts, _ = project.load(self.root)
        path = self.root / "product.step"
        geometry.step(parts, files["assembly"]["materials"], self.root, path)
        cad = cq.importers.importStep(str(path))
        box = cad.val().BoundingBox()
        self.assertEqual(len(cad.solids().vals()), len(parts))
        self.assertAlmostEqual(box.xlen, 160, places=4)
        self.assertAlmostEqual(box.zmax, 49, places=4)
        self.assertAlmostEqual(box.ymin, -60.1, places=4)

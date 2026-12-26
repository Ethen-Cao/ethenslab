"""Public project, lens, plate and motion contracts for the industrial library."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geometry  # noqa: E402
import hardware  # noqa: E402
import industrial  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402
import travel  # noqa: E402

DEMO = ROOT / "assets/examples/studio"


class PackagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.parts, warnings = project.load(DEMO)
        cls.rules = cls.files["assembly"]
        cls.report = {}
        with TemporaryDirectory() as tmp:
            cls.scene = hardware.generate(DEMO, cls.files, cls.parts, warnings, Path(tmp), cls.report)
        cls.bounds = {p["id"]: p["bounds"] for p in cls.scene["parts"]}

    def test_reference_geometry(self):
        self.assertTrue(self.scene["concept"])
        self.assertEqual(self.scene["studio"]["macro"], "jack1")
        self.assertEqual(len(self.scene["channels"]), 4)
        self.assertEqual(self.bounds["fins_24"][0][2], self.bounds["lid"][1][2])
        self.assertFalse(any("reference" in p for p in self.scene["parts"]))
        self.assertEqual(
            {r["type"] for r in self.report["spatialChecks"]},
            {
                "contact",
                "clearance",
                "aligned",
                "quad",
                "verticalTravel",
                "keepout",
                "aperture",
                "caseFastener",
                "caseProfile",
                "edgeLink",
                "thermalStack",
            },
        )
        self.assertGreater(self.report["spatialChecks"][-1]["pairs"], 500)

    def test_legacy_project(self):
        root = ROOT / "assets/examples/recorder"
        files, parts, warnings = project.load(root)
        with TemporaryDirectory() as tmp:
            scene = hardware.generate(root, files, parts, warnings, Path(tmp), {})
        self.assertNotIn("studio", scene)
        self.assertFalse(any("lod" in p for p in parts))
        self.assertEqual(scene["channels"], self.scene["channels"])

    def test_declared_openings(self):
        for part, axis, shift, error in [
            ("power", 0, 0.3, "outside aperture"),
            ("lan0", 2, -0.3, "outside aperture"),
            ("usb0", 1, 4, "span panel"),
        ]:
            with self.subTest(part=part), self.assertRaisesRegex(ValueError, error):
                items = deepcopy(self.parts)
                bounds = deepcopy(self.bounds)
                next(p for p in items if p["id"] == part)["at"][axis] += shift
                for v in bounds[part]:
                    v[axis] += shift
                project.checks(self.rules, items, bounds)

    def test_swapped_coax_locations(self):
        items = deepcopy(self.parts)
        a, b = [p for p in items if p["id"] in ("jack1", "jack3")]
        a["at"], b["at"] = b["at"], a["at"]
        with self.assertRaisesRegex(ValueError, "quad contact"):
            project.checks(self.rules, items, self.bounds)

    def test_service_motion(self):
        # Both endpoints clear. Only an intermediate pose intersects.
        groups = [
            dict(id="a", interval=[0, 0.65], offset=[0, 0, 10]),
            dict(id="b", interval=[0.3, 1], offset=[0, 0, 12]),
        ]
        parts = [dict(id=i, group=i) for i in ("a", "b")]
        bounds = {"a": [[0, 0, 0], [2, 2, 2]], "b": [[0, 0, 5], [2, 2, 7]]}
        delta, t = travel.minimum(*groups)
        self.assertLess(delta, -3)
        self.assertTrue(0.3 < t < 0.65)
        with self.assertRaisesRegex(ValueError, "travel"):
            travel.vertical(groups, parts, bounds)
        groups[0]["offset"][1] = 1
        with self.assertRaisesRegex(ValueError, "vertical"):
            travel.vertical(groups, parts, bounds)

    def test_project_limits(self):
        for config in (
            dict(lod=True),
            dict(lod=4),
            dict(macro="missing"),
            dict(open="nonexistent"),
            dict(url="http"),
        ):
            with self.subTest(config=config), self.assertRaises(ValueError):
                project.studio(dict(studio=config), {}, {})
        with self.assertRaisesRegex(ValueError, "microfinish"):
            project.studio(dict(studio={}), {"steel": {"finish": {"grain": 0.3}}}, {})
        for src in ("../boards.json", "/tmp/boards.json", "sub/boards.json"):
            with self.assertRaisesRegex(ValueError, "include"):
                project.expand(DEMO, dict(include=[src]))

    def test_fragment_change_detected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "copy"
            shutil.copytree(DEMO, root)
            original = hardware.inputs(root, self.files, self.parts)
            self.assertIn("palette/industrial", original)
            file = root / "boards.json"
            file.write_bytes(file.read_bytes() + b"\n")
            self.assertNotEqual(hardware.inputs(root, self.files, self.parts), original)

    def test_through_cut_volume(self):
        # Mesh signed volume equals plate minus the rectangular opening.
        panel = dict(
            type="component",
            kind="panel",
            size=[60, 4, 23],
            finish="face",
            openings=[dict(cut=[-5, 2, 12, 8], mate="J")],
        )
        _, pts, faces = next(kit.component(panel, 2).meshes())
        volume = 0
        for i, j, k in faces:
            x, y, z = pts[i]
            a, b, c = pts[j]
            d, e, f = pts[k]
            volume += (x * (b * f - c * e) - y * (a * f - c * d) + z * (a * e - b * d)) / 6
        self.assertAlmostEqual(volume, 4 * (60 * 23 - 12 * 8))
        panel["openings"].append(dict(cut=[-7, 2, 5], mate="K"))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            kit.component(panel, 2)

    def test_ports_orientation_and_detail(self):
        for kind in industrial.PORTS:
            for lod in range(3):
                with self.subTest(kind=kind, lod=lod):

                    def bounds(rear):
                        shape = dict(type="component", kind=kind, rear=rear)
                        streams = list(kit.component(shape, lod).meshes())
                        self.assertTrue(all(m in self.rules["materials"] for m, _, _ in streams))
                        return geometry.extents(v for _, pts, _ in streams for v in pts)

                    front, back = bounds(False), bounds(True)
                    self.assertAlmostEqual(front[0][1], -back[1][1])
                    self.assertAlmostEqual(front[1][1], -back[0][1])

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "CadQuery optional")
    def test_cad_port_bodies(self):
        for kind in industrial.PORTS:
            with self.subTest(kind=kind):
                b = kit.component(dict(type="component", kind=kind), 2)
                solid = b.cad()
                self.assertTrue(solid.isValid() and solid.Volume() > 0)
                bbox = solid.BoundingBox()
                a, c = geometry.extents(v for _, pts, _ in b.meshes() for v in pts)
                for v, w, length in zip(a, c, [bbox.xlen, bbox.ylen, bbox.zlen]):
                    self.assertAlmostEqual(w - v, length, delta=0.02)

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "CadQuery optional")
    def test_signed_datum_and_step_readback(self):
        import audit

        recipe = dict(type="component", kind="fin", length=32)
        item = dict(id="rib", group="cap", shape=recipe, lod=2, at=[-3, 0, 41], material="graphite")
        scene = dict(groups=[dict(bounds=[[-4.89, -16, 41], [-1.11, 16, 49]])])
        with TemporaryDirectory() as tmp:
            step = Path(tmp) / "rib.step"
            geometry.step([item], self.rules["materials"], DEMO, step)
            result = audit.step(step, scene)
            self.assertEqual(result["maxDeltaMM"], 0)
            # A reflected fin has exactly the same width, depth and overall height.
            scene["groups"][0]["bounds"] = [[-4.89, -16, 33], [-1.11, 16, 41]]
            with self.assertRaisesRegex(ValueError, "drift"):
                audit.step(step, scene)

    def test_detail_switches_preserve_identity(self):
        for lod in [0, 1, 2]:
            files, items, warnings = project.load(DEMO)
            for item in items:
                if "lod" in item:
                    item["lod"] = lod
            files["presentation"]["studio"]["lod"] = lod
            with self.subTest(lod=lod), TemporaryDirectory() as tmp:
                scene = hardware.generate(DEMO, files, items, warnings, Path(tmp), {})
                self.assertEqual(
                    [p["id"] for p in scene["parts"]], [p["id"] for p in self.scene["parts"]]
                )
                self.assertEqual(scene["channels"], self.scene["channels"])

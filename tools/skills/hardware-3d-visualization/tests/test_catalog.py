"""Checks across the component registry, panel, logical paths and exchange formats."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402
import hardware  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
import mounting  # noqa: E402
import project  # noqa: E402
import topology  # noqa: E402


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "fixture"
        shutil.copytree(ROOT / "assets/examples/io_fixture", self.root)
        self.data = project.read(self.root / "assembly.json")
        self.parts = {p["id"]: p for p in self.data["parts"]}

    def read(self):
        project.save(self.root / "assembly.json", self.data)
        return project.load(self.root, strict=True)

    def test_fixture(self):
        files, parts, warnings = self.read()
        report = {}
        scene = hardware.generate(self.root, files, parts, warnings, self.root, report)
        self.assertTrue(scene["concept"])
        self.assertEqual(len(scene["channels"]), 4)
        self.assertEqual(
            [p["id"] for p in scene["parts"] if p.get("housing") == "coaxBank"],
            ["cam1", "cam2", "cam3", "cam4"],
        )
        fixture_families = set(catalog.FAMILIES) - {"vehicle_headers", "vehicle_io", "amp_headers"}
        self.assertEqual(
            fixture_families,
            {catalog.lookup(p["spec"])[0] for p in scene["parts"] if "spec" in p},
        )
        checks = report["spatialChecks"]
        cuts = [c for c in checks if c["type"] == "aperture"]
        self.assertEqual((len(cuts), sum(c["face"] == "rear" for c in cuts)), (18, 5))
        self.assertTrue(all(c["minEdge"] > 0 for c in cuts))
        self.assertEqual(sum(c["holes"] for c in cuts), 2)
        self.assertTrue(any(c["type"] == "verticalTravel" and c["pairs"] for c in checks))
        self.assertEqual(
            sum(key.startswith("catalog/") for key in hardware.inputs(self.root, files, parts)),
            len(fixture_families) + 1,
        )
        self.assertFalse(any("mating" in p for p in parts if "mount" in p))

    def test_rotation_and_rear_mirror_keep_pin_numbers(self):
        shape = dict(self.parts["coaxBank"]["shape"], roll=90, rear=True)
        self.assertEqual(
            catalog.describe(shape)["ports"], [[-3.5, 3.5], [-3.5, -3.5], [3.5, 3.5], [3.5, -3.5]]
        )
        dsub = dict(self.parts["dsub"]["shape"], roll=270, rear=True)
        info = catalog.describe(dsub)
        self.assertEqual(info["cutout"], [10.2, 18.6])
        self.assertEqual(info["holes"], [[0, -12.5, 3.1], [0, 12.5, 3.1]])
        for invalid in (
            dict(roll=True),
            dict(roll=-1),
            dict(rear=1),
            dict(spec="../bad"),
            dict(width=16),
            dict(_section=1),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                catalog.describe({**shape, **invalid})

    def test_rear_legend_rotates_without_mirroring_mount_coordinates(self):
        panel = dict(
            type="component",
            kind="panel",
            finish="face",
            size=[60, 3, 22],
            openings=[],
            legends=[[7, 1, "AB", 2]],
            ticks=True,
        )
        for style in ({}, {"printStyle": "outline"}):

            def ink(back):
                part = kit.component(dict(panel, **style, rear=back), 1)
                return [
                    (x, y, z)
                    for mat, pts, _ in part.meshes()
                    if mat in ("ink", "mark")
                    for x, y, z in pts
                ]

            front, back = ink(False), ink(True)
            self.assertTrue(front and len(front) == len(back))
            for (x, y, z), (u, v, w) in zip(front, back):
                self.assertAlmostEqual(x + u, 14)
                self.assertAlmostEqual(y, -v)
                self.assertGreaterEqual(v, 1.5)
                self.assertAlmostEqual(z, w)

    def test_mount_plane_cut_and_clearance(self):
        files, parts, _ = self.read()
        items = {p["id"]: p for p in parts}
        panel = items["frontPlate"]
        p = items["coaxBank"]
        cut = panel["shape"]["openings"][0]
        self.assertEqual(mounting.aperture(panel, p, cut)["minEdge"], 0.2)
        with self.assertRaisesRegex(ValueError, "cutout"):
            mounting.aperture(panel, p, dict(cut, cut=[0, 0, 16.4, 16.4]))
        with self.assertRaisesRegex(ValueError, "plane"):
            mounting.aperture(panel, dict(p, at=[-78, -24, 58]), cut)
        with self.assertRaisesRegex(ValueError, "orientation"):
            mounting.aperture(panel, dict(p, shape=dict(p["shape"], rear=True)), cut)
        with self.assertRaisesRegex(ValueError, "span"):
            catalog.measure(mounting.full_shape(p), 20, 2)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            mounting.check_mounts(parts, {}, [])
        self.assertTrue(files["assembly"]["verticalTravel"])

    def test_port_errors(self):
        bank = self.parts["coaxBank"]
        ports = bank["ports"]
        bank["ports"] = ports[:3]
        with self.assertRaisesRegex(ValueError, "port count"):
            self.read()
        bank["ports"] = ports
        ports[0]["id"] = "terminal"
        with self.assertRaisesRegex(ValueError, "port id"):
            self.read()
        ports[0]["id"] = "cam1"
        bank["shape"]["_section"] = 1
        with self.assertRaises(ValueError):
            self.read()

    def test_obstruction_and_overlapping_plug_reservations(self):
        a = dict(id="a", at=[0, 0, 0], shape=dict(kind="catalog"), mating=[6, 8, 5])
        b = dict(a, id="b", at=[5, 0, 0])
        ca = dict(type="aperture", part="a")
        bounds = {"a": [[-1, -2, -1], [1, 3, 1]], "b": [[4, -2, -1], [6, 3, 1]]}
        with self.assertRaisesRegex(ValueError, "overlapping mating"):
            mounting.check_mounts([a, b], bounds, [ca, dict(ca, part="b")])
        bounds["b"] = [[1.5, -3, 0], [2, -2, 1]]
        with self.assertRaisesRegex(ValueError, "blocked mating"):
            mounting.check_mounts([a], bounds, [ca])

    def test_shared_services_are_traced_once(self):
        files, parts, _ = self.read()
        system = files["system"]
        mapping = files["mapping"]
        rows = mapping["channels"]
        link = dict(
            id="return1",
            channel="aux",
            source="bank",
            target="src1",
            basis="proposal",
            label="Bias",
            signal="power",
        )
        system["links"].append(link)
        base = deepcopy({"system": system, "mapping": mapping})
        rows[0]["services"] = ["return1"]
        ids = [p["id"] for p in parts]
        topology.validate(system, mapping, ids)
        with self.assertRaisesRegex(ValueError, "baseline mismatch"):
            topology.validate(system, mapping, ids, base)
        rows[1]["services"] = ["return1"]
        with self.assertRaisesRegex(ValueError, "duplicate mapped"):
            topology.validate(system, mapping, ids)
        del rows[1]["services"]
        link.update(source="src2", target="src3")
        with self.assertRaisesRegex(ValueError, "disconnected"):
            topology.validate(system, mapping, ids)

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "CadQuery unavailable")
    def test_same_material_overlap_and_touch(self):
        b = kit.Builder()
        for x in (0, 2):
            b.box("steel", (x, 0, 0), (2, 2, 2))
        self.assertTrue(interference.inspect_component(b)["ok"])
        b.box("steel", (3.5, 0, 0), (2, 2, 2))
        result = interference.inspect_component(b)
        self.assertFalse(result["ok"])
        self.assertEqual([r["volumeMM3"] for r in result["overlaps"]], [2.0])

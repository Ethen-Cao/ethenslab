"""Regress common cavities, keyed cutouts and the complete two-row assembly."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog  # noqa: E402
import hardware  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402
import vehicle_demo  # noqa: E402
import vehicle_views  # noqa: E402


def mount(key, **pose):
    return dict(type="component", kind="catalog", spec=key, **pose)


class VehicleTests(unittest.TestCase):
    def test_common_cavity_and_independent_ports(self):
        patterns = set()
        for tone in ("berry", "black", "blue", "green", "white", "brown"):
            shape = mount("vehicle_quad_" + tone)
            info = catalog.describe(shape)
            self.assertEqual(info["ports"], [[-2.8, 2.8], [2.8, 2.8], [-2.8, -2.8], [2.8, -2.8]])
            patterns.add(info["parameters"]["rib"])
            housing = kit.component(dict(shape, _section=0), 2)
            self.assertEqual(set(housing.port_ids), {None})
            for port in range(1, 5):
                contact = kit.component(dict(shape, _section=port), 2)
                self.assertEqual(set(contact.port_ids), {port})
        self.assertEqual(patterns, set(range(6)))
        self.assertNotIn("contour", catalog.describe(mount("mini_quad_z")))

    def test_clocking_and_actual_cutout_clearance(self):
        shape = mount("vehicle_pair_dual")
        front = catalog.describe(shape)
        self.assertEqual(front["ports"], [[-5, -1], [5, -1]])
        # Inside the rectangular envelope but outside the latch shoulders.
        self.assertLess(catalog._profile_gap(front["contour"], 10, 6), 0)
        self.assertGreater(catalog._profile_gap(front["contour"], 0, 6), 0)
        for rear in (False, True):
            pose = dict(shape, rear=rear, roll=90)
            data = catalog.describe(pose)
            for field in ("contour", "ports"):
                self.assertEqual(data[field], [[-z if rear else z, -x] for x, z in front[field]])
            self.assertEqual(catalog.measure(pose, 3, 2), catalog.measure(shape, 3, 2))

    def test_assembly_integration(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "vehicle"
            vehicle_demo.write(root)
            files, parts, warnings = project.load(root, strict=True)
            report = {}
            scene = hardware.generate(root, files, parts, warnings, root, report)
            self.assertTrue(scene["concept"])
            self.assertEqual(scene["channels"], [])
            self.assertEqual(len(scene["interfaces"]), 33)
            refs = {i["part"] for i in scene["interfaces"]}
            self.assertEqual(len(refs), 33)
            self.assertEqual({i["status"] for i in scene["interfaces"]}, {"proposal"})
            ids = {p["id"] for p in scene["parts"]}
            self.assertTrue({"mainBoard", "auxBoard"} | refs <= ids)
            cuts = [c for c in report["spatialChecks"] if c["type"] == "aperture"]
            self.assertEqual(len(cuts), 14)
            self.assertTrue(all(c["minEdge"] > 0 for c in cuts))
            self.assertEqual(
                {catalog.lookup(c["spec"])[0] for c in cuts},
                {"vehicle_io", "vehicle_headers", "shielded_io"},
            )
            self.assertIn("mating", vehicle_views.VIEWS)
            with self.assertRaises(FileExistsError):
                vehicle_demo.write(root)
            assembly = project.read(root / "assembly.json")
            assembly["parts"][0]["shape"]["openings"][0]["_contour"] = [[0, 0]]
            project.save(root / "assembly.json", assembly)
            with self.assertRaisesRegex(ValueError, "_contour"):
                project.load(root)

    def test_every_contact_can_be_selected_without_adding_signals(self):
        ports = [row["part"] for row in vehicle_demo.panels()[1]]
        docs = vehicle_demo.documents(ports, gap=6)
        plugged = [p for p in docs["assembly"]["parts"] if p["group"] == "harness"]
        self.assertEqual([p["id"] for p in plugged], ["plug_" + uid for uid in ports])
        self.assertEqual(docs["mapping"]["channels"], [])
        self.assertEqual(docs["requirements"]["enabled"], 0)
        motions = docs["presentation"]["groups"]
        self.assertLess(motions[-1]["interval"][1], min(g["interval"][0] for g in motions[:-1]))

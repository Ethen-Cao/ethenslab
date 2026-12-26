"""CAD input and export invariants for the optional panel directory."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import interfaces  # noqa: E402
import project  # noqa: E402
import topology  # noqa: E402


class InterfaceDirectory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, parts, _ = project.load(ROOT / "assets/examples/gateway", strict=True)
        cls.ids = {p["id"]: p for p in parts}

    def setUp(self):
        self.data = deepcopy(self.files)
        self.rows = self.data["mapping"]["interfaces"]
        self.parts = deepcopy(self.ids)
        self.sources = {s["id"]: s for s in self.data["requirements"]["sources"]}

    def resolve(self):
        return interfaces.resolve(self.data, self.parts, self.sources)

    def test_claims_are_derived_and_filtered(self):
        self.sources["mockup"]["reference"] = "internal-only"
        entries = self.resolve()
        self.assertEqual(len(entries), 11)
        self.assertEqual({e["part"] for e in entries if e["face"] == "rear"}, {"usbTop", "usbLow"})
        self.assertEqual(entries[0]["path"], ["Camera 1", "Deserializer", "Video processor"])
        self.assertEqual(entries[4]["path"], ["Video processor", "Network switch", "Uplink"])
        self.assertTrue(all("sourceRef" not in e and "route" not in e for e in entries))
        self.assertNotIn("internal-only", str(entries))
        self.sources["fixture"] = dict(review="pending", basis="verified")
        self.rows[0]["sourceRef"] = "fixture"
        with self.assertRaisesRegex(ValueError, "accepted"):
            self.resolve()
        self.sources["fixture"]["review"] = "accepted"
        self.assertEqual(self.resolve()[0]["status"], "proposal")
        self.sources["mockup"]["review"] = "rejected"
        with self.assertRaisesRegex(ValueError, "rejected"):
            self.resolve()

    def test_inventory_and_marks(self):
        for key, value, pattern in [
            ("ref", "j1.b", "duplicate"),
            ("part", "cameraBank", "housing"),
            ("spec", "obd16_socket", "wrong physical"),
            ("markPanel", "rearCover", "wrong side"),
            ("mark", "MISSING", "not printed"),
            ("route", ["in2", "out1"], "channel"),
            ("aggregate", 1, "boolean"),
        ]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, pattern):
                self.rows[0] = dict(self.files["mapping"]["interfaces"][0], **{key: value})
                self.resolve()
        self.rows[0] = self.files["mapping"]["interfaces"][0]
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, "missing physical ports"):
            self.resolve()

    def test_port_count_and_diagnostic_shell(self):
        counts = self.data["requirements"]["interfaceCounts"]
        for n in [1, True, 2.0]:
            counts["rj45_dual"] = n
            with self.assertRaisesRegex(ValueError, "interfaceCounts"):
                self.resolve()
        counts["rj45_dual"] = 2
        self.parts["frontCover"]["shape"]["legends"][1][2] = "OBD / DIAG"
        self.rows[4]["mark"] = "OBD / DIAG"
        with self.assertRaisesRegex(ValueError, "diagnostic socket"):
            self.resolve()

    def test_route_and_baseline(self):
        self.rows[4]["route"] = ["link", "in1"]
        with self.assertRaisesRegex(ValueError, "disconnected"):
            self.resolve()
        self.rows[4]["route"] = ["link", "net2"]
        with self.assertRaisesRegex(ValueError, "aggregate"):
            self.resolve()
        self.rows[4]["aggregate"] = self.rows[5]["aggregate"] = True
        self.resolve()
        baseline = {k: self.files[k] for k in ("system", "mapping")}
        with self.assertRaisesRegex(ValueError, "interfaces.J2.1.route"):
            topology.validate(self.data["system"], self.data["mapping"], self.parts, baseline)

    def test_detail_targets(self):
        options = self.data["presentation"]
        options.update(language="zh-CN", detailParts=["jack1", "jack2"])
        interfaces.presentation(options, self.parts)
        for ids in [
            ["jack1"],
            ["jack2", "jack1"],
            ["jack1", "jack1"],
            ["jack1", "serviceBank"],
            ["jack1", "cameraBank"],
            ["jack1", "tray"],
            ["jack1", []],
        ]:
            options["detailParts"] = ids
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, "detailParts"):
                interfaces.presentation(options, self.parts)

    def test_directory_cannot_promote_a_connector_or_relabel_its_neighbour(self):
        self.sources["service"] = dict(review="accepted", basis="verified")
        service = next(r for r in self.rows if r["part"] == "service")
        service["sourceRef"] = "service"
        result = next(r for r in self.resolve() if r["part"] == "service")
        self.assertEqual(result["status"], "proposal")
        service["mark"] = "DC IN"
        with self.assertRaisesRegex(ValueError, "outside its connector"):
            self.resolve()

    def test_reverse_traversal_does_not_hide_a_shared_route(self):
        self.rows[4]["route"] = ["net2", "link"]
        with self.assertRaisesRegex(ValueError, "aggregate"):
            self.resolve()

    def test_diagnostic_mark_with_reference_is_checked(self):
        self.parts["frontCover"]["shape"]["legends"][1][2] = "J2 OBD"
        self.rows[4]["mark"] = "J2 OBD"
        with self.assertRaisesRegex(ValueError, "diagnostic socket"):
            self.resolve()

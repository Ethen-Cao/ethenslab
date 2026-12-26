"""Offline system → native overview → contact binding checks."""

import base64
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import quote
import xml.etree.ElementTree as ET
import zlib

SKILL = Path(__file__).resolve().parents[1]
EXAMPLE = SKILL / "assets/examples/recorder"
SIBLING = SKILL.parent / "cockpit-system-diagram"
sys.path.insert(0, str(SKILL / "scripts"))
import topology  # noqa: E402


class TopologyTests(unittest.TestCase):
    def setUp(self):
        def load(name):
            return json.loads((EXAMPLE / (name + ".json")).read_text(encoding="utf-8"))

        self.system, self.mapping, self.base = map(load, ("system", "mapping", "baseline"))
        self.parts = {r["part"] for r in self.mapping["channels"]}
        self.parts.update(part for ids in self.mapping["components"].values() for part in ids)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.drawing = Path(tmp.name) / "new.drawio"

    def validation(self, baseline=None):
        return topology.validate(self.system, self.mapping, self.parts, baseline)

    def export(self):
        topology.export_drawio(self.system, self.drawing)
        return ET.parse(self.drawing)

    def test_independent_switch_outlets(self):
        self.system = json.loads((EXAMPLE.parent / "gateway" / "system.json").read_text())
        graph = self.export()
        topology.check_drawio(self.system, self.drawing)

        def turns(key):
            return [int(p.attrib["x"]) for p in graph.findall(f".//object[@id='{key}']//Array/mxPoint")]

        top, low = turns("net1"), turns("net2")
        self.assertEqual(len(top), 2)
        self.assertEqual([x + 16 for x in top], low)
        label = graph.find(".//mxCell[@id='view-label']/mxGeometry/mxPoint")
        self.assertLess(float(label.attrib["y"]), 0)

    def test_baseline_and_layout_independence(self):
        self.assertTrue(self.validation())
        self.system["nodes"].reverse()
        self.mapping["channels"].reverse()
        self.system["nodes"][0]["column"] = 6
        self.assertEqual(self.validation(self.base), [])

    def test_diff_finds_panel_interface_without_disclosing_source(self):
        gateway = EXAMPLE.parent / "gateway"
        base = {
            name: json.loads((gateway / (name + ".json")).read_text()) for name in ("system", "mapping")
        }
        self.system = deepcopy(base["system"])
        self.export()
        edge = next(e for e in self.system["links"] if e["id"] == "net1")
        edge["label"] = "Changed"
        changes = topology.diff(self.system, self.drawing, base)["changes"]
        row = next(item for item in changes if item["id"] == "net1")
        self.assertIn("lan1", row["affectedParts"])
        self.assertNotIn("lan2", row["affectedParts"])
        self.assertNotIn("sourceRef", row)

    def test_self_consistent_swaps_require_independent_schedule(self):
        for i, channel in enumerate(("C2", "C1")):
            self.system["links"][i]["channel"] = channel
            self.mapping["channels"][i]["channel"] = channel
        self.assertTrue(self.validation())
        with self.assertRaisesRegex(ValueError, "in1.channel"):
            self.validation(self.base)

    def test_complete_mapping_and_unique_physical_and_logical_slots(self):
        rows = self.mapping["channels"]
        for key in ("channel", "contact", "part", "vc"):
            with self.subTest(key=key):
                previous = rows[1][key]
                rows[1][key] = rows[0][key]
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    self.validation()
                rows[1][key] = previous
        rows[0]["vc"] = False
        with self.assertRaisesRegex(ValueError, "virtual channel"):
            self.validation()
        rows.pop(0)
        with self.assertRaisesRegex(ValueError, "missing mapping.*C1"):
            self.validation()

    def test_direct_non_video_and_unmapped_mockup(self):
        edge = self.system["links"][-1]
        edge.update(signal="communication", direction="both")
        direct = dict(
            channel=edge["channel"], edge=edge["id"], contact="A", connector="J2", part="jack1"
        )
        self.mapping["channels"] = [direct]
        base = deepcopy({"system": self.system, "mapping": self.mapping})
        self.assertEqual(self.validation(base), [])
        direct["vc"] = 1
        with self.assertRaisesRegex(ValueError, "output"):
            self.validation()
        self.mapping["channels"] = []
        self.assertIn("mockup", self.validation()[0])
        with self.assertRaisesRegex(ValueError, "baseline mismatch"):
            self.validation(base)

    def test_wrong_part_and_disconnected_route(self):
        row = self.mapping["channels"][0]
        row["output"] = "record"
        with self.assertRaisesRegex(ValueError, "discontinuous"):
            self.validation()
        self.parts.remove(row["part"])
        with self.assertRaisesRegex(ValueError, "assembly part"):
            self.validation()

    def test_reassignment_of_two_existing_parts(self):
        targets = self.mapping["components"]
        targets["des"], targets["host"] = targets["host"], targets["des"]
        self.assertTrue(self.validation())
        with self.assertRaisesRegex(ValueError, "components.des"):
            self.validation(self.base)

    def test_native_preview_and_sibling_contract(self):
        for i, (signal, direction) in enumerate(
            zip(sorted(topology.SIGNALS), ("forward", "reverse", "both", "none", "both", "forward"))
        ):
            self.system["links"][i].update(signal=signal, direction=direction, lineRole="secondary")
        self.system["links"][0]["basis"] = "verified"
        self.export()
        topology.check_drawio(self.system, self.drawing)
        result = subprocess.run(
            [sys.executable, "-B", str(SIBLING / "scripts/check-drawio.py"), str(self.drawing)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["warnings"], [])

    def test_layout_only_manual_edit_is_preserved(self):
        graph = self.export()
        graph.find(".//object[@id='host']/mxCell/mxGeometry").set("x", "728")
        graph.write(self.drawing, encoding="utf-8")
        saved = self.drawing.read_bytes()
        topology.check_drawio(self.system, self.drawing)
        with self.assertRaises(FileExistsError):
            topology.export_drawio(self.system, self.drawing)
        self.assertEqual(saved, self.drawing.read_bytes())

    def test_compact_title_and_subtitle_are_checked_with_legacy_fallback(self):
        self.system["title"] = "Camera & display <concept>"
        graph = self.export()
        topology.check_drawio(self.system, self.drawing)
        title = graph.find(".//object[@id='title']")
        subtitle = graph.find(".//object[@id='subtitle']")
        self.assertEqual(title.get("hardwareView"), "compact-v1")
        title.set("label", "Unrelated product")
        subtitle.set("label", "Final product / Verified links")
        for marked in (True, False):
            if not marked:
                del title.attrib["hardwareView"]
            result = topology.diff(self.system, self.save(graph))
            self.assertEqual({item["field"] for item in result["changes"]}, {"title", "subtitle"})
            with self.assertRaisesRegex(ValueError, "Verified links"):
                topology.check_drawio(self.system, self.drawing)

    def test_compact_parent_and_explicit_native_parent(self):
        graph = self.export()
        node = graph.find(".//object[@id='screen']")
        node.find("mxCell").set("parent", "host")
        with self.assertRaisesRegex(ValueError, "parent"):
            topology.check_drawio(self.system, self.save(graph))
        # A native hierarchical page may have its own headings and layout.
        del graph.find(".//object[@id='title']").attrib["hardwareView"]
        graph.find(".//object[@id='subtitle']").set("label", "External links")
        node.set("symbolType", "display")
        topology.check_drawio(self.system, self.save(graph))
        screen = next(n for n in self.system["nodes"] if n["id"] == "screen")
        screen["parent"] = "host"
        topology.check_drawio(self.system, self.drawing)
        node.find("mxCell").set("parent", "1")
        with self.assertRaisesRegex(ValueError, "parent"):
            topology.check_drawio(self.system, self.save(graph))
        with self.assertRaisesRegex(ValueError, "flat nodes"):
            topology.export_drawio(self.system, self.drawing.with_name("flat.drawio"))

    def test_metadata_and_visible_caption_drift(self):
        graph = self.export()
        a, b = [graph.find(f".//object[@id='{key}']") for key in ("in1", "in2")]
        a.set("channelKey", "C2")
        result = topology.diff(self.system, self.save(graph))
        self.assertIn("duplicate channel", result["issues"][0])
        b.set("channelKey", "C1")
        with self.assertRaisesRegex(ValueError, "channel"):
            topology.check_drawio(self.system, self.save(graph))
        a.set("signalClass", "power")
        a.set("lineRole", "secondary")
        a.set("basis", "verified")
        graph.find(".//mxCell[@id='in2-label']").set("value", "incorrect visible link rate")
        b.find("mxCell").set("style", "startArrow=blockThin;endArrow=none;")
        result = topology.diff(self.system, self.save(graph), self.base)
        self.assertFalse(result["issues"])
        self.assertEqual(
            {r["field"] for r in result["changes"]},
            {"channel", "signal", "lineRole", "direction", "basis", "caption"},
        )
        self.assertEqual([r["id"] for r in result["changes"] if r["field"] == "channel"], ["in1", "in2"])

    def save(self, graph):
        graph.write(self.drawing, encoding="utf-8")
        return self.drawing

    def test_three_way_port_conflict_preserves_all_values(self):
        graph = self.export()
        graph.find(".//object[@id='out1']/mxCell").set("target", "screen")
        self.system["links"][4]["target"] = "disk"
        result = topology.diff(self.system, self.save(graph), self.base)
        (conflict,) = result["changes"]
        self.assertEqual(
            (conflict["status"], conflict["baseline"], conflict["system"], conflict["drawing"]),
            ("conflict", "host", "disk", "screen"),
        )
        self.assertEqual({r["contact"] for r in conflict["affected"]}, {"A", "B"})
        self.assertIn(self.mapping["components"]["host"][0], conflict["affectedParts"])

    def test_missing_and_duplicate_cells_never_pass(self):
        graph = self.export()
        root = graph.find("diagram/mxGraphModel/root")
        root.remove(root.find("object[@id='in2']"))
        with self.assertRaisesRegex(ValueError, "in2"):
            topology.check_drawio(self.system, self.save(graph))
        root.append(deepcopy(root.find("object[@id='in1']")))
        with self.assertRaisesRegex(ValueError, "duplicate draw.io cell"):
            topology.extract(self.save(graph))

    def test_compressed_user_objects_bare_edges_and_page_identity(self):
        graph = self.export()
        page = graph.find("diagram")
        model = page.find("mxGraphModel")
        model.find(".//object[@id='in1']").tag = "UserObject"
        wrapper = model.find(".//object[@id='in2']")
        root = model.find("root")
        cell = wrapper.find("mxCell")
        cell.attrib.update(wrapper.attrib)
        root.remove(wrapper)
        root.append(cell)
        page.remove(model)
        raw = quote(ET.tostring(model, encoding="unicode")).encode("ascii")
        compressor = zlib.compressobj(wbits=-15)
        packed = compressor.compress(raw) + compressor.flush()
        page.text = base64.b64encode(packed).decode("ascii")
        renamed = deepcopy(page)
        renamed.set("id", "different")
        graph.getroot().insert(0, renamed)
        topology.check_drawio(self.system, self.save(graph))
        self.assertEqual(len(topology.extract(self.drawing)), 2)
        renamed.set("id", page.get("id"))
        with self.assertRaisesRegex(ValueError, "duplicate draw.io page"):
            topology.extract(self.save(graph))

    def test_malformed_and_ambiguous_input(self):
        for payload in (
            "<!DOCTYPE x><mxGraphModel/>",
            '<mxfile><diagram id="x">bad</diagram></mxfile>',
            "<mxfile/>",
            '<mxGraphModel><root><object id="a"><mxCell id="b"/></object></root></mxGraphModel>',
        ):
            with self.subTest(payload=payload):
                self.drawing.write_text(payload, encoding="utf-8")
                with self.assertRaises(ValueError):
                    topology.extract(self.drawing)

    def test_disconnected_keys_in_current_and_legacy_overviews(self):
        graph = self.export()
        graph.find(".//object[@id='record']").set("channelKey", "C1")
        for marked in (True, False):
            with self.subTest(marked=marked):
                if not marked:
                    del graph.find(".//object[@id='title']").attrib["hardwareView"]
                (page,) = topology.extract(self.save(graph))
                self.assertIn("headings", page)
                self.assertRegex(page["issues"][0], "duplicate channel C1: .*in1.*record.*flat overview")
                self.assertTrue(topology.diff(self.system, self.drawing)["issues"])

    def test_native_through_contact_must_match_signal_direction_and_side(self):
        src = SIBLING / "assets/cockpit-hardware-blocks.drawio"
        graph = ET.parse(src)
        page = graph.find("diagram[@id='camera-example']")
        for name, element, attr, value, reason in [
            ("coax-A", ".", "signalClass", "audio", "signal family"),
            ("trace-A", "mxCell", "source", "contact-B", "terminal"),
            ("coax-A", "mxCell", "style", "startArrow=none;endArrow=blockThin;entryY=0.5", "terminal"),
            ("trace-A", "mxCell", "style", "startArrow=blockThin;endArrow=none", "direction"),
            ("trace-A", "mxCell", "style", "", "unknown direction"),
            ("trace-A", "mxCell", "target", "feed-B", "same enclosure side"),
            ("coax-A", "mxCell", "target", "j2", "passive path"),
            ("ethernet-trace", "mxCell", "style", "startArrow=none;endArrow=none", "direction"),
        ]:
            with self.subTest(name=name, value=value):
                obj = page.find(f".//object[@id='{name}']").find(element)
                before = obj.get(attr)
                obj.set(attr, value)
                (snapshot,) = topology.extract(self.save(graph), "camera-example")
                obj.set(attr, before)
                self.assertTrue(
                    any("duplicate channel" in msg and reason in msg for msg in snapshot["issues"]),
                    snapshot["issues"],
                )

    def test_native_strip_accepts_direct_terminal_and_reversed_drawing_order(self):
        graph = ET.parse(SIBLING / "assets/cockpit-hardware-blocks.drawio")
        page = graph.find("diagram[@id='camera-example']")
        page.find(".//object[@id='coax-A']/mxCell").set("target", "contact-A")
        page.find(".//object[@id='trace-A']/mxCell").attrib.update(
            source="des", target="contact-A", style="startArrow=blockThin;endArrow=none"
        )
        (snapshot,) = topology.extract(self.save(graph), "camera-example")
        self.assertFalse(any("duplicate" in issue for issue in snapshot["issues"]))

    def test_native_channel_requires_one_connected_non_branching_passive_path(self):
        graph = ET.Element("mxGraphModel")
        root = ET.SubElement(graph, "root")
        for key in ("src", "j1", "j2", "dst"):
            ET.SubElement(
                root,
                "mxCell",
                id=key,
                vertex="1",
                layoutClass="connector" if key.startswith("j") else "device",
            )

        def wire(key, start, end):
            return ET.SubElement(
                root,
                "mxCell",
                id=key,
                edge="1",
                source=start,
                target=end,
                channelKey="CH",
                signalClass="video",
                style="startArrow=none;endArrow=blockThin",
            )

        wire("b", "j1", "j2")
        wire("a", "src", "j1")
        wire("c", "j2", "dst")

        def issues():
            return topology.extract(self.save(ET.ElementTree(graph)))[0]["issues"]

        self.assertEqual(issues(), [])
        stray = wire("stray", "j2", "j1")
        self.assertIn("branch", issues()[0])
        root.remove(stray)
        root.find("mxCell[@id='j1']").set("layoutClass", "processor")
        self.assertIn("reused active endpoint", issues()[0])
        root.find("mxCell[@id='j1']").set("layoutClass", "connector")
        root.remove(root.find("mxCell[@id='b']"))
        self.assertIn("no single passive path", issues()[0])

    def test_existing_sibling_pass_through_is_readable(self):
        path = SIBLING / "assets/cockpit-hardware-blocks.drawio"
        (page,) = topology.extract(path, "camera-example")
        self.assertIn("processor", {r["parent"] for r in page["nodes"]})
        self.assertFalse(any("duplicate" in issue for issue in page["issues"]))


if __name__ == "__main__":
    unittest.main()

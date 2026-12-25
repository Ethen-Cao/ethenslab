"""Offline acceptance of bundled models, privacy boundaries and port semantics."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from model import load, prepare
from render import extract, render, save

EXAMPLES = ROOT / "assets/examples"


class ProjectTests(unittest.TestCase):
    def test_all_views_roundtrip(self):
        for path in sorted(EXAMPLES.glob("*.json")):
            source = load(path)
            before = copy.deepcopy(source)
            for key in source.get("views", [None]):
                with self.subTest(source=path.name, view=key), tempfile.TemporaryDirectory() as folder:
                    out = Path(folder) / "view.svg"
                    svg = render(source, view=key, embed=True)
                    save(out, svg, False)
                    single = extract(out)
                    self.assertNotIn("views", single)
                    self.assertEqual(render(single, embed=True), svg)
                    self.assertEqual(render(single), render(source, view=key))
                    self.assertIsNone(ET.fromstring(render(single)).find("{*}metadata"))
            self.assertEqual(before, source)

    def test_unsupported_public_field(self):
        source = load(EXAMPLES / "pm-notify.json")
        for field in ["description", "timeLabel"]:
            source["views"]["ready"][field] = {"private": "unpublished"}
            with self.assertRaises(ValueError):
                render(source, view="ready", embed=True)
            del source["views"]["ready"][field]
        source["relations"]["enter"]["phase"] = {"private": "unpublished"}
        with self.assertRaises(ValueError):
            render(source, view="ready", embed=True)

    def test_select_only_required_items(self):
        source = load(EXAMPLES / "pm-notify.json")
        source["components"]["unused"] = ["secret", "private", "OEM"]
        source["views"]["rejected"]["title"] = "private"
        source["relations"]["unrelated"] = {"label": "private"}
        svg = render(source, view="ready", embed=True)
        self.assertNotIn("private", svg)
        self.assertNotIn("secret", svg)
        single = prepare(source, view="ready", embed=True)[2]
        self.assertEqual(len(single["components"]), 3)
        self.assertNotIn("ref", single["diagram"]["links"][0])
        source["views"]["ready"]["links"][0]["label"] = "changed"
        with self.assertRaises(ValueError):
            render(source, view="ready")

    def test_port_contract(self):
        for override in [{"role": "required"}, {"interface": "other"}, {"owner": "video"}]:
            model = load(EXAMPLES / "pm-notify.json")
            model["views"]["components"]["ports"]["socket-in"].update(override)
            with self.subTest(override=override), self.assertRaises(ValueError):
                render(model, view="components")

    def test_composite_instances(self):
        data = {
            "version": 2,
            "components": {"lib": ["Proxy", "代理库", "Tier1"]},
            "diagram": {
                "title": "双端代理",
                "type": "composite",
                "layout": [["left"], ["right"]],
                "instances": {"left": "lib", "right": "lib"},
                "links": [
                    {
                        "src": "left",
                        "dst": "right",
                        "relation": "assembly",
                        "label": "IService",
                        "srcPort": "consumer",
                        "dstPort": "provider",
                    }
                ],
                "ports": {
                    "consumer": {"role": "required", "interface": "IService", "owner": "left"},
                    "provider": {"role": "provided", "interface": "IService", "owner": "right"},
                },
            },
        }
        svg = render(data, embed=True)
        self.assertEqual(svg.count(">Proxy</text>"), 2)
        self.assertIn("需求接口", svg)
        self.assertIn("提供接口", svg)
        self.assertIn(">Tier1<", svg)

    def test_wrong_host_or_cyclic_parent(self):
        data = load(EXAMPLES / "sa8397.json")
        d = data["diagram"]
        d["parents"]["driver"] = "host"
        with self.assertRaises(ValueError):
            render(data)
        d["parents"]["driver"] = "guest"
        d["domains"][0]["parent"] = "guest"
        with self.assertRaises(ValueError):
            render(data)

    def test_no_clobber(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "diagram.svg"
            save(out, "previous", False)
            with self.assertRaises(FileExistsError):
                save(out, "new", False)
            self.assertEqual(out.read_text(), "previous")
            link = Path(folder) / "alias.svg"
            link.symlink_to(out)
            with self.assertRaises(ValueError):
                save(link, "new", True)
            self.assertEqual(out.read_text(), "previous")
            with self.assertRaises(UnicodeError):
                save(out, "\ud800", True)
            self.assertEqual(out.read_text(), "previous")

    def test_unique_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "wrong.json"
            out.write_text('{"components":{}, "components":{}}')
            with self.assertRaises(ValueError):
                load(out)

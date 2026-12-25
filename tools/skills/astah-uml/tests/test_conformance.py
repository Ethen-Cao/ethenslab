"""End-to-end conformance boundaries for both standalone and shared diagrams."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from astah_bridge import bridge
from compare import compare
from model import load, prepare
from render import render


def sample(name):
    return load(ROOT / "assets" / "examples" / (name + ".json"))


class Conformance(unittest.TestCase):
    def test_no_local_relation_or_investigation_in_strict(self):
        data = sample("route-service")
        d = data["views"]["callbacks"]
        d["conformance"] = "strict"
        with self.assertRaisesRegex(ValueError, "工程扩展"):
            render(data, view="callbacks")
        for e in data["relations"].values():
            e.update(relation="flow", label="RouteData")
        self.assertIn("«flow» RouteData", render(data, view="callbacks"))
        data["relations"]["notify"].update(relation="dataFlow")
        with self.assertRaisesRegex(ValueError, "工程扩展"):
            render(data, view="callbacks")
        d.update(conformance="engineering")
        self.assertIn("RouteData", render(data, view="callbacks"))
        trace = sample("investigation")
        trace["views"]["evidence"]["conformance"] = "strict"
        with self.assertRaisesRegex(ValueError, "standard"):
            render(trace, view="evidence")

    def test_boundary_and_mode(self):
        data = sample("dual-proxy")
        data["diagram"]["conformance"] = "strict"
        with self.assertRaisesRegex(ValueError, "工程边界"):
            render(data)
        for domain in data["diagram"]["domains"]:
            domain.update(type="os")
        self.assertIn("«executionEnvironment»", render(data))
        data["diagram"]["conformance"] = "unrecognized"
        with self.assertRaisesRegex(ValueError, "conformance"):
            render(data)

    def test_heading_is_separate_from_caption(self):
        data = sample("class-ends")
        d = data["diagram"]
        name = d.pop("frame")
        with self.assertRaisesRegex(ValueError, "frame"):
            render(data)
        d["conformance"] = "engineering"
        svg = ET.fromstring(render(data))
        self.assertEqual(svg.find("{*}title").text, d["title"])
        self.assertNotIn(d["title"], [n.text for n in svg.findall(".//{*}text")])
        d["frame"] = name
        self.assertIn(">" + name + "</text>", render(data))

    def test_role_aliases_and_native_bridge(self):
        data = sample("callback")
        d = data["diagram"]
        del data["components"]["driver"]
        d.update(instances={"driver": "panel"}, roles={"panel": "front", "driver": "rear"},
                 conformance="strict")
        svg = render(data)
        self.assertIn("front : Panel", svg)
        self.assertIn("rear : Panel", svg)
        _, (title, bases, _) = bridge.sequence(data)
        self.assertEqual(title, d["frame"])
        self.assertEqual(bases[0], ("front", "Panel"))
        self.assertEqual(bases[-1], ("rear", "Panel"))
        d["roles"]["panel"] = "rear"
        with self.assertRaisesRegex(ValueError, "名称重复"):
            render(data)
        d["roles"]["panel"] = ""
        self.assertIn(">:Panel</text>", render(data))
        with self.assertRaisesRegex(ValueError, "角色名"):
            bridge.sequence(data)
        d["roles"]["panel"] = "前排"
        with self.assertRaisesRegex(ValueError, "roles"):
            render(data)

    def test_investigation_metadata_does_not_override_relationship(self):
        data = sample("route-service")
        d = data["views"]["callbacks"]
        d["mode"] = "investigation"
        for e in data["relations"].values():
            e.update(kind="控制", basis="实测", relation="usage", label="IRoute")
        svg = ET.fromstring(render(data, view="callbacks", embed=True))
        self.assertEqual(svg.get("data-mode"), "investigation")
        self.assertTrue(all(p.get("stroke-dasharray") for p in svg.findall(".//{*}polyline")))
        self.assertIn("«use» E1 IRoute", "".join(svg.itertext()))
        self.assertNotIn("E1", svg.find("{*}metadata").text)
        data["relations"]["listen"]["blocked"] = True
        with self.assertRaisesRegex(ValueError, "阻断"):
            render(data, view="callbacks")

    def test_part_ownership_and_port_label(self):
        data = sample("parts")
        d = data["diagram"]
        d["ports"]["publicApi"]["interface"] = d["ports"]["api"]["interface"] = "IChanged"
        with self.assertRaisesRegex(ValueError, "接口名称"):
            prepare(data)
        d["ports"] = {k: p for k, p in d["ports"].items() if k in ("policyOut", "policyIn")}
        d["links"] = [d["links"][1]]
        d["domains"][0]["type"] = "node"
        with self.assertRaisesRegex(ValueError, "直属"):
            prepare(data)

    def test_compare_normalizes_coverage_and_legacy_self(self):
        old = sample("sequence-scopes")
        d = old["diagram"]
        d["fragments"][0].pop("covered")
        d["links"][1]["messageType"] = "self"
        new = deepcopy(old)
        new["diagram"]["fragments"][0]["covered"] = d["layout"][:]
        new["diagram"]["links"][1]["messageType"] = "sync"
        self.assertFalse(compare(old, new))
        new["diagram"]["fragments"][0]["covered"] = d["layout"][1:]
        self.assertIn("组合片段", str(compare(old, new)))

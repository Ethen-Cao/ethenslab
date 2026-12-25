"""Visually meaningful class endpoints and state compartments."""

import json
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from behavior import render_behavior
from compare import compare_view
from model import prepare
from render import render


class AssociationTests(unittest.TestCase):
    def setUp(self):
        data = json.loads((ROOT / "assets/examples/class-ends.json").read_text(encoding="utf-8"))
        self.d, self.components = data["diagram"], data["components"]
        self.edge = self.d["links"][0]

    def test_public_model_and_role_validation(self):
        data = {"diagram": self.d, "components": self.components, "version": 2}
        self.assertIn("observers", render(data))
        original = prepare(data)[:2]
        self.edge["dstEnd"]["multiplicity"] = "1..*"
        self.assertIn("[关系]", compare_view(original, prepare(data)[:2])[0])
        self.edge["dstEnd"]["role"] = "观察者"
        with self.assertRaisesRegex(ValueError, "dstEnd.role"):
            render(data)

    def draw(self):
        _, body = render_behavior(self.d, self.components, 1080)
        return ET.fromstring("<svg>" + body + "</svg>")

    def test_navigation_ownership_and_text(self):
        tree = self.draw()
        texts = {n.text: float(n.get("x")) for n in tree.findall("text")}
        self.assertEqual(set(texts), {"0..1", "publisher", "0..*", "observers"})
        self.assertLess(texts["publisher"], texts["observers"])
        self.assertLess(texts["0..1"], texts["0..*"])
        first, second = tree.findall("g[@transform]")
        self.assertIsNone(first.find("circle"))
        self.assertIsNotNone(second.find("circle"))
        self.assertIn("m-10", first.find("path").get("d"))
        self.assertIn("l11", second.find("path").get("d"))
        del self.edge["srcEnd"]["navigable"]
        self.assertEqual(1, len(self.draw().findall("g[@transform]")))

    def test_vertical_composition_and_label(self):
        self.d["layout"] = [["publisher"], ["observer"]]
        self.edge.update(relation="composition", label="owns")
        tree = self.draw()
        self.assertEqual(5, len(tree.findall("text")))
        first, second = tree.findall("g[@transform]")
        self.assertIn("rotate(-90)", first.get("transform"))
        self.assertIn("rotate(90)", second.get("transform"))
        self.assertEqual(len(first.findall("path")), 2)
        self.assertNotEqual(first.find("path").get("fill"), "white")
        self.edge["srcEnd"]["multiplicity"] = "*"
        with self.assertRaisesRegex(ValueError, "整体端"):
            self.draw()

    def test_reject_bad_end(self):
        for end in (
            {}, {"role": ""}, {"role": "a\nb"}, {"extra": 1}, {"multiplicity": "2..1"},
            {"multiplicity": "[0..1]"}, {"navigable": 1}, {"navigable": False, "ownedByClassifier": True},
        ):
            with self.subTest(end=end), self.assertRaises(ValueError):
                self.edge["dstEnd"] = end
                self.draw()

    def test_mixed_ownership_and_invalid_relations(self):
        del self.edge["srcEnd"]["ownedByClassifier"]
        with self.assertRaisesRegex(ValueError, "ownedByClassifier"):
            self.draw()
        self.edge["relation"] = "dependency"
        with self.assertRaisesRegex(ValueError, "关联端"):
            self.draw()

    def test_collision_at_short_end(self):
        self.d.update(height=340, boxes={"publisher": [90, 110, 400, 140], "observer": [510, 110, 400, 140]})
        with self.assertRaisesRegex(ValueError, "关联端符号"):
            self.draw()
        self.d["boxes"]["observer"][0] = 552
        with self.assertRaisesRegex(ValueError, "关联端标签"):
            self.draw()

    def test_state_compartments_and_external_self_transition(self):
        self.d = dict(
            type="state", conformance="strict", layout=[["publisher"]],
            members={"publisher": ["entry / init()", "Update [valid] / refresh()"]},
            boxes={"publisher": [340, 120, 400, 145]}, height=430,
            links=[dict(src="publisher", dst="publisher", label="Reset",
                        points=[[740, 175], [850, 175], [850, 355], [540, 355], [540, 265]])],
        )
        tree = self.draw()
        self.assertEqual(2, len(tree.findall("g[@data-node]/path")))
        self.assertEqual(1, len(tree.findall("polyline")))
        self.d["members"]["publisher"].append("entry / start()")
        with self.assertRaisesRegex(ValueError, "重复"):
            self.draw()

    def test_strict_class_and_activity_hints(self):
        self.d["members"]["publisher"] = ["private float speed;"]
        with self.assertRaisesRegex(ValueError, "语句终止符"):
            self.draw()
        self.d = dict(type="activity", conformance="strict", layout=[["publisher"], ["observer"]],
                      links=[dict(src="publisher", dst="observer", label="Notify", guard="valid")])
        self.assertIn("Notify [valid]", self.draw().itertext())
        self.d["links"][0]["guard"] = "[valid]"
        with self.assertRaisesRegex(ValueError, "方括号"):
            self.draw()

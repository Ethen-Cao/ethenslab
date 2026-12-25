import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from compare import compare


def single():
    return {
        "components": {"a": ["Producer", "请求端", "原生"], "b": ["Service", "服务端", "OEM"]},
        "diagram": {
            "type": "architecture",
            "title": "部署示意",
            "layout": [["a"], ["b"]],
            "links": [
                {"src": "a", "dst": "b", "label": "Request", "kind": "控制", "basis": "设计"},
                {"src": "b", "dst": "a", "label": "Response", "kind": "反馈", "basis": "设计"},
            ],
        },
    }


class Comparison(unittest.TestCase):
    def setUp(self):
        self.old = single()
        self.new = deepcopy(self.old)

    def test_sorted_structure_and_routes(self):
        self.new["diagram"]["links"].reverse()
        self.assertFalse(compare(self.old, self.new))
        self.new["diagram"]["links"][0]["offset"] = -65
        changes = compare(self.old, self.new)
        self.assertEqual(len(changes), 2)
        self.assertIn("[视觉]", changes[-1])

    def test_classification(self):
        for item in (self.old, self.new):
            item["diagram"].update(
                parents={"a": "first"},
                domains=[
                    {"id": "first", "name": "PVM", "box": [40, 80, 370, 200]},
                    {"id": "second", "name": "GVM", "box": [510, 80, 370, 200]},
                ],
            )
        self.new["components"]["a"][2] = "芯片厂商"
        self.new["diagram"]["parents"]["a"] = "second"
        changes = "\n".join(compare(self.old, self.new))
        self.assertIn("[归属] a  原生 → 芯片厂商", changes)
        self.assertIn("[部署] a  first → second", changes)
        self.assertNotIn("[视觉]", changes)

    def test_sequence_order_and_privacy(self):
        for item in (self.old, self.new):
            item["diagram"].update(type="sequence", layout=["a", "b"])
            item["diagram"]["links"][0]["label"] = "PRIVATE"
        self.new["diagram"]["links"].reverse()
        changes = "\n".join(compare(self.old, self.new))
        self.assertIn("消息顺序变更", changes)
        self.assertNotIn("PRIVATE", changes)

    def test_view_selection_and_registry(self):
        d = self.old["diagram"]
        old = {
            "version": 2,
            "components": self.old["components"],
            "relations": {"call": d["links"][0]},
            "views": {"v1": dict(d, links=[{"ref": "call"}]), "v2": d},
        }
        new = deepcopy(old)
        new["relations"]["call"] = dict(new["relations"]["call"], label="NEW LABEL")
        self.assertIn("[关系]", "\n".join(compare(old, new, view="v1")))
        self.assertFalse(compare(old, new, view="v2"))
        del new["views"]["v2"]
        self.assertIn("[视图] 移除", compare(old, new))
        with self.assertRaises(ValueError):
            compare(old, new, view="invalid")

    def test_report_rejected(self):
        with self.assertRaises(ValueError):
            compare({"diagrams": [self.old["diagram"]]}, self.old)

    def test_parallel_paths_keep_identity(self):
        from render import render

        for model in (self.old, self.new):
            first = model["diagram"]["links"][0]
            first.update(offset=-150)
            model["diagram"]["links"][1] = dict(first, label="PRIVATE", offset=150)
        for edge in self.new["diagram"]["links"]:
            edge["offset"] *= -1
        self.assertNotEqual(render(self.old), render(self.new))
        changes = compare(self.old, self.new)
        self.assertEqual(changes[1:], ["[视觉] 折线及标签位置  变更"])
        self.assertNotIn("PRIVATE", str(changes))
        self.new["diagram"]["links"].reverse()
        self.assertEqual(compare(self.old, self.new), changes)

    def test_no_extra_geometry_change_on_rename(self):
        for model in (self.old, self.new):
            model["diagram"]["links"][0]["offset"] = -50
        self.new["diagram"]["links"][0]["label"] = "RENAMED"
        changes = compare(self.old, self.new)
        self.assertIn("[关系]", str(changes))
        self.assertNotIn("[视觉]", str(changes))

    def test_implicit_defaults(self):
        from render import render

        for kind in ("class", "sequence"):
            old = single()
            old["version"] = 2
            d = old["diagram"]
            d["type"] = kind
            if kind == "sequence":
                d["layout"] = ["a", "b"]
            else:
                d["links"] = [{"src": "a", "dst": "b", "label": "Association"}]
            new = deepcopy(old)
            new["diagram"].update(width=1080, conformance="engineering")
            links = new["diagram"]["links"]
            if kind == "sequence":
                links[0]["messageType"] = "sync"
                links[1]["messageType"] = "reply"
            else:
                links[0]["relation"] = "association"
            with self.subTest(kind=kind):
                self.assertEqual(render(old), render(new))
                self.assertFalse(compare(old, new))

    def test_legacy_duplicate_domain_names(self):
        for model in (self.old, self.new):
            model["diagram"].update(
                domains=[
                    {"name": "worker", "box": [30, 80, 420, 200]},
                    {"name": "worker", "box": [510, 80, 420, 200]},
                ],
                boxes={"a": [50, 140, 220, 80], "b": [550, 140, 220, 80]},
                height=330,
            )
        self.new["diagram"]["domains"].reverse()
        self.assertFalse(compare(self.old, self.new))
        boxes = self.new["diagram"]["boxes"]
        boxes["a"], boxes["b"] = boxes["b"], boxes["a"]
        self.assertIn("[部署] a", str(compare(self.old, self.new)))

    def test_semantic_validation_before_compare(self):
        for attrs in (
            {
                "type": "sequence",
                "layout": ["a", "b"],
                "links": [
                    {"src": "a", "dst": "b", "label": "Destroy", "messageType": "destroy"},
                    {"src": "a", "dst": "b", "label": "Call Again", "messageType": "sync"},
                ],
            },
            {"type": "class", "links": [{"src": "a", "dst": "b", "relation": "typo"}]},
            {"type": "deployment", "parents": {"a": "unknown"}, "links": []},
        ):
            data = single()
            data["version"] = 2
            data["diagram"].update(attrs)
            with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                compare(data, data)

import copy
import json
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from render import render


def simple(seq=False):
    return {
        "components": {"p": ["Main", "业务", "OEM"], "s": ["Service", "服务", "原生"]},
        "diagram": {
            "type": "sequence" if seq else "architecture",
            "title": "组件关系",
            "layout": ["p", "s"] if seq else [["p"], ["s"]],
            "links": [{"src": "p", "dst": "s", "label": "Request", "kind": "控制", "basis": "实测"}],
        },
    }


class Regressions(unittest.TestCase):
    def test_no_evidence_upgrade(self):
        for seq in [True, False]:
            for field in (
                {"kind": "推测"},
                {"kind": "设计"},
                {"status": "未观察到发送"},
                {"label": "Request not sent"},
                {"findingRefs": ["absent"]},
            ):
                data = simple(seq)
                data["diagram"]["links"][0].update(field)
                with self.subTest(seq=seq, field=field), self.assertRaises(ValueError):
                    render(data)

    def test_report_findings(self):
        data = simple(True)
        data["diagrams"] = [data.pop("diagram")]
        data["findings"] = [{"id": "F1", "level": "待确认"}]
        data["diagrams"][0]["links"][0]["findingRefs"] = ["F1"]
        with self.assertRaises(ValueError):
            render(data, index=1)
        data["findings"][0]["level"] = "已证实"
        self.assertIn("实测", render(data, index=1))

    def test_legacy_design(self):
        data = simple(True)
        msg = data["diagram"]["links"][0]
        msg.pop("basis")
        msg["kind"] = "设计"
        before = copy.deepcopy(data)
        svg = render(data, embed=True)
        self.assertEqual(data, before)
        restored = json.loads(ET.fromstring(svg).find("{*}metadata").text)
        self.assertEqual(before, restored)
        self.assertEqual(svg, render(restored, embed=True))

    def test_no_hidden_fields(self):
        for key in ["privateMemo", "refs", "unused"]:
            data = simple()
            data["diagram"]["links"][0][key] = "private"
            with self.assertRaises(ValueError):
                render(data, embed=True)
        data = simple()
        data["diagram"]["notes"] = [
            {"title": "a", "text": "ok", "privateMemo": "hidden", "box": [1, 2, 3, 4]}
        ]
        with self.assertRaises(ValueError):
            render(data, embed=True)

    def test_unrelated_process(self):
        d = simple()
        d["diagram"].update(
            boxes={"p": [400, 80, 300, 90], "s": [400, 500, 300, 90]},
            height=650,
            domains=[{"name": "Other", "type": "process", "box": [150, 214, 720, 204]}],
        )
        d["diagram"]["links"][0].update(points=[[550, 170], [550, 500]], labelAt=[800, 475])
        with self.assertRaises(ValueError):
            render(d)

    def test_blocked_marker(self):
        data = simple()
        links = data["diagram"]["links"]
        links[0].update(offset=-3, blocked=True)
        links.append(dict(links[0], kind="记录", offset=3, blocked=False))
        with self.assertRaises(ValueError):
            render(data)
        links[0]["offset"] = -60
        self.assertIn("阻断", render(data))

    def test_automated_routes_are_stable(self):
        d = {
            "components": {k: [k, "节点", "原生"] for k in "auvwx"},
            "diagram": {"type": "architecture", "title": "通知实例", "layout": [["a"], list("uvwx")]},
        }
        links = [{"src": "a", "dst": k, "kind": "控制", "label": "Call"} for k in "uvwx"] + [
            {"src": k, "dst": "a", "kind": "反馈", "label": "Reply"} for k in "uvwx"
        ]
        d["diagram"]["links"] = links
        svg = render(d)
        for order in ([0, 2, 3, 4, 1, 5, 6, 7], list(reversed(range(8)))):
            d["diagram"]["links"] = [links[i] for i in order]
            self.assertEqual(svg, render(d))

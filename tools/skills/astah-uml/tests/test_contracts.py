"""Regressions for the public modelling and evidence contracts."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from model import prepare
from render import render
from semantics import ABSENT_SEND


def model(kind="architecture", **fields):
    d = {
        "title": "模型验证",
        "type": kind,
        "layout": ["a", "b"] if kind == "sequence" else [["a"], ["b"]],
        "links": [{"src": "a", "dst": "b", "label": "Connect"}],
        **fields,
    }
    return {
        "version": 2,
        "components": {"a": ["App", "应用", "OEM"], "b": ["Service", "服务", "原生"]},
        "diagram": d,
    }


class ModelContracts(unittest.TestCase):
    def test_note_evidence_and_scope(self):
        msg = {"kind": "注记", "label": "未见请求", "basis": "实测", "findingRefs": ["F"]}
        m = model("sequence", mode="investigation", links=[msg])
        m["findings"] = [{"id": "F", "level": "待确认"}]
        with self.assertRaises(ValueError):
            render(m)
        msg["basis"] = "推测"
        self.assertIn("推测", render(m))
        m["diagram"]["findingRefs"] = ["absent"]
        with self.assertRaises(ValueError):
            prepare(m)
        m["diagram"]["findingRefs"] = ["F"]
        self.assertIn("未见请求", render(m))
        msg.pop("basis")
        with self.assertRaises(ValueError):
            render(m)

    def test_note_badge_visible_even_when_status_present(self):
        note = {"kind": "注记", "label": "设备状态", "status": "超时"}
        m = model("sequence", mode="investigation", links=[note])
        results = set()
        for basis in ("实测", "推测", "设计"):
            note["basis"] = basis
            svg = render(m)
            self.assertIn(basis, svg)
            results.add(svg)
        self.assertEqual(len(results), 3)

    def test_non_events_are_notes_not_links(self):
        m = model("sequence", mode="investigation")
        e = m["diagram"]["links"][0]
        e.update(kind="控制", basis="实测")
        for label in ("Request not sent", "No message sent", "Send not observed", "Request not\nsent"):
            e["label"] = label
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "注记"):
                render(m)
        for command in ("Count Unsent Messages", "Read Unsent Queue", "Read Not Sent Count", "Send Request"):
            e["label"] = command
            self.assertIn(command, render(m))

    def test_legacy_evidence_terms(self):
        # Test the evidence rule separately so language checks cannot mask a regression.
        for label in (
            "未观察到发送请求",
            "请求未发出",
            "未见任何恢复消息被发送",
            "消息没有发送",
            "未补发",
        ):
            self.assertRegex(label, ABSENT_SEND)
        for command in ("查询未发送消息数", "读取未发送队列", "发送请求"):
            self.assertNotRegex(command, ABSENT_SEND)

    def test_selected_investigation_drops_references_only_after_validation(self):
        m = model("sequence", mode="investigation", findingRefs=["internal-id"])
        m["views"] = {"one": m.pop("diagram")}
        m["findings"] = [{"id": "internal-id", "level": "已证实", "text": "private"}]
        m["views"]["one"]["links"][0].update(kind="反馈", basis="实测", findingRefs=["internal-id"])
        original = deepcopy(m)
        selected = prepare(m, view="one", embed=True)[2]
        svg = render(m, view="one", embed=True)
        self.assertEqual(render(selected, embed=True), svg)
        self.assertNotIn("internal-id", svg)
        self.assertNotIn("private", svg)
        self.assertEqual(m, original)
        m["findings"][0]["level"] = "待确认"
        with self.assertRaises(ValueError):
            prepare(m, view="one", embed=True)

    def test_project_overrides_per_view(self):
        for kind in ("sequence", "architecture", "class"):
            m = model(kind)
            d = m.pop("diagram")
            m.update(views={"one": d}, relations={"r": d["links"][0]})
            d["links"] = [{"ref": "r", "offset": 60}]
            if kind == "architecture":
                prepare(m, view="one")
            else:
                with self.assertRaisesRegex(ValueError, kind):
                    prepare(m, view="one")
            if kind == "architecture":
                m["relations"]["r"]["points"] = [[250, 184], [250, 296]]
                with self.assertRaisesRegex(ValueError, "offset"):
                    prepare(m, view="one")

    def test_host_semantics(self):
        for fields in (
            {"parents": {"a": "absent"}},
            {"domains": [{"name": "a", "id": "outer", "parent": "outer"}]},
            {
                "domains": [
                    {"name": "a", "id": "child", "parent": "parent"},
                    {"name": "b", "id": "parent", "parent": "child"},
                ]
            },
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                prepare(model(**fields))

    def test_deployment_endpoints(self):
        edge = {"src": "a", "dst": "b", "label": "Install", "relation": "deployment"}
        for kind, left, right in (
            ("architecture", "artifact", "node"),
            ("deployment", "component", "component"),
            ("deployment", "node", "artifact"),
        ):
            with self.subTest(kind=kind, left=left), self.assertRaises(ValueError):
                prepare(model(kind, symbols={"a": left, "b": right}, links=[edge]))
        self.assertIn(
            "«deploy»", render(model("deployment", symbols={"a": "artifact", "b": "node"}, links=[edge]))
        )
        with self.assertRaises(ValueError):
            prepare(model("deployment"))
        with self.assertRaises(ValueError):
            prepare(model("composite"))

    def test_roles_and_ownership(self):
        for relationship, src, dst in (
            ("realization", "component", "interface"),
            ("manifestation", "artifact", "component"),
        ):
            m = model()
            m["diagram"]["links"][0]["relation"] = relationship
            with self.assertRaises(ValueError):
                prepare(m)
            m["diagram"]["symbols"] = {"a": src, "b": dst}
            render(m)
        m = model(symbols={"a": "node", "b": "interface"})
        m["components"]["a"][2] = "平台原生"
        m["components"]["b"][2] = "硬件"
        d, components, _ = prepare(m)
        self.assertEqual(components["a"][2], "原生")
        self.assertEqual(d["symbols"], {"a": "node", "b": "interface"})
        self.assertIn('r="8"', render(m))

    def test_standard_and_extension_labels(self):
        for rel in (
            "link",
            "load",
            "register",
            "call",
            "callback",
            "create",
            "read",
            "flow",
            "dataFlow",
        ):
            m = model()
            m["diagram"]["links"][0]["relation"] = rel
            svg = render(m)
            if rel == "dataFlow":
                self.assertNotIn("stroke-dasharray", svg)
            else:
                self.assertIn("«" + rel + "»", svg)
                self.assertIn("stroke-dasharray", svg)

    def test_legacy_host_requires_an_instance(self):
        m = model(
            "deployment",
            height=540,
            boxes={"a": [50, 150, 300, 92], "b": [50, 380, 300, 92]},
            domains=[{"name": "Worker", "type": "process", "box": [500, 90, 402, 205]}],
        )
        with self.assertRaisesRegex(ValueError, "宿主"):
            prepare(m)
        m["diagram"]["domains"][0]["box"] = [30, 90, 402, 205]
        self.assertIn("Worker", render(m))

    def test_nested_host_requires_an_instance(self):
        m = model(
            "deployment",
            domains=[
                {"id": "core", "name": "Core", "type": "layer", "parent": "vm"},
                {"id": "vm", "name": "Guest", "type": "vm"},
            ],
        )
        with self.assertRaisesRegex(ValueError, "宿主"):
            prepare(m)
        m["diagram"]["parents"] = {"a": "core"}
        prepare(m)

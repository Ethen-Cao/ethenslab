"""Sequence checks use the public model validation and inspect rendered SVG geometry."""

import json
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from model import prepare
from sequence import render_sequence


def message(kind="sync", src="a", dst="b"):
    row = {"label": kind, "messageType": kind}
    if src:
        row["src"] = src
    if dst:
        row["dst"] = dst
    return row


def render_rows(links, **kwargs):
    model = {
        "version": 2,
        "components": {k: [k, "测试", "原生"] for k in "abc"},
        "diagram": dict(type="sequence", title="Sequence", layout=list("abc"), links=links, **kwargs),
    }
    diagram, components, _ = prepare(model)
    _, body = render_sequence(diagram, components)
    return ET.fromstring("<svg>" + body + "</svg>")


class SequenceTests(unittest.TestCase):
    def test_aaos(self):
        data = json.loads((ROOT / "assets/examples/sequence.json").read_text(encoding="utf-8"))
        diagram, components, _ = prepare(data, embed=True)
        for width in [760, 1080, 1800]:
            _, body = render_sequence(diagram, components, width)
            root = ET.fromstring("<svg>" + body + "</svg>")
            self.assertEqual(len(root.findall(".//*[@data-activation]")), 3)
            self.assertEqual(len(root.findall('.//*[@data-fragment="alt"]')), 1)
            self.assertEqual(
                [n.get("data-message") for n in root.findall(".//*[@data-message]")],
                [e["messageType"] for e in diagram["links"]],
            )
            self.assertIn("[Rejected]", "".join(root.itertext()))
            self.assertIn("v30H", root.find('.//*[@data-message="self"]/path').get("d"))

    def test_message_semantics(self):
        svg = render_rows([message("sync"), message("async"), message("reply", "b", "a")])
        sync, async_msg, reply = svg.findall(".//*[@data-message]")
        self.assertNotEqual(sync[1].get("fill"), async_msg[1].get("fill"))
        self.assertIsNone(sync[0].get("stroke-dasharray"))
        self.assertIsNotNone(reply[0].get("stroke-dasharray"))
        self.assertEqual(reply[1].get("fill"), "none")

    def test_lifetimes(self):
        born, died = message("create"), message("destroy")
        svg = render_rows(
            [message("found", None, "a"), born, message(), died, message("lost", "a", None)]
        )
        self.assertEqual(len(svg.findall(".//circle")), 2)
        self.assertGreater(int(svg.find('.//*[@data-node="b"]').get("y")), 140)
        self.assertEqual(svg.find('.//*[@data-message="destroy"]')[-1].get("stroke-width"), "2.5")
        for invalid in [
            [message(), born],
            [died, message()],
            [born, born],
            [died, died],
            [message("found")],
            [message("self")],
            [message("lost")],
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                render_rows(invalid)

    def test_fragments(self):
        links = [message() for _ in range(4)]
        outer = {"type": "par", "start": 1, "end": 4, "operands": [{"start": 3}]}
        for op in ("opt", "loop", "break"):
            inner = {"type": op, "start": 1, "end": 2, "guard": "count < 3"}
            svg = render_rows(links, fragments=[inner, outer])
            self.assertEqual(
                [n.get("data-fragment") for n in svg.findall(".//*[@data-fragment]")], ["par", op]
            )
            self.assertIn("[count < 3]", "".join(svg.itertext()))
            with self.assertRaises(ValueError):
                render_rows(links, fragments=[outer, dict(inner, end=3)])
        ref = {"type": "ref", "start": 1, "end": 1}
        svg = render_rows([{"kind": "注记", "label": "Route Selection"}], fragments=[ref])
        self.assertIn("Route Selection", "".join(svg.itertext()))
        self.assertIsNone(svg.find(".//*[@data-message]"))
        with self.assertRaises(ValueError):
            render_rows(links, fragments=[ref])

    def test_nested_activity_and_invalid_intervals(self):
        links = [message()] * 4
        bar = {"lane": "a", "start": 1, "end": 3}
        svg = render_rows(links, activations=[bar, dict(bar, start=2)])
        first, nested = svg.findall(".//*[@data-activation]")
        self.assertLess(float(first.get("x")), float(nested.get("x")))
        for args in [
            {"activations": [bar, dict(bar, start=2, end=4)]},
            {"activations": [dict(bar, lane="c")]},
            {"fragments": [{"type": "alt", "start": 1, "end": 4, "guard": "ready"}]},
            {"fragments": [{"type": "loop", "start": 0, "end": 2, "guard": "ready"}]},
            {"fragments": [{"type": "loop", "start": 1, "end": 2, "guard": "ready", "secret": "x"}]},
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                render_rows(links, **args)

    def test_trace_note(self):
        row = {"kind": "注记", "lane": "a", "status": "未观察到发送", "label": "恢复", "when": "14:32"}
        svg = render_rows([row], mode="investigation")
        self.assertIn("未观察到发送", "".join(svg.itertext()))
        self.assertIn("14:32", "".join(svg.itertext()))
        self.assertIsNone(svg.find(".//polyline"))
        self.assertIsNone(svg.find(".//*[@data-message]"))
        with self.assertRaises(ValueError):
            render_rows([dict(row, src="a", dst="b")], mode="investigation")

    def test_activation_branch_boundaries(self):
        links = [message()] * 6
        for op in ("alt", "par"):
            fragment = {
                "type": op,
                "start": 2,
                "end": 5,
                "guard": "first",
                "operands": [{"start": 4, "guard": "second"}],
            }
            for a, b in [(2, 3), (4, 5), (1, 6)]:
                with self.subTest(op=op, valid=(a, b)):
                    render_rows(
                        links, fragments=[fragment], activations=[{"lane": "a", "start": a, "end": b}]
                    )
            for a, b in [(2, 4), (3, 5), (1, 3), (5, 6)]:
                with self.subTest(op=op, invalid=(a, b)), self.assertRaisesRegex(ValueError, "激活条"):
                    render_rows(
                        links, fragments=[fragment], activations=[{"lane": "a", "start": a, "end": b}]
                    )
        result = render_rows(
            links, activations=[{"lane": "a", "start": 1, "end": 3}, {"lane": "b", "start": 2, "end": 4}]
        )
        self.assertEqual(len(result.findall(".//*[@data-activation]")), 2)

    def test_nested_fragment_activation(self):
        links = [message()] * 8
        outer = {
            "type": "alt",
            "start": 1,
            "end": 8,
            "guard": "Accepted",
            "operands": [{"start": 6, "guard": "Rejected"}],
        }
        inner = {"type": "loop", "start": 2, "end": 4, "guard": "retry"}
        render_rows(links, fragments=[inner, outer], activations=[{"lane": "a", "start": 1, "end": 5}])
        with self.assertRaisesRegex(ValueError, "激活条"):
            render_rows(
                links, fragments=[inner, outer], activations=[{"lane": "a", "start": 1, "end": 4}]
            )

    def test_investigation_note_exposes_basis(self):
        for basis in ("实测", "设计", "推测"):
            note = {"kind": "注记", "basis": basis, "status": "未观察到发送", "label": "路由恢复"}
            root = render_rows([note], mode="investigation")
            with self.subTest(basis=basis):
                self.assertIn(basis, "".join(root.itertext()))
                self.assertIsNone(root.find(".//polyline"))

    def test_prepare_checks_lifetime_without_default_injection(self):
        link = {"src": "a", "dst": "b", "label": "Run"}
        source = {
            "version": 2,
            "components": {k: [k, "处理", "原生"] for k in "ab"},
            "diagram": {"type": "sequence", "title": "准备", "layout": ["a", "b"], "links": [link]},
        }
        prepared, _, _ = prepare(source)
        self.assertNotIn("messageType", prepared["links"][0])
        source["diagram"]["links"].insert(0, message("destroy"))
        with self.assertRaisesRegex(ValueError, "生命周期"):
            prepare(source)

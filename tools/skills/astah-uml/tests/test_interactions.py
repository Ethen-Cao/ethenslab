"""Public JSON-to-SVG tests for fragment scope and message notation."""

import re
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from model import load
from render import render


def model():
    return load(ROOT / "assets/examples/sequence-scopes.json")


class InteractionTests(unittest.TestCase):
    def test_local_loop_and_ref(self):
        data = model()
        for width in (760, 1080, 1800):
            data["diagram"]["width"] = width
            root = ET.fromstring(render(data))
            positions = []
            for name in ("client", "service", "driver"):
                node = root.find(f'.//*[@data-node="{name}"]')
                positions.append(float(node.get("x")) + float(node.get("width")) / 2)
            for frame, expected in (("loop", [1, 2]), ("ref", [1])):
                box = root.find(f'.//*[@data-scope="{frame}"]')
                x, w = float(box.get("x")), float(box.get("width"))
                self.assertEqual([i for i, p in enumerate(positions) if x < p < x + w], expected)
            labels = list(root.itertext())
            self.assertIn("loop (1, 3)", labels)
            self.assertIn("[retryPending]", labels)

    def test_scope_validation(self):
        for covered in ([], ["client", "driver"], ["service"], ["driver", "service"],
                        ["service", "driver", "driver"], ["other"], "service"):
            data = model()
            data["diagram"]["fragments"][0]["covered"] = covered
            with self.subTest(covered=covered), self.assertRaisesRegex(ValueError, "covered"):
                render(data)

    def test_alt_divider_stays_inside_local_scope(self):
        data = model()
        d = data["diagram"]
        d["fragments"] = [
            {"type": "alt", "start": 2, "end": 4, "guard": "deferred",
             "covered": ["service", "driver"], "operands": [{"start": 3, "guard": "else"}]},
        ]
        root = ET.fromstring(render(data))
        frame = root.find('.//*[@data-scope="alt"]')
        left, width = int(frame.get("x")), int(frame.get("width"))
        lines = [e.get("d") for e in root.findall(".//{*}path") if e.get("stroke-dasharray")]
        self.assertTrue(any(line.startswith(f"M{left} ") and line.endswith(f"H{left + width}") for line in lines))
        self.assertIn("[else]", list(root.itertext()))

    def test_nested_scope_and_break(self):
        data = model()
        inner = {"type": "break", "start": 3, "end": 3, "guard": "aborted"}
        data["diagram"]["fragments"].append(inner)
        root = ET.fromstring(render(data))
        outer = root.find('.//*[@data-scope="loop"]')
        nested = root.find('.//*[@data-scope="break"]')
        self.assertGreater(float(nested.get("x")), float(outer.get("x")))
        self.assertLess(float(nested.get("width")), float(outer.get("width")))
        inner.update(type="opt", covered=["client", "service", "driver"])
        with self.assertRaisesRegex(ValueError, "covered"):
            render(data)
        outer = data["diagram"]["fragments"][0]
        outer["type"] = "break"
        with self.assertRaisesRegex(ValueError, "break"):
            render(data)

    def test_loop_bounds(self):
        data = model()
        f = data["diagram"]["fragments"][0]
        del f["max"], f["guard"]
        self.assertIn("loop (1)", render(data))
        f["max"] = "*"
        self.assertIn("loop (1, *)", render(data))
        for update in ({"min": True}, {"min": -1}, {"max": 0}, {"max": None}, {"type": "opt"}):
            data = model()
            data["diagram"]["fragments"][0].update(update)
            with self.subTest(update=update), self.assertRaisesRegex(ValueError, "loop"):
                render(data)

    def test_self_message_sort(self):
        data = model()
        for typ in ("sync", "async", "self"):
            data["diagram"]["links"][1]["messageType"] = typ
            root = ET.fromstring(render(data))
            call = root.findall(".//*[@data-message]")[1]
            self.assertIn("v30H", call[0].get("d"))
            self.assertEqual(call[1].get("fill") == "none", typ == "async")

    def test_reply_can_omit_label(self):
        data = model()
        reply = data["diagram"]["links"][3]
        del reply["label"]
        root = ET.fromstring(render(data))
        self.assertIsNotNone(root.find('.//*[@data-message="reply"]'))
        reply["label"] = ""
        self.assertEqual(ET.tostring(root), ET.tostring(ET.fromstring(render(data))))
        reply["messageType"] = "async"
        with self.assertRaises(ValueError):
            render(data)

    def test_strict_fragment_brackets(self):
        data = model()
        d = data["diagram"]
        d["conformance"] = "strict"
        f = d["fragments"][0]
        f["guard"] = "   [retryPending] "
        with self.assertRaisesRegex(ValueError, "方括号"):
            render(data)
        d["fragments"] = [
            {"type": "alt", "start": 2, "end": 4, "guard": "pending[i]",
             "operands": [{"start": 3, "guard": "[else]"}]},
        ]
        with self.assertRaisesRegex(ValueError, "方括号"):
            render(data)
        d["fragments"][0]["operands"][0]["guard"] = "else"
        self.assertIn("[pending[i]]", render(data))

    def test_self_invocation_starts_at_receive_event(self):
        data = model()
        d = data["diagram"]
        d["conformance"] = "strict"
        d["activations"] = [{"lane": "service", "start": 1, "end": 6},
                            {"lane": "service", "start": 2, "end": 2}]
        for kind in ("sync", "async"):
            d["links"][1]["messageType"] = kind
            root = ET.fromstring(render(data))
            outer, inner = root.findall('.//*[@data-activation="service"]')
            call = root.findall(".//*[@data-message]")[1]
            path = re.fullmatch(r"M(\d+) (\d+)h(\d+)v(\d+)H(\d+)", call[0].get("d"))
            x, y, _, drop, u = map(int, path.groups())
            self.assertEqual(x, int(outer.get("x")) + int(outer.get("width")))
            self.assertEqual(u, int(inner.get("x")) + int(inner.get("width")))
            self.assertGreater(u, x)
            self.assertEqual(int(inner.get("y")), y + drop)
            self.assertTrue(call[1].get("d").startswith(f"M{u + 11} "))
            self.assertEqual(call[1].get("fill") == "none", kind == "async")

    def test_wrapped_role_keeps_type(self):
        data = model()
        data["diagram"].update(width=760, roles={"service": "frontSeatController"})
        root = ET.fromstring(render(data))
        labels = list(root.itertext())
        self.assertIn("frontSeatController", labels)
        self.assertIn(": RouteService", labels)

    def test_evidence_is_independent_of_message_sort(self):
        data = model()
        d = data["diagram"]
        d.pop("fragments")
        d["mode"] = "investigation"
        d["links"] = [
            {"src": "client", "dst": "service", "label": "selectRoute()", "messageType": "sync",
             "kind": "控制", "basis": "推测"},
            {"src": "service", "dst": "client", "label": "selectRoute()", "messageType": "reply",
             "kind": "反馈", "basis": "实测"},
            {"src": "driver", "dst": "service", "label": "Route Status", "kind": "反馈", "basis": "实测"},
        ]
        root = ET.fromstring(render(data))
        call, reply = root.findall(".//*[@data-message]")
        self.assertIsNone(call[0].get("stroke-dasharray"))
        self.assertIsNotNone(reply[0].get("stroke-dasharray"))
        self.assertIsNotNone(root.find(".//{*}polyline"))
        labels = list(root.itertext())
        self.assertIn("推测", "".join(labels))
        self.assertIn("E1 selectRoute()", labels)
        self.assertIn("E2 selectRoute()", labels)
        self.assertIn("E2 Route Status", labels)

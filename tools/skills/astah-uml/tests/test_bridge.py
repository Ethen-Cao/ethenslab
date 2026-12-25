"""The optional end-to-end test runs offline on temporary projects only."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from astah_bridge import bridge


def example():
    return {
        "version": 2,
        "components": {
            "caller": ["Client", "发送请求", "OEM"],
            "service": ["Service", "应答", "原生"],
            "device": ["Driver", "执行操作", "芯片厂商"],
        },
        "diagram": {
            "title": "请求与应答",
            "type": "sequence",
            "layout": ["caller", "service", "device"],
            "links": [
                {"src": "caller", "dst": "service", "label": "Request", "messageType": "sync"},
                {"src": "service", "dst": "device", "label": "Notify", "messageType": "async"},
                {"src": "service", "dst": "caller", "label": "Result", "messageType": "reply"},
            ],
        },
    }


class BridgeTests(unittest.TestCase):
    def test_selection(self):
        data = example()
        expected = bridge.sequence(data)
        self.assertIn("芯片厂商\t#FFF1B6", expected[0])
        self.assertEqual(expected[1][2][2]["dst"], "Client")
        data["views"] = {"request": data.pop("diagram")}
        self.assertEqual(bridge.sequence(data, "request"), expected)

    def test_legacy_default_matches_svg(self):
        from render import render

        data = example()
        del data["version"]
        for link in data["diagram"]["links"]:
            link.update(kind="控制", basis="设计")
        self.assertIn("Evidence", render(data))
        with self.assertRaises(ValueError):
            bridge.sequence(data)
        data["diagram"]["mode"] = "standard"
        self.assertIn("sync", bridge.sequence(data)[0])
        self.assertIn("sync", render(data))

    def test_match_coordinates_by_model_id(self):
        _, expected = bridge.sequence(example())
        title, lanes, messages = expected
        diagram = {
            "title": title,
            "lanes": [{"name": name, "base": base} for name, base in lanes],
            "messages": [dict(msg, modelId=str(i)) for i, msg in enumerate(messages)],
            "elements": [{"modelId": str(i), "messageY": 160 + 80 * i} for i in [2, 1, 0]],
        }
        bridge.verify_sequence(diagram, expected)
        for field, value in (("modelId", "0"), ("modelId", "other"), ("messageY", 100)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                changed = json.loads(json.dumps(diagram))
                changed["elements"][0][field] = value
                bridge.verify_sequence(changed, expected)

    def test_no_lossy_fallback(self):
        for updates in (
            {"phase": "A"},
            {"messageType": "destroy"},
            {"basis": "实测"},
            {"label": "Line\nBreak"},
            {"messageType": "reply"},
        ):
            data = example()
            data["diagram"]["links"][0].update(updates)
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                bridge.sequence(data)
        data = example()
        data["diagram"]["fragments"] = [{"type": "loop", "start": 1, "end": 2}]
        with self.assertRaises(ValueError):
            bridge.sequence(data)

    @unittest.skipUnless(os.environ.get("ASTAH_NATIVE_TEST") == "1", "可选的本机 Astah API 验证")
    def test_native_roundtrip(self):
        self.roundtrip(example())

    @unittest.skipUnless(os.environ.get("ASTAH_NATIVE_TEST") == "1", "可选的本机 Astah API 验证")
    def test_native_typed_roles(self):
        data = example()
        data["components"].pop("caller")
        data["diagram"].update(frame="RouteTransfer", instances={"caller": "device"},
                               roles={"caller": "publisher", "device": "subscriber"})
        self.roundtrip(data)

    @unittest.skipUnless(os.environ.get("ASTAH_NATIVE_TEST") == "1", "可选的本机 Astah API 验证")
    def test_native_async_callback(self):
        data = example()
        data["diagram"]["links"].insert(
            2, {"src": "device", "dst": "service", "messageType": "async", "label": "Callback"}
        )
        self.roundtrip(data)

    def roundtrip(self, data):
        def invoke(*args):
            run = subprocess.run(
                [sys.executable, "-B", bridge.__file__, *args],
                check=False,
                capture_output=True,
                encoding="utf-8",
                timeout=120,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src, project, image = (root / ("sample." + ext) for ext in ("json", "asta", "png"))
            src.write_text(json.dumps(data), encoding="utf-8")
            created = invoke("sequence", src, project)
            self.assertTrue(created["verified"])
            before = project.read_bytes()
            (view,) = invoke("inspect", project, "--id", created["id"])["diagrams"]
            self.assertEqual(
                [m["messageType"] for m in view["messages"]],
                [e["messageType"] for e in data["diagram"]["links"]],
            )
            by_id = {e["modelId"]: float(e["messageY"]) for e in view["elements"] if "messageY" in e}
            ys = [by_id[m["modelId"]] for m in view["messages"]]
            self.assertEqual(len(set(ys)), len(data["diagram"]["links"]))
            self.assertEqual(sorted(ys), ys)
            invoke("png", project, image, "--id", created["id"])
            self.assertTrue(image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(project.read_bytes(), before)

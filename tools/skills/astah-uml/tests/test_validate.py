"""Reading-size advisories and independent SVG verification."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import validate
from render import render
from model import load


class ValidationTests(unittest.TestCase):
    def test_width_and_thresholds(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="1600" font-family="Arial">'
               '<title>Title</title><text font-size="16">Client</text><text font-size="19">Service</text></svg>')
        for width, size, warning in [(760, "7.60", "警告"), (1000, "10.00", "提示"),
                                     (1200, "12.00", None), (2400, "16.00", None)]:
            with self.subTest(width=width):
                report, warnings = validate.inspect(svg, width)
                self.assertIn(size + "px", report)
                self.assertEqual(len(warnings), int(warning is not None))
                if warning:
                    self.assertIn(warning, warnings[0])
        with self.assertRaisesRegex(ValueError, "阅读宽度"):
            validate.inspect(svg, 0)
        with patch.object(validate, "font_reader", return_value=lambda *args: 400):
            self.assertEqual(len(validate.inspect(svg, 1600, fonts=True)[1]), 2)

    def test_symbol_only_activity(self):
        data = {"version": 2, "components": {"a": ["Start", "开始", "原生"], "b": ["End", "结束", "原生"]},
                "diagram": {"type": "activity", "title": "结束", "layout": [["a"], ["b"]],
                            "symbols": {"a": "initial", "b": "final"}, "links": [{"src": "a", "dst": "b"}]}}
        report, warnings = validate.inspect(render(data))
        self.assertIn("不适用", report)
        self.assertFalse(warnings)

    def test_cli_selected_view_and_stale_image(self):
        model = ROOT / "assets/examples/route-service.json"
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "test.svg"
            svg.write_bytes(render(load(model), view="callbacks", embed=True).encode())
            cmd = [sys.executable, "-B", "-E", "-S", ROOT / "scripts/validate.py", model, "--view", "callbacks",
                   "--svg", svg, "--embed-model", "--width", "480"]
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("警告", result.stderr)
            svg.write_bytes(svg.read_bytes() + b"\n")
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("不一致", result.stderr)

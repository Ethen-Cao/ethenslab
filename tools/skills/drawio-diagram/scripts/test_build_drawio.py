#!/usr/bin/env python3
"""Regression tests for native draw.io typography and editable geometry."""

import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET


HERE = Path(__file__).resolve().parent
ARCHITECTURE = HERE.parents[1] / "architecture-diagram"
MODEL = ARCHITECTURE / "assets/models/aaos-audio-overview.json"
THEME = json.loads((ARCHITECTURE / "assets/theme.json").read_text())


def read_cells(path):
    return {
        item.get("id"): (item, item.find("mxCell") if item.tag == "object" else item)
        for item in ET.parse(path).findall("diagram/mxGraphModel/root/*")
    }


def style(cell):
    return dict(item.split("=", 1) for item in cell.get("style", "").split(";") if item)


class TextScaleTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="drawio-builder-test-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.model = json.loads(MODEL.read_text())
        # Cover both an explicit label position and the default projection.
        next(edge for edge in self.model["edges"] if edge["id"] == "carapi").pop("labelPosition")
        self.model["meta"]["subtitle"] = "Audio APIs and service processes"

    def build(self, name, text_scale=None):
        if text_scale is not None:
            self.model["meta"]["textScale"] = text_scale
        source = self.directory / "source.json"
        source.write_text(json.dumps(self.model))
        output = self.directory / f"{name}.drawio"
        command = ["node", str(HERE / "build-drawio.mjs"), str(source), str(output)]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        return read_cells(output), json.loads(result.stdout)

    def test_visible_typography_scales_without_moving_model_geometry(self):
        original, original_report = self.build("original")
        scaled, _ = self.build("scaled", 1.25)
        self.assertEqual(original_report["warnings"], [])

        for identity, token in {
            "figure-title": "title",
            "figure-subtitle": "body",
            "container-android": "domain",
            "container-apis": "container",
            "node-corehal": "node",
            "edge-focus-label": "label",
            "legend-text-control": "legend",
        }.items():
            with self.subTest(cell=identity):
                font_size = THEME["type"][token]
                self.assertEqual(float(style(original[identity][1])["fontSize"]), font_size)
                self.assertEqual(float(style(scaled[identity][1])["fontSize"]), font_size * 1.25)

        title, subtitle = re.findall(r"font-size:([\d.]+)px", scaled["node-corehal"][0].get("label"))
        self.assertEqual(float(title), THEME["type"]["node"] * 1.25)
        self.assertEqual(float(subtitle), THEME["type"]["subtitle"] * 1.25)
        api_header = "startSize"
        self.assertGreater(float(style(scaled["container-apis"][1])[api_header]),
                           float(style(original["container-apis"][1])[api_header]))

        for identity, (_, cell) in original.items():
            if not identity.startswith(("container-", "node-", "edge-")):
                continue
            with self.subTest(cell=identity):
                enlarged = scaled[identity][1]
                self.assertEqual(ET.tostring(enlarged.find("mxGeometry")), ET.tostring(cell.find("mxGeometry")))
                for field in ("parent", "source", "target"):
                    self.assertEqual(enlarged.get(field), cell.get(field))
                before, after = style(cell), style(enlarged)
                for key in before:
                    if key.startswith(("entry", "exit")) or key in ("endSize", "strokeWidth"):
                        self.assertEqual(after[key], before[key])

    def test_scaled_text_room_is_a_warning_for_insufficient_line_space(self):
        _, report = self.build("oversized", 1.5)
        notices = [notice["message"] for notice in report["warnings"]
                   if notice["code"] == "scaled-text-room"]
        self.assertTrue(any(message.startswith("am has ") and message.endswith("before wrapping.")
                            for message in notices), notices)
        self.assertTrue(any(message.startswith("apis has ") for message in notices), notices)


if __name__ == "__main__":
    unittest.main()

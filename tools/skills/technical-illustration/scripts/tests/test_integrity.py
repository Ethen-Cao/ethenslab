"""Layered routing, actual surfaces, independent static views and delivery contracts."""
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from drawing import Canvas, measure
from render import ASSETS, load_model, render
from source import extract, inspect_svg, parse_model
from validate import audit, contrast


def example(name):
    return load_model(ASSETS / "examples" / (name + ".json"))


class IntegrityTests(unittest.TestCase):
    def test_classic_defaults(self):
        for source in ASSETS.glob("*.svg"):
            with self.subTest(source=source.name):
                svg = render(load_model(source.with_suffix(".json")))[0]
                self.assertEqual(svg, source.read_bytes())
                audit(svg)
                root = ET.fromstring(svg)
                root.find("{*}text").set("fill", "#3367C7")
                with self.assertRaisesRegex(ValueError, "low-contrast"):
                    audit(ET.tostring(root))

    def test_bypass_clearance_and_legacy_merge(self):
        m = example("layered-bypass")
        audit(render(m)[0])
        m["rows"][2].pop("groups")
        m["rows"][2]["label"] = "显示处理"
        m["rows"][2]["nodes"].insert(1, dict(id="idle", label="离线", x=1.5, idle=True))
        with self.assertRaisesRegex(ValueError, "bypass blocked"):
            render(m)
        m = example("layered-bypass")
        m["rows"][-1]["nodes"][1]["x"] = 1.6
        with self.assertRaises(ValueError):
            render(m)
        m = example("layered-merge")
        audit(render(m)[0])
        m["rows"][-1]["nodes"][0]["kind"] = "output"
        del m["layout"]
        with self.assertRaises(ValueError):
            render(m)
        m["layout"] = "layered"
        m["rows"][0]["nodes"] = m["rows"][0]["nodes"][1:2]
        m["edges"] = [m["edges"][1], m["edges"][-1]]
        with self.assertRaises(ValueError):
            render(m)

    def test_actual_background_and_line_contrast(self):
        root = ET.fromstring(render(example("metrics"))[0])
        root.findall("{*}text")[-1].set("fill", "#D93025")
        audit(ET.tostring(root))  # This label is on white, not on light blue.
        self.assertLess(contrast("#D93025", "#E8F0FE"), 4.5)
        first = root.find("{*}text")
        first.set("data-bg", "#FFFFFF")
        with self.assertRaisesRegex(ValueError, "background differs"):
            audit(ET.tostring(root))
        root = ET.fromstring(render(example("fanout"))[0])
        root.find(".//*[@data-from='fork']/{*}path").set("stroke", "#92ABCE")
        with self.assertRaisesRegex(ValueError, "low-contrast edge"):
            audit(ET.tostring(root))

    def test_lost_edges_and_missing_bars(self):
        root = ET.fromstring(render(example("pipeline"))[0])
        root.remove(root.find("{*}g[@data-from='decode']"))
        with self.assertRaisesRegex(ValueError, "disconnected"):
            audit(ET.tostring(root))
        model = example("mixed-fanout")
        root = ET.fromstring(render(model)[0])
        root.remove(root.find("{*}g[@data-from='crop']"))
        with self.assertRaisesRegex(ValueError, "SVG disagree"):
            audit(ET.tostring(root), model=model)
        root = ET.fromstring(render(example("metrics"))[0])
        root.find(".//*[@data-value]").set("fill", "#FFFFFF")
        with self.assertRaisesRegex(ValueError, "low-contrast bar"):
            audit(ET.tostring(root))

    def test_labels_and_graphics(self):
        self.assertGreater(measure("→", 20), measure("×", 20))
        for item in ("icon", "border", "edge", "curve"):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, "label"):
                m = example("pipeline")
                c = Canvas(m, load_model(ASSETS / "tokens.json"), 320, 168)
                c.text(120, 84, "标签")
                if item == "icon":
                    c.obstacle(102, 68, 22, 22)
                if item == "border":
                    c.rect(120, 10, 90, 120, "#FFFFFF", "#111111")
                if item == "edge":
                    c.path("M10 80H160V120", "#000000", edge=True)
                if item == "curve":
                    c.path("M20 80C60 100 180 60 220 80", "#000000", edge=True)
                c.finish()

    def test_address_views_and_embedding(self):
        m = example("tensor-references")
        base = ET.fromstring(render(m)[0])
        self.assertIsNone(base.find("{*}metadata"))
        for key in ("read", "write"):
            svg = render(m, step=key, embed_model=True)[0]
            self.assertEqual(m, extract(svg))
            self.assertEqual(svg, render(extract(svg), step=key, embed_model=True)[0])
            page = ET.fromstring(svg)
            self.assertEqual(page.get("viewBox"), base.get("viewBox"))
            self.assertEqual([p.get("d") for p in page.iterfind(".//{*}path")],
                             [p.get("d") for p in base.iterfind(".//{*}path")])
            self.assertEqual(len(page.findall(".//*[@data-emphasis='true']")), 2)
        m["steps"][0]["path"] = ["request", "input"]
        with self.assertRaisesRegex(ValueError, "no active edge"):
            render(m)

    def test_diagnostics_and_private_content(self):
        m = example("aggregation")
        del m["inputs"][1]["label"]
        with self.assertRaisesRegex(ValueError, r"inputs\[1\]\.label"):
            render(m)
        m = example("pipeline")
        m["description"] = "待补充TODO字段"
        with self.assertRaisesRegex(ValueError, "metadata"):
            render(m, embed_model=True)
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            parse_model('{"title":"X","title":"Y"}')
        for raw in ("/root/"+"demo", r"\\host\data", "/home/"+"example/a", "file:"+"///tmp/source", "%2FUsers%2Ftest%2Fa", "C:" + chr(92) + "Users"):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "local file"):
                m["description"] = raw
                render(m)
            with self.assertRaisesRegex(ValueError, "local file"):
                inspect_svg(f"<svg><!--{raw}--></svg>".encode())

    def test_batch_validation(self):
        models = ASSETS / "examples"
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            paths = [folder / "missing.json", models / "fanout.json", folder / "bad.json"]
            paths[-1].write_text("{}", encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", SCRIPTS / "validate.py", *paths],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("2/3", result.stderr)
            self.assertIn("fanout.json", result.stdout)

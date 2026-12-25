import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib


CHECKER = Path(__file__).with_name("check-drawio.py")
DIAGRAM = b'''<mxfile><diagram name="Architecture"><mxGraphModel><root>
  <mxCell id="0"/><mxCell id="1" parent="0"/>
  <mxCell id="codec" parent="1" vertex="1" value="Codec2">
    <mxGeometry x="0" y="0" width="200" height="80" as="geometry"/>
  </mxCell>
</root></mxGraphModel></diagram></mxfile>'''


def write_png(path, width):
    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload)))

    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", width, 1, 8, 0, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(bytes(width + 1)))
                     + chunk(b"IEND", b""))


class DrawioVisualTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.diagram = directory / "test.drawio"
        self.diagram.write_bytes(DIAGRAM)
        self.capture = directory / "layout.json"
        self.png = directory / "preview.png"
        self.layout = {"page": "Architecture", "sourceSha256": hashlib.sha256(DIAGRAM).hexdigest(),
                       "edges": [], "labels": [], "marks": [], "containers": [],
                       "nodes": [{"id": "codec", "parent": "1", "box": [0, 0, 200, 80],
                                  "textBox": [30, 14, 170, 70], "fontSize": 28}],
                       "text": [{"id": "codec", "kind": "node", "fontSize": 28,
                                 "box": [45, 14, 155, 46], "within": [0, 0, 200, 80]},
                                {"id": "codec", "kind": "other", "fontSize": 24,
                                 "box": [30, 46, 170, 70], "within": [0, 0, 200, 80]}]}

    def check(self, *args):
        self.capture.write_text(json.dumps(self.layout))
        result = subprocess.run([sys.executable, str(CHECKER), str(self.diagram),
                                 "--layout", str(self.capture), *args],
                                capture_output=True, text=True, check=False)
        return result.returncode, json.loads(result.stdout)

    def test_wide_vidc_export_fails_at_article_width(self):
        write_png(self.png, 4591)
        status, report = self.check("--export-png", str(self.png), "--display-width", "835",
                                    "--display-width", "342")
        self.assertEqual(status, 1)
        self.assertEqual(report["visual"]["article"][0]["minFontSize"], {"node": 5.09, "other": 4.37})
        self.assertEqual(report["visual"]["article"][1]["minFontSize"], {"node": 2.09, "other": 1.79})
        self.assertEqual([item["code"] for item in report["errors"]], ["article-font-size"] * 4)

    def test_double_density_export_keeps_css_size(self):
        write_png(self.png, 2000)
        status, report = self.check("--export-png", str(self.png), "--export-scale", "2",
                                    "--display-width", "835")
        self.assertEqual(status, 0)
        self.assertEqual(report["visual"]["article"][0]["minFontSize"], {"node": 23.38, "other": 20.04})
        self.assertEqual(report["visual"]["proportions"]["nodes"][0]["textInsets"],
                         {"top": 14, "right": 30, "bottom": 10, "left": 30})

    def test_rendered_text_overflow_fails(self):
        self.layout["text"][0]["box"][2] = 205
        status, report = self.check()
        self.assertEqual(status, 1)
        self.assertEqual(report["errors"][0]["code"], "text-overflow")

    def test_stale_capture_fails(self):
        self.diagram.write_bytes(DIAGRAM + b"\n")
        status, report = self.check()
        self.assertEqual(status, 1)
        self.assertIn("different .drawio revision", report["errors"][0]["message"])


if __name__ == "__main__":
    unittest.main()

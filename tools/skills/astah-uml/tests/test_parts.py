"""Composite boundary ports, internal parts and delegation connectors."""

import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from model import load
from render import render


def example():
    return load(ROOT / "assets/examples/parts.json")


class PartTests(unittest.TestCase):
    def test_part_faces_and_boundary_ports(self):
        data = example()
        svg = ET.fromstring(render(data))
        parts = svg.findall('.//*[@data-node]')
        self.assertEqual(len(parts), 2)
        for part in parts:
            self.assertIsNone(part.find(".//{*}path"))
            self.assertIn(" : ", part.find("{*}text").text)
        connectors = svg.findall('.//*[@data-connector="delegation"]')
        self.assertEqual(len(connectors), 2)
        edges = set()
        for connector in connectors:
            self.assertIsNone(connector.find("{*}path"))
            pts = connector.find("{*}polyline").get("points")
            edges.add(pts)
            centers = [(int(p.get("x")) + 6, int(p.get("y")) + 6) for p in connector.findall("{*}rect")]
            self.assertEqual(pts, " ".join(f"{x},{y}" for x, y in centers))
        self.assertEqual(edges, {"36,207 229,207", "1244,207 1051,207"})
        # Internal assembly keeps its socket and ball.
        self.assertIsNotNone(svg.find('.//{*}circle[@r="10"]'))

    def test_vertical_and_bent_delegation(self):
        for points in ([[380, 84], [380, 157]], [[36, 153], [145, 153], [145, 207], [229, 207]]):
            with self.subTest(points=points):
                data = example()
                link = data["diagram"]["links"][0]
                link.pop("labelAt")
                link["points"] = points
                self.assertIn(" ".join(f"{x},{y}" for x, y in points), render(data))

    def test_delegation_port_contract(self):
        for change in ({"role": "required"}, {"owner": "back"}, {"interface": "Other"}):
            data = example()
            data["diagram"]["ports"]["publicApi"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                render(data)
        for change in ({"src": "back"}, {"relation": "assembly"}, {"dst": "service"}):
            data = example()
            data["diagram"]["links"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                render(data)

    def test_only_component_to_direct_part(self):
        for key, value in (("type", "architecture"), ("symbols", {"front": "component", "back": "part"})):
            data = example()
            data["diagram"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                render(data)
        data = example()
        data["diagram"]["domains"][0]["type"] = "layer"
        with self.assertRaises(ValueError):
            render(data)

    def test_boundary_port_must_fit_canvas_and_keep_label_inside(self):
        data = example()
        d = data["diagram"]
        d["domains"][0]["box"] = [24, 84, 1220, 246]
        d["links"][0]["points"][0][0] = 24  # Port protrudes 6 pixels to the left.
        with self.assertRaises(ValueError):
            render(data)
        d["domains"][0]["box"] = [26, 84, 1218, 246]
        d["links"][0]["points"][0][0] = 26
        render(data)
        d["links"][0]["labelAt"] = [132, 207]
        with self.assertRaises(ValueError):
            render(data)

    def test_delegation_cannot_cross_another_part(self):
        data = example()
        data["components"]["third"] = ["Buffer", "缓冲请求", "OEM"]
        d = data["diagram"]
        d["layout"][0].append("third")
        d["symbols"]["third"] = "part"
        d["parents"]["third"] = "service"
        d["boxes"]["third"] = [68, 228, 130, 80]
        render(data)
        d["boxes"]["third"][1] = 192
        with self.assertRaises(ValueError):
            render(data)

    def test_delegation_stays_inside_and_avoids_titles(self):
        for points in (
            [[37, 207], [229, 207]],  # Off the outer boundary.
            [[36, 207], [230, 207]],  # Not on the part's edge.
            [[36, 207], [15, 207], [15, 142], [380, 142], [380, 157]],  # Faces outward.
            [[36, 140], [120, 140], [120, 75], [380, 75], [380, 157]],  # Exits host.
            [[240, 84], [240, 157]],  # Crosses the title.
            [[36, 207], [36, 240], [229, 240]],  # Runs along boundary.
        ):
            data = example()
            data["diagram"]["links"][0]["points"] = points
            with self.subTest(points=points), self.assertRaises(ValueError):
                render(data)

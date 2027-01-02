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
        self.assertEqual(edges, {"72,207 229,207", "1208,207 1051,207"})
        # Internal assembly keeps its socket and ball.
        self.assertIsNotNone(svg.find('.//{*}g[@stroke-linejoin="round"]/{*}circle[@r="10"]'))

    def test_delegation_role_is_visible_and_independent_of_side(self):
        data = example()
        for provided, required in (("72 207", "1208 207"), ("1208 207", "72 207")):
            svg = ET.fromstring(render(data))
            ball = svg.find('.//*[@data-port-role="provided"]')
            socket = svg.find('.//*[@data-port-role="required"]')
            self.assertIn(f"translate({provided})", ball.get("transform"))
            self.assertIn(f"translate({required})", socket.get("transform"))
            self.assertIsNotNone(ball.find('{*}circle[@r="10"]'))
            self.assertIsNone(socket.find("{*}circle"))
            self.assertIn("a16 16", socket.find("{*}path").get("d"))
            for port in data["diagram"]["ports"].values():
                if port["interface"] in ("IRoute", "IDevice"):
                    port["role"] = "required" if port["role"] == "provided" else "provided"

    def test_vertical_and_bent_delegation(self):
        for points, angle in (
            ([[380, 110], [380, 157]], -90),
            ([[380, 330], [380, 257]], 90),
            ([[72, 133], [380, 133], [380, 157]], 180),
        ):
            with self.subTest(points=points):
                data = example()
                d = data["diagram"]
                d["height"] = 400
                link = d["links"][0]
                if len(points) == 2:
                    d["domains"][0]["box"] = [72, 110, 1136, 220]
                    link.pop("labelAt")
                link["points"] = points
                result = render(data)
                self.assertIn(" ".join(f"{x},{y}" for x, y in points), result)
                svg = ET.fromstring(result)
                marker = svg.find('.//*[@data-port-role="provided"]')
                self.assertIn(f"rotate({angle})", marker.get("transform"))
                other = svg.find('.//*[@data-port-role="required"]')
                self.assertIn("rotate(0)", other.get("transform"))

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
        d["domains"][0]["box"] = [62, 84, 1146, 246]
        d["links"][0]["points"][0][0] = 62  # 42 pixels outside the boundary, one too few.
        with self.assertRaisesRegex(ValueError, "委托端口外侧"):
            render(data)
        d["domains"][0]["box"] = [63, 84, 1145, 246]
        d["links"][0]["points"][0][0] = 63
        render(data)
        d["links"][0]["labelAt"] = [150, 207]
        with self.assertRaises(ValueError):
            render(data)

    def test_marker_respects_parent_and_notes(self):
        data = example()
        d = data["diagram"]
        d["domains"][0].update(parent="outer", box=[72, 110, 1136, 220])
        d["domains"].append({"id": "outer", "name": "Host", "type": "component", "box": [25, 66, 1235, 284]})
        render(data)
        d["domains"][1]["box"] = [26, 66, 1234, 284]
        with self.assertRaisesRegex(ValueError, "委托端口外侧"):
            render(data)
        data = example()
        d = data["diagram"]
        d["domains"][0]["box"][2] = 1108
        d["links"][2]["points"][0][0] = 1180
        d["notes"] = [{"title": "A", "text": "X", "box": [1190, 170, 70, 80]}]
        with self.assertRaisesRegex(ValueError, "委托端口外侧"):
            render(data)

    def test_adjacent_delegations_need_space_for_external_symbols(self):
        data = example()
        d = data["diagram"]
        for key in ("publicApi", "api"):
            d["ports"][key + "2"] = dict(d["ports"][key], interface="ILog")
        link = dict(d["links"][0], srcPort="publicApi2", dstPort="api2", label="ILog", labelAt=[150, 280])
        d["links"].append(link)
        link["points"] = [[72, 245], [229, 245]]
        render(data)
        link["points"] = [[72, 235], [229, 235]]
        with self.assertRaisesRegex(ValueError, "布线冲突"):
            render(data)

    def test_delegation_cannot_cross_another_part(self):
        data = example()
        data["components"]["third"] = ["Buffer", "缓冲请求", "OEM"]
        d = data["diagram"]
        d["layout"][0].append("third")
        d["symbols"]["third"] = "part"
        d["parents"]["third"] = "service"
        d["boxes"]["third"] = [85, 228, 130, 80]
        render(data)
        d["boxes"]["third"][1] = 192
        with self.assertRaises(ValueError):
            render(data)

    def test_delegation_stays_inside_and_avoids_titles(self):
        for points in (
            [[73, 207], [229, 207]],  # Off the outer boundary.
            [[72, 207], [230, 207]],  # Not on the part's edge.
            [[72, 207], [40, 207], [40, 140], [380, 140], [380, 157]],  # Faces outward.
            [[72, 160], [120, 160], [120, 95], [380, 95], [380, 157]],  # Exits host.
            [[240, 110], [240, 157]],  # Crosses the title.
            [[72, 207], [72, 240], [229, 240]],  # Runs along boundary.
        ):
            data = example()
            data["diagram"]["domains"][0]["box"] = [72, 110, 1136, 220]
            data["diagram"]["links"][0]["points"] = points
            with self.subTest(points=points), self.assertRaises(ValueError):
                render(data)

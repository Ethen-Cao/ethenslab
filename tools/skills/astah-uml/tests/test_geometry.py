"""Regression tests for structural symbols, footprint, routing and label ownership."""

import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from render import render


def pair():
    return {
        "version": 2,
        "components": {"a": ["Client", "请求服务", "OEM"], "b": ["Service", "提供服务", "原生"]},
        "diagram": {
            "type": "architecture",
            "title": "接口",
            "layout": [["a"], ["b"]],
            "links": [{"src": "a", "dst": "b", "relation": "dependency", "label": "Test"}],
        },
    }


def assembly():
    model = pair()
    d = model["diagram"]
    d.update(
        layout=[["a", "b"]],
        ports={
            "out": {"owner": "a", "role": "required", "interface": "IFocus"},
            "in": {"owner": "b", "role": "provided", "interface": "IFocus"},
        },
    )
    d["links"][0].update(relation="assembly", srcPort="out", dstPort="in", label="IFocus")
    return model


class GeometryTests(unittest.TestCase):
    def test_centered_host_title_keeps_two_sides_clear(self):
        data = pair()
        group = {"id": "os", "type": "os", "name": "Host", "align": "middle", "box": [40, 250, 920, 200]}
        d = data["diagram"]
        d.update(height=500, domains=[group], parents={"b": "os"},
                 boxes={"a": [80, 80, 220, 80], "b": [80, 325, 220, 80]})
        d["links"][0]["points"] = [[190, 160], [190, 325]]
        root = ET.fromstring(render(data))
        title = root.find('.//*[@data-domain="os"]/{*}text')
        self.assertEqual((title.get("x"), title.get("text-anchor")), ("500", "middle"))
        group["align"] = "start"
        with self.assertRaisesRegex(ValueError, "无可用路径"):
            render(data)

    def test_domain_symbols(self):
        data = pair()
        group = {"id": "scope", "name": "Worker", "box": [50, 90, 750, 300]}
        data["diagram"].update(
            height=440, domains=[group], parents={"a": "scope", "b": "scope"},
            boxes={"a": [90, 165, 200, 80], "b": [480, 165, 200, 80]}, links=[],
        )
        for kind, tag, faces, dashed in (
            ("node", None, 2, False),
            ("device", "device", 2, False),
            ("vm", "vm", 2, False),
            ("os", "executionEnvironment", 2, False),
            ("executionEnvironment", "executionEnvironment", 2, False),
            ("process", "OSProcess", 0, False),
            ("thread", "thread", 0, True),
            ("component", "component", 0, False),
            ("layer", None, 0, False),
        ):
            with self.subTest(kind=kind):
                group["type"] = kind
                svg = ET.fromstring(render(data))
                scope = svg.find('.//*[@data-domain="scope"]')
                self.assertEqual(len(scope.findall(".//{*}path")), faces)
                self.assertEqual(bool(scope.find(".//{*}rect").get("stroke-dasharray")), dashed)
                title = scope.find(".//{*}text").text.split()
                self.assertEqual(title, [f"«{tag}»", "Worker"] if tag else ["Worker"])

    def test_runtime_scopes_fit_without_projecting_faces(self):
        data = pair()
        # Both boundaries sit exactly at their respective top and right limits.
        process = {"id": "svc", "name": "Host", "type": "process", "box": [30, 66, 950, 320]}
        thread = {"id": "tx", "name": "Tx", "type": "thread", "box": [80, 101, 895, 250], "parent": "svc"}
        data["diagram"].update(
            width=1000, height=430, domains=[process, thread], parents={"a": "tx", "b": "tx"},
            boxes={"a": [110, 180, 200, 80], "b": [490, 180, 200, 80]},
        )
        render(data)
        for scope in (process, thread):
            with self.subTest(scope=scope["id"]):
                old = scope["type"]
                scope["type"] = "vm"
                with self.assertRaises(ValueError):
                    render(data)
                scope["type"] = old

    def test_domain_width_accounts_for_displayed_keyword(self):
        data = pair()
        scope = {"id": "scope", "name": "Worker", "box": [600, 80, 210, 250]}
        data["diagram"].update(
            height=420, domains=[scope], boxes={"a": [80, 125, 200, 80], "b": [80, 270, 200, 80]},
            links=[],
        )
        for kind in ("process", "os"):
            with self.subTest(kind=kind):
                scope["type"] = kind
                with self.assertRaisesRegex(ValueError, "容器标题过长"):
                    render(data)

    def test_label_avoids_unrelated_process(self):
        data = pair()
        d = data["diagram"]
        d.update(
            height=550,
            boxes={"a": [300, 100, 200, 90], "b": [300, 400, 200, 90]},
            domains=[{"id": "other", "name": "Other", "type": "process", "box": [411, 205, 300, 180]}],
        )
        svg = ET.fromstring(render(data))
        label = next(t for t in svg.findall(".//{*}text") if t.text == "Test")
        self.assertLess(float(label.get("x")), 400)
        d["links"][0]["labelAt"] = [580, 350]
        with self.assertRaises(ValueError):
            render(data)

    def test_horizontal_label_uses_gap_beyond_projected_face(self):
        data = pair()
        d = data["diagram"]
        d.update(
            height=420,
            boxes={"a": [90, 180, 200, 90], "b": [610, 180, 200, 90]},
            domains=[
                {"id": "left", "name": "Guest", "type": "vm", "box": [40, 92, 395, 256]},
                {"id": "right", "name": "Svc", "type": "process", "box": [590, 92, 300, 256]},
            ],
            parents={"a": "left", "b": "right"},
        )
        # The ordinary midpoint at x=450 overlaps the VM. Its side extends six units.
        root = ET.fromstring(render(data))
        label = next(t for t in root.findall(".//{*}text") if t.text == "Test")
        self.assertEqual(float(label.get("x")), (435 + 6 + 590) / 2)
        d["links"][0]["labelAt"] = [450, 200]
        with self.assertRaisesRegex(ValueError, "labelAt"):
            render(data)

    def test_vertical_two_line_label_between_processes(self):
        data = pair()
        d = data["diagram"]
        d.update(
            height=480,
            boxes={"a": [420, 120, 200, 90], "b": [420, 332, 200, 90]},
            domains=[
                {"id": "top", "name": "App", "type": "process", "box": [270, 80, 400, 150]},
                {"id": "bottom", "name": "Svc", "type": "process", "box": [270, 286, 400, 156]},
            ],
            parents={"a": "top", "b": "bottom"},
        )
        d["links"][0]["label"] = "Test\nMore"
        root = ET.fromstring(render(data))
        baselines = [float(t.get("y")) for t in root.findall(".//{*}text") if t.text in ("Test", "More")]
        self.assertEqual(baselines, [252.5, 275.5])  # Center at (230 + 286) / 2.

    def test_span_fallback_resolves_joint_conflict_without_moving_fixed_label(self):
        data = pair()
        d = data["diagram"]
        d.update(
            height=420,
            boxes={"a": [90, 180, 200, 90], "b": [610, 180, 200, 90]},
            domains=[
                {"id": "left", "name": "App", "type": "process", "box": [40, 92, 350, 256]},
                {"id": "right", "name": "Svc", "type": "process", "box": [530, 92, 300, 256]},
            ],
            parents={"a": "left", "b": "right"},
        )
        root = ET.fromstring(render(data))
        label = next(t for t in root.findall(".//{*}text") if t.text == "Test")
        self.assertEqual(float(label.get("x")), 450)  # Keep a usable midpoint, not the gap center.
        d["links"].append(
            {"src": "b", "dst": "a", "relation": "dependency", "label": "Fixed", "labelAt": [450, 264]}
        )
        root = ET.fromstring(render(data))
        labels = {t.text: (float(t.get("x")), float(t.get("y"))) for t in root.findall(".//{*}text")}
        self.assertEqual(labels["Fixed"], (450, 270))
        self.assertLess(labels["Test"][0], 390)

    def test_route_and_label_stay_inside_common_host(self):
        data = pair()
        d = data["diagram"]
        d.update(
            height=610,
            boxes={"a": [340, 190, 220, 90], "b": [340, 420, 220, 90]},
            domains=[
                {"id": "vm", "name": "VM", "type": "vm", "box": [80, 80, 920, 500]},
                {
                    "id": "svc",
                    "name": "Svc",
                    "type": "process",
                    "parent": "vm",
                    "box": [200, 140, 540, 400],
                },
            ],
            parents={"a": "svc", "b": "svc"},
        )
        self.assertIn("Test", render(data))
        edge = d["links"][0]
        edge["labelAt"] = [820, 350]
        with self.assertRaises(ValueError):
            render(data)
        edge["labelAt"] = [600, 350]
        edge["points"] = [[340, 235], [140, 235], [140, 465], [340, 465]]
        with self.assertRaises(ValueError):
            render(data)

    def test_raised_sides_respect_host(self):
        data = pair()
        d = data["diagram"]
        d.update(
            height=520,
            boxes={"a": [395, 200, 200, 80], "b": [680, 200, 200, 80]},
            links=[],
            domains=[{"id": "vm", "name": "Guest", "type": "vm", "box": [250, 100, 350, 300]}],
            parents={"a": "vm"},
            symbols={"a": "node"},
        )
        with self.assertRaises(ValueError):
            render(data)
        d["boxes"]["a"][0] -= 6
        self.assertIn("Client", render(data))

    def test_explicit_shape_is_independent_of_origin(self):
        data = pair()
        data["components"]["a"][2] = "硬件"
        d = data["diagram"]
        d.update(symbols={"a": "artifact", "b": "node"}, links=[])
        svg = ET.fromstring(render(data))
        self.assertIsNotNone(svg.find('.//*[@data-node="a"]/{*}path[@transform]'))
        self.assertIsNotNone(svg.find('.//*[@data-node="b"]/{*}g/{*}path'))

    def test_assembly_default_side_by_side(self):
        data = assembly()
        for width in (760, 1080, 1800):
            data["diagram"]["width"] = width
            with self.subTest(width=width):
                self.assertIn("IFocus", render(data))

    def test_assembly_long_label_and_fixed_label(self):
        data = assembly()
        d = data["diagram"]
        edge = d["links"][0]
        edge["label"] = "IFocus - Request Focus"
        self.assertIn(edge["label"], render(data))
        edge.update(label="IFocus", labelAt=[540, 100])
        self.assertIn("IFocus", render(data))

    def test_assembly_vertical_clearance(self):
        data = assembly()
        d = data["diagram"]
        d.update(
            height=460, boxes={"a": [260, 100, 280, 90], "b": [260, 266, 280, 90]}, symbols={"b": "node"}
        )
        self.assertIn("IFocus", render(data))
        d["boxes"]["b"][1] -= 1
        with self.assertRaises(ValueError):
            render(data)

    def test_assembly_minimum_gap(self):
        for symbol, minimum in (("component", 70), ("node", 76)):
            data = assembly()
            d = data["diagram"]
            d.update(
                height=300,
                boxes={"a": [50, 100, 380, 90], "b": [430 + minimum, 100, 380, 90]},
                symbols={"a": symbol},
            )
            with self.subTest(symbol=symbol):
                self.assertIn("IFocus", render(data))
                d["boxes"]["b"][0] -= 1
                with self.assertRaises(ValueError):
                    render(data)

    def test_parallel_registration_and_callback(self):
        data = pair()
        d = data["diagram"]
        d.update(
            layout=[["a", "b"]],
            links=[
                {"src": "a", "dst": "b", "relation": "register", "label": "registerListener()"},
                {"src": "b", "dst": "a", "relation": "callback", "label": "onReady()"},
            ],
        )
        svg = render(data)
        root = ET.fromstring(svg)
        for group in root.findall(".//{*}g"):
            path = group.find("{*}polyline")
            if path is not None:
                self.assertIn("stroke-dasharray", path.attrib)
        levels = sorted(
            float(p.get("points").split()[0].split(",")[1]) for p in root.findall(".//{*}polyline")
        )
        labels = sorted(float(t.get("y")) for t in root.findall(".//{*}text") if t.text.startswith("«"))
        self.assertLess(labels[0], levels[0])
        self.assertGreater(labels[1], levels[1])
        d["links"].reverse()
        self.assertEqual(render(data), svg)

    def test_relationship_notation(self):
        data = pair()
        d = data["diagram"]
        for kind in (
            "flow",
            "dataFlow",
            "link",
            "load",
            "register",
            "call",
            "callback",
            "create",
            "read",
        ):
            with self.subTest(kind=kind):
                d["links"][0]["relation"] = kind
                svg = render(data)
                root = ET.fromstring(svg)
                path = root.find(".//{*}polyline")
                self.assertIsNotNone(path)
                if kind == "dataFlow":
                    self.assertNotIn("stroke-dasharray", path.attrib)
                    self.assertNotIn("«", svg)
                else:
                    self.assertIn("stroke-dasharray", path.attrib)
                    self.assertIn(f"«{kind}» Test", svg)


class CenteredPortTests(unittest.TestCase):
    def test_face_fractions_and_opposite_ends(self):
        from layout import allocate

        a = (300, 300, 240, 120)
        for b, face, axis, origin, length in [
            ((300, 70, 240, 120), 300, 0, 300, 240),
            ((300, 550, 240, 120), 420, 0, 300, 240),
            ((0, 300, 240, 120), 300, 1, 300, 120),
            ((630, 300, 240, 120), 540, 1, 300, 120),
        ]:
            for count in (1, 2, 3, 4, 6):
                links = [
                    {"src": "a", "dst": "b"} if i % 2 else {"src": "b", "dst": "a"} for i in range(count)
                ]
                ports = allocate(links, {"a": a, "b": b})
                actual = sorted(ports["a", i][axis] for i in range(count))
                for i in range(count):
                    self.assertEqual(ports["a", i][1 - axis], face)
                    self.assertEqual(ports["a", i][axis], ports["b", i][axis])
                    self.assertAlmostEqual(actual[i], origin + length * (i + 1) / (count + 1))

    def test_reserves_manual_face_slot(self):
        from layout import allocate

        boxes = {"a": (90, 100, 300, 120), "b": (90, 400, 300, 120)}
        for settings in [{"offset": -50}, {"points": [[190, 220], [190, 400]]}]:
            links = [{"src": "a", "dst": "b", **settings}, {"src": "b", "dst": "a"}]
            ports = allocate(links, boxes)
            self.assertEqual(ports["a", 1], (290, 220))
            self.assertEqual(ports["b", 1], (290, 400))
            if "offset" in settings:
                self.assertEqual(ports["a", 0], (190, 220))

    def test_vertical_register_and_callback_labels_outside(self):
        data = pair()
        d = data["diagram"]
        d.update(
            height=480,
            boxes={"a": [270, 90, 540, 100], "b": [270, 320, 540, 100]},
            links=[
                {"src": "b", "dst": "a", "label": "onReady()", "relation": "callback"},
                {"src": "a", "dst": "b", "label": "bind()", "relation": "register"},
            ],
        )
        svg = render(data)
        root = ET.fromstring(svg)
        paths = {p.get("points") for p in root.findall(".//{*}polyline")}
        self.assertEqual(paths, {"450,191 450,319", "630,319 630,191"})
        labels = {
            t.text.split()[0]: float(t.get("x"))
            for t in root.findall(".//{*}text")
            if t.text.startswith("«")
        }
        self.assertLess(labels["«register»"], 450)
        self.assertGreater(labels["«callback»"], 630)
        d["links"].reverse()
        self.assertEqual(svg, render(data))

    def test_auto_rows_keep_axis_despite_unequal_widths(self):
        from layout import positions

        d = {"layout": [["a", "b"], ["c", "d"]], "links": [{"src": "c", "dst": "d", "label": "Action"}]}
        boxes, _ = positions(d, 1080)
        for first, second in zip(*d["layout"]):
            x, _, w, _ = boxes[first]
            u, _, v, _ = boxes[second]
            self.assertNotEqual(w, v)
            self.assertEqual(x + w / 2, u + v / 2)

    def test_pm_notify_straight_paths(self):
        from model import load

        model = load(ROOT / "assets/examples/pm-notify.json")
        view = model["views"]["components"]
        self.assertTrue(all("points" not in e and "offset" not in e for e in view["links"]))
        root = ET.fromstring(render(model, view="components"))
        paths = [
            tuple(tuple(map(float, pt.split(","))) for pt in p.get("points").split())
            for p in root.findall(".//{*}polyline")
        ]
        self.assertEqual(len(paths), 8)
        for start, end in paths:
            self.assertTrue(start[0] == end[0] or start[1] == end[1])
        boxes = view["boxes"]
        axis = boxes["suspend"][0] + boxes["suspend"][2] / 2
        for src, dst in (("unit", "notify"), ("suspend", "sleep"), ("sleep", "kernel")):
            x, y, w, h = boxes[src]
            u, v, width, _ = boxes[dst]
            mid = x + w / 2
            self.assertEqual(mid, u + width / 2)
            if src != "unit":
                self.assertEqual(mid, axis)
            self.assertIn(((mid, y + h + 1), (mid, v - 1)), paths)
        x, y, w, h = boxes["video"]
        u = boxes["receiver"][0]
        self.assertIn(((x + w + 1, y + h / 3), (u - 1, y + h / 3)), paths)
        self.assertIn(((u - 1, y + 2 * h / 3), (x + w + 1, y + 2 * h / 3)), paths)

    def test_parallel_ports_in_unequal_rows(self):
        model = pair()
        model["components"].update({"left": ["Left", "左", "原生"], "right": ["Right", "右", "原生"]})
        d = model["diagram"]
        d["layout"] = [["a"], ["left", "b", "right"]]
        register = {"src": "b", "dst": "a", "relation": "register", "label": "Bind"}
        d["links"] = [
            {"src": "a", "dst": "left", "relation": "call", "label": "Left"},
            register,
            {"src": "a", "dst": "b", "relation": "callback", "label": "Notify"},
            {"src": "a", "dst": "right", "relation": "call", "label": "Right"},
        ]
        for assembly_mode in (False, True):
            if assembly_mode:
                d["ports"] = {
                    "out": {"owner": "b", "role": "required", "interface": "IRoute"},
                    "in": {"owner": "a", "role": "provided", "interface": "IRoute"},
                }
                register.update(relation="assembly", srcPort="out", dstPort="in", label="IRoute")
            for width in (960, 1080, 1081, 1140, 1180, 1200, 1440):
                d["width"] = width
                with self.subTest(width=width, assembly=assembly_mode):
                    root = ET.fromstring(render(model))
                    paths = [p.get("points").split() for p in root.findall(".//{*}polyline")]
                    straight = [line for line in paths if len(line) == 2]
                    self.assertEqual(len(straight), 1 if assembly_mode else 2)
                    for start, end in straight:
                        self.assertEqual(start.split(",")[0], end.split(",")[0])

    def test_fixed_boxes_keep_exact_centers_for_small_misalignment(self):
        m = pair()
        m["diagram"].update(height=470, boxes={"a": [240, 100, 320, 90], "b": [240, 310, 322, 90]})
        line = ET.fromstring(render(m)).find(".//{*}polyline")
        self.assertEqual(line.get("points").split()[::3], ["400,191", "401,309"])

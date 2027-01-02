"""Offline checks of diagram semantics, geometry, glyphs and escaping."""

import copy
import json
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from behavior import render_behavior
from model import prepare


class AdditionalViews(unittest.TestCase):
    def setUp(self):
        self.project = json.loads((ROOT / "assets/examples/behavior.json").read_text(encoding="utf-8"))

    def drawing(self, view):
        d, cs, _ = prepare(self.project, view=view, embed=True)
        h, content = render_behavior(d, cs, d.get("width", 1080))
        svg = ET.fromstring(f'<svg height="{h}">{content}</svg>')
        self.assertEqual(set(cs), {n.get("data-node") for n in svg.findall("g[@data-node]")})
        self.assertEqual(len(d["links"]), len(svg.findall("polyline")))
        return svg

    def test_state_guard(self):
        d = self.project["views"]["power-state"]
        d["links"][1].update(guard="a < b", effect="release()")
        original = copy.deepcopy(d)
        result = self.drawing("power-state")
        self.assertIn("Suspend Request [a < b] / release()", list(result.itertext()))
        self.assertEqual(d, original)
        d["links"][-1]["guard"] = d["links"][-2]["guard"]
        with self.assertRaisesRegex(ValueError, "守卫"):
            self.drawing("power-state")

    def test_activity(self):
        result = self.drawing("prepare-actions")
        self.assertEqual(3, len(result.findall(".//circle")))
        self.assertEqual(2, len(result.findall(".//rect[@height='10']")))
        d = self.project["views"]["prepare-actions"]
        d["links"].append({"src": "end", "dst": "save"})
        with self.assertRaisesRegex(ValueError, "终止"):
            self.drawing("prepare-actions")

    def test_independent_flow_finals(self):
        view = "independent-flows"
        svg = self.drawing(view)
        for key in ("saved", "released"):
            node = svg.find(f"g[@data-node='{key}']")
            self.assertEqual("white", node.find("circle").get("fill"))
            self.assertEqual(2, node.find("path").get("d").count("L"))
        d = self.project["views"][view]
        d["links"].append({"src": "released", "dst": "save"})
        with self.assertRaisesRegex(ValueError, "终止"):
            prepare(self.project, view=view)
        del d["links"][-2:]
        with self.assertRaisesRegex(ValueError, "终止"):
            prepare(self.project, view=view)

    def test_flow_final_requires_activity(self):
        for view, key in (("power-state", "playing"), ("media-types", "session")):
            self.project["views"][view]["symbols"][key] = "flowFinal"
            with self.subTest(view=view), self.assertRaisesRegex(ValueError, "图元类型"):
                prepare(self.project, view=view)

    def test_manual_flow_final_geometry(self):
        view = "service-lanes"
        d = self.project["views"][view]
        d["symbols"]["end"] = "flowFinal"
        self.drawing(view)
        d["boxes"]["end"][2] += 1
        with self.assertRaisesRegex(ValueError, "正方形"):
            self.drawing(view)
        d["boxes"]["end"][2] -= 1
        d["links"][-1]["points"] = [[266, 500], [266, 566]]
        with self.assertRaisesRegex(ValueError, "端点"):
            self.drawing(view)

    def test_nested_states(self):
        view = "composite-state"
        d = self.project["views"][view]
        d["domains"].reverse()
        d["domains"][0]["name"] = "Flow <A & B>"
        result = self.drawing(view)
        self.assertEqual(
            ["playback", "standby"], [g.get("data-domain") for g in result.findall("g[@data-domain]")]
        )
        self.assertIn("Flow <A & B>", list(result.itertext()))
        d["domains"][1]["parent"] = "standby"
        with self.assertRaisesRegex(ValueError, "循环"):
            self.drawing(view)
        del d["domains"][1]["parent"]
        del d["parents"]["preparing"]
        with self.assertRaisesRegex(ValueError, "非所属域"):
            self.drawing(view)

    def test_boundary_crossings(self):
        view = "composite-state"
        d = self.project["views"][view]
        label_at = d["links"][1]["labelAt"]
        d["links"][1]["labelAt"] = [label_at[0], d["domains"][1]["box"][1]]
        with self.assertRaisesRegex(ValueError, "标签"):
            self.drawing(view)
        d["links"][1]["labelAt"] = label_at
        d["domains"][1]["name"] = "Process Suspend Notification and Prepare Audio Session Recovery"
        with self.assertRaisesRegex(ValueError, "标题"):
            self.drawing(view)
        d["domains"][1]["name"] = "Standby"
        d["links"][-1]["points"] = [[740, 660], [980, 660], [980, 270], [740, 270]]
        with self.assertRaisesRegex(ValueError, "穿出"):
            self.drawing(view)

    def test_partition_ownership(self):
        view = "service-lanes"
        d = self.project["views"][view]
        result = self.drawing(view)
        self.assertEqual(2, len(result.findall("g[@data-domain]")))
        d["domains"][1]["box"][3] -= 20
        with self.assertRaisesRegex(ValueError, "对齐"):
            self.drawing(view)
        d["domains"][1]["box"][3] += 20
        d["domains"][1]["parent"] = "controller"
        with self.assertRaisesRegex(ValueError, "嵌套"):
            self.drawing(view)
        del d["domains"][1]["parent"]
        del d["height"], d["boxes"]
        with self.assertRaisesRegex(ValueError, "手工"):
            self.drawing(view)

    def test_shared_lane_border_and_labels(self):
        view = "service-lanes"
        d = self.project["views"][view]
        d["domains"].reverse()
        svg = self.drawing(view)
        self.assertEqual(1, len(svg.findall("g[@data-domain]/rect[@stroke]")))
        divider = d["domains"][0]["box"][0]
        labels = [t for t in svg.findall("text") if t.text in ("Request", "Ready")]
        self.assertEqual(2, len(labels))
        for label in labels:
            self.assertGreater(abs(float(label.get("x")) - divider), 40)
        edge = d["links"][1]
        edge["labelAt"] = [divider, 260]
        with self.assertRaisesRegex(ValueError, "标签"):
            self.drawing(view)
        del edge["labelAt"]
        edge["points"] = [[420, 296], [divider, 296], [divider, 310], [620, 310]]
        with self.assertRaisesRegex(ValueError, "边框重合"):
            self.drawing(view)

    def test_only_lanes_may_share_exact_vertical_sides(self):
        view = "service-lanes"
        d = self.project["views"][view]
        left, right = d["domains"]
        original = left["box"][2]
        for gap in (-1, 1, 3):
            left["box"][2] = original - gap
            with self.subTest(gap=gap), self.assertRaisesRegex(ValueError, "重叠"):
                self.drawing(view)
        left["box"][2] = original - 4
        self.drawing(view)
        left["box"][2] = original
        d["boxes"]["save"][0] = 220
        with self.assertRaisesRegex(ValueError, "应完整位于"):
            self.drawing(view)
        d["boxes"]["save"][0] = 120
        d["type"] = left["type"] = right["type"] = "state"
        with self.assertRaisesRegex(ValueError, "重叠"):
            self.drawing(view)

    def test_class(self):
        result = self.drawing("media-types")
        self.assertEqual("9 6", result.findall("polyline")[0].get("stroke-dasharray"))
        self.assertEqual("white", result.findall("path")[0].get("fill"))
        self.assertNotEqual("white", result.findall("path")[1].get("fill"))
        d = self.project["views"]["media-types"]
        d["links"][-1].update(src="session", dst="api", relation="realization")
        result = self.drawing("media-types")
        ends = {p.get("points").split()[-1] for p in result.findall("polyline")}
        self.assertEqual(2, len(ends))
        d["links"][0]["relation"] = "unknown"
        with self.assertRaisesRegex(ValueError, "未知类关系"):
            self.drawing("media-types")

    def test_explicit_loop(self):
        d = self.project["views"]["power-state"]
        d.update(
            layout=[["playing"]],
            boxes={"playing": [340, 120, 400, 100]},
            height=340,
            symbols={},
            members={},
            links=[
                {
                    "src": "playing",
                    "dst": "playing",
                    "label": "Progress",
                    "points": [[740, 160], [850, 160], [850, 290], [540, 290], [540, 220]],
                    "labelAt": [698, 260],
                }
            ],
        )
        self.drawing("power-state")
        d["links"][0]["points"][1] = [850, 161]
        with self.assertRaises(ValueError):
            self.drawing("power-state")

    def test_hidden_fields(self):
        d = self.project["views"]["power-state"]
        d["links"][1]["effect"] = {"memo": "discard"}
        with self.assertRaises(ValueError):
            self.drawing("power-state")

    def test_region_initials_and_triggers(self):
        d = self.project["views"]["power-state"]
        d.update(
            layout=[["start", "end"], ["playing", "preparing"]],
            symbols={"start": "initial", "end": "initial"},
            members={},
            links=[{"src": "start", "dst": "playing"}, {"src": "end", "dst": "preparing"}],
        )
        with self.assertRaisesRegex(ValueError, "初始伪状态"):
            self.drawing("power-state")
        d.update(type="activity")
        self.drawing("power-state")
        d.update(type="state", layout=[["start"], ["playing"]], symbols={"start": "initial"})
        d["links"] = [{"src": "start", "dst": "playing", "effect": "open()"}]
        self.assertIn("/ open()", list(self.drawing("power-state").itertext()))
        for key in ["label", "guard"]:
            d["links"][0][key] = "ready"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "初始转移"):
                self.drawing("power-state")
            del d["links"][0][key]

    def test_composite_initial_is_local(self):
        d = self.project["views"]["composite-state"]
        d["symbols"]["preparing"] = "initial"
        d["links"] = [{"src": "start", "dst": "playing"}, {"src": "preparing", "dst": "suspended"}]
        d["boxes"]["preparing"] = [525, 461, 30, 30]
        self.drawing("composite-state")
        d["parents"].pop("preparing")
        with self.assertRaisesRegex(ValueError, "初始伪状态"):
            self.drawing("composite-state")

    def test_realization_requires_interface(self):
        d = self.project["views"]["media-types"]
        d["symbols"].clear()
        with self.assertRaisesRegex(ValueError, "realization"):
            self.drawing("media-types")
        d["symbols"] = {"media": "interface", "api": "interface"}
        with self.assertRaisesRegex(ValueError, "realization"):
            self.drawing("media-types")

    def test_same_row_horizontal_bars(self):
        d = self.project["views"]["prepare-actions"]
        d.update(
            layout=[["start", "split"], ["save", "release"], ["join", "end"]],
            symbols={"start": "initial", "end": "final", "split": "fork", "join": "join"},
        )
        d["links"] = d["links"][:5] + [{"src": "join", "dst": "end"}]
        result = self.drawing("prepare-actions")
        paths = result.findall("polyline")
        for path in (paths[0], paths[-1]):
            points = [tuple(map(float, pt.split(","))) for pt in path.get("points").split()]
            self.assertEqual(len(points), 4)
            self.assertEqual(points[0][0], points[1][0])
            self.assertEqual(points[-1][0], points[-2][0])

    def test_label_may_not_use_another_lane(self):
        d = self.project["views"]["service-lanes"]
        d["links"][0].update(label="Save", labelAt=[629, 220])
        with self.assertRaisesRegex(ValueError, "标签"):
            self.drawing("service-lanes")

    def test_semantics_before_drawing(self):
        view = "media-types"
        d = self.project["views"][view]
        d["links"][0]["relation"] = "typo"
        with self.assertRaisesRegex(ValueError, "未知类关系"):
            prepare(self.project, view=view)
        d["links"][0]["relation"] = "realization"
        d["symbols"].clear()
        with self.assertRaisesRegex(ValueError, "realization"):
            prepare(self.project, view=view)

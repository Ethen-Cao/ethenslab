"""Regression coverage for directed flows, selectors and fixed-position explanations."""

import sys
import unittest
import xml.etree.ElementTree as ET
from itertools import permutations, product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from render import ASSETS, load_model, render
from validate import audit


def example(name):
    return load_model(ASSETS / "examples" / (name + ".json"))


def node(key, kind):
    return {"id": key, "label": key, "kind": kind}


def route(*ids):
    return set(zip(ids, ids[1:]))


def checked(model, **options):
    svg, _, _ = render(model, **options)
    audit(svg, 760)
    return ET.fromstring(svg)


def edges(root):
    return {(n.get("data-from"), n.get("data-to")): n for n in root.iter() if "data-from" in n.attrib}


class FlowTests(unittest.TestCase):
    def test_every_mixed_branch_order(self):
        # 248 combinations. Checking the entire graph catches a lost middle
        # operation even if the visible source and destination still match.
        for count in range(2, 7):
            for steps in product((False, True), repeat=count):
                direct = {"layout": "fanout", "title": "图像分发", "description": "部分支路裁剪",
                          "input": node("camera", "camera"), "hub": node("fork", "split"), "branches": []}
                reverse = {"layout": "aggregation", "title": "事件汇聚", "description": "部分来源筛选",
                           "output": node("queue", "buffer"), "hub": node("join", "merge"), "inputs": []}
                forward, backward = route("camera", "fork"), route("join", "queue")
                for i, enabled in enumerate(steps):
                    key, step = f"item{i}", f"op{i}"
                    branch, source = {"output": node(key, "screen")}, node(key, "log")
                    if enabled:
                        branch["step"] = node(step, "crop")
                        source["step"] = node(step, "filter")
                    via = [step] if enabled else []
                    forward |= route("fork", *via, key)
                    backward |= route(key, *via, "join")
                    direct["branches"].append(branch)
                    reverse["inputs"].append(source)
                for model, expected in ((direct, forward), (reverse, backward)):
                    with self.subTest(layout=model["layout"], steps=steps):
                        self.assertEqual(set(edges(checked(model))), expected)

    def test_selector_pairs(self):
        for name, field in (("input-switch", "sources"), ("comparison", "outputs")):
            for count in (2, 3):
                for change in permutations(range(count), 2):
                    with self.subTest(direction=field, count=count, pair=change):
                        model = example(name)
                        model["note"] = "只显示切换前后的稳定状态"
                        if count == 3:
                            model[field].append(node("third", "device"))
                        ids = [option["id"] for option in model[field]]
                        expected = set()
                        for index, prefix in enumerate(("before-", "after-")):
                            key = ids[change[index]]
                            model["states"][index]["selected"] = key
                            a, b = (key, "output") if field == "sources" else ("source", key)
                            expected |= route(prefix + a, prefix + "switch", prefix + b)
                        root = checked(model)
                        self.assertEqual(set(edges(root)), expected)
                        for i, key in enumerate(ids):
                            pair = [root.find(f".//*[@id='{p}-{key}']") for p in ("before", "after")]
                            self.assertEqual([g.get("data-idle") == "true" for g in pair],
                                             [i != chosen for chosen in change])
                            left, right = [g.find("{*}rect") for g in pair]
                            for attr in ("width", "height", "y"):
                                self.assertEqual(left.get(attr), right.get(attr))
                            self.assertEqual(float(right.get("x")) - float(left.get("x")),
                                             float(root.get("width")) / 2)

    def test_pipeline_without_focus(self):
        for count, notes in product(range(2, 6), (False, True)):
            with self.subTest(count=count, notes=notes):
                model = example("pipeline")
                del model["focus"]
                model["stages"] = model["stages"][:count]
                if not notes:
                    for station in model["stages"]:
                        station.pop("note", None)
                root = checked(model)
                self.assertEqual(set(edges(root)), route(*(s["id"] for s in model["stages"])))
                self.assertFalse(root.findall(".//{*}g/{*}rect"))

    def test_legacy_scene(self):
        model = example("fanout")
        self.assertNotIn("scene", model)
        legacy = checked(model)
        model["scene"] = "parking"
        self.assertEqual(ET.tostring(legacy), ET.tostring(checked(model)))
        for branch in model["branches"]:
            del branch["step"]
            branch["output"]["view"] = "original"
        self.assertEqual(set(edges(checked(model))), {("sensor", "fork"), ("fork", "cluster"), ("fork", "console")})

    def test_emphasis_preserves_geometry_and_graph(self):
        def geometry(root):
            # Include every route and station, including the non-emphasized ones.
            keys = ("id", "data-from", "data-to", "data-idle", "x", "y", "cx", "cy",
                    "d", "transform", "width", "height", "{http://www.w3.org/1999/xlink}href")
            return [(n.tag, *(n.get(k) for k in keys)) for g in root.findall("{*}g") for n in g.iter()]

        model = example("mixed-fanout")
        base = checked(model)
        self.assertEqual(set(edges(base)), route("sensor", "fork", "recorder") | route("fork", "crop", "display"))
        for step in model["steps"]:
            page = checked(model, step=step["id"])
            self.assertEqual(geometry(page), geometry(base))
            self.assertEqual({pair for pair, n in edges(page).items() if n.get("data-emphasis") == "true"},
                             route(*step["path"]))

    def test_reject_inconsistent_models(self):
        for name, path, value in [
            ("mixed-fanout", ("scene",), "../other.svg"),
            ("mixed-fanout", ("input", "view"), "crop"),
            ("mixed-fanout", ("branches", 0, "output", "view"), "guides"),
            ("mixed-fanout", ("branches", 1, "output", "view"), "original"),
            ("mixed-fanout", ("steps", 0, "path"), ["sensor", "recorder"]),
            ("preprocess", ("inputs", 1, "step", "id"), "local"),
            ("preprocess", ("inputs", 1, "step", "step"), node("extra", "filter")),
            ("input-switch", ("states", 1, "selected"), "main"),
            ("input-switch", ("sources", 1, "id"), "output"),
            ("comparison", ("source", "kind"), "merge"),
            ("comparison", ("outputs", 0, "label"), "输入→解码→输出"),
        ]:
            with self.subTest(name=name, path=path):
                model = target = example(name)
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    render(model)

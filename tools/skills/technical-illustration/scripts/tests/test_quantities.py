"""Semantic and geometry regressions for the three quantitative layouts."""

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from render import ASSETS, load_model, render
from validate import audit


def example(name):
    return load_model(ASSETS / "examples" / (name + ".json"))


def chart(model):
    svg = render(model)[0]
    audit(svg)
    return ET.fromstring(svg)


def labels(root):
    return [t.text for t in root.iterfind(".//{*}text")]


class QuantityTests(unittest.TestCase):
    def test_decimal_totals_and_badges(self):
        model = example("metrics")
        model.update(total=1.6, unit="μs")
        for part in model["parts"]:
            part["value"] /= 10
        for event in model["timeline"]:
            event["at"] /= 10
        for basis, badge in (("example", "示例值"), ("estimate", "估算值"), ("measured", "实测值")):
            with self.subTest(basis=basis):
                model["basis"] = basis
                texts = labels(chart(model))
                self.assertIn(badge, texts)
                self.assertIn("1.3 μs", texts)
        model["unit"] = "MB"
        with self.assertRaisesRegex(ValueError, "time unit"):
            render(model)

    def test_budget_marker_compares_with_total(self):
        model = example("budget")
        for limit, status in ((16.67, "余量  0.67 ms"), (16, "余量  0 ms"), (12.5, "超出  3.5 ms")):
            with self.subTest(limit=limit):
                model["budget"] = limit
                root = chart(model)
                self.assertIn(status, labels(root))
                bar = root.find(".//*[@data-total]")
                origin, width = float(bar.get("x")), float(bar.get("width"))
                tick = root.find(".//*[@data-budget]")
                position = float(tick.get("d").split()[0][1:])
                self.assertAlmostEqual((position-origin)/width, limit/16, places=5)
                self.assertAlmostEqual(float(root.findall("{*}circle")[-1].get("cx")), origin+width)
        model["budget"] = 0
        with self.assertRaisesRegex(ValueError, "budget"):
            render(model)

    def test_group_elapsed_includes_idle_but_overlap_is_a_union(self):
        model = example("intervals")
        runs = chart(model).findall(".//*[@data-elapsed]")
        self.assertEqual([(x.get("data-elapsed"), x.get("data-overlap")) for x in runs],
                         [("32", "0"), ("24", "8")])
        # Three active lanes from 7 to 10 count once. The gap 12..16 is idle.
        model.pop("ticks")
        model["groups"] = [{"label": "G", "lanes": [
            {"label": "A", "spans": [{"label": "X", "start": 4, "end": 12},
                                     {"label": "Y", "start": 16, "end": 20}]},
            {"label": "B", "spans": [{"label": "X", "start": 6, "end": 10}]},
            {"label": "C", "spans": [{"label": "X", "start": 7, "end": 11}]}]}]
        run = chart(model).find(".//*[@data-elapsed]")
        self.assertEqual((run.get("data-elapsed"), run.get("data-overlap")), ("16", "5"))

    def test_exclusive_resource_and_axis(self):
        model = example("intervals")
        decode = model["groups"][1]["lanes"][1]["spans"][0]
        decode["start"] = 7.9
        with self.assertRaisesRegex(ValueError, "decoder"):
            render(model)
        decode["start"] = 8
        chart(model)  # The next decoder job can start exactly when the first ends.
        for ticks in ([0, 8, 8, 32], [1, 10, 32], [0, 24]):
            with self.subTest(ticks=ticks), self.assertRaisesRegex(ValueError, "ticks"):
                render(dict(model, ticks=ticks))

    def test_common_scale_and_zero_baseline(self):
        model = example("paired")
        model["pairs"][0].update(before=0, after=7)
        root = chart(model)
        left, right = root.findall(".//*[@data-before]")
        self.assertIn("Δ +7 ms", labels(left))
        self.assertFalse(any("%" in s for s in labels(left)))
        self.assertIn("−25.0%", labels(right))
        small = float(left.find(".//*[@data-value]").get("width"))
        large = float(right.find(".//*[@data-value]").get("width"))
        self.assertAlmostEqual(small/large, 7/28, places=5)
        for bad in (-1, True, float("nan")):
            model["pairs"][0]["before"] = bad
            with self.subTest(before=bad), self.assertRaises(ValueError):
                render(model)

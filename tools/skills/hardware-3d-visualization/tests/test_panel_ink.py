"""Invariants of socket-relative and grid printing on both panel faces."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import kit  # noqa: E402
import panel_ink  # noqa: E402


def panel(**changes):
    base = dict(
        type="component",
        kind="panel",
        size=[120, 2, 50],
        finish="face",
        openings=[
            dict(mate="gpio", cut=[-27, 8, 28, 14]),
            dict(mate="lan1", cut=[9, 8, 16, 13]),
            dict(mate="lan2", cut=[30, 8, 16, 13]),
        ],
        portLabels=[dict(mate="gpio", offset=[0, -10], text="UART2", height=2)],
        labelGroups=[dict(mates=["lan2", "lan1"], offset=[0, -10], text="LAN", height=2)],
        pinTables=[
            dict(
                mate="gpio",
                offset=[0, -17],
                height=1.2,
                cell=[5.6, 3.6],
                rows=[
                    ["GND", "RX", "TX", "GPIO6", "GPIO5"],
                    ["GND", "GPIO1", "GPIO2", "GPIO3", "GPIO4"],
                ],
            )
        ],
    )
    return {**base, **changes}


def ink(shape, lod=2):
    return [p for m, vs, _ in kit.component(shape, lod).meshes() if m == "ink" for p in vs]


class PanelInkTests(unittest.TestCase):
    def test_relative_anchors_and_inventory(self):
        s = panel(legends=[[0, 20, "Type-C", 2]])
        self.assertEqual(
            list(panel_ink.labels(s)),
            [[0, 20, "Type-C", 2], (-27, -2, "UART2", 2), (19.5, -2, "LAN", 2)],
        )
        s["openings"][0]["cut"][0] += 4
        s["openings"][2]["cut"][0] += 2
        self.assertEqual(list(panel_ink.labels(s))[1:], [(-23, -2, "UART2", 2), (20.5, -2, "LAN", 2)])
        self.assertTrue(ink(s))
        self.assertFalse(ink(s, 0))

    def test_outside_reading_order_and_grid_bounds(self):
        s = panel(labelGroups=[], portLabels=[])
        front, back = ink(s), ink(dict(s, rear=True))
        self.assertEqual(len(front), len(back))
        self.assertTrue(
            all(
                abs(x + u + 54) < 1e-8 and y == -v and y < -1 and z == w
                for (x, y, z), (u, v, w) in zip(front, back)
            )
        )
        for pts in (front, back):
            xs, _, zs = zip(*pts)
            for actual, want in zip(
                (min(xs), max(xs), min(zs), max(zs)), (-41.07, -12.93, -12.67, -5.33)
            ):
                self.assertAlmostEqual(actual, want)

    def test_rear_group_ends_and_signs(self):
        s = panel(
            portLabels=[
                dict(at=[-26, -2], text="DC_IN", height=2),
                dict(at=[-39, -2], text="+", height=2),
                dict(at=[-14, -2], text="-", height=2),
            ]
        )
        for rear in (True, False):
            pts = [(x, z) for x, _, z in ink(dict(s, rear=rear), 1) if x > 0]
            self.assertAlmostEqual(min(x for x, z in pts), 8.86)
            self.assertAlmostEqual(max(x for x, z in pts), 30.14)
            self.assertTrue(any(z > -1 and abs(x - 9) < 0.1 for x, z in pts))
            self.assertTrue(any(z > -1 and abs(x - 30) < 0.1 for x, z in pts))

    def test_all_lods_reject_collisions_and_bad_fields(self):
        table = panel()["pinTables"][0]
        group = panel()["labelGroups"][0]
        cases = [
            panel(pinTables=[dict(table, **change)])
            for change in (
                dict(rows=[["1"], []]),
                dict(cell=[3, 3]),
                dict(rows=[["?"]]),
                dict(rows=[]),
                dict(height=True),
                dict(stroke=0.9),
                dict(offset=[0, -2]),
                dict(offset=[0, -10]),
                dict(offset=[0, -35]),
                dict(at=[0, 0]),
                dict(mate="missing"),
            )
        ]
        cases.extend(
            panel(labelGroups=[dict(group, **change)])
            for change in (
                dict(mates=["lan2", "lan2"]),
                dict(mates=["lan1", []]),
                dict(text="NETWORK STATUS"),
                dict(extra=True),
                dict(offset=[0, -7.9]),
                dict(offset=[-12, -10]),
            )
        )
        cases.extend(
            [
                panel(portLabels={}),
                panel(legends=[[-27, -2, "A", 1]]),
                panel(portLabels=[dict(at=[59, 0], text="LAN", height=2)]),
                panel(pinTables=[table, table]),
                panel(
                    portLabels=[dict(at=[0, -21], text="A", height=2)],
                    split=dict(levels=[[-60, -21]], gap=0.4),
                ),
            ]
        )
        for lod in range(3):
            for i, s in enumerate(cases):
                with self.subTest(lod=lod, case=i), self.assertRaises(ValueError):
                    kit.component(s, lod)

    @unittest.skipUnless(find_spec("cadquery"), "Requires CadQuery")
    def test_no_ink_in_step(self):
        plain = kit.component(panel(pinTables=[], portLabels=[], labelGroups=[]), 2)
        painted = kit.component(panel(), 2)
        self.assertEqual(list(painted.meshes(False)), list(plain.meshes()))
        self.assertEqual(len(painted.cad().Solids()), 1)
        self.assertAlmostEqual(painted.cad().Volume(), plain.cad().Volume())

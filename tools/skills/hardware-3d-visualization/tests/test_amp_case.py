"""Mechanical checks for the finned amplifier proxy without its separate interface row."""

from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import amp_case  # noqa: E402
import geometry  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
import project  # noqa: E402
import travel  # noqa: E402


def assembly(lod):
    a = dict(
        unit="mm",
        palette="industrial",
        defaults=dict(source="proxy", revision="A"),
        materials=amp_case.materials(),
        parts=amp_case.parts(),
        checks=amp_case.checks(),
    )
    groups = [
        dict(id=name, interval=[0, 1], offset=[0, 0, z])
        for name, z in (("base", 0), ("pcb", 42), ("lid", 88))
    ]
    project.expand(ROOT, a)
    parts = project.instances(a, {g["id"] for g in groups}, {"proxy": {}}, ROOT)
    return a, groups, [dict(p, lod=lod) for p in parts]


class AmplifierCaseTests(unittest.TestCase):
    def test_stack_and_port_clearance(self):
        with TemporaryDirectory() as temp:
            for lod in (0, 1, 2):
                a, groups, parts = assembly(lod)
                boxes = geometry.glb(parts, a["materials"], groups, ROOT, Path(temp) / "amp.glb")
                self.assertEqual(boxes["ampLid"], [[-126, 0, 34], [126, 184, 58]])
                self.assertEqual(boxes["ampBoard"], [[-119, 19, 8], [119, 177, 10]])
                for name, (lo, hi) in boxes.items():
                    self.assertTrue(lo[1] >= 3 or lo[2] >= 34, name)
                    self.assertTrue(
                        lo[1] >= 18 or lo[2] >= 30 or hi[2] <= 5 or lo[0] >= 120 or hi[0] <= -120, name
                    )
                self.assertGreater(travel.vertical(groups, parts, boxes)["pairs"], 0)
                rows = project.checks(a, parts, boxes)
                self.assertEqual(
                    [r["planesMM"] for r in rows if r["type"] == "thermalStack"], [[14, 15.5]] * 6
                )

    def test_fin_ramp_and_validation(self):
        spec = dict(type="component", kind="ampCover", count=16, rise=14, setback=22)
        for lod in (0, 1, 2):
            shape = kit.component(spec, lod)
            vertices = [v for _, pts, _ in shape.meshes() for v in pts]
            self.assertEqual(min(y for x, y, z in vertices if z == 19), 45)
            roots = {c[0] for _, c, kind, *_ in shape.ops if kind == "rim"}
            self.assertEqual(len(roots), 16)
        for override in [
            dict(count=True),
            dict(count=30),
            dict(count=17.5),
            dict(setback=0),
            dict(rise=25),
            dict(logo="x"),
        ]:
            with self.assertRaises(ValueError):
                kit.component(dict(spec, **override), 2)

    @unittest.skipUnless(find_spec("cadquery"), "CadQuery unavailable")
    def test_casting_and_board_solids(self):
        _, _, parts = assembly(2)
        lid = next(p["shape"] for p in parts if p["id"] == "ampLid")
        report = interference.inspect_component(kit.component(lid, 2))
        self.assertTrue(report["ok"], report)
        report = interference.inspect_fit(parts, ROOT)
        self.assertTrue(report["ok"], report)

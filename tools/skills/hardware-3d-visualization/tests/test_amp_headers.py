"""Mechanical datums shared by amplifier socket blades, plug and test leads."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402
import interference  # noqa: E402
import kit  # noqa: E402
from components import amp_headers as heads  # noqa: E402


COUNTS = {"amp_left": 8, "amp_split": 28, "amp_bank": 16, "amp_small": 8}


def shape(key, kind="catalog", **pose):
    return dict(type="component", kind=kind, spec=key, **pose)


class AmplifierHeaders(unittest.TestCase):
    def test_apertures_and_contact_datums(self):
        for key, count in COUNTS.items():
            spec = catalog.describe(shape(key))
            self.assertEqual(spec["ports"], [[0, 0]])
            self.assertEqual(spec["family"], "amp_headers")
            for lod in range(3):
                with self.subTest(key=key, lod=lod):
                    result = catalog.measure(shape(key), 3, lod)
                    self.assertEqual(result, dict(minEdge=0.3, actualDepth=[10, 9]))
                    model = kit.component(shape(key), lod)
                    tips = [
                        (x, min(y for _, y in params[0][0]), z)
                        for mat, (x, _, z), _, params, *_ in model.ops
                        if mat == "silver"
                    ]
                    self.assertEqual(len(set(tips)), count)
                    self.assertEqual(tips, heads.pins(key))
                    plug = kit.component(shape(key, "ampPlug"), lod)
                    exits = [(x, -23, z) for x, _, z in tips]
                    self.assertEqual(heads.exits(key), exits)
                    ends = [(x, z) for mat, (x, _, z), *_ in plug.ops if mat == "resin"]
                    self.assertEqual(ends, [(x, z) for x, _, z in exits])
                    start = min(y for _, pts, _ in plug.meshes(False) for _, y, _ in pts)
                    self.assertAlmostEqual(start, -23)

    def test_mixed_terminals_and_two_distinct_cavities(self):
        pins = heads.pins("amp_split")
        self.assertEqual(
            [pins[i] for i in (1, 15, 3, 17)],
            [(-20, -6.5, 2.2), (-20, -6.5, -3.8), (-12, -6.5, 2.2), (-12, -6.5, -3.8)],
        )
        model = kit.component(shape("amp_split"), 2)
        left, right, *windows = model.ops[1][3][0][1:]
        self.assertLess(max(x for x, _ in left), min(x for x, _ in right))
        self.assertEqual(len(windows), 2)
        self.assertLess(
            max(x for x, _ in left) - min(x for x, _ in left),
            max(x for x, _ in right) - min(x for x, _ in right),
        )
        thickness = [op[3][1] for op in model.ops if op[0] == "silver"]
        self.assertEqual((thickness.count(0.60), thickness.count(0.44)), (8, 20))

    def test_rear_clocking_keeps_exits_on_the_correct_face(self):
        for key in COUNTS:
            rear = kit.component(shape(key, "ampPlug", roll=90, rear=True), 2)
            surface = [
                (x, z)
                for m, pts, _ in rear.meshes(False)
                if m == "resin"
                for x, y, z in pts
                if abs(y - 23) < 1e-5
            ]
            self.assertTrue(surface)
            for x, _, z in heads.exits(key):
                self.assertTrue(any(abs(a + z) < 1e-5 and abs(b + x) < 2 for a, b in surface))

    def test_reject_unknown_specs_and_invalid_orientations(self):
        for extra in ({"rear": 1}, {"roll": 180.0}, {"roll": 45}, {"pinout": 1}):
            with self.assertRaisesRegex(ValueError, "amplifier plug"):
                kit.component(shape("amp_left", "ampPlug", **extra), 2)
        for bad in (None, [], "usb_c_24"):
            with self.assertRaisesRegex(ValueError, "amplifier header"):
                heads.pins(bad)
        _, record = catalog.lookup("amp_small")
        for edits in ({"ports": [[1, 2]]}, {"cutout": [26, 15]}, {"depth": [11, 10]}):
            with self.assertRaisesRegex(ValueError, "amplifier header"):
                heads.build(kit.Builder(), {**record, **edits}, 2)

    @unittest.skipUnless(find_spec("cadquery"), "Requires CadQuery")
    def test_receptacle_and_plug_seat_without_penetration(self):
        for key in COUNTS:
            with self.subTest(key=key):
                plug = kit.component(shape(key, "ampPlug"), 2)
                self.assertTrue(interference.inspect_component(plug)["ok"])
                parts = [
                    dict(id=kind, at=(0, 0, 0), lod=2, shape=shape(key, kind))
                    for kind in ("ampPlug", "catalog")
                ]
                result = interference.inspect_fit(parts, ROOT)
                self.assertTrue(result["ok"])
                self.assertTrue(result["instancePairs"])

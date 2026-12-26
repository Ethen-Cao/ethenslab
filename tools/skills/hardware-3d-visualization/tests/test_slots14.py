"""Check socket profiles from their shared CAD/mesh recipes in the catalog."""

from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import kit  # noqa: E402
import geometry  # noqa: E402
import interference  # noqa: E402
from components import cage_storage, shielded_io  # noqa: E402

LIBRARY = {}
for module in (shielded_io, cage_storage):
    records = json.loads(
        (ROOT / "assets/catalog" / (module.__name__.split(".")[-1] + ".json")).read_text()
    )
    for name, spec in records.items():
        LIBRARY[name] = (module, spec)


def build(key, lod=2):
    module, spec = LIBRARY[key]
    b = kit.Builder()
    module.build(b, spec, lod)
    return b


class SlotTests(unittest.TestCase):
    def test_three_envelopes(self):
        for key, (_, spec) in LIBRARY.items():
            for lod in range(3):
                with self.subTest(key=key, lod=lod):
                    b = build(key, lod)
                    low, high = geometry.extents(v for _, pts, _ in b.meshes() for v in pts)
                    out, inside = spec["depth"]
                    self.assertAlmostEqual(-low[1], out)
                    self.assertAlmostEqual(high[1], inside)
                    for index, opening in zip((0, 2), spec["cutout"]):
                        self.assertLess(max(abs(low[index]), abs(high[index])), opening / 2)

    def test_contact_count(self):
        counts = {
            "usb_c_24": 24,
            "usb_c_16": 16,
            "usb_a_4": 4,
            "usb_a_9": 9,
            "usb_a_stack": 18,
            "hdmi_a": 19,
            "dp": 20,
            "rj45": 8,
            "rj45_dual": 16,
            "rj45_down": 8,
            "rj45_quad": 32,
            "micro_sd": 8,
        }
        for uid, n in counts.items():
            with self.subTest(uid=uid):
                self.assertEqual(sum(op[0] == "gold" for op in build(uid).ops), n)

    def test_type_c_mouth_and_two_flush_rows(self):
        for key in ("usb_c_16", "usb_c_24"):
            model = build(key)
            opening = model.ops[0][3][0][1]
            for values, expected in zip(zip(*opening), (8.34, 2.56)):
                self.assertAlmostEqual(max(values) - min(values), expected)
            contacts = [op for op in model.ops if op[0] == "gold"]
            for sign in (-1, 1):
                row = [op for op in contacts if op[1][2] * sign > 0]
                self.assertEqual(len(row), len(contacts) // 2)
                for _, at, _, (_, thickness), *rest in row:
                    self.assertAlmostEqual(at[2] * sign + thickness / 2, 0.35)

    def test_multiplexed_housings(self):
        for name in ("usb_a_stack", "rj45_dual", "rj45_quad"):
            centers = LIBRARY[name][1]["ports"]
            for lod in range(3):
                b = build(name, lod)
                self.assertEqual(set(b.port_ids), {None, *range(1, len(centers) + 1)})
                for index, center in enumerate(centers, 1):
                    shell = kit.Builder()
                    shell.ops = [op for op, part in zip(b.ops, b.port_ids) if part == index]
                    lo, hi = geometry.extents(p for _, pts, _ in shell.meshes() for p in pts)
                    for axis, target in zip((0, 2), center):
                        self.assertAlmostEqual((lo[axis] + hi[axis]) / 2, target)

    def test_sfp_insertion(self):
        states = {key: build("sfp_" + key) for key in ("empty", "cap", "lc")}
        cage = states["empty"].ops
        for name in ("cap", "lc"):
            self.assertEqual(states[name].ops[: len(cage)], cage)
        self.assertEqual(sum(op[0] == "glass" for op in states["lc"].ops), 2)

    def test_invalid_options(self):
        for key, edits in [
            ("usb_c_24", {"pins": 12}),
            ("hdmi_a", {"pins": 20}),
            ("usb_a_9", {"pins": 9.0}),
            ("rj45", {"leds": 1}),
            ("rj45", {"latch": "left"}),
            ("sfp_empty", {"state": "unknown"}),
            ("micro_sd", {"state": "lc"}),
        ]:
            module, spec = LIBRARY[key]
            item = deepcopy(spec)
            item["parameters"].update(edits)
            with self.subTest(key=key, edits=edits), self.assertRaises(ValueError):
                module.build(kit.Builder(), item, 0)

    @unittest.skipUnless(find_spec("cadquery"), "needs CadQuery")
    def test_nonoverlapping_volume(self):
        for key in LIBRARY:
            with self.subTest(key=key):
                b = build(key)
                result = interference.inspect_component(b)
                self.assertTrue(result["ok"], result["overlaps"][:3])

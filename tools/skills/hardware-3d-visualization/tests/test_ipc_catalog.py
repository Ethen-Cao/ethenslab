"""Recessed terminal banks, SIM opening and removable RF hole blank."""

from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import catalog  # noqa: E402
import kit  # noqa: E402

CASES = {
    "terminal_2x5": [28, 14.8],
    "terminal_2_lock": [18, 7.4],
    "sim_slot": [19, 5.5],
    "antenna_cap": [6.5],
}


def shape(spec):
    return dict(type="component", kind="catalog", spec=spec)


class IndustrialPorts(unittest.TestCase):
    def test_panel_datums_and_clearances(self):
        for key, opening in CASES.items():
            with self.subTest(key=key):
                report = catalog.check_one(key)
                info = catalog.describe(shape(key))
                self.assertEqual(report["checkedPoses"], 24)
                self.assertGreater(report["minEdge"], 0)
                self.assertEqual(report["actualDepth"], info["depth"])
                self.assertEqual(info["cutout"], opening)
                self.assertEqual(info["holes"], [])
                self.assertEqual(info["ports"], [[0, 0]])
        cap = catalog.describe(shape("antenna_cap"))
        self.assertEqual(cap["cutout"], catalog.describe(shape("sma_jack"))["cutout"])
        self.assertEqual(cap["termination"], "mechanical")

    def test_locks_are_not_contact_positions(self):
        for key, rows, cols in (("terminal_2x5", 2, 5), ("terminal_2_lock", 1, 2)):
            for lod in range(3):
                with self.subTest(key=key, lod=lod):
                    ops = kit.component(shape(key), lod).ops
                    pins = [op[1] for op in ops if op[0] == "nickel"]
                    locks = [op[1] for op in ops if op[0] == "gold"]
                    self.assertEqual(len(pins), rows * cols)
                    self.assertEqual(len({p[0] for p in pins}), cols)
                    self.assertEqual(len({p[2] for p in pins}), rows)
                    self.assertEqual(len(locks), rows * 2)
                    self.assertGreater(min(abs(p[0]) for p in locks), max(abs(p[0]) for p in pins))

    def test_reject_unmodelled_mounts(self):
        for key, change in (
            ("terminal_2x5", dict(columns=6)),
            ("terminal_2_lock", dict(rows=True)),
            ("sim_slot", dict(state="card")),
            ("antenna_cap", dict(diameter=8)),
        ):
            family, spec = catalog.lookup(key)
            spec["parameters"].update(change)
            with self.subTest(key=key), self.assertRaises(ValueError):
                import_module("components." + family).build(kit.Builder(), spec, 2)

    @unittest.skipUnless(find_spec("cadquery"), "Requires CadQuery")
    def test_cutouts_and_blind_bores(self):
        import interference

        for key in CASES:
            builder = kit.component(shape(key), 2)
            with self.subTest(key=key):
                self.assertTrue(interference.inspect_component(builder)["ok"])
                solids = builder.cad().Solids()

                def filled(x, y, z):
                    return any(s.isInside((x, y, z)) for s in solids)

                if key.startswith("terminal_"):
                    for finish, (x, _, z), *_ in builder.ops:
                        if finish == "gold":
                            self.assertFalse(filled(x, 3, z))
                            self.assertTrue(filled(x + 1.22, 3, z))
                            self.assertTrue(filled(x, 8, z))
                        elif finish == "nickel":
                            self.assertFalse(filled(x, 0.4, z))
                            self.assertTrue(filled(x, 4, z))
                elif key == "sim_slot":
                    self.assertFalse(filled(0, 0, 1.9))
                    self.assertTrue(filled(7, 0, 1.9))
                    self.assertFalse(filled(0, 8, 0))
                    self.assertTrue(filled(0, 15, 0))
                else:
                    self.assertTrue(filled(0, 3, 0))
                    self.assertTrue(filled(3.8, -0.4, 0))
                    self.assertFalse(filled(3.8, 0.4, 0))

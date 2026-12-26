"""Isolated mechanical checks for the opt-in panel library."""

from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402
import geometry  # noqa: E402
import kit  # noqa: E402
import mounting  # noqa: E402


def shape(key, **options):
    return dict(type="component", kind="catalog", spec=key, **options)


def ops(key, lod=2):
    return kit.component(shape(key), lod).ops


class PanelParts(unittest.TestCase):
    def test_dsub_pin_count_and_mounting_drills(self):
        for key, pins in (("de9_male", 9), ("de9_female", 9), ("hd15_female", 15), ("db25_male", 25)):
            with self.subTest(key=key):
                _, item = catalog.lookup(key)
                contacts = [entry for entry in ops(key) if entry[0] == "gold"]
                self.assertEqual(len(contacts), pins)
                self.assertEqual(len({entry[1] for entry in contacts}), pins)
                for terminal in contacts:
                    profile, _ = terminal[3]
                    self.assertEqual(any(d == 0 for d, _ in profile), key.endswith("_male"))
                self.assertEqual(len(item["holes"]), 2)
                for x, z, d in item["holes"]:
                    self.assertGreater(abs(x) - d / 2, item["cutout"][0] / 2)
                    self.assertEqual(z, 0)

    def test_one_source_of_truth_for_rear_mount_and_holes(self):
        panel = dict(
            id="panel",
            at=[9, 0, 0],
            shape=dict(type="component", kind="panel", rear=True, openings=[dict(mate="p")]),
        )
        item = dict(id="p", at=[12, 1.5, -1], shape=shape("de9_male", roll=90, rear=True))
        mounting.prepare(dict(palette="industrial", materials={}, parts=[panel, item]))
        hole, top, bottom = panel["shape"]["openings"]
        self.assertEqual(hole["cut"], [3, -1, 10.2, 18.6])
        self.assertEqual(top["cut"], [3, 11.5, 3.1])
        self.assertEqual(bottom["cut"], [3, -13.5, 3.1])
        self.assertAlmostEqual(catalog.measure(item["shape"], 3, 2)["minEdge"], 0.2)

    def test_mixed_blades_are_not_signal_pins(self):
        for key, signal, power in (("ecu_32", 30, 2), ("ecu_64", 60, 4)):
            parts = ops(key)
            self.assertEqual(sum(t[0] == "gold" for t in parts), signal)
            blades = [t for t in parts if t[0] == "satin"]
            self.assertEqual(len(blades), power)
            self.assertTrue(all(t[3][0][0] > 0.56 for t in blades))

    def test_diagnostic_socket_is_one_mating_face_with_two_rows(self):
        key = "obd16_socket"
        self.assertEqual(catalog.describe(shape(key))["ports"], [[0, 0]])
        self.assertEqual(catalog.describe(shape(key, rear=True, roll=90))["cutout"], [18.4, 40.4])
        for lod in (0, 1, 2):
            entries = ops(key, lod)
            insert = next(op for op in entries if op[0] == "resin" and op[1][1] < 0)
            outline, guide, *cavities = insert[3][0]
            self.assertGreater(max(x for x, z in outline if z > 0), max(x for x, z in outline if z < 0))
            self.assertGreater(max(x for x, _ in guide), 14)
            self.assertEqual(len(cavities), 16)
            sleeves = [op for op in entries if op[0] == "nickel"]
            self.assertEqual(len(sleeves), 16 if lod else 0)
            if lod:
                sites = {(x, z) for _, (x, _, z), *_ in sleeves}
                self.assertEqual(sites, {(4 * i - 14, z) for z in (-4.3, 4.3) for i in range(8)})
                self.assertTrue(all(len(op[3][0]) == 2 for op in sleeves))

    def test_terminal_spacing_and_locks(self):
        for n in (2, 4, 6, 8):
            key = f"terminal_{n}"
            _, spec = catalog.lookup(key)
            parts = ops(key)
            pins = sorted(t[1][0] for t in parts if t[0] == "nickel")
            self.assertEqual(len(pins), n)
            self.assertAlmostEqual(pins[-1] - pins[0], (n - 1) * spec["parameters"]["pitch"])
            self.assertEqual(
                sum(t[0] == "gold" for t in parts), 2 if spec["parameters"]["flange"] else 0
            )
        for name in ("xt30", "xt60"):
            self.assertEqual(sum(t[0] == "gold" for t in ops(name)), 2)
        self.assertEqual(sum(t[0] == "nickel" for t in ops("iec_c14")), 3)

    def test_recessed_switches_and_inserts(self):
        entries = ops("reset")
        self.assertTrue(all(o[1][1] > 0 for o in entries if o[0] == "orange"))
        self.assertTrue(any(t[0] == "optic" for t in ops("power_button_16")))
        for key, count in (("dip4", 4), ("dip8", 8)):
            self.assertEqual(sum(t[0] == "dielectric" for t in ops(key)), count)
            self.assertEqual(sum(t[-1] for t in ops(key)), count)

    def test_guard_has_real_openings(self):
        frame = next(t for t in ops("fan_guard_40") if t[0] == "blackSteel")
        self.assertEqual(frame[2], "prism")
        self.assertEqual(len(frame[3][0]), 1 + 6 * 3)
        for key in ("fan_guard_40", "breather", "ground_m4", "ground_m5", "audio_35"):
            for lod in (0, 1, 2):
                b = kit.component(shape(key), lod)
                a, z = geometry.extents(v for _, pts, _ in b.meshes(False) for v in pts)
                for size, val in zip((-a[1], z[1]), catalog.lookup(key)[1]["depth"]):
                    self.assertAlmostEqual(size, val)

    def test_parameters_rejected_at_all_detail_levels(self):
        for key, wrong in (
            ("de9_male", {"gender": "unknown"}),
            ("obd16_socket", {"gender": "male"}),
            ("ecu_32", {"powerBlades": True}),
            ("ecu_64", {"signalPins": 61}),
            ("terminal_4", {"pins": 0}),
            ("terminal_6", {"pitch": 3.5e12}),
            ("terminal_8", {"flange": 1}),
            ("xt60", {"pitch": False}),
            ("dip4", {"positions": [1, 0, True, 0]}),
            ("breather", {"slots": 0}),
            ("ground_m4", {"diameter": 4.1}),
            ("fan_guard_40", {"spokes": None}),
        ):
            family, item = catalog.lookup(key)
            item["parameters"].update(wrong)
            for lod in (0, 1, 2):
                with self.subTest(key=key, lod=lod), self.assertRaises(ValueError):
                    import_module("components." + family).build(kit.Builder(), item, lod)

    @unittest.skipUnless(find_spec("cadquery"), "needs CadQuery")
    def test_vent_and_mixed_bank_are_clear_of_internal_overlap(self):
        from interference import inspect_component

        for key in (
            "breather",
            "ecu_32",
            "de9_female",
            "obd16_socket",
            "terminal_4",
            "power_button_16",
            "ground_m4",
        ):
            with self.subTest(key=key):
                result = inspect_component(kit.component(shape(key), 2))
                self.assertEqual(result["overlaps"], [])

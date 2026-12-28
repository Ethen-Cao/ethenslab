"""Validate the complete amplifier study from face positions to routed leads."""

from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import amp_demo  # noqa: E402
from components import amp_headers  # noqa: E402
import hardware  # noqa: E402
import interference  # noqa: E402
import mechanical_demo  # noqa: E402
import project  # noqa: E402
import wire_clearance  # noqa: E402


class AmplifierTests(unittest.TestCase):
    def test_states_keep_panel_and_evidence(self):
        master = amp_demo.documents("bare")
        self.assertFalse(master["mapping"]["channels"])
        self.assertEqual([e["ref"] for e in master["mapping"]["interfaces"]], ["A1", "A2", "A3", "A4"])
        for mode, wires, plugs, clips in [
            ("bare", 0, 0, 0),
            ("probes", 4, 0, 4),
            ("bench", 36, 3, 4),
            ("full", 60, 4, 0),
        ]:
            with self.subTest(mode=mode):
                docs = amp_demo.documents(mode)
                self.assertEqual(docs["mapping"], master["mapping"])
                parts = docs["assembly"]["parts"]
                self.assertEqual(
                    [p for p in parts if p["group"] != "harness"], master["assembly"]["parts"]
                )
                kinds = [p["shape"].get("kind") for p in parts]
                self.assertEqual(kinds.count("ampPlug"), plugs)
                self.assertEqual(kinds.count("ampClip"), clips)
                report = wire_clearance.check(parts)
                self.assertEqual(report["wires"], wires)
                self.assertFalse(report["overlaps"])
                if wires:
                    self.assertGreater(report["minGapMM"], 0)
                    self.assertGreater(report["minRadiusMM"], 8)
                for p in parts:
                    s = p["shape"]
                    if s.get("kind") == "wireRun":
                        self.assertEqual(s["points"][0], [0, 0, 0])
                        self.assertGreater(
                            p["at"][2] + min(pt[2] for pt in s["points"]), s["diameter"] / 2
                        )

    def test_clip_placement_and_stripe(self):
        docs = amp_demo.documents("bench")
        by_id = {p["id"]: p for p in docs["assembly"]["parts"]}
        for n, stripe in [(2, "jacketGold"), (16, "jacketIvory"), (4, None), (18, None)]:
            clip, lead = (by_id[f"{tag}_A2_{n:02}"] for tag in ("clip", "lead"))
            tip = [x + y for x, y in zip(by_id["A2"]["at"], amp_headers.pins("amp_split")[n - 1])]
            self.assertEqual(clip["at"], tip)
            self.assertEqual(lead["at"], [tip[0], tip[1] - 4.9, tip[2]])
            self.assertEqual(lead["shape"]["stripe"], stripe)
            self.assertEqual(clip["shape"]["diameter"], lead["shape"]["diameter"])
        for p in by_id.values():
            if not p["id"].startswith(("lead_A1_", "lead_A3_", "lead_A4_")):
                continue
            _, key, pos = p["id"].split("_")
            header = by_id[key]
            anchor = amp_headers.exits(header["shape"]["spec"])[int(pos) - 1]
            self.assertEqual(p["at"], [a + b for a, b in zip(header["at"], anchor)])

    def test_selective_leads(self):
        for pins in ([16], [2, 4], [14, 15, 28], list(range(1, 29))):
            parts = amp_demo.documents("probes", pins)["assembly"]["parts"]
            self.assertEqual(
                {p["id"] for p in parts if p["id"].startswith("clip_")},
                {f"clip_A2_{n:02}" for n in pins},
            )
            self.assertFalse(wire_clearance.check(parts)["overlaps"])
        for mode, pins in [
            ("full", [1]),
            ("bare", [2]),
            ("bench", []),
            ("probes", [1, 1]),
            ("probes", [0]),
            ("bench", [29]),
            ("bench", [True]),
            ("unlisted", None),
        ]:
            with self.assertRaises(ValueError):
                amp_demo.documents(mode, pins)

    def test_overlapping_leads_stop_export(self):
        docs = amp_demo.documents("probes", [2, 16])
        with TemporaryDirectory() as folder:
            src = Path(folder) / "study"
            mechanical_demo.write(src, docs)
            files, parts, warnings = project.load(src, strict=True)
            a, b = [p for p in parts if p["shape"].get("kind") == "wireRun"]
            b["at"] = a["at"]
            with self.assertRaisesRegex(ValueError, "wire clearance conflict"):
                hardware.generate(src, files, parts, warnings, Path(folder), {})
            self.assertFalse((Path(folder) / "product.glb").exists())

    @unittest.skipUnless(find_spec("cadquery"), "CadQuery unavailable")
    def test_only_separated_runs_skip_boolean(self):
        shape = dict(
            type="component",
            kind="wireRun",
            diameter=1.4,
            jacket="jacketGreen",
            points=[[0, 0, 0], [10, -10, 0]],
            stripe=None,
        )
        a, b = [
            dict(id=name, at=[x, 0, 0], shape=shape, lod=0) for name, x in [("wireA", 0), ("wireB", 3)]
        ]
        result = interference.inspect_fit([a, b], ROOT)
        self.assertTrue(result["ok"])
        self.assertEqual(result["separatedWirePairs"], 1)
        b["at"] = [0.5, 0, 0]
        result = interference.inspect_fit([a, b], ROOT)
        self.assertFalse(result["ok"])
        self.assertNotIn("separatedWirePairs", result)


if __name__ == "__main__":
    unittest.main()

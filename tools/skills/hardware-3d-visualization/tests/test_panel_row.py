"""Front panel X packing uses both the actual part and its openings."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402
import kit  # noqa: E402
import mounting  # noqa: E402
from panel_row import layout  # noqa: E402


class PanelRow(unittest.TestCase):
    def test_empty_invalid_unknown(self):
        for specs in ([], ["absent"], [1], None, "fakra_c"):
            with self.subTest(specs=specs), self.assertRaises(ValueError):
                layout(specs)
        for gap in (0, -1, None, True, float("nan"), float("inf")):
            with self.subTest(gap=gap), self.assertRaises(ValueError):
                layout(["fakra_c"], gap)

    def test_single_and_repeated_housings(self):
        self.assertEqual(layout(["fakra_c"]), ([0], 14))
        self.assertEqual(layout(("fakra_c",) * 3, gap=1.5), ([-15.5, 0, 15.5], 45))
        # DE-9 flange spans 31 mm, much wider than its 18.6 mm aperture.
        self.assertEqual(layout(["de9_male", "fakra_c"]), ([-8, 16.5], 47))

    def test_asymmetric_mounting_hole_shifts_the_datums(self):
        with patch.object(catalog, "describe", return_value={"cutout": [14], "holes": [[-11, 0, 2]]}):
            self.assertEqual(layout(["fakra_c", "fakra_c"]), ([-8, 13], 40))

    def test_mixed_row_fits_a_split_panel(self):
        specs = ["vehicle_quad_blue", "usb_c_24", "fakra_c"]
        centers, width = layout(specs)
        self.assertAlmostEqual(width, 41.8)
        units = [
            dict(
                id=f"J{i}",
                group="base",
                at=[x, 0, 0],
                shape=dict(type="component", kind="catalog", spec=spec),
            )
            for i, (x, spec) in enumerate(zip(centers, specs))
        ]
        w = width + 8
        panel = dict(
            id="front",
            group="base",
            at=[0, 1.5, 0],
            shape=dict(
                type="component",
                kind="panel",
                size=[w, 3, 30],
                finish="alloy",
                openings=[dict(mate=u["id"]) for u in units],
                split=dict(levels=[[-w / 2, 0]], gap=0.3),
            ),
        )
        mounting.prepare(dict(parts=[panel, *units], materials={}, palette="industrial"))
        self.assertEqual(len(kit.component(panel["shape"], 2).ops), 2)
        openings = panel["shape"]["openings"]
        for unit, opening in zip(units, openings, strict=True):
            self.assertEqual(mounting.aperture(panel, unit, opening)["part"], unit["id"])
        for left, right in zip(openings, openings[1:]):
            x1, _, w1, _ = left["cut"]
            x2, _, w2, _ = right["cut"]
            self.assertAlmostEqual(x2 - x1 - (w1 + w2) / 2, 2)


if __name__ == "__main__":
    unittest.main()

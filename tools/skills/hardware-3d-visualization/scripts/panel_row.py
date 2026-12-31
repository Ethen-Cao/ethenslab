"""Compact X layouts of upright front-panel catalog parts, in millimetres."""

import catalog
from contracts import number
import kit


def _span(spec):
    """Union the assembled housing, aperture and mounting drills in datum coordinates."""
    shape = dict(type="component", kind="catalog", spec=spec)
    info = catalog.describe(shape)
    half = info["cutout"][0] / 2
    left, right = -half, half
    for x, _, diameter in info["holes"]:
        left, right = min(left, x - diameter / 2), max(right, x + diameter / 2)
    for lod in range(3):
        for _, points, _ in kit.component(shape, lod).meshes(include_ink=False):
            left = min(left, min(p[0] for p in points))
            right = max(right, max(p[0] for p in points))
    return left, right


def layout(specs, gap=2):
    """Return X mounting datums and occupied width, centred on the row's outer edges."""
    kit.need(number(gap) and gap > 0, "row gap must be positive")
    kit.need(
        isinstance(specs, (list, tuple)) and specs and all(isinstance(s, str) for s in specs),
        "expected a nonempty row of catalog IDs",
    )
    spans = {spec: _span(spec) for spec in dict.fromkeys(specs)}
    centers, width = [], 0
    for spec in specs:
        left, right = spans[spec]
        x = width - left + (gap if centers else 0)
        centers.append(x)
        width = x + right
    return [x - width / 2 for x in centers], width

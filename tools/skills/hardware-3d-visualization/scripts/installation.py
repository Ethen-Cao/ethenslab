"""Mounting checks for milled case extensions, covers and board connectors (mm)."""

from contracts import number, vec
from kit import need
from markings import outline
import catalog
import mounting

EPS = 1e-5


def badge(b, s, lod):
    """Metal edge, dark insert and a single planar print along the long axis."""
    need(
        set(s) == {"type", "kind", "size", "text", "height", "finish"} and vec(s["size"]),
        "invalid identity plate",
    )
    w, d, h = s["size"]
    size = s["height"]
    need(
        number(size)
        and 1 <= size <= w * 0.58
        and min(w, d) >= 9
        and d > 2 * w
        and 1 <= h <= 6
        and isinstance(s["finish"], str)
        and s["finish"],
        "invalid nameplate dimensions",
    )
    glyphs = outline(s["text"], size)
    need(glyphs and all(abs(x) <= d / 2 - 3 for poly in glyphs for x, y in poly), "legend exceeds plate")
    need(
        all(0.07 * size - y <= w * 0.315 - 0.05 for poly in glyphs for x, y in poly),
        "legend overlaps nameplate stripe",
    )
    b.box("satin", (0, 0, 0.16), (w, d, 0.32), 1.75, 0.11)
    b.box(s["finish"], (0, 0, (h + 0.32) / 2), (w - 0.68, d - 0.68, h - 0.32), 1.46, 0.18)
    if lod:
        b.ink = True
        b.add("ink", (0.07 * size, 0, h + 0.01), "decal90", glyphs)
        b.add(
            "aqua",
            (0, 0, h + 0.01),
            "decal",
            (
                (
                    (w * 0.315, -d * 0.32),
                    (w * 0.345, -d * 0.32),
                    (w * 0.345, d * 0.32),
                    (w * 0.315, d * 0.32),
                ),
            ),
        )
        b.ink = False


def verify(assembly, parts, bounds):
    """Check true mounting planes, material land, neighbouring ribs and closed access."""
    setup = assembly["installation"]
    ids = {part["id"]: part for part in parts}
    rows = []
    for field, face in (("base", "bottom"), ("cover", "top")):
        key = setup[field]
        need(
            isinstance(key, str)
            and key in ids
            and ids[key]["shape"].get("kind") == "casePlate"
            and ids[key]["shape"].get("face") == face,
            f"installation.{field}: expected {face} case plate",
        )
    need(type(setup.get("boardLinks", False)) is bool, "boardLinks must be boolean")
    if setup.get("boardLinks"):
        required = {
            p["id"]
            for p in parts
            if mounting.is_catalog(p)
            and not p.get("mount")
            and catalog.describe(mounting.full_shape(p))["termination"] == "board"
        }
        present = {c["socket"] for c in assembly.get("checks", []) if c["type"] == "edgeLink"}
        need(required <= present, f"missing panel-to-board links: {sorted(required - present)}")
        rows.append(dict(type="boardCoverage", sockets=sorted(required)))
    for p in parts:
        s = p["shape"]
        kind = s.get("kind")
        if kind not in ("mountWing", "coolingRib", "identityPlate"):
            continue
        wing = kind == "mountWing"
        key = setup["base" if wing else "cover"]
        ref = ids[key]
        label = p["id"]
        need(p["group"] == ref["group"], f"{label}: mounting group mismatch")
        low, high = bounds[label]
        a, b = bounds[key]
        stock = ref["shape"]
        if wing:
            i = int(s["side"] > 0)
            need(
                abs(bounds[key][i][0] - bounds[label][1 - i][0]) < EPS
                and abs(low[2] - a[2]) < EPS
                and abs(high[2] - b[2]) < EPS
                and low[1] >= a[1] + stock["radius"]
                and high[1] <= b[1] - stock["radius"],
                f"{label}: unsupported mounting wing",
            )
        else:
            margin = max(stock.get("bevel", 0), stock["radius"])
            need(
                abs(low[2] - b[2]) < EPS
                and all(a[i] + margin <= low[i] < high[i] <= b[i] - margin for i in (0, 1)),
                f"{label}: unsupported lid feature",
            )
            for x, y, d in stock["through"]:
                dx, dy = [
                    max(low[i] - v, v - high[i], 0)
                    for i, v in enumerate((x + ref["at"][0], y + ref["at"][1]))
                ]
                need(dx * dx + dy * dy > (d / 2) ** 2, f"{label}: covered through hole")
        for other, (lo, hi) in bounds.items():
            if other in (label, key):
                continue
            need(
                any(min(high[i], hi[i]) - max(low[i], lo[i]) <= EPS for i in range(3)),
                f"{label}: obstruction by {other}",
            )
        rows.append(dict(type="installation", part=label, support=key, result="nominal mounting face"))
    return rows

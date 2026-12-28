"""Vehicle headers with a shared keyed cavity. Illustrative dimensions in mm."""

from kit import need, rect
from components.shrouded_io import _pins


def _mirror(right):
    """Bottom-to-top half of a profile, reflected about its vertical centre."""
    return right + [(-x, z) for x, z in reversed(right)]


def outline(style, margin=0):
    # The relief around the raised latch follows the same datum as the barrel.
    m = margin
    if style == "quad":
        return _mirror(
            [
                (6.1 + m, -8 - m),
                (6.65 + m, -7.78 - m),
                (7 + m, -7.2 - m),
                (7 + m, 4.2 + m),
                (6.84 + m, 5.04 + m),
                (6.46 + m, 5.68 + m),
                (4.65 + m, 7.55 + m),
                (4.02 + m, 7.90 + m),
                (3.31 + m, 8 + m),
            ]
        )
    need(style == "dual", "unknown automotive header style")
    return _mirror(
        [
            (10.7 + m, -7 - m),
            (11.5 + m, -6.2 - m),
            (11.5 + m, 3.25 + m),
            (10.7 + m, 4 + m),
            (4.6 + m, 4 + m),
            (3.9 + m, 6.1 + m),
            (3.0 + m, 7 + m),
        ]
    )


def _cavity(style):
    if style == "quad":
        return _mirror(
            [
                (5.38, -6.7),
                (6.02, -6.05),
                (6.02, 3.2),
                (5.67, 4.3),
                (4.75, 5.31),
                (3.42, 5.73),
                (2.52, 5.73),
                (2.52, 6.99),
            ]
        )
    return _mirror(
        [
            (9.6, -5.8),
            (10.35, -5.15),
            (10.35, 2.28),
            (9.8, 2.9),
            (2.62, 2.9),
            (2.62, 5.86),
        ]
    )


def _shroud(b, style, shell, front, back, lod):
    """Moulded body, rear termination and a real window through the top wall."""
    outer = outline(style)
    inner = _cavity(style)
    b.extrude("resin", (0, back / 2, 0), [outer], back)
    roof, ceiling = (8, 6.99) if style == "quad" else (7, 5.86)
    # The slot is open between two crossbars. A lip at the rear catches the latch.
    # Join the outer and inner half-profiles into a single open U.
    i, j = len(outer) // 2, len(inner) // 2
    u_section = [
        *outer[:i],
        (2, roof),
        (2, ceiling),
        *reversed(inner[:j]),
        *reversed(inner[j:]),
        (-2, ceiling),
        (-2, roof),
        *outer[i:],
    ]
    b.extrude(shell, (0, -front / 2, 0), [u_section], front)
    for y, span in ((-front + 0.65, 1.3), (-0.72, 1.44)):
        b.extrude(shell, (0, y, (roof + ceiling) / 2), [rect(4, roof - ceiling)], span)
    if lod:
        ramp = [(0, -front + 1.36), (0, -1.51), (-0.57, -1.51), (-0.57, -2.45)]
        b.extrude(shell, (0, 0, ceiling), [ramp], 2.8, "x")
        for side in (-1, 1):
            b.box(shell, (side * 2.94, -front / 2, roof + 0.14), (0.53, front - 0.75, 0.28), 0.08, 0.04)


def _coax(b, x, z, lod):
    # Polished lead-in, thin rolled rim, insulating collar, recessed pin.
    n = (24, 40, 64)[lod]
    b.turn(
        "contactSleeve",
        (x, 0, z),
        [
            (4.8, 0),
            (4.8, 5.49),
            (4.74, 5.57),
            (4.67, 5.6),
            (4.38, 5.6),
            (4.28, 5.50),
            (4.28, 0),
        ],
        sides=n,
    )
    b.turn("steel", (x, 0, z), [(4.28, 0), (4.28, 0.57), (3.8, 0.70), (2.42, 0.70), (2.42, 0)], sides=n)
    b.turn(
        "insulator", (x, 0, z), [(2.42, 0), (2.42, 0.72), (2.1, 0.96), (0.52, 0.96), (0.52, 0)], sides=n
    )
    _pins(b, (x, 0, z), [(0, 0)], 0.52, 4.98, lod)


def _pair(b, x, z, lod):
    b.extrude("silver", (x, -2.75, z), [rect(7.2, 4.7, r=0.94), rect(6.54, 4.04, r=0.61)], 5.5)
    b.extrude("black", (x, -0.66, z), [rect(6.54, 4.04, r=0.61)], 1.32)
    b.extrude("resin", (x, -1.6, z), [rect(4.76, 2.24, r=0.4)], 0.56)
    _pins(b, (x, -1.88, z), [(-1.2, 0), (1.2, 0)], 0.56, 3.05, lod)


def build(b, spec, lod):
    p = spec["parameters"]
    style = p.get("style")
    quad = style == "quad"
    positions = [[-2.8, 2.8], [2.8, 2.8], [-2.8, -2.8], [2.8, -2.8]] if quad else [[-5, -1], [5, -1]]
    need(style in ("quad", "dual") and spec["ports"] == positions, "vehicle header contact order")
    need(
        spec["depth"] == [7.5 if quad else 7, 9]
        and spec["cutout"] == ([14.6, 16.6] if quad else [23.6, 14.6]),
        "vehicle header envelope",
    )
    need(
        set(p) == ({"shell", "style", "rib"} if quad else {"shell", "style"}),
        "vehicle header parameters",
    )
    shell = p["shell"]
    _shroud(b, style, shell, *spec["depth"], lod)
    if quad:
        # Independent illustrative rib patterns, not manufacturer coding tables.
        rib = p["rib"]
        need(type(rib) is int and 0 <= rib < 6, "unknown guide pattern")
        for side, level in ((-1, (-3.2, 0, 2.2)[rib % 3]), (1, (-2.2, 1.9)[rib // 3])):
            b.box(shell, (side * 5.81, -3.6, level), (0.42, 7.2, 0.73), 0.08, 0.04)
    for index, (x, z) in enumerate(positions, 1):
        b.port = index
        (_coax if quad else _pair)(b, x, z, lod)
    b.port = None

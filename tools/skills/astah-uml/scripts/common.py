"""Static drawing primitives shared by component and sequence views."""

from html import escape
from unicodedata import east_asian_width

ORIGINS = {
    "原生": ("#D5F2DE", "#39805A"),
    "OEM": ("#CBE4FC", "#356FA8"),
    "芯片厂商": ("#FFF1B6", "#997416"),
    "硬件": ("#E2E4E7", "#66707A"),
    "Tier1": ("#EDE2FF", "#8055AD"),
    "第三方": ("#FFE3CE", "#B76B32"),
    "待核实": ("#F8FAFC", "#93A2B5"),
}
COLORS = {"控制": "#506176", "反馈": "#0F4C81", "记录": "#0F4C81", "恢复": "#166534", "故障": "#B42318"}
BASES = {"设计", "实测", "推测"}


# Calibrated upper advances in thousandths of an em, ASCII 32..126, for
# Liberation Sans regular/bold (Arial-compatible). Do not depend on host fonts.
# fmt: off
_ADVANCES = (
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
    1015, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
    333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584,
)
# fmt: on


def measure(s, size):
    def units(c):
        if " " <= c <= "~":
            return _ADVANCES[ord(c) - 32]
        return 1000 if east_asian_width(c) in "FWA" else 800

    return sum(map(units, s)) * size / 1000


def text(x, y, s, size=18, *, bold=False, color="#0F172A", anchor="middle"):
    return (
        f'<text x="{x:g}" y="{y:g}" text-anchor="{anchor}" fill="{color}" '
        f'font-size="{size}" font-weight="{700 if bold else 400}">{escape(s)}</text>'
    )


def edge(points, link):
    """Untyped investigation edge. Evidence never determines line style."""
    kind = link["kind"]
    color = COLORS[kind]
    pts = " ".join(f"{x:g},{y:g}" for x, y in points)
    (x, y), (u, v) = points[-2:]
    angle = (0 if u > x else 180) if y == v else (90 if v > y else -90)
    arrow = "M-11 -5L0 0 -11 5" + ("Z" if kind == "记录" else "")
    result = (
        f'<g fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round">'
        f'<polyline points="{pts}"/>'
        f'<g transform="translate({u:g} {v:g}) rotate({angle})"><path d="{arrow}"/>'
    )
    if link.get("blocked"):
        result += (
            '<circle cx="-24" cy="0" r="9" fill="white" stroke="#B42318"/>'
            '<path d="M-29 -5l10 10m0 -10 -10 10" stroke="#B42318"/>'
        )
    return result + "</g></g>"

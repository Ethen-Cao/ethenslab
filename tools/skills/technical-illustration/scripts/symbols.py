"""Small semantic glyphs on a 24-unit grid, plus one reusable vector scene."""

import xml.etree.ElementTree as ET
from pathlib import Path

from drawing import element

ICONS = {
    "spectrum": "M2 21H22 M4 16V18 M8 9V18 M12 3V18 M16 6V18 M20 13V18",
    "level": "M2 18V15A10 10 0 0 1 22 15V18Z M12 15L17 9 M6 12L5 11 M12 8V7 M18 12L19 11",
    "scale": "M11 13H3V21H11Z M3 9V3H9 M15 21H21V15 M14 10L21 3 M15 3H21V9",
    "layers": "M2 7L12 2L22 7L12 12Z M2 12L12 17L22 12 M2 17L12 22L22 17",
    "mix": "M4 12H20 M12 4V20",
    "split": "M12 2V8H4V20 M12 8H20V20 M1 17L4 20L7 17 M17 17L20 20L23 17",
    "switch": "M12 2V7L19 18 M5 18V22 M19 18V22",
    "screen": "M4 4H20Q22 4 22 6V16Q22 18 20 18H4Q2 18 2 16V6Q2 4 4 4Z M12 18V21 M7 21H17",
    "speaker": "M2 9H6L12 4V20L6 15H2Z M16 9Q19 12 16 15 M19 6Q25 12 19 18",
    "headphones": "M3 15V12A9 9 0 0 1 21 12V15 M3 13H7V21H5Q3 21 3 19Z M21 13H17V21H19Q21 21 21 19Z",
    "output": "M13 4H4V20H13 M9 12H22 M18 8L22 12L18 16",
    "device": "M4 4H20V20H4Z M8 8H16V16H8Z M8 1V4 M16 1V4 M8 20V23 M16 20V23 M1 8H4 M1 16H4 M20 8H23 M20 16H23",
    "camera": "M2 7H7L9 4H15L17 7H22V20H2Z M16 13A4 4 0 1 1 8 13A4 4 0 1 1 16 13Z",
    "signal": "M2 12H4L7 5L11 20L15 3L18 12H22",
    "crop": "M5 2V19H22 M2 5H10 M19 14V22 M12 12L20 4 M15 4H20V9",
    "guides": "M2 21L8 3 M22 21L16 3 M8 5H16 M6 12H18 M3 19H21",
    "music": "M10 17V6L21 3V14 M10 17A4 3 0 1 1 2 17A4 3 0 1 1 10 17 M21 14A4 3 0 1 1 13 14A4 3 0 1 1 21 14",
    "navigation": "M12 2L21 21L12 16L3 21Z",
    "bell": "M3 18Q6 15 6 10A6 6 0 0 1 18 10Q18 15 21 18Z M10 21Q12 23 14 21 M12 2V4",
    "mic": "M8 6A4 4 0 0 1 16 6V11A4 4 0 0 1 8 11Z M5 10V11A7 7 0 0 0 19 11V10 M12 18V22 M9 22H15",
    "buffer": "M2 4H22V20H2Z M7 4V20 M12 4V20 M17 4V20",
    "filter": "M2 4H22L14 13V19L10 21V13Z",
    "network": "M9 2H15V8H9Z M2 16H8V22H2Z M16 16H22V22H16Z M12 8V12H5V16 M12 12H19V16",
    "record": "M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12 M16 12A4 4 0 1 1 8 12A4 4 0 1 1 16 12",
    "clock": "M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12 M12 6V12L16 14",
}


def icon(c, kind, x, y, size, color, parent=None):
    g = c.group(parent=parent, transform=f"translate({x} {y}) scale({size / 24:.6g}) translate(-12 -12)")
    if kind == "fanout":
        c.path("M5 12H8C13 12 11 5 18 5 M8 12C13 12 11 19 18 19", color, 1.8, parent=g)
        for u, v in ((4, 12), (20, 5), (20, 19)):
            c.circle(u, v, 1.9, c.colors["canvas"], color, 1.6, g)
    else:
        c.path(ICONS[kind], color, 2.5 if kind == "mix" else 1.8, parent=g)


def parking(c, view, x, y, parent):
    """One scene for the original, a 3x crop about the cone and the overlay."""
    if "xmlns:xlink" not in c.root.attrib:
        source = Path(__file__).resolve().parents[1] / "assets/icons/parking.svg"
        defs = ET.parse(source).getroot().find("{*}defs")
        for node in defs.iter():
            node.tag = node.tag.rsplit("}", 1)[-1]
        c.root.set("xmlns:xlink", "http://www.w3.org/1999/xlink")
        c.root.append(defs)
    g = c.group(parent=parent, transform=f"translate({x - 96} {y - 54})")
    frame = c.group(parent=g, clip_path="url(#frame)")
    scene = element(frame, "use", **{"xlink:href": "#scene"})
    if view == "crop":
        scene.set("transform", "translate(-69 -139) scale(3)")
    elif view == "guides":
        element(frame, "use", **{"xlink:href": "#guides"})
    element(g, "use", **{"xlink:href": "#rim"})

"""Validate a rendered view and estimate its readability at a given CSS width."""

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from common import measure
from model import load, require
from render import render


def font_reader(family):
    """Measure without per-glyph rounding. Never feed host font metrics into the layout."""
    try:
        import gi

        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo
    except (ImportError, ValueError) as exc:
        raise ValueError("--fonts 需要 PyGObject、Pango 和 PangoCairo") from exc
    context = PangoCairo.FontMap.get_default().create_context()
    if hasattr(context, "set_round_glyph_positions"):
        context.set_round_glyph_positions(False)
    layout = Pango.Layout.new(context)
    font = Pango.FontDescription()
    font.set_family(family)

    def read(text, size, weight):
        font.set_absolute_size(size * Pango.SCALE)
        font.set_weight(Pango.Weight(weight))
        layout.set_font_description(font)
        layout.set_text(text, -1)
        require(not layout.get_unknown_glyphs_count(), "本机字体缺少字形")
        return layout.get_size()[0] / Pango.SCALE

    return read


def inspect(svg, width=760, fonts=False):
    require(width > 0, "阅读宽度应为正整数")
    root = ET.fromstring(svg)
    scale = min(1, width / float(root.attrib["width"]))
    read = font_reader(root.attrib["font-family"]) if fonts else None
    sizes, warnings = [], []
    for i, node in enumerate(root.iter("{http://www.w3.org/2000/svg}text"), 1):
        if not node.text:
            continue
        size = float(node.attrib["font-size"])
        sizes.append(size * scale)
        if read:
            actual = read(node.text, size, int(node.get("font-weight", "400")))
            delta = actual - measure(node.text, size)
            if delta > 1:
                warnings.append(f"第 {i} 处文字实测比估算宽 {delta:.1f}px，请检查留白")
    if not sizes:
        return "无可见文字，字号检查不适用", warnings
    smallest = min(sizes)
    report = f"阅读宽度 {width}px，最小字号 {smallest:.2f}px"
    if smallest < 10:
        warnings.append("警告：" + report + "，建议拆图或调整布局")
    elif smallest < 12:
        warnings.append("提示：" + report + "，建议在正文宽度复核")
    return report, warnings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--view")
    group.add_argument("--index", type=int)
    parser.add_argument("--svg", type=Path, help="与已有 SVG 逐字节比对")
    parser.add_argument("--embed-model", action="store_true")
    parser.add_argument("--width", type=int, default=760, help="正文可用宽度，单位为 CSS px")
    parser.add_argument("--fonts", action="store_true", help="使用本机 Pango 复核文字宽度和字形")
    args = parser.parse_args()
    try:
        svg = render(load(args.source), index=args.index, view=args.view, embed=args.embed_model)
        if args.svg:
            require(svg.encode("utf-8") == args.svg.read_bytes(), "SVG 与所选模型重绘结果不一致")
        report, warnings = inspect(svg, args.width, args.fonts)
        for warning in warnings:
            print(warning, file=sys.stderr)
        if not warnings:
            print(report)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, ET.ParseError, OSError) as exc:
        parser.exit(1, f"校验失败，{exc}\n")


if __name__ == "__main__":
    main()

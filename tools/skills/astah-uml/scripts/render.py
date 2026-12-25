#!/usr/bin/env python3
"""Convert a local UML model or one selected report diagram to standalone SVG."""

import argparse
import json
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from html import escape
from pathlib import Path

sys.dont_write_bytecode = True

from behavior import render_behavior
from common import COLORS, ORIGINS, edge, measure, text
from components import render_components
from model import OTHER, TAGS, load, prepare, read_json, require
from sequence import render_sequence


def assembly_legend(d, width, y):
    if not any(e.get("relation") == "assembly" for e in d["links"]):
        return []
    samples = []
    if any(e.get("relation") == "dependency" for e in d["links"]):
        samples.append(
            (
                '<path d="M0 0H42" stroke-dasharray="8 5"/><path d="M31 -6L42 0L31 6"/>',
                "依赖",
                "Dependency",
            )
        )
    samples.extend(
        [
            ('<rect x="15" y="-6" width="12" height="12"/>', "端口", "Port"),
            ('<path d="M0 0H24M38 -14a14 14 0 0 0 0 28"/>', "需求接口", "Required"),
            ('<path d="M23 0H42"/><circle cx="13" cy="0" r="10"/>', "提供接口", "Provided"),
        ]
    )
    drawn = [f'<path d="M11 {y - 30}H{width - 11}" stroke="#CBD5E1"/>']
    step = (width - 56) / len(samples)
    for i, (icon, name, english) in enumerate(samples):
        label = name + "  " + english if step >= 240 else name
        x = round(28 + step * (i + 0.5) - (54 + measure(label, 17)) / 2)
        drawn.append(
            f'<g transform="translate({x} {y})" fill="none" stroke="#304D70" stroke-width="2">{icon}</g>'
        )
        drawn.append(text(x + 54, y + 6, label, 17, color="#334155", anchor="start"))
    return drawn


def annotate_evidence(d):
    """Add keyed evidence labels to the drawing copy before measuring it."""
    codes = {}
    if d["mode"] == "investigation":
        for e in d["links"]:
            if e.get("kind") == "注记":
                continue
            pair = (e["kind"], e["basis"])
            code = codes.setdefault(pair, f"E{len(codes) + 1}")
            e["label"] = f"{code} {e['label']}"
    return codes


def frame(d, components, keys, w, h, body, model, codes):
    tag = d.get("frameKind", TAGS[d["type"]])
    name = d.get("frame", "")
    header, tab = [], 10
    if d["mode"] == "investigation":
        heading = "Evidence" + (" · " + name if name else "")
        tab = 44 + measure(heading, 19)
        header.append(text(24, 38, heading, 19, bold=True, anchor="start"))
    elif name:
        start = max(80, 46 + measure(tag, 20)) if tag else 24
        tab = round(start + 20 + measure(name, 20))
        header.append(
            f'<path d="M10 10H{tab}V39l-14 13H10Z" fill="#F1F5F9" stroke="#506176" stroke-width="1.6"/>'
        )
        if tag:
            header.append(text(24, 38, tag, 19, bold=True, anchor="start"))
        header.append(text(start, 38, name, 19, bold=True, anchor="start"))
    x = w - 28
    origins = set() if d["type"] in ("state", "activity") else {components[k][2] for k in keys}
    for origin in reversed([o for o in ORIGINS if o in origins]):
        fill, stroke = ORIGINS[origin]
        origin = "平台原生" if origin == "原生" else origin
        x -= round(measure(origin, 17))
        header.append(text(x, 39, origin, 17, color="#334155", anchor="start"))
        x -= 30
        header.append(
            f'<rect x="{x}" y="24" width="21" height="16" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
        )
        x -= 23
    require(x >= tab, "图框标题过长，请缩短 frame 或加宽画布")
    foot = assembly_legend(d, w, h + 18)
    if foot:
        h += 58
    if codes:
        cursor = 30
        row = h + 20
        foot.append(f'<path d="M11 {h - 7}H{w - 11}" stroke="#CBD5E1"/>')
        for (kind, basis), code in codes.items():
            label = f"{code}  {basis} · {kind}"
            step = 36 + round(measure(label, 17))
            if cursor + step > w:
                row += 34
                cursor = 30
            foot.append(text(cursor, row + 6, label, 17, anchor="start", color=COLORS[kind]))
            cursor += step
        if any(e.get("blocked") for e in d["links"]):
            if cursor + 110 > w:
                row += 34
                cursor = 30
            foot.extend(
                [
                    edge(
                        [(cursor, row), (cursor + 54, row)],
                        {"kind": "控制", "basis": "实测", "blocked": True},
                    ),
                    text(cursor + 66, row + 6, "阻断", 17, anchor="start"),
                ]
            )
        h = row + 36
    title = escape(d["title"])
    desc = escape(d.get("description") or "、".join(components[k][0] for k in keys))
    meta = ""
    if model is not None:
        raw = json.dumps(model, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        meta = '<metadata id="astah-uml-model">' + escape(raw, quote=False) + "</metadata>"
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
        f'data-mode="{d["mode"]}" data-conformance="{d["conformance"]}" '
        'role="img" aria-labelledby="title desc" font-family="Arial, Noto Sans CJK SC, Microsoft YaHei, sans-serif">\n'
        f'<title id="title">{title}</title><desc id="desc">{desc}</desc>\n{meta}\n'
        f'<rect width="{w}" height="{h}" fill="white"/>\n'
        + (f'<rect x="10" y="10" width="{w - 20}" height="{h - 20}" fill="none" stroke="#506176" stroke-width="1.6"/>\n'
           if name and d["mode"] == "standard" else "")
        + "\n".join(header + [body] + foot)
        + "\n</svg>\n"
    )
    ET.fromstring(svg)
    return svg


def render(data, index=None, embed=False, view=None):
    d, components, clean = prepare(data, index, view, embed)
    draw = (
        render_behavior
        if d["type"] in OTHER
        else render_sequence
        if d["type"] == "sequence"
        else render_components
    )
    width = d.get("width", 1080)
    codes = annotate_evidence(d)
    h, body = draw(d, components, width)
    return frame(d, components, list(components), width, h, body, clean if embed else None, codes)


def extract(path):
    raw = path.read_text(encoding="utf-8-sig")
    require("<!DOCTYPE" not in raw.upper(), "不支持含 DOCTYPE 的 SVG")
    records = ET.fromstring(raw).findall('{http://www.w3.org/2000/svg}metadata[@id="astah-uml-model"]')
    require(len(records) == 1 and records[0].text, "SVG 需含唯一的内嵌单图模型")
    result = read_json(records[0].text)
    require(isinstance(result, dict) and "diagram" in result, "仅提取独立单图模型")
    prepare(result, embed=True, read_only=True)
    return result


def save(path, content, force):
    # Do not truncate an existing picture on validation, encoding or disk errors.
    require(not path.is_symlink(), "输出不能是符号链接")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        candidate = Path(folder) / path.name
        candidate.write_text(content, encoding="utf-8")
        if force:
            candidate.replace(path)
        else:
            os.link(candidate, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    view = parser.add_mutually_exclusive_group()
    view.add_argument("--index", type=int, help="报告图序号，从 1 开始")
    view.add_argument("--view", help="工程视图键")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--select", action="store_true", help="从工程展开为独立单图 JSON")
    action.add_argument("--embed-model", action="store_true", help="嵌入检查过的单图模型")
    action.add_argument(
        "--extract", action="store_true", help="从可信 SVG 提取内嵌单图，无法恢复完整工程"
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    try:
        require(args.source.resolve() != args.output.resolve(), "输入输出不能相同")
        ext = ".json" if args.extract or args.select else ".svg"
        require(args.output.suffix.lower() == ext, "输出扩展名应为 " + ext)
        if args.extract:
            require(args.index is None and args.view is None, "提取不接受图号或视图")
            result = extract(args.source)
        else:
            data = load(args.source)
            if args.select:
                result = prepare(data, args.index, args.view, embed=True)[2]
                render(result)
            else:
                result = render(data, args.index, args.embed_model, args.view)
        out = (
            result
            if ext == ".svg"
            else json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        )
        save(args.output, out, args.force)
        print(args.output)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, ET.ParseError, OSError) as err:
        parser.exit(1, f"绘图失败，{err}\n")


if __name__ == "__main__":
    main()

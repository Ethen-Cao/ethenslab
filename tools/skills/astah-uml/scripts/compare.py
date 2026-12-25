#!/usr/bin/env python3
"""Compare two standalone diagrams or the active views of versioned UML projects."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
from behavior import class_relation
from layout import inside, raised
from model import POSITION, load, prepare, require
from sequence import effective_fragments, message_type

PROPERTIES = {
    "boxes": "节点坐标",
    "routes": "折线及标签位置",
    "domains": "容器位置",
    "layout": "行列布局",
    "frame": "框名",
    "notes": "批注位置",
    "width": "画布宽度",
    "height": "画布高度",
    "symbols": "节点类型",
    "members": "成员",
    "operations": "操作",
    "details": "组件补充说明",
    "fragments": "组合片段",
    "activations": "激活条",
    "timeLabel": "时间列",
    "type": "类型",
    "mode": "绘图模式",
    "conformance": "合规级别",
    "frameKind": "图框种类",
    "title": "标题",
    "description": "说明",
}


def freeze(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def names(data):
    require(isinstance(data, dict) and "diagrams" not in data, "不接受故障报告，请使用独立单图或工程")
    if "views" in data:
        require(isinstance(data["views"], dict) and data["views"], "工程至少需要一个视图")
        return set(data["views"])
    require("diagram" in data, "缺少 diagram 或 views")
    return {None}


def domain_keys(groups, legacy):
    """Older flat domains have no ID. Disambiguate repeated names by visual order."""
    if not legacy:
        yield from ((g["id"], g) for g in groups)
        return
    counts = Counter(g["name"] for g in groups)
    used = set(counts)
    index = Counter()
    for g in sorted(groups, key=lambda item: (item["box"][1], item["box"][0], item["box"][2:])):
        name = ident = g["name"]
        if counts[name] > 1:
            while ident in used:
                index[name] += 1
                ident = f"{name}#{index[name]}"
            used.add(ident)
        yield ident, g


def split(d, components):
    """Keep semantic membership separate from geometry and message sequence."""
    domains, boxes, parents = {}, d.get("boxes", {}), dict(d.get("parents", {}))
    visual = {k: d[k] for k in ("height", "layout", "boxes") if k in d}
    visual["width"] = d.get("width", 1080)
    visual["frame"] = d.get("frame", "")
    legacy = "parents" not in d and not any("id" in g or "parent" in g for g in d.get("domains", []))
    for ident, g in domain_keys(d.get("domains", []), legacy):
        require(ident not in domains, "请用唯一的域 id 区分同名容器")
        domains[ident] = (g["name"], g.get("type", "node"), g.get("parent"))
        visual.setdefault("domains", {})[ident] = (g["box"], g.get("align", "start"))
        if legacy:
            for key, box in boxes.items():
                if d.get("symbols", {}).get(key) == "node":
                    box = raised(box)
                if inside(box, g["box"]):
                    parents[key] = ident
    notes = d.get("notes", [])
    visual["notes"] = [n["box"] for n in notes]
    links, routes = [], []
    by_relation = defaultdict(Counter)
    for e in d["links"]:
        body = {k: v for k, v in e.items() if k not in POSITION | {"refs", "findingRefs"}}
        if d["type"] == "class":
            body["relation"] = class_relation(e)
        if d["type"] == "sequence" and d["mode"] == "standard" and e.get("kind") != "注记":
            body["messageType"] = message_type(e)
        if body.get("messageType") == "self":
            body["messageType"] = "sync"
        identity = freeze(body)
        links.append(identity)
        path = {k: e[k] for k in POSITION if k in e}
        if path:
            routes.append(freeze([e["src"], e["dst"], path]))
            by_relation[identity][freeze(path)] += 1
    visual["routes"] = sorted(routes)
    sem = {
        "组件": {k: (name, desc) for k, (name, desc, _) in components.items()},
        "归属": {k: v[2] for k, v in components.items()},
        "实例": d.get("instances", {}),
        "角色": d.get("roles", {}),
        "部署域": domains,
        "部署": parents,
        "接口": d.get("ports", {}),
        "定义": {k: d[k] for k in ("symbols", "members", "operations", "details") if k in d},
        "时序": {k: d[k] for k in ("fragments", "activations", "timeLabel") if k in d},
        "视图": {k: d[k] for k in ("type", "mode", "conformance", "frameKind", "title", "description") if k in d},
        "批注": {str(i + 1): (n["title"], n["text"]) for i, n in enumerate(notes)},
        "视觉": visual,
    }
    if d.get("fragments"):
        sem["时序"]["fragments"] = effective_fragments(d)
    return sem, links, by_relation


def safe_id(key):
    return str(key).replace("\n", " ").replace("\r", " ")[:80]


def link_title(raw):
    e = json.loads(raw)
    if e.get("kind") == "注记":
        return "注记"
    tag = e.get("messageType") or e.get("relation") or e.get("kind", "边")
    return f"{safe_id(e.get('src', '•'))} → {safe_id(e.get('dst', '•'))} ({safe_id(tag)})"


def compare_view(before, after):
    a, edges, routes = split(*before)
    b, new_edges, new_routes = split(*after)
    changes = []
    # Equal endpoint/coordinate sets can still hide two parallel links trading places.
    # A label edit alone must not introduce a visual change.
    if a["视觉"]["routes"] == b["视觉"]["routes"] and any(
        routes.get(key) != new_routes.get(key) for key in set(edges) & set(new_edges)
    ):
        changes.append("[视觉] 折线及标签位置  变更")
    for group, left in a.items():
        right = b[group]
        for key in sorted(set(left) | set(right)):
            if key not in left or key not in right:
                if group == "归属":
                    continue
                label = "新增" if key in right else "移除"
            elif left[key] == right[key]:
                continue
            elif group in ("归属", "部署", "实例"):
                label = f"{safe_id(left[key])} → {safe_id(right[key])}"
            else:
                label = "变更"
            prop = PROPERTIES.get(key, key) if group in ("视觉", "时序", "定义", "视图") else key
            changes.append(f"[{group}] {safe_id(prop)}  {label}")
    seq = any(d["type"] == "sequence" for d, _ in (before, after))
    if seq:
        # Report index and endpoints only, never a message body or timestamp.
        for i in range(max(len(edges), len(new_edges))):
            x = edges[i] if i < len(edges) else None
            y = new_edges[i] if i < len(new_edges) else None
            if x != y:
                old, new = link_title(x) if x else "无", link_title(y) if y else "无"
                delta = "内容变更" if old == new else f"{old}  ⇒  {new}"
                changes.append(f"[消息] 第 {i + 1} 条  {delta}")
        if edges != new_edges and Counter(edges) == Counter(new_edges):
            changes.append("[消息] 消息顺序变更")
    else:
        pairs = [Counter(edges), Counter(new_edges)]
        for delta, items in (("移除", pairs[0] - pairs[1]), ("新增", pairs[1] - pairs[0])):
            for item, count in sorted(items.items()):
                changes.append(f"[关系] {delta} {link_title(item)} ×{count}")
    return changes


def compare(old, new, view=None):
    """Only compare referenced definitions. Expand shared relations before matching."""
    old_names, new_names = names(old), names(new)
    require((None in old_names) == (None in new_names), "请比较同类输入，单图与工程不能混用")
    selected = old_names | new_names
    if view is not None:
        require(view in selected, "指定视图在两个版本中均不存在")
        selected = {view}
    result = []
    for name in sorted(selected):
        left = prepare(old, view=name, read_only=True)[:2] if name in old_names else None
        right = prepare(new, view=name, read_only=True)[:2] if name in new_names else None
        if left and right:
            changes = compare_view(left, right)
        else:
            changes = ["[视图] 新增" if right else "[视图] 移除"]
        if changes:
            result.extend(["【" + safe_id(name or "单图") + "】"] + changes)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--view", help="仅核对指定的工程视图")
    args = parser.parse_args()
    try:
        changes = compare(load(args.before), load(args.after), args.view)
        print("\n".join(changes) if changes else "所选视图无变化")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        parser.exit(1, f"比较失败，{exc}\n")


if __name__ == "__main__":
    main()

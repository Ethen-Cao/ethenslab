"""Small, static UML state machine, activity and class views."""

import itertools
import re
from collections import defaultdict
from math import sqrt

from common import ORIGINS, escape, measure, text
from layout import hierarchy, inside
from routing import span_centers

INK = "#334155"
FLOW = {
    "state": {"state", "initial", "final", "choice"},
    "activity": {"action", "decision", "initial", "final", "flowFinal", "merge", "fork", "join"},
    "class": {"class", "interface"},
}
DIAMONDS = {"decision", "merge", "choice"}
CIRCLES = {"initial", "final", "flowFinal"}
BARS = {"fork", "join"}
TRIANGLES = {"generalization", "realization"}
WHOLE = {"aggregation", "composition"}
ASSOCIATIONS = WHOLE | {"association"}
RELATIONS = TRIANGLES | ASSOCIATIONS | {"dependency"}
ENDS = ("srcEnd", "dstEnd")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def coords(v, n):
    check(isinstance(v, list) and len(v) == n and all(type(i) is int for i in v), f"坐标需要 {n} 个整数")
    return tuple(v)


def overlap(a, b, gap=6):
    x, y, w, h = a
    u, v, r, s = b
    return x + w + gap > u and u + r + gap > x and y + h + gap > v and v + s + gap > y


def clear_border(rect, box):
    x, y, w, h = box
    return not overlap(rect, box) or inside(rect, (x + 6, y + 6, w - 12, h - 12))


def class_relation(link):
    return link.get("relation", "association")


def validate_end(end, location):
    check(
        isinstance(end, dict) and end and end.keys() <= {"role", "multiplicity", "navigable", "ownedByClassifier"},
        f"{location} 关联端字段错误",
    )
    for field in ("navigable", "ownedByClassifier"):
        check(field not in end or type(end[field]) is bool, f"{location}.{field} 需要布尔值")
    check(not end.get("ownedByClassifier") or end.get("navigable", True), f"{location} 分类器拥有的端必须可导航")
    if "role" in end:
        value = end["role"]
        check(isinstance(value, str) and value.strip() and value.splitlines() == [value], f"{location}.role 需要单行名称")
    if "multiplicity" in end:
        value = end["multiplicity"]
        check(
            isinstance(value, str) and re.fullmatch(r"\*|[0-9]+(?:\.\.(?:[0-9]+|\*))?", value),
            f"{location}.multiplicity 需要单值、* 或范围，例如 0..1",
        )
        lo, sep, hi = value.partition("..")
        check(not sep or hi == "*" or int(lo) <= int(hi), f"{location} 多重性上限过小")


def state_sections(items):
    # Internal behaviors and internal transitions occupy separate compartments.
    behaviors, transitions = [], []
    for item in items:
        trigger, sep, _ = item.partition("/")
        if sep and trigger.strip() in {"entry", "do", "exit"}:
            behaviors.append(item)
        else:
            transitions.append(item)
    return [part for part in (behaviors, transitions) if part]


def validate_semantics(d, keys):
    """Resolve diagram symbols and validate rules shared by rendering and comparison."""
    family = d["type"]
    for field in ("symbols", "members", "operations"):
        values = d.get(field, {})
        check(isinstance(values, dict) and set(values) <= set(keys), f"{field} 包含未知节点")
    default = "action" if family == "activity" else family
    shapes = {k: d.get("symbols", {}).get(k, default) for k in keys}
    incoming, outgoing = defaultdict(list), defaultdict(list)
    ownership = []
    for e in d["links"]:
        a, b = e["src"], e["dst"]
        check(a in shapes and b in shapes, "连线端点不在本图内")
        for field in ("label", "guard", "effect"):
            if field in e:
                check(isinstance(e[field], str) and "\n" not in e[field], f"{field} 需要单行文字")
        incoming[b].append(e)
        outgoing[a].append(e)
        if family == "class" and class_relation(e) in ASSOCIATIONS:
            for side in ENDS:
                if side in e:
                    validate_end(e[side], f"{a} → {b} {side}")
                ownership.append("ownedByClassifier" in e.get(side, {}))
            if class_relation(e) == "composition":
                upper = e.get("srcEnd", {}).get("multiplicity", "1").split("..")[-1]
                check(upper != "*" and int(upper) <= 1, f"{a} → {b} 组合的整体端多重性上限不能超过 1")
        else:
            check(not set(ENDS).intersection(e), "关联端只用于类图的关联、聚合和组合")
        if family == "class":
            check("guard" not in e and "effect" not in e, "类关系不使用守卫和动作")
            check(class_relation(e) in RELATIONS, "未知类关系")
            if class_relation(e) == "realization":
                check(
                    shapes[a] == "class" and shapes[b] == "interface",
                    f"{a} → {b} 的 realization 须从实现类指向 interface",
                )
        else:
            check("relation" not in e, "行为边不使用类关系")
            if d.get("conformance") == "strict":
                guard = e.get("guard", "").strip()
                check(not (guard.startswith("[") and guard.endswith("]")), "guard 不要重复填写方括号")
                check(guard != "else" or shapes[a] in ("decision", "choice"), "else 只能用于决策或选择分支")
                check(family != "activity" or "effect" not in e, "活动边不能设置状态转移动作")
    check(not any(ownership) or all(ownership), "启用所有权圆点时，全图所有关联的两端须填写 ownedByClassifier")
    if "domains" in d or "parents" in d:
        groups, parents = d.get("domains"), d.get("parents")
        check(
            family in {"activity", "state"} and groups and isinstance(parents, dict),
            "需用 domains 定义边界并用 parents 指定节点归属",
        )
        role = "lane" if family == "activity" else "state"
        for group in groups:
            check(group.get("type") == role and "id" in group, f"需要 {role} 边界和 id")
        if family == "activity":
            check(not any("parent" in g for g in groups), "泳道不支持嵌套")
            check(set(parents) == set(keys), "每个活动节点都要指定泳道")
        used = set(parents.values()) | {g.get("parent") for g in groups}
        for group in groups:
            check(group["id"] in used, f"{group['id']} 为空")
    initial_regions = set()
    for k, kind in shapes.items():
        check(kind in FLOW[family], f"{k} 的图元类型不适用于 {family}")
        for field in ("members", "operations"):
            if k not in d.get(field, {}):
                continue
            permitted = family == "class" or (kind == "state" and field == "members")
            items = d[field][k]
            check(
                permitted
                and isinstance(items, list)
                and all(isinstance(s, str) and s.strip() and "\n" not in s for s in items),
                f"{k}.{field} 需要适用于本图元的单行文字数组",
            )
            if d.get("conformance") == "strict":
                if kind == "state":
                    behaviors = [item.partition("/")[0].strip() for item in items]
                    for keyword in ("entry", "do", "exit"):
                        check(behaviors.count(keyword) <= 1, f"{k} 重复的 {keyword} 内部行为")
                else:
                    check(
                        not any(s.rstrip().endswith(";") for s in items),
                        f"{k}.{field} 使用 UML 属性或操作表示法，去掉源语言语句终止符",
                    )
        ni, no = len(incoming[k]), len(outgoing[k])
        if kind == "initial":
            check(ni == 0 and no == 1, f"{k} 初始节点只允许一条出边，不能有入边")
            if family == "state":
                region = d.get("parents", {}).get(k)
                check(region not in initial_regions, "同一状态区域只能有一个初始伪状态")
                initial_regions.add(region)
                transition = outgoing[k][0]
                check(
                    not transition.get("label") and not transition.get("guard"),
                    f"{k} 初始转移不可含触发事件或守卫条件，动作请用 effect",
                )
        if kind in ("final", "flowFinal"):
            check(ni and not no, f"{k} 终止节点只接收入边")
        if kind in ("fork", "decision", "choice"):
            check(ni == 1 and no >= 2, f"{k} 需要一条入边和至少两条出边")
        if kind in ("merge", "join"):
            check(ni >= 2 and no == 1, f"{k} 需要至少两条入边和一条出边")
        if kind in ("choice", "decision"):
            guards = [e.get("guard", "").strip() for e in outgoing[k]]
            check(all(guards) and len(set(guards)) == no, f"{k} 分支须有不同的守卫条件")
    return shapes


def geometry(d, shapes, width):
    manual = d.get("boxes")
    if manual is not None:
        check(isinstance(manual, dict) and set(manual) == set(shapes), "boxes 须覆盖本图节点")
        return {k: coords(box, 4) for k, box in manual.items()}, d.get("height")
    check("height" not in d, "自定义 height 时需要 boxes")
    y, boxes = 84, {}
    for row_index, row in enumerate(d["layout"]):
        cell = (width - 48) / len(row)
        lateral = [e for e in d["links"] if "points" not in e and e["src"] in row and e["dst"] in row]
        gutter = 68
        for edge in lateral:
            if any(side in edge for side in ENDS):
                spans = [
                    max(measure(edge.get(side, {}).get(field, ""), 16) for field in ("role", "multiplicity"))
                    for side in ENDS
                ]
                title = edge.get("label", "")
                gap = 2 * max(spans) + measure(title, 17) if title else sum(spans)
                gutter = max(gutter, gap + 76)
        sizes = {}
        for k in row:
            kind = shapes[k]
            body = len(d.get("members", {}).get(k, [])) + len(d.get("operations", {}).get(k, []))
            if kind in CIRCLES:
                size = (30, 30)
            elif kind in DIAMONDS:
                size = (54, 54)
            elif kind in BARS:
                size = (round(cell * 0.78), 10)
            else:
                h = 82 if kind == "action" else 72 + body * 25
                if kind == "state" and len(state_sections(d.get("members", {}).get(k, []))) == 2:
                    h += 18
                if kind in FLOW["class"]:
                    h = 100 + body * 25 + (20 if kind == "interface" else 0)
                size = (min(420, round(cell - gutter)), h)
            sizes[k] = size
        tallest = max(h for w, h in sizes.values())
        if any(shapes[e["dst"]] in BARS for e in lateral):
            y += 38
        for i, (k, (w, h)) in enumerate(sizes.items()):
            boxes[k] = (round(24 + cell * (i + 0.5)) - w / 2, y + (tallest - h) / 2, w, h)
        y += tallest + 90
        if row_index < len(d["layout"]) - 1 and any(
            any(side in e for side in ENDS) and (e["src"] in row) != (e["dst"] in row)
            for e in d["links"]
        ):
            y += 58
        if any(shapes[e["src"]] in BARS for e in lateral):
            y += 38
    return boxes, y - 54


def node(k, value, kind, box, d):
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    name, desc, origin = value
    out = [f'<g data-node="{escape(k)}"><title>{escape(name)} · {escape(desc)}</title>']
    if kind in CIRCLES:
        check(w == h and 22 <= w <= 48, f"{k} 圆形需边长 22–48 的正方形")
        if kind == "flowFinal":
            # Keep the outline inside the same box used to attach incoming arrows.
            radius = w / 2 - 1
            delta = radius / sqrt(2)
            out.append(
                f'<circle cx="{cx}" cy="{cy}" r="{radius}" stroke="{INK}" stroke-width="2" fill="white"/>'
                f'<path d="M{cx - delta:g} {cy - delta:g}L{cx + delta:g} {cy + delta:g}'
                f'M{cx - delta:g} {cy + delta:g}L{cx + delta:g} {cy - delta:g}" '
                f'stroke="{INK}" stroke-width="2" fill="none"/>'
            )
        else:
            out.append(f'<circle cx="{cx}" cy="{cy}" r="{w / 2}" fill="{INK}"/>')
        if kind == "final":
            out.append(
                f'<circle cx="{cx}" cy="{cy}" r="{w * 0.34}" stroke="white" stroke-width="4" fill="none"/>'
            )
    elif kind in DIAMONDS:
        check(min(w, h) >= 32, f"{k} 菱形过小")
        out.append(
            f'<path d="M{cx} {y}L{x + w} {cy} {cx} {y + h} {x} {cy}Z" '
            'fill="#FFF1B6" stroke="#997416" stroke-width="2"/>'
        )
    elif kind in BARS:
        check(w >= 60 and 7 <= h <= 16, f"{k} 需水平粗线条，高 7–16")
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{INK}"/>')
    else:
        classifier = kind in FLOW["class"]
        fill, stroke = ORIGINS[origin] if classifier else ("#EAF3FF", "#42658D")
        radius = 0 if classifier else (24 if kind == "action" else 13)
        out.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.7"/>'
        )

        def line(s, baseline, size=18, left=False, bold=False):
            check("\n" not in s and measure(s, size) <= w - 32, f"{k} 文字过长，请加宽图元")
            out.append(
                text(
                    x + 14 if left else cx,
                    baseline,
                    s,
                    size,
                    color=INK,
                    bold=bold,
                    anchor="start" if left else "middle",
                )
            )

        members, ops = d.get("members", {}).get(k, []), d.get("operations", {}).get(k, [])
        if classifier or members:
            pad = 20 if kind == "interface" else 0
            if pad:
                line("«interface»", y + 24, 17)
            line(name, y + pad + 33, 21, bold=True)
            row = y + pad + 48
            for items in [members, ops] if classifier else state_sections(members):
                out.append(f'<path d="M{x} {row}h{w}" stroke="{stroke}" stroke-width="1.3"/>')
                for item in items:
                    line(item, row + 25, 17, left=True)
                    row += 25
                row += 18
            check(row <= y + h, f"{k} 文字所需高度超过节点高度")
        else:
            check(h >= 66, f"{k} 节点过矮")
            line(name, cy - 5, 21, bold=True)
            line(desc, cy + 20, 17)
    return "".join(out) + "</g>"


def port(pt, other, box, kind):
    x, y, w, h = box
    a, b = pt
    u, v = other
    mx, my = x + w / 2, y + h / 2
    pad = 20 if kind == "action" else 12
    center_only = kind in DIAMONDS | CIRCLES
    top = a == u and ((b == y and v < b) or (b == y + h and v > b))
    side = b == v and ((a == x and u < a) or (a == x + w and u > a))
    return (top and (a == mx if center_only else x + pad <= a <= x + w - pad)) or (
        side and (b == my if center_only else y + pad <= b <= y + h - pad)
    )


def automatic_ports(links, boxes, shapes):
    """Fan in to different positions on a shared superclass or state."""
    ends = defaultdict(list)
    for i, e in enumerate(links):
        if "points" in e:
            continue
        for k, other in ((e["src"], e["dst"]), (e["dst"], e["src"])):
            x, y, w, h = boxes[k]
            u, v, r, s = boxes[other]
            same_row = y + h / 2 == v + s / 2
            if shapes[k] in BARS:
                ends[k, k == e["src"] if same_row else y < v].append((u + r / 2, other, i))
            elif not same_row and shapes[k] in ("class", "interface", "state", "action"):
                ends[k, y < v].append((u + r / 2, other, i))
    ports = {}
    for (k, _), items in ends.items():
        x, _, w, _ = boxes[k]
        ordered = sorted(items)
        if shapes[k] in BARS:
            # Align a branch with its adjacent node where possible. Fan out branches
            # with colliding projected ports across the whole bar instead.
            projected = [min(max(pos, x + 12), x + w - 12) for pos, _, _ in ordered]
            if all(b - a > 20 for a, b in itertools.pairwise(projected)):
                for (_, _, i), pos in zip(ordered, projected):
                    ports[k, i] = pos
                continue
        for j, (_, _, i) in enumerate(ordered):
            ports[k, i] = x + w * (j + 1) / (len(items) + 1)
    return ports


def path(e, boxes, shapes, ports, index):
    if "points" in e:
        check(isinstance(e["points"], list) and len(e["points"]) >= 2, "points 至少包含两个端点")
        return [coords(p, 2) for p in e["points"]]
    a, b = e["src"], e["dst"]
    check(a != b, "请用 points 明确标出自身回路")
    x, y, w, h = boxes[a]
    u, v, r, s = boxes[b]
    ax, ay, bx, by = x + w / 2, y + h / 2, u + r / 2, v + s / 2
    if ay == by:
        if shapes[a] in BARS or shapes[b] in BARS:
            check(
                not (shapes[a] in BARS and shapes[b] in BARS),
                "同排两个同步条之间请用 points 从上下边接入，或将同步条分行",
            )
            ax, bx = ports.get((a, index), ax), ports.get((b, index), bx)
            if shapes[b] in BARS:
                top = min(y, v) - 32
                return [(ax, y), (ax, top), (bx, top), (bx, v)]
            bottom = max(y + h, v + s) + 32
            return [(ax, y + h), (ax, bottom), (bx, bottom), (bx, v + s)]
        return [(x + w if ax < bx else x, ay), (u if ax < bx else u + r, by)]
    ax, bx = ports.get((a, index), ax), ports.get((b, index), bx)
    start, end = (y + h, v) if ay < by else (y, v + s)
    if ax == bx:
        return [(ax, start), (bx, end)]
    if shapes[a] in DIAMONDS:
        return [(x + w if ax < bx else x, ay), (bx, ay), (bx, end)]
    if shapes[b] in DIAMONDS:
        return [(ax, start), (ax, by), (u if ax < bx else u + r, by)]
    mid = (start + end) / 2
    return [(ax, start), (ax, mid), (bx, mid), (bx, end)]


def association_end(points, end, diamond=None):
    """Symbols from the classifier boundary outward: ownership, aggregation, navigation."""
    (x, y), (a, b) = points[:2]
    angle = (0 if x > a else 180) if y == b else (90 if y > b else -90)
    symbols, length = [], 0
    if end.get("ownedByClassifier"):
        symbols.append(f'<circle cx="-3" cy="0" r="3" fill="{INK}" stroke="none"/>')
        length += 6
    if diamond:
        fill = INK if diamond == "composition" else "white"
        symbols.append(f'<path d="M{-length} 0l-12 -7 -12 7 12 7Z" fill="{fill}"/>')
        length += 24
    if "navigable" in end:
        if end["navigable"]:
            symbols.append(f'<path d="M{-length - 11} -6l11 6 -11 6"/>')
        else:
            symbols.append(f'<path d="M{-length - 15} -5l10 10m-10 0l10 -10"/>')
        length += 16
    if not symbols:
        return "", 0
    out = f'<g transform="translate({x:g} {y:g}) rotate({angle})" fill="none" stroke="{INK}" stroke-width="2">'
    return out + "".join(symbols) + "</g>", length


def end_labels(points, end, occupied, fits):
    """Try both sides of the terminal segment. Keep the role and multiplicity at the same end."""
    (x, y), (a, b) = points[:2]
    dx, dy = (a > x) - (a < x), (b > y) - (b < y)
    for sign in (-1, 1):
        items = []
        for field, side in (("role", sign), ("multiplicity", -sign)):
            if field not in end:
                continue
            value = end[field]
            w, h = measure(value, 16) + 8, 22
            cx = x + (dx if dx else side) * (w / 2 + 14)
            cy = y + (dy if dy else side) * (h / 2 + 14)
            rect = (cx - w / 2, cy - h / 2, w, h)
            if not fits(rect) or any(overlap(rect, r, 10) for r in occupied):
                break
            items.append((rect, text(cx, cy + 5, value, 16, color=INK)))
        else:
            occupied.extend(rect for rect, _ in items)
            return "".join(svg for _, svg in items)
    raise ValueError("关联端标签没有可用空间，请加宽画布或调整关联两端的间距")


def arrow(points, relation, edge):
    pts = " ".join(f"{x:g},{y:g}" for x, y in points)
    dash = ' stroke-dasharray="9 6"' if relation in ("dependency", "realization") else ""
    line = f'<polyline points="{pts}" fill="none" stroke="{INK}" stroke-width="2"{dash}/>'
    if relation in ASSOCIATIONS and any(side in edge for side in ENDS):
        first, n = association_end(points, edge.get("srcEnd", {}), relation if relation in WHOLE else None)
        last, m = association_end(points[::-1], edge.get("dstEnd", {}))
        distances = [abs(x - a) + abs(y - b) for (x, y), (a, b) in itertools.pairwise(points)]
        check(
            distances[0] >= n + 4 and distances[-1] >= m + 4 and (len(distances) > 1 or distances[0] >= n + m + 4),
            "关联端符号重叠，请增大端部线段间距",
        )
        return line + first + last
    if relation == "association":
        return line
    if relation in WHOLE:
        points = points[::-1]
        glyph = "M0 0L-12 -7 -24 0 -12 7Z"
        fill = INK if relation == "composition" else "white"
    elif relation in TRIANGLES:
        glyph, fill = "M0 0L-17 -10 -17 10Z", "white"
    else:
        glyph, fill = "M-11 -6L0 0 -11 6", "none"
    (ax, ay), (bx, by) = points[-2:]
    angle = (0 if bx > ax else 180) if ay == by else (90 if by > ay else -90)
    return (
        line + f'<path d="{glyph}" transform="translate({bx} {by}) rotate({angle})" '
        f'stroke="{INK}" stroke-width="2" stroke-linejoin="round" fill="{fill}"/>'
    )


def regions(d, boxes, canvas):
    """Composite states and vertical activity partitions have explicit ownership."""
    if "domains" not in d and "parents" not in d:
        return [], [], {}, {}
    lanes = d["type"] == "activity"
    check("boxes" in d, "复合状态与泳道需使用手工 boxes")
    for group in d["domains"]:
        check("box" in group, f"{group['id']} 需要 box")
    domains, ancestors = hierarchy(d, boxes, canvas)
    right_edges = {x + w for _, (x, _, w, _) in domains.values()} if lanes else set()
    parts, titles = [], []
    for key, (g, (x, y, w, h)) in domains.items():
        name, align = g.get("name"), g.get("align", "start")
        check(
            isinstance(name, str) and name.strip() and "\n" not in name and align in ("start", "end"),
            f"{key} 需要单行标题及 start 或 end 对齐",
        )
        tw = measure(name, 18)
        check(tw + 32 <= w, f"{key} 标题过宽")
        tx = x + 16 if align == "start" else x + w - 16
        fill = "white" if lanes or ancestors[key] else "#F5F8FC"
        if x in right_edges:
            # The left neighbor owns the shared divider, regardless of drawing order.
            border = f'<path d="M{x} {y}h{w}v{h}h{-w}" fill="none" stroke="#8294AA" stroke-width="1.6"/>'
        else:
            border = (
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{0 if lanes else 16}" '
                f'fill="{fill}" stroke="#8294AA" stroke-width="1.6"/>'
            )
        parts.append(f'<g data-domain="{escape(key)}">{border}')
        if lanes:
            parts.append(f'<rect x="{x + 1}" y="{y + 1}" width="{w - 2}" height="33" fill="#E7EEF7"/>')
            titles.append((x, y, w, 34))
        else:
            titles.append((tx if align == "start" else tx - tw, y + 5, tw, 24))
        parts.append(text(tx, y + 24, name, 18, bold=True, color=INK, anchor=align) + "</g>")
    return parts, titles, domains, ancestors


def opposite_bar_ports(first, second, bars):
    """Lines may align across the opposite faces of the same fork/join."""
    if first[2] or second[2]:
        return False
    (x1, y1, _, h1), (x2, y2, _, _) = sorted((first, second), key=lambda segment: segment[1])
    return any(
        y1 + h1 == y and y2 == y + h and x <= min(x1, x2) and max(x1, x2) <= x + w for x, y, w, h in bars
    )


def label_positions(segments, domains, width):
    """Keep the original midpoints first, then try either side of crossed boundaries."""
    ordered = sorted(segments, key=lambda s: s[2] + s[3], reverse=True)
    for split in (False, True):
        for x, y, dx, dy in ordered:
            mid = x + dx / 2 if dx else y + dy / 2
            centers = span_centers((x, y, dx, dy), domains) if split else [mid]
            for center in centers:
                for sign in (1, -1):
                    yield (center, y - sign * 24) if dx else (x + sign * (width / 2 + 14), center)


def render_behavior(d, components, width):
    keys = [k for row in d["layout"] for k in row]
    shapes = validate_semantics(d, keys)
    boxes, height = geometry(d, shapes, width)
    check(type(height) is int and 150 <= height <= 2800, "请提供 150–2800 的画布高度")
    parts, titles, domains, ancestors = regions(d, boxes, (20, 68, width - 40, height - 88))
    occupied, labels, ends = [], [], []
    bars = [boxes[k] for k in keys if shapes[k] in BARS]

    def fits(rect):
        x, y, w, h = rect
        return min(w, h) >= 0 and x >= 20 and y >= 68 and x + w <= width - 20 and y + h <= height - 20

    for k, box in boxes.items():
        check(fits(box) and not any(overlap(box, o, 12) for o in occupied), f"{k} 越界或节点重叠")
        occupied.append(box)
        parts.append(node(k, components[k], shapes[k], box, d))

    occupied.extend(titles)
    ports = automatic_ports(d["links"], boxes, shapes)
    for index, e in enumerate(d["links"]):
        a, b = e["src"], e["dst"]
        name = f"{a} → {b}"
        pts = path(e, boxes, shapes, ports, index)
        for k, i, j in ((a, 0, 1), (b, -1, -2)):
            if shapes[k] in BARS:
                check(
                    port(pts[i], pts[j], boxes[k], shapes[k]),
                    f"{name} 须垂直进出同步条 {k} 的上边或下边，距两端至少 12",
                )
            else:
                check(port(pts[i], pts[j], boxes[k], shapes[k]), f"{name} 的端点须垂直进出正确图元边界")
        segs = []
        for i, ((x, y), (u, v)) in enumerate(itertools.pairwise(pts)):
            seg = min(x, u), min(y, v), abs(x - u), abs(y - v)
            check((x == u) != (y == v) and fits(seg), f"{name} 需要画布内正交线段")
            for key, (_, bound) in domains.items():
                if key in ancestors[a] and key in ancestors[b]:
                    check(inside(seg, bound) and clear_border(seg, bound), f"{name} 不应穿出 {key} 边界")
                elif d["type"] == "state" and key not in ancestors[a] and key not in ancestors[b]:
                    check(not overlap(seg, bound), f"{name} 不应穿过无关复合状态 {key}")
                elif overlap(seg, bound):
                    left, top, w, h = bound
                    check(
                        min(abs(x - left), abs(x - left - w)) >= 6
                        if x == u
                        else min(abs(y - top), abs(y - top - h)) >= 6,
                        f"{name} 与 {key} 边框重合",
                    )
            if i:
                check((x == u) != (segs[-1][2] == 0), f"{name} 删除共线折点")
            ignore = {a if i == 0 else None, b if i == len(pts) - 2 else None}
            check(
                not any(overlap(seg, n, 12) for k, n in boxes.items() if k not in ignore)
                and not any(overlap(seg, n, 20) for n in titles + segs[:-1])
                and not any(
                    overlap(seg, n, 20) and not opposite_bar_ports(seg, n, bars)
                    for n in occupied[len(boxes) + len(titles) :]
                ),
                f"{name} 穿过节点、标题或其他连线，请调整 points",
            )
            segs.append(seg)
        relation = class_relation(e) if d["type"] == "class" else "flow"
        check(
            sum(segs[-1][2:]) >= (22 if relation in TRIANGLES else 14)
            and (relation not in WHOLE or sum(segs[0][2:]) >= 28),
            f"{name} 端部线段过短",
        )
        occupied.extend(segs)
        parts.append(arrow(pts, relation, e))
        for side, path_points in (("srcEnd", pts), ("dstEnd", pts[::-1])):
            if side in e:
                ends.append((path_points, e[side]))
        title = e.get("label", "")
        if e.get("guard"):
            title += f" [{e['guard']}]"
        if e.get("effect"):
            title += f" / {e['effect']}"
        if title.strip():
            owners = set(ancestors.get(a, [])) | set(ancestors.get(b, []))
            labels.append((title.strip(), segs, e.get("labelAt"), owners))
        else:
            check("labelAt" not in e, f"{name} 无标签，删除 labelAt")

    for points, end in ends:
        parts.append(end_labels(points, end, occupied, fits))
    for title, segs, manual, owners in labels:
        w, h = measure(title, 17) + 8, 24
        options = [coords(manual, 2)] if manual is not None else label_positions(segs, domains, w)
        for cx, cy in options:
            rect = cx - w / 2, cy - h / 2, w, h
            if (
                fits(rect)
                and not any(overlap(rect, other, 10) for other in occupied)
                and all(
                    clear_border(rect, box) if key in owners else not overlap(rect, box)
                    for key, (_, box) in domains.items()
                )
            ):
                occupied.append(rect)
                parts.append(text(cx, cy + 6, title, 17, color=INK))
                break
        else:
            raise ValueError(f"标签 {title} 无可用空间，请指定 labelAt 或调整布局")
    return height, "\n".join(parts)

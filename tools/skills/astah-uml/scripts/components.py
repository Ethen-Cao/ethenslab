"""Orthogonal UML component views with explicit deployment boundaries."""

from common import COLORS, ORIGINS, edge, escape, measure, text
from layout import coords, domain_extent, hierarchy, inside, positions, raised, touch
from routing import delegation_marker, place_labels, route_all
from semantics import DOMAIN_TYPES, EXTENSIONS

INK = "#334155"
DOMAIN_TAGS = {"process": "OSProcess", "os": "executionEnvironment"}
STEREOTYPES = {
    "usage": "use",
    "deployment": "deploy",
    "manifestation": "manifest",
    "flow": "flow",
    **{name: name for name in EXTENSIONS},
}


def lines(value, w, size, field, limit=2):
    rows = value.split("\n")
    if len(rows) > limit or any(not s.strip() or measure(s, size) > w for s in rows):
        raise ValueError(f"{field} 文字过长或有空行，请明确换行、扩宽或缩短文字")
    return rows


def panel(box, fill, stroke, raised=False, *, dashed=False):
    x, y, w, h = box
    dash = ' stroke-dasharray="8 5"' if dashed else ""
    extra = ""
    if raised:
        extra = (
            f'<path d="M{x} {y}l6 -6h{w}l-6 6Z" fill="#E8EDF3" stroke="{stroke}"/>'
            f'<path d="M{x + w} {y}l6 -6v{h}l-6 6Z" fill="#CBD5E1" stroke="{stroke}"/>'
        )
    return (
        f'<g stroke-width="1.6" stroke-linejoin="round">{extra}'
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{stroke}"{dash}/></g>'
    )


def component(k, value, box, detail, symbol):
    x, y, w, h = box
    name, desc, origin = value
    fill, stroke = ORIGINS[origin]
    is_node = symbol == "node"
    if symbol not in ("component", "artifact", "node", "interface", "part"):
        raise ValueError(f"{k} 组件类型不受支持")
    parts = [f'<g data-node="{escape(k)}">', panel(box, fill, stroke, is_node)]
    if symbol == "artifact":
        parts.append(
            f'<path transform="translate({x + w - 29} {y + 9})" d="M0 0H11L18 7V22H0Z M11 0V7H18" '
            f'fill="white" stroke="{stroke}" stroke-width="1.6"/>'
        )
    elif symbol == "interface":
        parts.append(
            f'<circle cx="{x + w - 19}" cy="{y + 19}" r="8" fill="white" stroke="{stroke}" stroke-width="2"/>'
        )
    elif symbol == "component":
        parts.append(
            f'<path transform="translate({x + w - 30} {y + 9})" stroke="{stroke}" stroke-width="1.5" '
            'fill="white" d="M5 0H21V20H5Z M0 4H9V8H0Z M0 12H9V16H0Z" fill-rule="evenodd"/>'
        )
    margin = 24 if is_node or symbol == "part" else 72
    rows = [(s, 22) for s in lines(name, w - margin, 22, k)]
    rows += [(s, 18) for s in lines(desc, w - 20, 18, k)]
    if detail:
        rows += [(s, 17) for s in lines(detail, w - 20, 17, k, 3)]
    height = sum(size + 7 for _, size in rows)
    if height + 8 > h:
        raise ValueError(f"{k} 高度不足，至少需要 {height + 8}")
    top = y + (h - height) / 2
    for s, size in rows:
        parts.append(
            text(
                x + w / 2,
                top + size + 1,
                s,
                size,
                bold=size == 22,
                color="#0F172A" if size == 22 else INK,
            )
        )
        top += size + 7
    return "".join(parts) + "</g>"


def note(item, box):
    x, y, w, h = box
    rows = lines(item["title"], w - 46, 18, "批注标题", 1) + lines(item["text"], w - 28, 17, "批注", 7)
    if len(rows) * 24 + 14 > h:
        raise ValueError("批注高度不足")
    return (
        f'<g stroke="#94A3B8" fill="#F8FAFC" stroke-width="1.5">'
        f'<path d="M{x} {y}h{w - 18}l18 18v{h - 18}h-{w}Z"/>'
        f'<path d="M{x + w - 18} {y}v18h18" fill="#E2E8F0"/></g>'
        + "".join(
            text(
                x + 14,
                y + (h - 24 * len(rows)) / 2 + i * 24 + 18,
                s,
                17 if i else 18,
                bold=not i,
                color=INK,
                anchor="start",
            )
            for i, s in enumerate(rows)
        )
    )


def boundary_interface(points, role):
    """Draw the external contract along the outward normal of the first port."""
    x, y = points[0]
    angle, _ = delegation_marker(points)
    icon = (
        '<path d="M6 0H22"/><circle cx="32" cy="0" r="10" fill="white"/>'
        if role == "provided"
        else '<path d="M6 0H26 M42 -16a16 16 0 0 0 0 32"/>'
    )
    return f'<g data-port-role="{role}" transform="translate({x:g} {y:g}) rotate({angle})">{icon}</g>'


def structural_edge(points, link, ports):
    """Assembly joins complementary ports. Delegation joins like ports across a boundary."""
    relation = link["relation"]
    (x, y), (u, v) = points[-2:]
    angle = (0 if u > x else 180) if y == v else (90 if v > y else -90)
    if relation == "assembly":
        length = abs(x - u) + abs(y - v)
        mid = length / 2
        # Arrow anchors clear the outline by one pixel. A port must straddle it.
        return (
            f'<g transform="translate({x:g} {y:g}) rotate({angle})" stroke="#304D70" '
            'stroke-width="2" fill="white" stroke-linejoin="round">'
            f'<path d="M5 0H{mid - 16:g} M{mid + 10:g} 0H{length - 5:g}" fill="none"/>'
            f'<rect x="-7" y="-6" width="12" height="12"/>'
            f'<rect x="{length - 5:g}" y="-6" width="12" height="12"/>'
            f'<path d="M{mid:g} -16a16 16 0 0 0 0 32" fill="none"/>'
            f'<circle cx="{mid:g}" cy="0" r="10"/></g>'
        )
    pts = " ".join(f"{a:g},{b:g}" for a, b in points)
    if relation == "delegation":
        interface = boundary_interface(points, ports[link["srcPort"]]["role"])
        terminals = "".join(
            f'<rect x="{a - 6:g}" y="{b - 6:g}" width="12" height="12" fill="white"/>'
            for a, b in (points[0], points[-1])
        )
        return (
            '<g data-connector="delegation" stroke="#304D70" stroke-width="2" '
            f'fill="none" stroke-linejoin="round"><polyline points="{pts}"/>{interface}{terminals}</g>'
        )
    dash = "" if relation in ("association", "dataFlow") else ' stroke-dasharray="8 5"'
    head = ""
    if relation != "association":
        tip = "M-15 -8L0 0 -15 8Z" if relation == "realization" else "M-11 -6L0 0 -11 6"
        head = f'<path d="{tip}" fill="white" transform="translate({u:g} {v:g}) rotate({angle})"/>'
    return (
        f'<g stroke="#40556F" stroke-width="2" fill="none" stroke-linejoin="round">'
        f'<polyline points="{pts}"{dash}/>{head}</g>'
    )


def render_components(d, components, width):
    keys = [k for row in d["layout"] for k in row]
    links = []
    for e in d["links"]:
        extra = STEREOTYPES.get(e.get("relation"))
        links.append(dict(e, label=f"«{extra}» {e['label']}") if extra else e)
    boxes, height = positions({**d, "links": links}, width, components)
    canvas = (20, 66, width - 40, height - 86)
    domains, ancestry = hierarchy(d, boxes, canvas)
    symbols = d.get("symbols", {})
    nodes = {k for k in keys if symbols.get(k) == "node"}
    parts, occupied = [], []

    def reserve(rect, who):
        if not inside(rect, canvas) or min(rect[2:]) <= 0 or any(touch(rect, r) for r in occupied):
            raise ValueError(f"{who} 越界或与其他内容重叠")
        occupied.append(rect)

    for key, (g, box) in domains.items():
        x, y, w, _h = box
        kind = g.get("type", "node")
        if kind not in DOMAIN_TYPES:
            raise ValueError("未知容器类型")
        tag = DOMAIN_TAGS.get(kind, kind)
        name = g["name"] if kind in ("node", "layer") else f"«{tag}»  " + g["name"]
        align = g.get("align", "start")
        tw = measure(name, 18)
        if align not in ("start", "middle", "end") or "\n" in name or tw + 28 > w:
            raise ValueError(f"{key} 容器标题过长或对齐方式错误")
        tx = {"start": x + 14, "middle": x + w / 2, "end": x + w - 14}[align]
        left = {"start": tx, "middle": tx - tw / 2, "end": tx - tw}[align]
        reserve((left, y + 8, tw, 24), name)
        neutral = "#F5F8FC" if len(ancestry[key]) % 2 == 0 else "#FFFFFF"
        parts.extend(
            [
                f'<g data-domain="{escape(key)}">',
                panel(box, neutral, "#8999AD", domain_extent(g, box) != box, dashed=kind == "thread"),
                text(tx, y + 27, name, 18, bold=True, color=INK, anchor=align),
                "</g>",
            ]
        )
    for item in d.get("notes", []):
        box = coords(item["box"], 4, "note")
        if any(touch(box, domain_extent(g, b)) and not inside(box, b) for g, b in domains.values()):
            raise ValueError("批注不能压住部署边界")
        reserve(box, "批注")
        parts.append(note(item, box))
    for k in keys:
        box = boxes[k]
        reserve(raised(box) if k in nodes else box, k)
        parts.append(
            component(k, components[k], box, d.get("details", {}).get(k), symbols.get(k, "component"))
        )

    # Boundary ports share the routing coordinate space, but not the list of
    # solid obstacles. A delegation must be able to enter its owning component.
    endpoints = {**boxes, **{key: box for key, (_, box) in domains.items()}}
    paths = route_all(links, endpoints, nodes, occupied, domains, ancestry, canvas)
    labels = place_labels(links, paths, endpoints, occupied, domains, ancestry, canvas)
    for e, (points, _), (x, y, rows) in zip(links, paths, labels):
        relation = e.get("relation")
        parts.append(structural_edge(points, e, d.get("ports", {})) if relation else edge(points, e))
        color = INK if relation else COLORS[e["kind"]]
        parts.extend(
            text(x, y + 6 + (j - (len(rows) - 1) / 2) * 23, s, 18, color=color)
            for j, s in enumerate(rows)
        )
    return height, "\n".join(parts)

"""Finite orthogonal search with deterministic variable ordering and backtracking."""

import itertools

from common import measure
from layout import allocate, coords, domain_extent, inside, touch

# One pixel of connector clearance is already consumed by each node's outline.
_OUTLINE = 1
_ASSEMBLY_GAP = 70
_DELEGATION_LENGTH = 43
_DELEGATION_RADIUS = 17


def _port(p, q, box, is_node):
    x, y, w, h = box
    a, b = p
    u, v = q
    if x + 10 <= a <= x + w - 10 and a == u:
        if b == y and v < b:
            return a, b - (_OUTLINE + (6 if is_node else 0))
        if b == y + h and v > b:
            return a, b + _OUTLINE
    if y + 10 <= b <= y + h - 10 and b == v:
        if a == x and u < a:
            return a - _OUTLINE, b
        if a == x + w and u > a:
            return a + (_OUTLINE + (6 if is_node else 0)), b
    raise ValueError("端点需在相应节点边缘，距角至少 10，垂直进出")


def _routes(i, e, ports, boxes, canvas):
    if "points" in e:
        if not isinstance(e["points"], list) or len(e["points"]) < 2:
            raise ValueError("points 至少需要两个端点")
        yield [coords(p, 2, "points") for p in e["points"]]
        return
    start = ports[e["src"], i]
    end = ports[e["dst"], i]
    x, y = start
    u, v = end
    if x == u or y == v:
        yield [start, end]
    _a, b, _w, h = boxes[e["src"]]
    vertical = y in (b, b + h)
    if x != u and y != v:
        for fraction in (0.5, 0.3, 0.7, 0.18, 0.82, 0.4, 0.6, 0.24, 0.76):
            if vertical:
                mid = round(y + (v - y) * fraction)
                yield [start, (x, mid), (u, mid), end]
            else:
                mid = round(x + (u - x) * fraction)
                yield [start, (mid, y), (mid, v), end]
    # A long dependency can skirt a row or column of unrelated nodes.
    if vertical and abs(v - y) > 115:
        sign = 1 if v > y else -1
        for lane in [canvas[0] + 9, canvas[0] + canvas[2] - 9]:
            for pad in [36, 20, 54]:
                p, q = y + pad * sign, v - pad * sign
                if lane not in (x, u):
                    yield [start, (x, p), (lane, p), (lane, q), (u, q), end]
    if not vertical and abs(u - x) > 80:
        sign = 1 if u > x else -1
        for lane in (min(y, v) - 80, max(y, v) + 80, canvas[1] + 8, canvas[1] + canvas[3] - 8):
            if lane not in (y, v):
                yield [
                    start,
                    (x + 22 * sign, y),
                    (x + 22 * sign, lane),
                    (u - 22 * sign, lane),
                    (u - 22 * sign, v),
                    end,
                ]


def _bounds(points, e, canvas):
    rects = []
    for j, ((x, y), (u, v)) in enumerate(itertools.pairwise(points)):
        seg = min(x, u), min(y, v), abs(x - u), abs(y - v)
        if (x == u) == (y == v) or (j and (x == u) == (rects[-1][2] == 0)):
            raise ValueError("折点不得重复、斜向、共线或折返")
        # Two forward legs joined by a short lateral step cannot intersect.
        # Keep clearance checks for backtracking and all earlier legs.
        earlier = rects[:-1]
        if j >= 2:
            (a, b), (c, f) = points[j - 2 : j]
            if (c - a) * (u - x) + (f - b) * (v - y) > 0:
                earlier = rects[:-2]
        if any(touch(seg, r, 2) for r in earlier):
            return None
        rects.append(seg)
    relation = e.get("relation")
    if relation == "assembly":
        if len(rects) != 1 or sum(rects[0][2:]) + 2 * _OUTLINE < _ASSEMBLY_GAP:
            return None
        x, y, w, h = rects[0]
        rects.append((x + w / 2 - 17, y + h / 2 - 17, 34, 34))
        for (a, b), (u, v) in (points, points[::-1]):
            # Centre each square on its owner's outline.
            dx = (a > u) - (a < u)
            dy = (b > v) - (b < v)
            rects.append((a + dx - 6, b + dy - 6, 12, 12))
    elif relation == "delegation":
        if sum(rects[0][2:]) < 16 or sum(rects[-1][2:]) < 16:
            return None
        for a, b in (points[0], points[-1]):
            rects.append((a - 6, b - 6, 12, 12))
        if any(touch(rects[-2], r) for r in rects[1:-2]) or any(touch(rects[-1], r) for r in rects[:-3]):
            return None
    elif relation != "association":
        length = 36 if e.get("blocked") else 17 if relation == "realization" else 14
        if sum(rects[-1][2:]) < length:
            return None
        (x, y), (u, v) = points[-2:]
        radius = 10 if e.get("blocked") else 8 if relation == "realization" else 6
        # Check the entire arrow and optional obstruction, not just its centreline.
        rects.append(
            (u - radius, min(v, v + length * (1 if y > v else -1)), radius * 2, length)
            if x == u
            else (min(u, u + length * (1 if x > u else -1)), v - radius, length, radius * 2)
        )
        if any(touch(rects[-1], old, 2) for old in rects[:-3]):
            return None
    return rects if all(inside(rect, canvas) for rect in rects) else None


def span_centers(segment, domains):
    """Return midpoints along a split horizontal or vertical segment, longest span first."""
    x, y, dx, dy = segment
    start, end = (x, x + dx) if dx else (y, y + dy)
    cuts = {start, end}
    for group, bound in domains.values():
        # A projected face occupies the strip between the inner and outer edges.
        for left, top, width, height in (bound, domain_extent(group, bound)):
            if dx and top <= y <= top + height:
                cuts.update((left, left + width))
            if dy and left <= x <= left + width:
                cuts.update((top, top + height))
    ordered = sorted(p for p in cuts if start <= p <= end)
    if len(ordered) == 2:
        return []
    spans = sorted(itertools.pairwise(ordered), key=lambda pair: pair[1] - pair[0], reverse=True)
    return [(a + b) / 2 for a, b in spans]


def _locations(segments, w, h, e, boxes, split_domains=None):
    if "labelAt" in e:
        yield coords(e["labelAt"], 2, "labelAt")
        return
    for x, y, dx, dy in sorted(segments, key=lambda s: s[2] + s[3], reverse=True):
        gap = 24 if e.get("relation") == "assembly" else 12
        centers = [x + dx / 2] if dx else [y + dy * t for t in (0.5, 0.32, 0.68, 0.2, 0.8)]
        if split_domains:
            extra = span_centers((x, y, dx, dy), split_domains)
            centers += [p for p in extra if p not in centers]
        for side in (1, -1):
            if dx:
                # Opposing calls on two parallel ports need labels on the outside.
                _, top, _, height = boxes[e["src"]]
                sign = -side if y < top + height / 2 else side
                for cx in centers:
                    yield cx, y + sign * (h / 2 + gap)
            else:
                # Mirror parallel labels about the component axis, including
                # automatically spaced ports with no explicit offset.
                left, _, width, _ = boxes[e["src"]]
                sign = -side if x < left + width / 2 else side
                for cy in centers:
                    yield x + sign * (w / 2 + gap), cy
        # A long label can sit above or below the hosts of a short assembly.
        if dx and e.get("relation") == "assembly":
            src, dst = boxes[e["src"]], boxes[e["dst"]]
            yield x + dx / 2, max(src[1] + src[3], dst[1] + dst[3]) + h / 2 + 10
            yield x + dx / 2, min(src[1], dst[1]) - h / 2 - 10


def _solve(options, clearance, attempts):
    # Most constrained connector first. Equal cases use stable semantic order.
    order = sorted(range(len(options)), key=lambda i: (len(options[i]), i))
    chosen = [None] * len(order)

    def visit(pos, taken):
        if pos == len(order):
            return True
        i = order[pos]
        for val, rects in options[i]:
            if attempts[0] <= 0:
                return False
            attempts[0] -= 1
            if any(touch(a, b, clearance) for a in rects for b in taken):
                continue
            chosen[i] = (val, rects)
            if visit(pos + 1, taken + rects):
                return True
        return False

    return chosen if visit(0, []) else None


def _region(edge, domains, ancestry, canvas):
    """Both connector and label must stay in their nearest common host."""
    if not domains:
        return canvas, []
    src, dst = ancestry[edge["src"]], ancestry[edge["dst"]]
    if edge.get("relation") == "delegation":
        src = [edge["src"], *src]
    allowed = set(src + dst)
    excluded = [domain_extent(g, b) for key, (g, b) in domains.items() if key not in allowed]
    common = next((key for key in src if key in dst), None)
    if common is not None:
        x, y, w, h = domains[common][1]
        canvas = (x + 4, y + 4, w - 8, h - 8)
    return canvas, excluded


def delegation_marker(points):
    """Rotate the external interface away from the first, inward connector leg."""
    (x, y), (u, v) = points[:2]
    length, radius = _DELEGATION_LENGTH, _DELEGATION_RADIUS
    if x == u:
        return (90 if y > v else -90), (x - radius, y if y > v else y - length, 2 * radius, length)
    return (0 if x > u else 180), (x if x > u else x - length, y - radius, length, 2 * radius)


def _delegation(points, edge, boxes, obstacles, domains, ancestry, canvas):
    """Connect the inside of a boundary port to the outside of a part port."""
    src, dst = edge["src"], edge["dst"]
    outer, part = boxes[src], boxes[dst]
    (x, y), (a, b) = points[:2]
    # Check the mirrored direction at the boundary. Keep both port centers
    # exactly on the unshifted edges, unlike ordinary arrow tips.
    _port((x, y), (2 * x - a, 2 * y - b), outer, False)
    _port(points[-1], points[-2], part, False)
    left, top, width, height = outer
    interior = left + 4, top + 4, width - 8, height - 8
    if any(not inside((*p, 0, 0), interior) for p in points[1:]):
        return None
    _, marker = delegation_marker(points)
    if (
        not inside(marker, canvas)
        or any(
            not inside(marker, (x + 4, y + 4, w - 8, h - 8))
            for x, y, w, h in (domains[k][1] for k in ancestry[src])
        )
        or any(touch(marker, obj, 1) for obj in obstacles)
    ):
        raise ValueError(f"{src} 委托端口外侧需预留 {_DELEGATION_LENGTH} 的接口空间，并避开其他图元")
    rects = _bounds(points, edge, canvas)
    if rects is None or not inside(rects[-1], interior):
        return None
    if any(not inside(rects[-2], domains[k][1]) for k in ancestry[src]):
        return None
    # The part's own port square and last perpendicular segment touch it.
    for obj in obstacles:
        if obj == part:
            check = rects[:-3] + [rects[-2]]
        else:
            check = rects
        if any(touch(r, obj, 1) for r in check):
            return None
    rects.append(marker)
    return rects


def route_all(links, boxes, nodes, occupied, domains, ancestry, canvas):
    ports = allocate(links, boxes)
    options = []
    for i, e in enumerate(links):
        src, dst = e["src"], e["dst"]
        region, forbidden = _region(e, domains, ancestry, canvas)
        obstacles = occupied + forbidden
        choices = []
        for points in _routes(i, e, ports, boxes, region):
            if e.get("relation") == "delegation":
                rects = _delegation(points, e, boxes, obstacles, domains, ancestry, canvas)
                if rects is not None:
                    choices.append((points, rects))
                continue
            for j, k, node in ((0, 1, src), (-1, -2, dst)):
                points[j] = _port(points[j], points[k], boxes[node], node in nodes)
            rects = _bounds(points, e, region)
            if rects is None:
                continue
            check = rects[:-2] if e.get("relation") == "assembly" else rects
            if any(touch(a, b, 1) for a in check for b in obstacles):
                continue
            choices.append((points, rects))
        if not choices:
            reason = (
                f"装配线需直连，含立体外沿的两框净距至少 {_ASSEMBLY_GAP}"
                if e.get("relation") == "assembly"
                else "请检查端口、折点及箭头空间"
            )
            raise ValueError(f"{src} → {dst} 无可用路径，{reason}，并检查部署边界")
        options.append(choices)
    paths = _solve(options, 4, [60000])
    if paths is None:
        raise ValueError("布线冲突，请错开端口、增大间距或指定正交折点")
    return paths


def place_labels(links, paths, boxes, occupied, domains, ancestry, canvas):
    taken = occupied + [r for _, rects in paths for r in rects]

    def candidates(e, path, split_domains):
        points, rects = path
        region, forbidden = _region(e, domains, ancestry, canvas)
        rows = e["label"].split("\n")
        if len(rows) > 2 or any(not row.strip() for row in rows):
            raise ValueError("连线标签限一至两行")
        w, h = max(measure(s, 18) for s in rows) + 4, 23 * len(rows)
        choices = []
        for x, y in _locations(rects[: len(points) - 1], w, h, e, boxes, split_domains):
            box = x - w / 2, y - h / 2, w, h
            if (
                inside(box, region)
                and not any(touch(box, r) for r in forbidden)
                and not any(touch(box, r) for r in taken)
                and all(
                    inside(box, bound) or not touch(box, domain_extent(g, bound))
                    for g, bound in domains.values()
                )
            ):
                choices.append(((x, y, rows), [box]))
        return choices

    # Extra choices change the solver's variable ordering. Keep all successful
    # layouts stable and spend only the remaining search budget on split spans.
    attempts = [15000]
    for split_domains in (None, domains):
        options = [candidates(e, path, split_domains) for e, path in zip(links, paths)]
        result = _solve(options, 4, attempts)
        if result is not None:
            return [val for val, _ in result]
        if not domains or not attempts[0]:
            break
    for e, choices in zip(links, options):
        if not choices:
            raise ValueError(f"{e['label']} 标签越界或冲突，请调整 labelAt")
    raise ValueError("连线标签冲突，请增加留白或指定 labelAt")

"""Node positions, deployment containment and port allocation."""

from collections import Counter, defaultdict
from math import ceil

from common import measure

# Only deployment nodes have projecting top and right faces. Runtime scopes
# (processes and threads) still own their contents, but occupy a flat rectangle.
NODE_DOMAINS = {"node", "device", "executionEnvironment", "vm", "os"}


def coords(seq, n, field):
    if not isinstance(seq, list) or len(seq) != n or any(type(v) != int for v in seq):
        raise ValueError(f"{field} 需要 {n} 个整数坐标")
    return tuple(seq)


def inside(a, b):
    x, y, w, h = a
    u, v, r, s = b
    return u <= x and v <= y and x + w <= u + r and y + h <= v + s


def touch(a, b, pad=4):
    x, y, w, h = a
    u, v, r, s = b
    return x + w + pad > u and u + r + pad > x and y + h + pad > v and v + s + pad > y


def raised(box):
    x, y, w, h = box
    return x, y - 6, w + 6, h + 6


def domain_extent(group, box):
    """The projected top and right sides belong to a three-dimensional boundary."""
    return raised(box) if group.get("type", "node") in NODE_DOMAINS else box


def positions(d, width, components=None):
    rows = d["layout"]
    keys = [k for row in rows for k in row]
    if "boxes" in d:
        if set(d["boxes"]) != set(keys):
            raise ValueError("boxes 必须与 layout 的组件键完全匹配")
        boxes = {k: coords(d["boxes"][k], 4, k) for k in keys}
        height = d.get("height")
        if type(height) != int or not 150 <= height <= 3000:
            raise ValueError("手动画布 height 需为 150–3000 的整数")
        return boxes, height
    if any(k in d for k in ("domains", "notes", "height")):
        raise ValueError("设置域、批注或高度时需填写 boxes")
    automatic = not any("points" in e or "offset" in e for e in d["links"])
    boxes = {}
    y = 86
    for row in rows:
        stride = (width - 96) / len(row)
        # Account for the rendered label, including its UML keyword. On a row
        # of two nodes keep a full interface connector clear of either face.
        space = 56
        for edge in d["links"]:
            if edge["src"] not in row or edge["dst"] not in row:
                continue
            if edge.get("relation") == "assembly":
                space = max(space, 80)
            if "labelAt" not in edge:
                label_width = max(measure(s, 18) for s in edge["label"].split("\n"))
                space = max(space, ceil(label_width) + 20)
        w = min(510, int(stride) - space)
        if w < 105:
            raise ValueError("每行节点过多，请加宽或拆图")
        # Widths dictated by different label lengths must not shift a shared axis
        # by half a pixel. Keep integer boxes symmetric about each column centre.
        if automatic:
            w += w % 2
        for j, k in enumerate(row):
            mid = 48 + (j + 0.5) * stride
            left = round(mid) - w // 2 if automatic else round(mid - w / 2)
            boxes[k] = (left, y, w, 98)
        count = sum((e.get("src") in row or e.get("dst") in row) for e in d["links"])
        y += 98 + max(112, min(216, count * 19))
    if automatic and components:
        _align_parallel(d, boxes, components)
    return boxes, max(y + h for _, y, _, h in boxes.values()) + 36


def _align_parallel(d, boxes, components):
    """Match the pitch of centred parallel links without displacing individual endpoints."""
    counts, pairs, balance = Counter(), Counter(), Counter()
    centers = {key: x + w / 2 for key, (x, _, w, _) in boxes.items()}
    for edge in d["links"]:
        a, b = sorted((edge["src"], edge["dst"]), key=lambda k: boxes[k][1])
        if boxes[a][1] != boxes[b][1]:
            counts[a, "S"] += 1
            counts[b, "N"] += 1
            pairs[a, b] += 1
            side = (centers[b] > centers[a]) - (centers[b] < centers[a])
            balance[a, "S"] += side
            balance[b, "N"] -= side

    def fits(key, width):
        name, desc, _ = components[key]
        margin = 24 if d.get("symbols", {}).get(key) in ("node", "part") else 72
        rows = [(name, 22, margin), (desc, 18, 20), (d.get("details", {}).get(key, ""), 17, 20)]
        return width >= 105 and all(
            measure(row, size) + padding <= width
            for value, size, padding in rows
            for row in value.split("\n")
        )

    locked = set()
    for (a, b), n in sorted(pairs.items()):
        if n < 2 or a in locked or b in locked:
            continue
        if centers[a] != centers[b] or balance[a, "S"] or balance[b, "N"]:
            continue
        w, v = boxes[a][2], boxes[b][2]
        m, k = counts[a, "S"] + 1, counts[b, "N"] + 1
        if w * k == v * m or (m - k) % 2:
            continue
        # Keep integer, centred boxes. Do not shrink through text or icons.
        pitch = min(w // m, v // k)
        if m % 2:
            pitch -= pitch % 2
        if fits(a, m * pitch) and fits(b, k * pitch):
            for key, new_width in ((a, m * pitch), (b, k * pitch)):
                left, top, old_width, height = boxes[key]
                boxes[key] = (left + (old_width - new_width) // 2, top, new_width, height)
                locked.add(key)


def hierarchy(d, boxes, canvas):
    """Use geometry only for legacy, flat domains. Never infer a new deployment silently."""
    domains = {}
    owners = {}
    legacy = not any("id" in g or "parent" in g for g in d.get("domains", [])) and "parents" not in d
    for i, g in enumerate(d.get("domains", [])):
        key = str(i) if legacy else g.get("id")
        if not isinstance(key, str) or not key.strip() or key in domains or key in boxes:
            raise ValueError("域 id 需非空且全图唯一")
        box = coords(g["box"], 4, "domain")
        if min(box[2:]) < 40 or not inside(domain_extent(g, box), canvas):
            raise ValueError(f"{key} 部署边界越界")
        domains[key] = (g, box)
        owners[key] = g.get("parent")
    lanes = {
        k: (y, h) for k, (g, (_, y, _, h)) in domains.items()
        if d.get("type") == "activity" and g.get("type") == "lane"
    }
    if len(set(lanes.values())) > 1:
        raise ValueError("垂直泳道应上下对齐")
    owners.update(d.get("parents", {}))
    symbols = d.get("symbols", {})
    footprints = {k: raised(box) if symbols.get(k) == "node" else box for k, box in boxes.items()}
    if legacy:
        for k, box in footprints.items():
            for group, (_, bound) in domains.items():
                if inside(box, bound):
                    owners[k] = group
    ancestry = {}
    for key in list(domains) + list(boxes):
        chain = []
        parent = owners.get(key)
        while parent is not None:
            if parent not in domains or parent in chain or parent == key:
                raise ValueError(f"{key} 父域缺失或循环嵌套")
            chain.append(parent)
            parent = owners.get(parent)
        ancestry[key] = chain
    for key, chain in ancestry.items():
        box = domain_extent(*domains[key]) if key in domains else footprints[key]
        for group, (g, bound) in domains.items():
            if group == key:
                continue
            if group in chain:
                x, y, w, h = bound
                if not inside(box, (x + 5, y + 35, w - 10, h - 40)):
                    raise ValueError(f"{key} 应完整位于 {group} 的标题下方")
            elif key not in ancestry[group] and touch(box, domain_extent(g, bound)):
                if key in lanes and group in lanes and chain == ancestry[group]:
                    # Adjacent lanes may share exactly one vertical side. Keep normal
                    # clearance for nodes, other domains and nonzero gaps.
                    if box[0] + box[2] == bound[0] or bound[0] + bound[2] == box[0]:
                        continue
                raise ValueError(f"{key} 与非所属域 {group} 重叠")
    ordered = sorted(domains, key=lambda k: len(ancestry[k]))
    return {key: domains[key] for key in ordered}, ancestry


def _pin(points, index, box):
    """Count a manual endpoint on its actual face, even if the route bends."""
    if not isinstance(points, list) or len(points) < 2:
        raise ValueError("points 至少需要两个端点")
    a, b = coords(points[index], 2, "points")
    x, y, w, h = box
    if b in (y, y + h):
        return ("N" if b == y else "S"), a - x
    if a in (x, x + w):
        return ("W" if a == x else "E"), b - y
    raise ValueError("端点需在相应节点边缘")


def allocate(links, boxes):
    """Distribute incoming and outgoing connections together on each physical face."""
    neighbors = defaultdict(list)
    pins = defaultdict(list)
    ports = {}
    for i, edge in enumerate(links):
        src, dst = edge["src"], edge["dst"]
        for key, other, end in ((src, dst, 0), (dst, src, -1)):
            if "points" in edge:
                if "offset" in edge:
                    raise ValueError("手工坐标和 offset 不能同时使用")
                face, pinned = _pin(edge["points"], end, boxes[key])
                pins[key, face].append(pinned)
                continue
            x, y, w, h = boxes[key]
            a, b, c, f = boxes[other]
            if b >= y + h or b + f <= y:
                face = "S" if b >= y + h else "N"
                span, center = w, a + c / 2
            else:
                face = "E" if a >= x + w else "W"
                span, center = h, b + f / 2
            if "offset" in edge:
                if abs(edge["offset"]) > span / 2 - 12:
                    raise ValueError(f"{key} 端口越界")
                pos = span / 2 + edge["offset"]
                pins[key, face].append(pos)
                ports[key, i] = _on_face(boxes[key], face, pos)
            else:
                # Use the same order at both ends, regardless of arrow direction.
                rank = {"register": 0, "callback": 2}.get(edge.get("relation"), 1)
                neighbors[key, face].append((center, other, rank, i))

    for (key, face), group in neighbors.items():
        box = boxes[key]
        span = box[2] if face in "NS" else box[3]
        fixed = pins[key, face]
        n = len(group) + len(fixed)
        slots = [span * j / (n + 1) for j in range(1, n + 1)]
        # A fixed anchor takes the nearest slot. Never move a hand-drawn path.
        for pos in sorted(fixed):
            slots.remove(min(slots, key=lambda v: abs(v - pos)))
        for (_, _, _, i), pos in zip(sorted(group), slots):
            if min(pos, span - pos) < 10:
                raise ValueError(f"{key} 端口过密，请加长组件边或拆图")
            ports[key, i] = _on_face(box, face, pos)
    return ports


def _on_face(box, face, pos):
    x, y, w, h = box
    if face in "NS":
        return x + pos, y + (h if face == "S" else 0)
    return x + (w if face == "E" else 0), y + pos

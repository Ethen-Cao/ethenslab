"""Render ordered UML interactions or evidence-annotated incident traces."""

from collections import defaultdict

from common import ORIGINS, edge, escape, measure, text

INK = "#334155"
SELF_DROP = 30
TYPES = {"sync", "async", "reply", "self", "create", "destroy", "lost", "found"}


def _check(s, size, limit, field):
    if not isinstance(s, str) or not s.strip() or "\n" in s or measure(s, size) > limit:
        raise ValueError(f"{field} 需要宽度不超过 {int(limit)} 的单行文字")


def _lines(s, limit, field):
    lines = s.split("\n")
    if len(lines) == 1 and limit < measure(s, 18) <= 2 * limit:
        for i in sorted(range(1, len(s)), key=lambda j: abs(j * 2 - len(s))):
            if max(measure(s[:i], 18), measure(s[i:], 18)) <= limit:
                lines = [s[:i].rstrip(), s[i:].lstrip()]
                break
    if len(lines) > 2:
        raise ValueError(f"{field} 只接受一至两行非空文字")
    for t in lines:
        _check(t, 18, limit, field)
    return lines


def _ranges(items, count, field):
    """Assign nesting depth. Partially overlapping intervals cannot form frames."""
    if not isinstance(items, list):
        raise TypeError(f"{field} 需为数组")
    for item in items:
        if (
            not isinstance(item, dict)
            or type(item.get("start")) is not int
            or type(item.get("end")) is not int
            or not 1 <= item["start"] <= item["end"] <= count
        ):
            raise ValueError(f"{field} 需要 1 ≤ start ≤ end ≤ 消息条数")
    stack = []
    for item in sorted(items, key=lambda f: (f["start"], -f["end"])):
        a, b = item["start"], item["end"]
        while stack and stack[-1]["end"] < a:
            stack.pop()
        if stack:
            outer = stack[-1]
            if (
                b > outer["end"]
                or (a, b) == (outer["start"], outer["end"])
                or any(a < op["start"] <= b for op in outer.get("operands", []))
            ):
                raise ValueError(f"{field} 区间重复、交叉或跨越操作数边界")
        yield item, len(stack)
        stack.append(item)


def _scope(fragment, enclosing, links):
    """A rectangular fragment can only cover adjacent lifelines in display order."""
    covered = fragment.get("covered", enclosing)
    if not isinstance(covered, list) or not covered or covered[0] not in enclosing:
        raise ValueError("covered 应为所在范围内的非空生命线键数组")
    first = enclosing.index(covered[0])
    if covered != enclosing[first : first + len(covered)]:
        raise ValueError("covered 须按 layout 连续排列且位于父片段内")
    if fragment["type"] == "break" and covered != enclosing:
        raise ValueError("break 须覆盖所在片段的全部生命线")
    for i in range(fragment["start"] - 1, fragment["end"]):
        if any(links[i][k] not in covered for k in ("src", "dst", "lane") if k in links[i]):
            raise ValueError(f"片段 covered 未包含第 {i + 1} 条消息或注记的生命线")
    return covered


def _operator(f):
    """Loop repetition bounds are part of the operator, separate from its guard."""
    if "min" not in f and "max" not in f:
        return f["type"]
    low, high = f.get("min"), f.get("max")
    if f["type"] != "loop" or type(low) is not int or low < 0:
        raise ValueError("仅 loop 可指定次数，min 须为非负整数")
    if "max" not in f:
        return f"loop ({low})"
    if high != "*" and (type(high) is not int or high < low):
        raise ValueError("loop 的 max 须为 * 或不小于 min 的整数")
    return f"loop ({low}, {high})"


def _fragments(items, links, lanes, *, strict=False):
    starts, cuts, stops = defaultdict(list), {}, defaultdict(list)
    scopes = [lanes]
    for f, depth in _ranges(items, len(links), "fragments"):
        a, b, kind = f["start"], f["end"], f.get("type")
        if kind not in ("alt", "opt", "loop", "par", "break", "ref"):
            raise ValueError("片段支持 alt、opt、loop、par、break、ref")
        covered = _scope(f, scopes[depth], links)
        scopes[depth + 1 :] = [covered]
        f = dict(f, covered=covered, operator=_operator(f))
        ops = f.get("operands", [])
        if not isinstance(ops, list) or bool(ops) != (kind in ("alt", "par")):
            raise ValueError("仅 alt、par 需要在 operands 中列出后续分支")
        if kind == "ref":
            msg = links[a - 1]
            if (
                a != b
                or msg["kind"] != "注记"
                or any(k in msg for k in ("status", "lane"))
                or "guard" in f
            ):
                raise ValueError("ref 仅能引用一条无状态、无泳道的注记")
        elif kind not in ("par", "loop") and not f.get("guard"):
            raise ValueError(f"{kind} 缺少首个 guard")
        previous = a
        for op in ops:
            if (
                not isinstance(op, dict)
                or type(op.get("start")) is not int
                or not previous < op["start"] <= b
                or (kind == "alt" and not op.get("guard"))
            ):
                raise ValueError(f"{kind} 分支需要递增的 start，alt 还需 guard")
            previous = op["start"]
            cuts[previous] = (depth, op.get("guard", ""))
        for entry in [f, *ops]:
            if "guard" in entry:
                guard = entry["guard"]
                if not isinstance(guard, str) or not guard.strip() or "\n" in guard:
                    raise ValueError("guard 需要非空单行文字")
                if strict and guard.strip().startswith("[") and guard.strip().endswith("]"):
                    raise ValueError("guard 不要重复填写方括号")
        starts[a].append((depth, f))
        stops[b].insert(0, (depth, f))
    return starts, cuts, stops


def effective_fragments(d):
    """Compare the resolved coverage, including inheritance from a parent."""
    starts, _, _ = _fragments(d["fragments"], d["links"], d["layout"])
    return [
        {key: value for key, value in fragment.items() if key != "operator"}
        for start in sorted(starts)
        for _, fragment in starts[start]
    ]


def message_type(link):
    if link.get("kind") == "注记":
        return "note"
    return link.get("messageType", "reply" if link.get("kind") == "反馈" else "sync")


def _check_activation_scope(act, fragments):
    """An activation may surround a fragment or stay inside one operand."""
    first, last = act["start"], act["end"]
    for fragment in fragments:
        a, b = fragment["start"], fragment["end"]
        if last < a or first > b or (first < a and b < last):
            continue
        if not (a <= first <= last <= b) or any(
            first < op["start"] <= last for op in fragment.get("operands", [])
        ):
            raise ValueError(f"{act['lane']} 的激活条 {first}–{last} 跨越片段边界或分支，请拆分")


def validate_semantics(d, keys):
    """Validate lifetimes and interaction intervals independently of SVG coordinates."""
    links = d["links"]
    standard = d.get("mode") == "standard"
    if len(keys) < 2:
        raise ValueError("时序图至少需要两个参与者")
    fragments = _fragments(d.get("fragments", []), links, keys, strict=d.get("conformance") == "strict")
    if not standard and (d.get("activations") or d.get("fragments")):
        raise ValueError("UML 片段和激活条请使用 standard")
    born, died, active, types = {}, {}, defaultdict(dict), []
    for i, msg in enumerate(links, 1):
        if msg["kind"] == "注记":
            if "messageType" in msg:
                raise ValueError("注记不能同时是 UML 消息")
            types.append("note")
            continue
        kind = message_type(msg) if standard else msg.get("messageType")
        if standard and (msg.get("basis") == "推测" or msg.get("blocked")):
            raise ValueError("推测、阻断属于调查模式")
        a, b = msg.get("src"), msg.get("dst")
        if (
            (kind not in TYPES and (standard or kind is not None))
            or (a == b and kind not in ("sync", "async", "self"))
            or (a != b and kind == "self")
            or (a is not None if kind == "found" else a not in keys)
            or (b is not None if kind == "lost" else b not in keys)
        ):
            raise ValueError(f"第 {i} 条消息的 messageType 与端点不符")
        if kind in ("create", "destroy"):
            events = born if kind == "create" else died
            if b in events:
                raise ValueError(f"{b} 重复 {kind}")
            events[b] = i
        types.append(kind)
    for i, msg in enumerate(links, 1):
        for key in ("src", "dst", "lane"):
            lane = msg.get(key)
            if lane is not None and not born.get(lane, 0) <= i <= died.get(lane, len(links)):
                raise ValueError(f"第 {i} 条消息中的 {lane} 超出生命周期")
    bars = defaultdict(list)
    for act in d.get("activations", []):
        if not isinstance(act, dict) or act.get("lane") not in keys:
            raise ValueError("激活条需要有效的 lane")
        bars[act["lane"]].append(act)
    for lane, items in bars.items():
        for act, depth in _ranges(items, len(links), "activations"):
            _check_activation_scope(act, d.get("fragments", []))
            for i in (act["start"], act["end"]):
                if lane not in (links[i - 1].get("src"), links[i - 1].get("dst")):
                    raise ValueError(f"{lane} 激活条端点未参与第 {i} 条消息")
            for i in range(act["start"], act["end"] + 1):
                active[i][lane] = depth
    return types, born, died, active, bars, fragments


def _message(x, u, y, kind, bend=0):
    """Standard UML notation. Dashed reply lines carry no evidence meaning."""
    direction = 1 if u > x else -1
    stem = f"M{x} {y}H{u}"
    if bend:
        direction = -1 if bend > 0 else 1
        stem = f"M{x} {y}h{bend}v{SELF_DROP}H{u}"
        y += SELF_DROP
    dash = ' stroke-dasharray="8 5"' if kind in ("reply", "create") else ""
    fill = INK if kind in ("sync", "self", "destroy") else "none"
    tip = f"M{u - direction * 11} {y - 6}L{u} {y}l{-direction * 11} 6"
    extra = ""
    if kind in ("lost", "found"):
        extra = f'<circle cx="{u if kind == "lost" else x}" cy="{y}" r="6" fill="{INK}"/>'
    if kind == "destroy":
        cross = u + direction * 11
        extra = f'<path d="M{cross - 10} {y - 10}l20 20m0 -20l-20 20" stroke-width="2.5"/>'
    return (
        f'<g data-message="{kind}" stroke="{INK}" fill="none" stroke-width="1.9">'
        f'<path d="{stem}"{dash}/><path d="{tip}" fill="{fill}"/>{extra}</g>'
    )


def render_sequence(d, components, width=1080):
    lanes, links = d["layout"], d["links"]
    if not 2 <= len(lanes) <= 9 or not 760 <= width <= 1800:
        raise ValueError("时序图需要 2–9 个参与者，宽度 760–1800")
    standard = d.get("mode") == "standard"
    clock = d.get("timeLabel", "")
    times = [clock] + [e.get("when", "") for e in links]
    column = max((measure(t, 16) + 24 for t in times if t), default=0)
    left, right = 22 + round(column), width - 22
    if column > width * 0.32:
        raise ValueError("时序图时间列过宽，请精简 timeLabel 或 when")
    step = (right - left) / len(lanes)
    xs = {key: round(left + (i + 0.5) * step) for i, key in enumerate(lanes)}
    types, born, died, active, bars, fragments = validate_semantics(d, lanes)
    starts, cuts, stops = fragments
    parts, lifelines, headers = [], [], []
    received, opened = {}, {}
    box_width = int(step) - 16

    def participant(key, top, width=box_width):
        x = xs[key]
        name, desc, origin = components[key]
        fill, stroke = ORIGINS[origin]
        labels = [name]
        if measure(name, 19) > width - 18 and " : " in name:
            role, classifier = name.split(" : ", 1)
            labels = [role, ": " + classifier]
        for line in labels:
            _check(line, 19, width - 18, f"{key} 名称")
        _check(desc, 16, width - 18, f"{key} 功能")
        headers.append(
            f'<rect data-node="{escape(key)}" x="{x - width / 2}" y="{top}" width="{width}" '
            f'height="68" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
        )
        for j, line in enumerate(labels):
            headers.append(text(x, top + (28 if len(labels) == 1 else 20 + 21 * j), line, 19, bold=True))
        headers.append(text(x, top + (53 if len(labels) == 1 else 61), desc, 16, color=INK))

    def guard_label(x, y, guard, limit):
        if guard:
            label = f"[{guard}]"
            _check(label, 17, limit, "guard")
            parts.append(
                f'<rect x="{x - 5}" y="{y + 2}" width="{measure(label, 17) + 10}" height="28" fill="white"/>'
            )
            parts.append(text(x, y + 22, label, 17, anchor="start", color=INK))

    if clock:
        _check(clock, 16, column - 12, "timeLabel")
        parts.append(text(22 + column / 2, 111, clock, 16, bold=True))
    for key in lanes:
        if key not in born:
            participant(key, 72)
    y = 154
    for i, (msg, kind) in enumerate(zip(links, types), 1):
        if i in cuts:
            depth, guard = cuts[i]
            _, l, r = opened[depth]
            parts.append(
                f'<path d="M{l} {y}H{r}" stroke="#64748B" stroke-dasharray="8 5"/>'
            )
            guard_label(l + 18, y, guard, r - l - 36)
            y += 34 if guard else 14
        if msg.get("phase"):
            _, l, r = opened[len(opened) - 1] if opened else (0, 22, width - 22)
            _check(msg["phase"], 18, r - l - 34, "phase")
            parts.append(f'<rect x="{l}" y="{y}" width="{r - l}" height="36" fill="#EAF0F7"/>')
            parts.append(text(l + 14, y + 25, msg["phase"], 18, bold=True, anchor="start"))
            y += 45
        for depth, f in starts[i]:
            op = f["type"]
            first = lanes.index(f["covered"][0])
            x = round(left + step * first) + 12 * depth
            end = round(left + step * (first + len(f["covered"]))) - 12 * depth
            w = end - x
            if step / 2 - 12 * depth < 30:
                raise ValueError("片段嵌套过深，请拆图或增加画布宽度")
            opened[depth] = y, x, end
            tab = max(81, round(measure(f["operator"], 17)) + 34)
            if tab + 6 > w:
                raise ValueError(f"{op} 标题过宽，请加宽画布")
            if op == "ref":
                parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="40" fill="white"/>')
            parts.append(
                f'<path data-fragment="{op}" d="M{x} {y}h{tab}v20l-12 10h-{tab - 12}Z" '
                'fill="#F1F5F9" stroke="#506176" stroke-width="1.5"/>'
            )
            parts.append(text(x + (tab - 12) / 2, y + 21, f["operator"], 17, bold=True))
            guard = f.get("guard", "")
            if guard and measure(f"[{guard}]", 17) > w - tab - 29:
                y += 34
                guard_label(x + 14, y, guard, w - 28)
            else:
                guard_label(x + tab + 18, y, guard, w - tab - 29)
            y += 39
        _, l, r = opened[len(opened) - 1] if opened else (0, left, right)
        a, b, align, color = l + 8, r - 8, "middle", "#0F172A"
        note = kind == "note"
        same_lane = not note and msg.get("src") == msg.get("dst")
        label = msg["label"]
        if note and msg.get("status"):
            label = msg["status"] + " · " + label
        if note and not standard and msg.get("basis"):
            label = msg["basis"] + " · " + label
        if note and msg.get("lane"):
            x = xs[msg["lane"]]
            if x <= (l + r) / 2:
                a, align = x + 18, "start"
            else:
                b, align = x - 18, "end"
        if not note:
            src, dst = msg.get("src"), msg.get("dst")
            x, u = xs.get(src), xs.get(dst)
            if kind == "found":
                x = u + round(step * 0.38) * (1 if u < (l + r) / 2 else -1)
            elif kind == "lost":
                u = x + round(step * 0.38) * (1 if x < (l + r) / 2 else -1)
            direction = 1 if u > x else -1
            sender = active[i].get(src, -1)
            if same_lane:
                # A new invocation starts at the receive event, after the bend.
                # At the send event only the enclosing activations are present.
                sender = sum(act["start"] < i <= act["end"] for act in bars[src]) - 1
                direction = 1 if active[i].get(src, 0) > 0 or x <= (l + r) / 2 else -1
                if r - l > step + 1:
                    a, b = (x + 18, r - 8) if direction > 0 else (l + 8, x - 18)
            if sender >= 0:
                x += 7 * sender + direction * 7
            if kind == "create":
                head_width = min(box_width, 2 * (min(u - l, r - u) - 6))
                u -= direction * head_width / 2
            elif kind == "destroy":
                u -= direction * 11
            elif dst in active[i]:
                u += 7 * active[i][dst] + (direction if same_lane else -direction) * 7
            if not same_lane and (u - x) * direction < 22:
                raise ValueError("消息过短，请调整激活条或加宽画布")
            if min(x, u) < l + 4 or max(x, u) > r - 4:
                raise ValueError("消息超出片段范围，请加宽画布")
        lines = [] if kind == "reply" and not label.strip() else _lines(label, b - a - 28, f"第 {i} 条消息")
        w = max((measure(t, 18) for t in lines), default=0) + 20
        h = 24 * len(lines) + 12
        cy = y + h / 2
        if msg.get("when"):
            _check(msg["when"], 16, column - 12, "when")
            parts.append(text(22 + column / 2, cy + 6, msg["when"], 16, color="#475569"))
        if starts[i] and starts[i][-1][1]["type"] == "ref":
            tx = (a + b) / 2
            parts.append(f'<rect x="{l}" y="{y}" width="{r - l}" height="{h + 16}" fill="white"/>')
        elif note:
            color = "#92400E" if msg.get("status") or msg.get("basis") == "推测" else "#1D4E89"
            if msg.get("lane"):
                parts.append(f'<circle cx="{x}" cy="{cy}" r="6" fill="{color}"/>')
                a, b = (a, a + w + 8) if align == "start" else (b - w - 8, b)
            parts.append(
                f'<path d="M{a} {y}H{b - 10}l10 10V{y + h}H{a}Z M{b - 10} {y}v10h10" '
                'fill="#F8FAFC" stroke="#94A3B8" stroke-width="1.2"/>'
            )
            tx = (a + b) / 2 if align == "middle" else (a + 10 if align == "start" else b - 16)
        else:
            tx = max(a + w / 2, min((x + u) / 2, b - w / 2))
            if lines:
                parts.append(f'<rect x="{tx - w / 2}" y="{y}" width="{w}" height="{h}" fill="#FFFFFF"/>')
            arrow_y = y + h + (46 if kind == "create" else 7)
            received[i] = arrow_y + (SELF_DROP if same_lane else 0)
            if kind == "create":
                participant(dst, arrow_y - 34, head_width)
            if kind:
                bend = 0
                if same_lane:
                    span = min(40, (r - x if direction > 0 else x - l) - 8)
                    if span - direction * (u - x) < 18:
                        raise ValueError("自消息折返空间不足，请加宽画布")
                    bend = direction * span
                parts.append(_message(x, u, arrow_y, kind, bend))
            else:
                parts.append(edge([(x, arrow_y), (u, arrow_y)], msg))
        for j, line in enumerate(lines):
            parts.append(text(tx, y + 25 + j * 24, line, 18, color=color, anchor=align))
        y += h + {"note": 16, "create": 100}.get(kind, 29) + (SELF_DROP if same_lane else 0)
        for depth, f in stops[i]:
            top, x, end = opened.pop(depth)
            parts.append(
                f'<rect data-scope="{f["type"]}" x="{x}" y="{top}" width="{end - x}" '
                f'height="{y - top}" fill="none" stroke="#506176" stroke-width="1.6"/>'
            )
            y += 14
    if y > 3000:
        raise ValueError("时序图过长，请分图")
    for k, x in xs.items():
        start = received[born[k]] + 34 if k in born else 140
        end = received[died[k]] if k in died else y
        lifelines.append(
            f'<path d="M{x} {start}V{end}" stroke="#94A3B8" stroke-width="1.5" stroke-dasharray="6 5"/>'
        )
        for item, depth in _ranges(bars[k], len(links), "activations"):
            first, last = item["start"], item["end"]
            top = max(start, received[first])
            bottom = min(end, received[last] + 12)
            if bottom <= top:
                raise ValueError("激活条需要在对象存活期间")
            lifelines.append(
                f'<rect data-activation="{escape(k)}" x="{x + 7 * depth - 7}" y="{top}" '
                f'width="14" height="{bottom - top}" stroke="#475569" fill="#E2E8F0" stroke-width="1.4"/>'
            )
    return y + 22, "\n".join(lifelines + headers + parts)

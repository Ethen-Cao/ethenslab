"""Aligned time intervals. Elapsed, busy and concurrent time have different meanings."""

from collections import defaultdict
from decimal import Decimal

from drawing import Canvas, check, fields, label, measure
from layouts.metrics import TIME_UNITS, chart_header, chart_info, fmt, number


def overlaps(events):
    """Union of intervals with at least two active lanes, counting each instant once."""
    result = []
    active = 0
    for time, change in sorted(events.items()):
        if active < 2 <= active + change:
            start = time
        if active >= 2 > active + change:
            result.append((start, time))
        active += change
    return result


def parse_group(group, index):
    fields(group, "label lanes", "label lanes")
    key, lanes = f"groups[{index}]", group["lanes"]
    check(isinstance(lanes, list) and 1 <= len(lanes) <= 6, f"{key}.lanes: supply 1..6 lanes")
    times, resources, rows = defaultdict(int), defaultdict(list), {}
    for i, lane in enumerate(lanes):
        fields(lane, "label spans", "label spans")
        location = f"{key}.lanes[{i}]"
        name, spans = label(lane["label"]).strip(), lane["spans"]
        check(name not in rows, f"{location}.label: duplicate lane {name}")
        check(isinstance(spans, list) and 1 <= len(spans) <= 12, f"{location}.spans: supply 1..12 intervals")
        rows[name] = []
        for j, span in enumerate(spans):
            fields(span, "label start end resource", "label start end")
            at = f"{location}.spans[{j}]"
            a, b = number(span["start"], at + ".start"), number(span["end"], at + ".end")
            check(a < b, f"{at}: end must be later than start")
            check(not j or a >= rows[name][-1][1], f"{at}: spans must be ordered and cannot overlap in one lane")
            if "resource" in span:
                resource = label(span["resource"]).strip()
                resources[resource].append((a, b, at))
            rows[name].append((a, b, label(span["label"])))
            times[a] += 1
            times[b] -= 1
    # Groups are alternative runs. Within one run, a resource is exclusive on [start, end).
    for resource, jobs in resources.items():
        jobs.sort()
        for first, second in zip(jobs, jobs[1:]):
            check(second[0] >= first[1], f"{second[2]}: {resource} already in use by {first[2]}")
    return rows, min(times), max(times), overlaps(times)


def tick_values(model, low, high):
    if "ticks" not in model:
        return [low + (high - low) * i / 4 for i in range(5)]
    raw = model["ticks"]
    check(isinstance(raw, list) and 2 <= len(raw) <= 9, "ticks: supply 2..9 timestamps")
    ticks = [number(x, f"ticks[{i}]") for i, x in enumerate(raw)]
    check(all(a < b for a, b in zip(ticks, ticks[1:])), "ticks: timestamps must increase")
    check(ticks[0] <= low and ticks[-1] >= high, "ticks: range must contain all intervals")
    return ticks


def render(model, tokens):
    lang, unit = chart_info(model, tokens, "groups", "ticks")
    check(unit in TIME_UNITS, "unit: intervals require a time unit")
    items = model["groups"]
    check(isinstance(items, list) and 1 <= len(items) <= 4, "groups: supply 1..4 runs")
    groups = {}
    for i, group in enumerate(items):
        result = parse_group(group, i)
        name = label(group["label"]).strip()
        check(name not in groups, f"groups[{i}].label: duplicate group name")
        groups[name] = result
    starts = min(start for _, start, _, _ in groups.values())
    stops = max(stop for _, _, stop, _ in groups.values())
    ticks = tick_values(model, starts, stops)
    check(ticks[-1] > ticks[0], "ticks: rescale your time units")
    node, note, focus = tokens["node"], tokens["note"], tokens["focus"]
    lanes = dict.fromkeys(lane for rows, *_ in groups.values() for lane in rows)
    group_w = max(measure(s, node, 700) for s in groups)
    lane_w = max(measure(s, note) for s in lanes)
    stamp_w = max(measure(f"{fmt(stop-start)} {unit}", focus, 700, True)
                  for _, start, stop, _ in groups.values())
    axis, elapsed, concurrent = (("时间", "总历时", "重叠") if lang == "zh" else ("Time", "Elapsed", "Overlap"))
    xmin = max(144, 72 + group_w + lane_w, 56 + measure(f"{axis} ({unit})", note))
    xmax = min(800, tokens["width"] - 64 - stamp_w)
    check(xmax - xmin >= 448, "shorten group and lane labels or rescale time units")

    def x(at):
        return round(xmin + (xmax - xmin) * float((at - ticks[0]) / (ticks[-1] - ticks[0])), 3)

    # Stable lane fills and one shared scale make differences comparable across runs.
    accent = {name: i % 2 == 1 for i, name in enumerate(lanes)}
    height = 136 + sum(52 * len(rows) + 40 + (60 if overlap else 0)
                       for rows, _, _, overlap in groups.values())
    c = Canvas(model, tokens, tokens["width"], height)
    colors = c.colors
    chart_header(c, model, lang)
    c.text(24, 132, f"{axis} ({unit})", note, colors["secondary"], anchor="start")
    total_x = (xmax + c.w) / 2
    c.text(total_x, 132, elapsed, note, colors["secondary"])
    for time in ticks:
        c.text(x(time), 132, fmt(time), note, colors["secondary"], mono=True)
    y = 156
    for i, (name, (rows, start, stop, overlap)) in enumerate(groups.items()):
        cy = y + len(rows) * 26 - 4
        duration = sum((b - a for a, b in overlap), Decimal(0))
        g = c.group(data_elapsed=fmt(stop-start), data_overlap=fmt(duration))
        if i:
            c.path(f"M24 {y-24}H{c.w-24}", colors["border"], 1.5)
        c.text(24, cy + 7, name, node, weight=700, anchor="start", parent=g)
        c.text(total_x, cy + 7, f"{fmt(stop-start)} {unit}", focus, colors["primaryText"],
               700, parent=g, mono=True, room=c.w-xmax-24)
        for time in ticks:
            c.path(f"M{x(time)} {y-6}v{52*len(rows)+4}", colors["border"], 1.5).set("stroke-dasharray", "4 5")
        for lane, spans in rows.items():
            fg, bg = (("canvas", "primaryText") if accent[lane] else ("ink", "primarySurface"))
            outline = colors["primaryText" if accent[lane] else "connector"]
            c.text(xmin - 18, y + 29, lane, note, colors["secondary"], anchor="end", parent=g)
            for j, (a, b, caption) in enumerate(spans):
                left, right = x(a), x(b)
                check(measure(caption, node, 600) + 14 <= right - left,
                      f"{name}/{lane}/{caption}: interval too short for its label")
                if j and spans[j-1][1] < a:
                    check(left - x(spans[j-1][1]) >= 3, f"{name}/{lane}: time gap too narrow to show")
                rect = c.rect(left, y, round(right-left, 3), 44, colors[bg], outline, 4, 1, g)
                rect.set("data-start", fmt(a))
                rect.set("data-end", fmt(b))
                if j and spans[j-1][1] == a:
                    c.path(f"M{left} {y+1}v42", colors["canvas"], 2)
                c.text((left+right)/2, y+29, caption, node, colors[fg], 600, parent=g,
                       bg=colors[bg], room=round(right-left-14, 3))
            y += 52
        if overlap:
            for a, b in overlap:
                check(x(b) - x(a) >= 2, f"{name}: overlap too narrow to show")
                c.path(f"M{x(a)} {y+3}v10H{x(b)}v-10", colors["primaryText"], 2.5, edge=True)
            middle = (x(overlap[0][0]) + x(overlap[-1][1])) / 2
            caption = concurrent if len(overlap) == 1 else ("重叠合计" if lang == "zh" else "Total overlap")
            c.text(middle, y+43, f"{caption} {fmt(duration)} {unit}", note, colors["primaryText"], 600)
            y += 60
        y += 40
    return c.finish()

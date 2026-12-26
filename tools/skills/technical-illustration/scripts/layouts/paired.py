"""Independent before/after comparisons with a common zero-based scale."""

from drawing import Canvas, check, fields, label, measure
from layouts.metrics import chart_header, chart_info, fmt, number


def difference(before, after, unit):
    """Give an absolute difference when the starting value cannot be a divisor."""
    delta = after - before
    sign = "−" if delta < 0 else "+" if delta > 0 else ""
    if before == 0:
        return f"Δ {sign}{fmt(delta)} {unit}"
    magnitude = abs(delta) * 100 / before
    if magnitude != 0 and f"{magnitude:.1f}" == "0.0":
        return ("↓" if delta < 0 else "↑") + " <0.1%"
    return f"{sign}{magnitude:.1f}%"


def render(model, tokens):
    lang, unit = chart_info(model, tokens, "beforeLabel afterLabel direction pairs")
    before_label = label(model["beforeLabel"]).strip()
    after_label = label(model["afterLabel"]).strip()
    check(before_label != after_label, "beforeLabel and afterLabel must differ")
    direction = label(model["direction"])
    check(direction in ("lower", "higher"), "direction: expected lower or higher")
    node, note, focus = tokens["node"], tokens["note"], tokens["focus"]
    items = model["pairs"]
    check(isinstance(items, list) and 1 <= len(items) <= 6, "pairs: supply 1..6 comparisons")
    pairs = {}
    for i, item in enumerate(items):
        fields(item, "label before after", "label before after")
        name = label(item["label"]).strip()
        check(name not in pairs, f"pairs[{i}].label: duplicate name")
        pairs[name] = (number(item["before"], f"pairs[{i}].before"),
                       number(item["after"], f"pairs[{i}].after"))
    values = [v for pair in pairs.values() for v in pair]
    maximum = max(values)
    # Wide rows accommodate long labels or engineering units. Never change scale by row.
    left = 40 + max(measure(txt, note, 500) for txt in (before_label, after_label))
    right = 40 + max(measure(f"{fmt(v)} {unit}", note, 600, True) for v in values)
    heading = max(measure(name, focus, 700) + measure(difference(a, b, unit), focus+4, 700, True) + 68
                  for name, (a, b) in pairs.items())
    columns = 2 if len(pairs) % 2 == 0 and max(left + 176 + right, heading) <= 444 else 1
    width = 444 if columns == 2 else 912
    check(max(left + 176 + right, heading) <= width, "shorten labels or rescale units")
    bar_length = width - left - right
    bottom = 96 + len(pairs) // columns * 224
    c = Canvas(model, tokens, tokens["width"], bottom + 84)
    colors = c.colors
    chart_header(c, model, lang)
    for i, (name, (before, after)) in enumerate(pairs.items()):
        x, y = 24 + (i % columns) * 468, 116 + (i // columns) * 224
        g = c.group(data_before=fmt(before), data_after=fmt(after))
        bg = colors["surface"]
        c.rect(x, y, width, 204, bg, r=tokens["radius"], parent=g)
        c.text(x+22, y+44, name, focus, weight=700, anchor="start", parent=g, bg=bg)
        c.text(x+width-22, y+44, difference(before, after, unit),
               focus+4, colors["primaryText"], 700, "end", g, bg=bg, mono=True)
        for j, (phase, value) in enumerate(((before_label, before), (after_label, after))):
            cy = y + 92 + j * 62
            c.text(x+22, cy+6, phase, note, colors["secondary"], 500, "start", g,
                   bg=bg, room=left-30)
            c.rect(x+left, cy-12, bar_length, 24, colors["primarySurface"], r=4, parent=g)
            if value:
                actual = round(bar_length * float(value / maximum), 3)
                check(actual >= 2, f"pairs[{i}]: value too small on the shared scale")
                color = colors["primaryText" if j else "connector"]
                c.rect(x+left, cy-12, actual, 24, color, r=4, parent=g).set("data-value", fmt(value))
            c.text(x+width-22, cy+6, f"{fmt(value)} {unit}", note, colors["ink"],
                   600, "end", g, bg=bg, mono=True, room=right-30)

    limits = f"0–{fmt(maximum)} {unit}" if maximum else f"0 {unit}"
    zero = any(a == 0 for a, _ in pairs.values())
    if lang == "zh":
        preference = "越低越好" if direction == "lower" else "越高越好"
        scale = f"共用刻度 {limits}，{preference}"
        rule = f"变化率以同组的「{before_label}」为基准。" + ("基准为零时，Δ 只表示绝对变化量。" if zero else "")
    else:
        scale = f"Common scale {limits} · {direction.capitalize()} is better"
        rule = f"Change uses each group's {before_label} as baseline." + (" Δ shows the difference if zero." if zero else "")
    c.text(24, bottom+35, scale, note, weight=500, anchor="start")
    c.text(24, bottom+66, rule, note, colors["secondary"], anchor="start")
    return c.finish()

"""Additive quantities, optional serial boundaries and an independent total budget."""

from decimal import Decimal

from drawing import Canvas, check, fields, label, measure


BASIS = {
    "zh": {"example": "示例值", "estimate": "估算值", "measured": "实测值"},
    "en": {"example": "Example", "estimate": "Estimate", "measured": "Measured"},
}
TIME_UNITS = {"ns", "µs", "μs", "us", "ms", "s", "min", "h", "纳秒", "微秒", "毫秒", "秒", "分钟", "小时"}
COMMON = "layout title description basis scope label unit "


def number(raw, where="value"):
    check(type(raw) in (int, float), f"{where}: expected a JSON number")
    value = Decimal(str(raw))
    check(value.is_finite() and value >= 0, f"{where}: expected a finite non-negative value")
    return value or Decimal(0)


def fmt(value):
    return format(value.normalize(), "f")


def chart_info(model, tokens, extra, optional=""):
    required = COMMON + extra
    fields(model, required + " language " + optional, required)
    lang = label(model.get("language", "zh"))
    check(lang in BASIS, "language must be zh or en")
    check(label(model["basis"]) in BASIS[lang], "basis must be example, estimate or measured")
    label(model["scope"])
    label(model["label"])
    unit = label(model["unit"])
    check(unit == unit.strip() and measure(unit, tokens["focus"] + 2) <= 104, "use one short unit")
    return lang, unit


def chart_header(c, model, lang, compact=False):
    """The additive chart already repeats the metric label next to its total."""
    colors, t = c.colors, c.tokens
    badge = BASIS[lang][model["basis"]]
    width = max(96, (measure(badge, t["note"], 600) + 31) // 8 * 8)
    c.rect(24, 16, width, 36, colors["primarySurface"], r=18)
    c.text(24 + width / 2, 40, badge, t["note"], colors["primaryText"], 600,
           bg=colors["primarySurface"], room=width-16)
    if not compact:
        c.text(40 + width, 42, model["label"], t["focus"] + 2, weight=700, anchor="start", room=c.w-width-64)
    x, y = (40 + width, 40) if compact else (24, 88)
    check(measure(model["scope"], t["note"]) <= c.w - x - 24, "shorten the measurement scope")
    c.text(x, y, model["scope"], t["note"], colors["secondary"], anchor="start", room=c.w-x-24)


def timeline(c, events, parts, unit, y, limit):
    check(unit in TIME_UNITS, "a timeline requires a time unit")
    check(isinstance(events, list) and len(events) == len(parts) + 1,
          "supply the start and every serial stage boundary")
    colors, t = c.colors, c.tokens
    elapsed, right = 0, 16
    # Under budget, the time axis and the budget gauge use the same scale.
    end = round(88 + 784 * float(sum(parts) / limit), 3)
    c.path(f"M88 {y} H{end}", colors["connector"], 3, edge=True)
    for i, event in enumerate(events):
        fields(event, "label at", "label at")
        name, at = label(event["label"]), number(event["at"], f"timeline[{i}].at")
        if i:
            elapsed += parts[i - 1]
        check(at == elapsed, f"timeline[{i}].at: expected {elapsed} {unit}")
        x = round(88 + 784 * float(at / limit), 3)
        stamp = f"{fmt(at)} {unit}"
        half = max(measure(name, t["node"]), measure(stamp, t["note"], mono=True)) / 2
        check(x - half >= right + 8 and x + half <= 936,
              f"{name}: timeline labels overlap or exceed the canvas")
        right = x + half
        c.circle(x, y, 7, colors["canvas"] if i == 0 else colors["primary"], colors["primary"], 3)
        c.text(x, y - 24, name, t["node"])
        c.text(x, y + 40, stamp, t["note"], colors["secondary"], mono=True)


def gauge(c, budget, total, unit, y, lang):
    """Zero-based bar with a separate marker. The component bars have their own scale."""
    colors, t = c.colors, c.tokens
    limit = max(total, budget)
    actual = round(784 * float(total / limit), 3)
    marker = round(784 * float(budget / limit), 3)
    check(min(actual, marker) >= 2, "budget and total need a comparable scale")
    exceeded = total > budget
    if lang == "en":
        key, result = "Budget", ("Over by" if exceeded else "Remaining")
    else:
        key, result = "预算", ("超出" if exceeded else "余量")
    # Keep the marker on a separate track so small margins remain legible as text.
    c.rect(88, y, 784, 16, colors["primarySurface"], r=4)
    bar = c.rect(88, y, actual, 16, colors["primaryText"], r=4)
    bar.set("data-total", fmt(total))
    marker_x = 88 + marker
    c.rect(marker_x - 3.5, y - 7, 7, 30, colors["canvas"])
    tick = c.path(f"M{marker_x} {y-7}V{y+23}", colors["ink"], 3, edge=True)
    tick.set("data-budget", fmt(budget))
    c.text(88, y + 56, f"{key}  {fmt(budget)} {unit}", t["node"], weight=500, anchor="start")
    status = f"{result}  {fmt(abs(budget-total))} {unit}"
    ink = "negative" if exceeded else "positive"
    if total == budget:
        ink = "ink"
        x = 872 - measure(status, t["node"], 600) - 24
        c.path(f"M{x} {y+36}l11 20h-22Z", colors["warning"], 2.5, edge=True)
        c.path(f"M{x} {y+43}v5m0 4v.5", colors["ink"], 2, edge=True)
    c.text(872, y + 56, status, t["node"], colors[ink], 600, "end")


def render(model, tokens):
    lang, unit = chart_info(model, tokens, "total parts", "timeline budget")
    node, note, focus = tokens["node"], tokens["note"], tokens["focus"]
    check(measure(model["label"], focus) <= 240, "shorten the metric label")
    items = model["parts"]
    check(isinstance(items, list) and 2 <= len(items) <= 6, "supply 2..6 additive parts")
    parts, notes = {}, {}
    for i, item in enumerate(items):
        fields(item, "label value note", "label value")
        name = label(item["label"]).strip()
        value = number(item["value"], f"parts[{i}].value")
        check(name not in parts and measure(name, node) <= 136, f"parts[{i}].label: duplicate or long label")
        check(value > 0 and measure(f"{fmt(value)} {unit}", node, 600, True) <= 140,
              f"parts[{i}].value: use a positive value and a suitable unit")
        parts[name] = value
        if "note" in item:
            notes[name] = label(item["note"])
            check(measure(notes[name], note) <= 552, f"parts[{i}].note: shorten the note")
    total = number(model["total"], "total")
    check(total == sum(parts.values()), "total must equal the sum of all parts in the same unit")
    budget = number(model["budget"], "budget") if "budget" in model else None
    check(budget is None or budget > 0, "budget must be positive")
    pitch = 80 if notes else 56
    height = max(184, len(parts) * pitch + 32)
    bottom = 72 + height
    gauge_y = bottom + (144 if "timeline" in model else 32)
    h = gauge_y + 84 if budget else bottom + (144 if "timeline" in model else 24)
    c = Canvas(model, tokens, tokens["width"], h)
    colors = c.colors
    chart_header(c, model, lang, compact=True)
    bg = colors["surface"]
    c.rect(24, 72, 288, height, bg, r=tokens["radius"])
    c.rect(328, 72, 608, height, colors["canvas"], colors["border"], r=tokens["radius"])
    middle = 72 + height / 2
    c.text(168, middle - 36, model["label"], focus, bg=bg, room=240)
    size = 4 * node
    unit_size = focus + 2
    while size > 56 and measure(fmt(total), size, 700) + measure(unit, unit_size) + 8 > 248:
        size -= 4
    width = measure(fmt(total), size, 700) + measure(unit, unit_size) + 8
    check(width <= 248, "total label too wide, rescale all values to a larger unit")
    c.text(168 - width / 2, middle + 52, fmt(total), size, colors["primaryText"], 700, "start", bg=bg)
    c.text(168 + width / 2, middle + 52, unit, unit_size, colors["secondary"], 400, "end", bg=bg)
    maximum = max(parts.values())
    left = 376 + max(measure(name, node) for name in parts)
    right = 888 - max(measure(f"{fmt(v)} {unit}", node, 600, True) for v in parts.values())
    for i, (name, value) in enumerate(parts.items()):
        y = middle + (2 * i - len(parts) + 1) * pitch / 2 - (14 if notes else 0)
        width = round((right - left) * float(value / maximum), 3)
        check(width >= 2, f"{name}: too small for a legible proportional bar")
        c.text(352, y + 7, name, node, anchor="start", room=left-360)
        c.rect(left, y - 12, width, 24, colors["primary"], r=4).set("data-value", fmt(value))
        c.text(912, y + 7, f"{fmt(value)} {unit}", node, colors["primaryText"], 600, "end",
               mono=True, room=904-right)
        if name in notes:
            c.text(352, y + 36, notes[name], note, colors["secondary"], anchor="start", room=552)
    if "timeline" in model:
        timeline(c, model["timeline"], list(parts.values()), unit, bottom + 72, max(total, budget or total))
    if budget:
        gauge(c, budget, total, unit, gauge_y, lang)
    return c.finish()

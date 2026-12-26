"""An additive quantity, its parts and optional serial time boundaries."""

from decimal import Decimal

from drawing import Canvas, check, fields, label, measure


BASIS = {
    "zh": {"example": "示例值", "estimate": "估算值", "measured": "实测值"},
    "en": {"example": "Example", "estimate": "Estimate", "measured": "Measured"},
}
TIME_UNITS = {"ns", "µs", "μs", "us", "ms", "s", "min", "h", "纳秒", "微秒", "毫秒", "秒", "分钟", "小时"}


def number(raw):
    check(type(raw) in (int, float), "metrics require JSON numbers")
    value = Decimal(str(raw))
    check(value.is_finite() and value >= 0, "metrics require finite non-negative numbers")
    return value


def fmt(value):
    return format(value.normalize(), "f")


def timeline(c, events, parts, unit, y):
    check(unit in TIME_UNITS, "a timeline requires a time unit")
    check(isinstance(events, list) and len(events) == len(parts) + 1,
          "supply the start and every serial stage boundary")
    colors = c.colors
    c.path(f"M88 {y} H872", colors["connector"], 3)
    total, elapsed, right = sum(parts), 0, 16
    for i, event in enumerate(events):
        fields(event, "label at", "label at")
        name, at = label(event["label"]), number(event["at"])
        if i:
            elapsed += parts[i - 1]
        check(at == elapsed, f"{name}: expected elapsed time {elapsed} {unit}")
        x = round(88 + 784 * float(at / total), 3)
        stamp = f"{fmt(at)} {unit}"
        half = max(measure(name, 20), measure(stamp, 18)) / 2
        check(x - half >= right + 8 and x + half <= 936,
              f"{name}: timeline labels overlap or exceed the canvas")
        right = x + half
        c.circle(x, y, 7, colors["canvas"] if i == 0 else colors["primary"], colors["primary"], 3)
        c.text(x, y - 24, name)
        c.text(x, y + 40, stamp, 18, colors["secondary"])


def render(model, tokens):
    required = "layout title description basis scope label unit total parts"
    fields(model, required + " timeline language", required)
    lang = label(model.get("language", "zh"))
    check(lang in BASIS, "language must be zh or en")
    basis, scope, unit = label(model["basis"]), label(model["scope"]), label(model["unit"])
    check(basis in BASIS[lang], "basis must be example, estimate or measured")
    badge = BASIS[lang][basis]
    badge_width = max(96, (measure(badge, 18) + 31) // 8 * 8)
    check(measure(scope, 18) <= 872 - badge_width, "shorten the measurement scope")
    check(unit == unit.strip() and measure(unit, 24) <= 104, "use one short unit")
    check(measure(label(model["label"]), 22) <= 240, "shorten the metric label")
    items = model["parts"]
    check(isinstance(items, list) and 2 <= len(items) <= 6, "supply 2..6 additive parts")
    parts = {}
    for item in items:
        fields(item, "label value", "label value")
        name, value = label(item["label"]).strip(), number(item["value"])
        check(name not in parts and measure(name, 20) <= 136, f"{name}: duplicate or long label")
        check(value > 0 and measure(f"{fmt(value)} {unit}", 20) <= 128,
              f"{name}: use a positive value and a suitable unit")
        parts[name] = value
    total = number(model["total"])
    check(total == sum(parts.values()), "total must equal the sum of all parts in the same unit")
    height = max(184, len(parts) * 56 + 32)
    bottom = 72 + height
    c = Canvas(model, tokens, tokens["width"], bottom + (144 if "timeline" in model else 24))
    colors = c.colors
    c.rect(24, 16, badge_width, 36, colors["primarySurface"], r=18)
    c.text(24 + badge_width // 2, 40, badge, 18, colors["primaryText"], 600)
    c.text(40 + badge_width, 40, scope, 18, colors["secondary"], anchor="start")
    c.rect(24, 72, 288, height, colors["surface"], r=tokens["radius"])
    c.rect(328, 72, 608, height, colors["canvas"], colors["border"], r=tokens["radius"])
    middle = 72 + height / 2
    c.text(168, middle - 36, model["label"], 22)
    size = 80
    while size > 56 and measure(fmt(total), size) + measure(unit, 24) + 8 > 248:
        size -= 4
    width = measure(fmt(total), size) + measure(unit, 24) + 8
    check(width <= 248, "total label too wide, rescale all values to a larger unit")
    c.text(168 - width / 2, middle + 52, fmt(total), size, colors["primaryText"], 700, "start")
    c.text(168 + width / 2, middle + 52, unit, 24, colors["secondary"], 400, "end")
    maximum = max(parts.values())
    left = 376 + max(measure(name, 20) for name in parts)
    right = 888 - max(measure(f"{fmt(v)} {unit}", 20) for v in parts.values())
    for i, (name, value) in enumerate(parts.items()):
        y = middle + (2 * i - len(parts) + 1) * 28
        width = round((right - left) * float(value / maximum), 3)
        check(width >= 2, f"{name}: too small for a legible proportional bar")
        c.text(352, y + 7, name, anchor="start")
        c.rect(left, y - 12, width, 24, colors["primary"], r=4)
        c.text(912, y + 7, f"{fmt(value)} {unit}", 20, colors["primaryText"], 600, "end")
    if "timeline" in model:
        timeline(c, model["timeline"], list(parts.values()), unit, bottom + 72)
    return c.finish()

"""Static SVG primitives shared by all layouts (Python 3.9+)."""

import math
import unicodedata as ud
import xml.etree.ElementTree as ET


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def fields(obj, allowed, required=()):
    def keys(items):
        return set(items.split() if isinstance(items, str) else items)

    check(isinstance(obj, dict), "expected an object")
    at = getattr(obj, "location", "$")
    missing = keys(required) - set(obj)
    if missing:
        raise ValueError(f"{at}.{min(missing)}: missing field")
    extra = set(obj) - keys(allowed)
    check(not extra, f"{at}: unknown fields {sorted(extra)}")


def label(value):
    check(
        isinstance(value, str)
        and value.strip()
        and not any(ud.category(c) in ("Cc", "Cs") for c in value),
        f"invalid label {value!r}",
    )
    return value


def element(parent, tag, **params):
    attrs = {k.replace("_", "-"): str(v) for k, v in params.items()}
    return ET.SubElement(parent, tag, attrs)


def legacy_measure(s, size):
    return math.ceil(
        size
        * sum(
            1
            if ud.east_asian_width(c) in "WF"
            else 0.32
            if c in " ijltI.,:·|/"
            else 0.9
            if c in "MW@%mw"
            else 0.72
            if c.isupper()
            else 0.59
            for c in s
        )
    )


def measure(s, size, weight=400, mono=False):
    """Conservative offline advances. Keep classic geometry independent of estimates."""
    def advance(ch):
        if ud.combining(ch):
            return 0
        if ud.east_asian_width(ch) in "WF" or ch in "—→←↔↑↓⇒⇐⇔":
            return 1
        if mono:
            return .61
        if ch in "…–":
            return .76
        if ch in " ijltI.,:·|/":
            return .34 if weight >= 600 else .32
        if ch in "MW@%mw":
            return .92
        if ch.isupper():
            return .74 if weight >= 600 else .72
        return .59
    return math.ceil(size * sum(map(advance, s)))


class Canvas:
    """All coordinates are in viewBox units. Text uses alphabetic baselines."""

    def __init__(self, model, tokens, w, h):
        self.w, self.h, self.colors = w, h, tokens["colors"]
        self.tokens = tokens
        self.labels, self.branches, self.frames = [], [], []
        self.root = ET.Element("svg", {
            "xmlns": "http://www.w3.org/2000/svg", "width": str(w), "height": str(h),
            "viewBox": f"0 0 {w} {h}", "font-family": tokens["font"], "role": "img",
            "aria-labelledby": "ti-title ti-desc", "data-layout": model["layout"],
        })
        element(self.root, "title", id="ti-title").text = label(model["title"])
        element(self.root, "desc", id="ti-desc").text = label(model["description"])
        self.rect(0, 0, w, h, self.colors["canvas"])

    def _add(self, parent, tag, **attrs):
        return element(self.root if parent is None else parent, tag, **attrs)

    def group(self, id=None, parent=None, **attrs):
        if id is not None:
            attrs["id"] = id
        return self._add(parent, "g", **attrs)

    def obstacle(self, x, y, w, h):
        self.branches.append((x, y, x+w, y+h))

    def rect(self, x, y, w, h, fill, stroke="none", r=0, sw=1, parent=None):
        if stroke != "none" and sw and w > 0 and h > 0:
            self.frames.append((x, y, x+w, y+h))
        return self._add(parent, "rect", x=x, y=y, width=w, height=h, rx=r, fill=fill,
                         stroke=stroke, stroke_width=sw)

    def path(self, d, stroke, sw=2, fill="none", parent=None, *, edge=False):
        if edge:
            from geometry import edge_boxes
            self.branches.extend(edge_boxes(d, sw / 2 + 1))
        node = self._add(parent, "path", d=d, stroke=stroke, stroke_width=sw, fill=fill,
                         stroke_linecap="round", stroke_linejoin="round")
        if edge:
            node.set("data-edge", "true")
        return node

    def circle(self, x, y, r, fill, stroke="none", sw=1, parent=None):
        return self._add(parent, "circle", cx=x, cy=y, r=r, fill=fill, stroke=stroke, stroke_width=sw)

    def branch(self, x, y, u, v, parent):
        mid = (x + u) / 2
        self.path(f"M{x} {y}C{mid:g} {y} {mid:g} {v} {u} {v}",
                  self.colors["connector"], self.tokens["link"], parent=parent)
        # The cubic is monotone on both axes. Consecutive samples bound the
        # entire span between them, including a 5-unit clearance around the line.
        a, b = x, y
        for i in range(1, 65):
            t = i / 64
            px = x + (u-x) * (1.5*t - 1.5*t*t + t**3)
            py = y + (v-y) * (3*t*t - 2*t**3)
            self.branches.append((a-5, min(b, py)-5, px+5, max(b, py)+5))
            a, b = px, py

    def text(self, x, y, s, size=20, color=None, weight=400, anchor="middle", parent=None, *, bg=None, mono=False, room=None):
        width = measure(label(s), size, weight, mono)
        left = x - {"start": 0, "middle": width/2, "end": width}[anchor]
        box = (left, y-.9*size, left+width, y+.22*size)
        check(left >= 0 and left+width <= self.w and box[1] >= 0 and box[3] <= self.h,
              f"label outside canvas: {s!r}")
        self.labels.append((s, box))
        t = self._add(parent, "text", x=x, y=y, font_size=size, text_anchor=anchor,
                      fill=color or self.colors["ink"], font_weight=weight)
        if room is not None:
            check(width <= room, f"label exceeds available width: {s!r}")
            t.set("data-room", str(room))
        if bg:
            t.set("data-bg", bg)
        if mono:
            t.set("font-family", self.tokens["mono"])
        t.text = s
        return t

    def finish(self):
        for i, (name, (x, y, u, v)) in enumerate(self.labels):
            def overlaps(box):
                return x < box[2] and u > box[0] and y < box[3] and v > box[1]

            check(not any(map(overlaps, self.branches)), f"label too close to edge or icon: {name!r}")
            for frame in self.frames:
                if overlaps(frame):
                    a, b, c, d = frame
                    check(a <= x and b <= y and c >= u and d >= v,
                          f"label crosses border: {name!r}")
            for other, box in self.labels[:i]:
                check(not overlaps(box), f"overlapping labels: {name!r}, {other!r}")
        ET.indent(self.root)
        return ET.tostring(self.root, encoding="utf-8") + b"\n", self.w, self.h

"""Panel markings aligned to prepared apertures. Coordinates stay in panel X,Z."""

from contracts import number, vec
from kit import need
from markings import outline, validate_text


def _records(s, key):
    rows = s.get(key, [])
    need(isinstance(rows, list) and len(rows) <= 128, f"invalid panel {key}")
    for row in rows:
        need(
            isinstance(row, dict) and number(row.get("height")) and 0.4 <= row["height"] <= 6,
            f"invalid {key} record or character height",
        )
        yield row


def _mate(s, key):
    need(isinstance(key, str) and key, "expected aperture mate ID")
    matches = [o["cut"] for o in s["openings"] if o.get("mate") == key]
    need(len(matches) == 1, "unknown or ambiguous print anchor")
    return matches[0][:2]


def _anchor(s, row, fields):
    if "at" in row:
        need(row.keys() == fields | {"at"} and vec(row["at"], 2), "invalid panel print position")
        return row["at"]
    need(
        row.keys() == fields | {"mate", "offset"} and vec(row["offset"], 2), "invalid panel print offset"
    )
    x, z = _mate(s, row["mate"])
    dx, dz = row["offset"]
    return x + dx, z + dz


def _stroke(row):
    thickness = row.get("stroke", 0.14)
    need(number(thickness) and 0.05 <= thickness <= 0.4, "invalid panel print stroke")
    return thickness


def _labels(s):
    for row in _records(s, "portLabels"):
        x, z = _anchor(s, row, {"height", "text"})
        validate_text(row["text"])
        yield (x, z, row["text"], row["height"]), None
    for row in _records(s, "labelGroups"):
        need(
            row.keys() - {"stroke"} == {"height", "text", "mates", "offset"}
            and vec(row["offset"], 2)
            and isinstance(row["mates"], list)
            and 2 <= len(row["mates"]) <= 64,
            "invalid label group",
        )
        points = [_mate(s, key) for key in row["mates"]]
        (left, z0), (right, z1) = min(points), max(points)
        need(len(set(row["mates"])) == len(points) and right > left, "invalid label group span")
        dx, dz = row["offset"]
        validate_text(row["text"])
        yield (
            ((left + right) / 2 + dx, (z0 + z1) / 2 + dz, row["text"], row["height"]),
            (left, right, dz, _stroke(row)),
        )


def labels(s):
    """Text anchors for interface inventory checks, excluding the pin-definition cells."""
    yield from s.get("legends", [])
    for label, _ in _labels(s):
        yield label


def _bar(x, z, w, h):
    return (
        (x - w / 2, z - h / 2),
        (x + w / 2, z - h / 2),
        (x + w / 2, z + h / 2),
        (x - w / 2, z + h / 2),
    )


def _grid(rows, cw, ch, t, h):
    """Grid cells in viewing order, with disjoint ink at line intersections."""
    width, height = cw * len(rows[0]), ch * len(rows)
    for i in range(len(rows) + 1):
        yield _bar(0, height / 2 - i * ch, width + t, t)
    for i, row in enumerate(rows):
        z = height / 2 - (i + 0.5) * ch
        for j in range(len(row) + 1):
            yield _bar(-width / 2 + j * cw, z, t, ch - t)
        for j, text in enumerate(row):
            x = (j + 0.5) * cw - width / 2
            for quad in outline(text, h):
                yield tuple((u + x, v + z) for u, v in quad)


def build(b, s, lod, check_print, occupied):
    depth = s["size"][1]
    sign = -1 if b.reverse_ink else 1

    def reserve(x, z, w, h):
        need(
            all(abs(x - u) > (w + a) / 2 or abs(z - v) > (h + c) / 2 for u, v, a, c in occupied),
            "overlapping panel markings",
        )
        check_print(x, z, w, h)

    def decal(x, z, quads):
        if lod:
            b.ink = True
            try:
                b.add("ink", (sign * x, -depth / 2 - 0.008, z), "decal", tuple(quads), "y")
            finally:
                b.ink = False

    for (x, z, text, h), group in _labels(s):
        width = 0.82 * len(text) * h
        reserve(x, z, width, 1.05 * h)
        if lod:
            decal(x, z, outline(text, h))
        if group:
            left, right, dz, t = group
            # Both bracket ends point towards their apertures. Leave the centre clear for text.
            reach = max(0.7 * h, 2 * t)
            dy = reach if dz <= 0 else -reach
            for end, direction in [(left, 1), (right, -1)]:
                span = abs(end - x) - width / 2 - 0.35 * h
                need(direction * (x - end) > 0 and span > t, "label group too narrow")
                reserve(end + direction * (span - t) / 2, z + dy / 2, span + t, reach + t)
                decal(
                    end,
                    z,
                    [
                        _bar(sign * direction * (span - t) / 2, 0, span + t, t),
                        _bar(0, dy / 2, t, reach - t),
                    ],
                )
    for table in _records(s, "pinTables"):
        keys = {"height", "cell", "rows"} | ({"stroke"} if "stroke" in table else set())
        x, z = _anchor(s, table, keys)
        rows = table["rows"]
        need(
            isinstance(rows, list)
            and 1 <= len(rows) <= 16
            and isinstance(rows[0], list)
            and 1 <= len(rows[0]) <= 32
            and all(isinstance(row, list) and len(row) == len(rows[0]) for row in rows)
            and vec(table["cell"], 2),
            "invalid pin table grid",
        )
        cw, ch = table["cell"]
        t, h = _stroke(table), table["height"]
        for row in rows:
            for text in row:
                validate_text(text)
                need(
                    0.82 * len(text) * h + t + 0.2 <= cw and 1.05 * h + t + 0.2 <= ch,
                    "pin label exceeds cell",
                )
        reserve(x, z, cw * len(rows[0]) + t, ch * len(rows) + t)
        decal(x, z, _grid(rows, cw, ch, t, h))

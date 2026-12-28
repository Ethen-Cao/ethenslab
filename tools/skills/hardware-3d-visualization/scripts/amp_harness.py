"""Amplifier harness proxy. Terminal identities only describe the visible connector face."""

from math import cos, sin, tau
from components import amp_headers
from contracts import number, vec
from kit import need, rect

MODES = ("bench", "bare", "probes", "full")
PROBES = (2, 16, 4, 18)
SAMPLES = (*range(0, 225, 2), 225)


def materials():
    colors = {
        "jacketBlack": "#15161B",
        "jacketAsh": "#303035",
        "jacketIvory": "#E5E4D8",
        "jacketRed": "#C32131",
        "jacketGreen": "#008267",
        "jacketLime": "#6CB72F",
        "jacketGold": "#E3B929",
        "jacketBlue": "#165088",
    }
    m = {key: dict(color=color, metallic=0, roughness=0.34) for key, color in colors.items()}
    m["loomTape"] = dict(
        color="#232426",
        metallic=0,
        roughness=0.64,
        finish=dict(grain=0.22, depth=0.018, spread=0.14, stretch=[1, 1, 1]),
    )
    return m


def make(parts, mode, pins):
    need(mode in MODES, "invalid amplifier mode")
    need(pins is None or mode in ("probes", "bench"), "individual leads require bench or probes")
    if mode == "bare":
        return []
    return _loom(parts, mode, PROBES if pins is None else pins)


def _clip(b, diameter, lod):
    # The crimp terminates at the end plane of the blade. Flattened box, rolled
    # seam, short neck, two compressed bands. No speculative pin engagement.
    slim = diameter < 1.6
    width = 1.89 if slim else 2.40
    b.extrude(
        "nickel", (0, -1.14, 0), [rect(width, 1.19, r=0.19), rect(width - 0.32, 0.87, r=0.105)], 2.28
    )
    for side in (-1, 1):
        b.box(
            "silver",
            (side * (width * 0.25 + 0.025), -1.27, 0.645),
            (width * 0.5 - 0.09, 1.84, 0.10),
            0.07,
            0.022,
        )
    b.box("satin", (0, -2.44, 0), (width, 0.32, 1.17), 0.078, 0.03)
    r = diameter + 0.32
    b.turn(
        "nickel",
        (0, 0, 0),
        [
            (1.17, 2.6),
            (r, 3.15),
            (r, 3.69),
            (r - 0.13, 3.79),
            (r - 0.13, 4.06),
            (r, 4.16),
            (r, 4.78),
            (r - 0.10, 4.9),
            (0, 4.9),
            (0, 2.6),
        ],
        sides=(16, 24, 40)[lod],
    )


def _wrap(b, size):
    # Through-cut cloth sleeve. Raised overlapping turns reproduce the tape edge.
    w, d, h = size
    rad = h * 0.25
    b.extrude("loomTape", (0, 0, 0), [rect(w + 0.60, h + 0.60, r=rad + 0.30), rect(w, h, r=rad)], d)
    for y in (-d * 0.31, d * 0.09, d * 0.41):
        b.extrude(
            "loomTape",
            (0, y, 0),
            [rect(w + 0.83, h + 0.83, r=rad + 0.415), rect(w + 0.60, h + 0.60, r=rad + 0.30)],
            0.67,
        )


def build(b, s, lod):
    key = s["kind"]
    base = {"type", "kind"}
    if key == "ampClip":
        need(
            s.keys() == base | {"diameter"} and number(s["diameter"]) and 1 <= s["diameter"] <= 2.3,
            "invalid crimp size",
        )
        _clip(b, s["diameter"], lod)
    elif key == "loomWrap":
        need(
            s.keys() == base | {"size"}
            and vec(s["size"])
            and min(s["size"]) >= 4
            and s["size"][0] >= s["size"][2],
            "invalid tape size",
        )
        _wrap(b, s["size"])
    else:
        need(False, "invalid harness component")


def _blend(x, a, b):
    t = max(0, min(1, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def _spline(s, stations):
    """Monotone cubic Hermite interpolation. Constant spans keep the ties straight."""
    for j, (left, right) in enumerate(zip(stations, stations[1:])):
        if s <= right[0]:
            break
    h = right[0] - left[0]
    t = (s - left[0]) / h

    def slope(k, c):
        if k == 0 or k + 1 == len(stations):
            return 0
        a, b, d = stations[k - 1 : k + 2]
        p = (b[c] - a[c]) / (b[0] - a[0])
        q = (d[c] - b[c]) / (d[0] - b[0])
        return 0 if p * q <= 0 else 2 * p * q / (p + q)

    return tuple(
        left[i]
        + (right[i] - left[i]) * t * t * (3 - 2 * t)
        + h * t * (1 - t) * ((1 - t) * slope(j, i) - t * slope(j + 1, i))
        for i in range(1, len(left))
    )


# At each distance from a wire-entry face: lateral offset, height above
# the work surface, lateral pitch ratio and half the row spacing (mm).
# Header-specific centres create a fan-out, sag, two local tie lands and
# gentle lay on the support. Paired wires rotate about these centres.
_RUNS = {
    "amp_left": [
        (21, -3, 10, 0.77, 2.08),
        (43, -10, 5.15, 0.55, 1.66),
        (56, -10, 5.15, 0.55, 1.66),
        (87, -15, 3.12, 0.64, 1.66),
        (137, -36, 3.6, 0.85, 1.90),
        (225, -65, 3.95, 0.87, 1.85),
    ],
    "amp_bank": [
        (17, 1.7, 12.5, 1.04, 1.26),
        (36, -1.5, 8.1, 0.95, 0.95),
        (65, -8.5, 4.8, 0.61, 0.92),
        (85, -8.5, 4.8, 0.61, 0.92),
        (138, -18, 4.2, 0.68, 0.94),
        (176, -10, 4.65, 0.70, 0.95),
        (225, 8, 5.5, 0.78, 1.0),
    ],
    "amp_small": [
        (20, 6, 8.8, 1.04, 1.62),
        (41, 10, 3.83, 1, 1.02),
        (72, 10, 2.60, 0.96, 1.00),
        (104, 28, 2.74, 1.04, 1.01),
        (149, 59, 3.08, 1.12, 1.07),
        (225, 85, 3.42, 1.02, 1.0),
    ],
    "amp_split": [
        (25, -1, 10.0, 0.94, 1.85),
        (55, -5, 4.1, 0.85, 1.12),
        (84, -16, 3.5, 0.90, 1.10),
        (142, -22, 3.10, 0.87, 1.03),
        (225, -31, 3.1, 0.87, 1.03),
    ],
}


def _pair_route(spec, x, z, row, col, mid):
    sign = 1 if row == 0 else -1
    dz = abs(z - mid)
    guides = [(0, 0, mid, 1, dz), (4, 0, mid, 1, dz), *_RUNS[spec]]
    pair = spec in ("amp_bank", "amp_small")
    phase = col * 2.37 + (1.24 if spec == "amp_small" else 0)
    pitch = 28 + (col * 7) % 18
    pts = []
    for s in SAMPLES:
        shift, floor, scale, r = _spline(s, guides)
        offset = x * scale + shift
        live = _blend(s, 5, 36)
        angle = 0
        if pair:
            # Ease into a lay from parallel plug exits. The two sides of a
            # pair always share phase, pitch and common-mode displacement.
            angle = live * (tau * (s - 23) / pitch + 0.75 * sin(phase))
            if spec == "amp_bank":
                # Interleave the pairs at different heights before narrowing
                # the spacing so they form a loose rounded loom, not a ribbon.
                stack = _blend(s, 4, 35)
                free = 1 - _blend(s, 44, 63) + _blend(s, 86, 121)
                up = 1 if col % 2 else -1
                offset += live * free * (0.32 * sin(s / 16 + phase) + 0.13 * sin(s / 7 + phase))
                floor += stack * (2.0 * up + free * (0.52 + 0.45 * sin(s / 13 + phase)))
            else:
                offset += live * (
                    0.46 * sin(s / 15 + phase) + (1 if col >= 2 else -1) * 6 * _blend(s, 30, 82)
                )
                floor += live * (0.95 + 1.0 * sin(s / 13 + phase))
        elif spec == "amp_left":
            # Keep the whole cross section still inside the binding.
            mix = _blend(s, 56, 98) + 0.5 * live * (1 - _blend(s, 23, 41))
            floor += mix * (0.76 + 0.76 * sin(s / 16 + phase))
            offset += mix * 0.51 * sin(s / 14 + phase)
        else:
            floor += live * 0.48 * (1 + cos(s / 14 + phase))
        pts.append((offset - x + sign * r * sin(angle), -s, floor - z + sign * r * cos(angle)))
    return pts


def _free_pair(fine, row, z, mid):
    """Separate bench leads, twisting the marked pair only after the ferrules."""
    sign = 1 if row == 0 else -1
    guides = (
        [
            (0, 0, mid, 3),
            (3, 0, mid, 3),
            (11, -2, 16.55, 2.18),
            (25, -15, 20.7, 1.02),
            (44, -28, 17.1, 1.05),
            (65, -27, 6.1, 1.1),
            (90, -29, 2.6, 1.0),
            (150, -22, 3.15, 1.08),
            (225, -34, 3.1, 1.06),
        ]
        if fine
        else [
            (0, 0, mid, 3),
            (4, 0, mid, 3),
            (16, -1.0, 12.6, 2.85),
            (37, -8, 6.3, 2.16),
            (66, -13, 3.8, 3.3),
            (115, 0, 3.6, 2.58),
            (155, 1, 3.95, 2.15),
            (225, 12, 3.4, 1.91),
        ]
    )
    pts = []
    for s in SAMPLES:
        x, centre, r = _spline(s, guides)
        a = (
            _blend(s, 5, 30) * (tau * (s - 22) / 35 + 0.6)
            if fine
            else -1.62 * _blend(s, 6, 58) - 0.73 * sin(s / 21) * _blend(s, 38, 76)
        )
        pts.append((x + sign * r * sin(a), -s, centre + sign * r * cos(a) - z))
    return pts


def _color(spec, col, row):
    if spec == "amp_left":
        return (
            (2.28, "Red", "Blue")
            if (col, row) == (3, 0)
            else (2.55, "Black" if (col + row) % 3 else "Ash", None)
        )
    if spec == "amp_bank":
        return 1.44, ("Ivory" if row == (col // 2 + col) % 2 else "Black"), None
    if spec == "amp_small":
        return (
            1.38,
            (("Lime", "Ivory", "Black", "Green"), ("Ivory", "Black", "Red", "Ivory"))[row][col],
            None,
        )
    return 1.54, ("Ivory" if row == col % 2 else "Black"), None


def _loom(parts, mode, pins):
    need(
        isinstance(pins, (tuple, list))
        and pins
        and all(type(i) is int and 1 <= i <= 28 for i in pins)
        and len(pins) == len(set(pins)),
        "A2 positions must be unique integers from 1 to 28",
    )
    result = []

    def add(label, position, kind, **config):
        result.append(
            dict(
                id=label,
                group="harness",
                at=list(position),
                precision="proxy",
                shape=dict(type="component", kind=kind, **config),
            )
        )

    for p in parts:
        if p["shape"]["kind"] != "catalog":
            continue
        ref = p["id"]
        spec = p["shape"]["spec"]
        tx, ty, tz = p["at"]
        probe = spec == "amp_split" and mode != "full"
        if mode == "probes" and not probe:
            continue
        if probe:
            anchors = amp_headers.pins(spec)
        else:
            anchors = amp_headers.exits(spec)
            add("plug_" + ref, p["at"], "ampPlug", spec=spec)
        count = len(anchors) // 2
        mid = tz + (anchors[0][2] + anchors[count][2]) / 2
        for k, (x, y, dz) in enumerate(anchors, 1):
            if probe and k not in pins:
                continue
            row, col = divmod(k - 1, count)
            stem = f"{ref}_{k:02}"
            z = tz + dz
            d, color, stripe = _color(spec, col, row)
            if probe:
                if col == 1:
                    d, color, stripe = 1.42, "Green", ("Ivory" if row else "Gold")
                elif col == 3:
                    d, color = 2.04, ("Lime" if row else "Red")
                add("clip_" + stem, [tx + x, ty + y, z], "ampClip", diameter=d)
                y -= 4.9
            path = (
                _free_pair(col == 1, row, z, mid)
                if probe and set(pins) <= set(PROBES)
                else _pair_route(spec, x, z, row, col, mid)
            )
            pts = [[round(v, 5) for v in pt] for pt in path]
            add(
                "lead_" + stem,
                [tx + x, ty + y, z],
                "wireRun",
                diameter=d,
                points=pts,
                jacket="jacket" + color,
                stripe="jacket" + stripe if stripe else None,
            )
        if spec == "amp_bank":
            add("binding_" + ref, [tx - 8.5, ty - 23 - 75, 4.8], "loomWrap", size=[20.4, 16, 8.0])
        if spec == "amp_left":
            add("binding_" + ref, [tx - 10, ty - 23 - 49.5, 5.15], "loomWrap", size=[13.8, 11.8, 6.7])
    return result

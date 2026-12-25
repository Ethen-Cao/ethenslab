"""Advisory whitespace measurements from absolute, rendered draw.io geometry."""

from collections import defaultdict
from typing import NamedTuple


EPSILON = 0.05
ROUTE_CLEARANCE = 8
PORT_CLEARANCE = 8
AXES = (('vertical', 'top', 'bottom'), ('horizontal', 'left', 'right'))


class Box(NamedTuple):
    x1: float
    y1: float
    x2: float
    y2: float


def _box(value):
    if isinstance(value, dict):
        return Box(value['x1'], value['y1'], value['x2'], value['y2'])
    return Box(*value)


def _envelope(boxes):
    return Box(min(box.x1 for box in boxes), min(box.y1 for box in boxes),
               max(box.x2 for box in boxes), max(box.y2 for box in boxes))


def _insets(outer, inner):
    return {'top': inner.y1 - outer.y1, 'right': outer.x2 - inner.x2,
            'bottom': outer.y2 - inner.y2, 'left': inner.x1 - outer.x1}


def _rounded(values):
    return {name: round(value, 1) for name, value in values.items()}


def _clip(first, second):
    box = Box(max(first.x1, second.x1), max(first.y1, second.y1),
              min(first.x2, second.x2), min(first.y2, second.y2))
    if box.x2 - box.x1 > EPSILON and box.y2 - box.y1 > EPSILON:
        return box
    return None


def _path_geometry(edges):
    bands = defaultdict(list)
    endpoints = defaultdict(list)
    for edge in edges:
        points = []
        for point in edge['points']:
            pair = (point['x'], point['y']) if isinstance(point, dict) else tuple(point)
            if not points or pair != points[-1]:
                points.append(pair)
        if len(points) < 2:
            continue
        endpoints[edge.get('source')].append((points[0], points[1]))
        endpoints[edge.get('target')].append((points[-1], points[-2]))
        padding = ROUTE_CLEARANCE + edge.get('strokeWidth', 0) / 2
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            box = Box(min(x1, x2) - padding, min(y1, y2) - padding,
                      max(x1, x2) + padding, max(y1, y2) + padding)
            # Only the distance transverse to a straight track is needed.
            # The track can span a wide gap in its own direction without
            # making that entire gap necessary. Each bend reserves both axes.
            if abs(x1 - x2) > EPSILON:
                bands['vertical'].append(box)
            if abs(y1 - y2) > EPSILON:
                bands['horizontal'].append(box)
    return bands, endpoints


def _port_envelope(face, text, endpoints):
    x1, y1, x2, y2 = text
    for (x, y), (next_x, next_y) in endpoints:
        # The rendered path may end a few pixels before the vertex because
        # draw.io draws an arrowhead separately. Use the terminal direction
        # to identify the side instead of treating corners as two ports.
        if abs(x - next_x) <= EPSILON and face.x1 <= x <= face.x2:
            side = face.y1 if next_y < y else face.y2
            if abs(y - side) <= ROUTE_CLEARANCE:
                x1 = min(x1, max(face.x1, x - PORT_CLEARANCE))
                x2 = max(x2, min(face.x2, x + PORT_CLEARANCE))
        elif abs(y - next_y) <= EPSILON and face.y1 <= y <= face.y2:
            side = face.x1 if next_x < x else face.x2
            if abs(x - side) <= ROUTE_CLEARANCE:
                y1 = min(y1, max(face.y1, y - PORT_CLEARANCE))
                y2 = max(y2, min(face.y2, y + PORT_CLEARANCE))
    return Box(x1, y1, x2, y2)


def _free_intervals(start, end, intervals):
    cursor = start
    for low, high in sorted(intervals):
        if low - cursor > EPSILON:
            yield cursor, low
        cursor = max(cursor, high)
    if end - cursor > EPSILON:
        yield cursor, end


def _bands(content, children, tracks, marks):
    child_bounds = _envelope(children)
    clipped_children = [box for child in children if (box := _clip(child, content))]
    clipped_marks = [box for mark in marks if (box := _clip(mark, content))]
    for axis, first, last in AXES:
        indices = (1, 3) if axis == 'vertical' else (0, 2)
        start, end = (content[index] for index in indices)
        child_start, child_end = (child_bounds[index] for index in indices)
        clipped_routes = [box for track in tracks[axis] if (box := _clip(track, content))]
        projected = [(box[indices[0]], box[indices[1]])
                     for box in clipped_children + clipped_marks + clipped_routes]
        for low, high in _free_intervals(start, end, projected):
            side = first if high <= child_start + EPSILON else last if low >= child_end - EPSILON else None
            yield {'axis': axis, 'start': low, 'end': high, 'size': high - low, 'side': side}


def _inset_notice(code, identity, insets, limits):
    sides = [side for side, gap in insets.items() if gap > limits[side] + EPSILON]
    if not sides:
        return None
    distances = ', '.join(f'{side} {insets[side]:.1f}px' for side in sides)
    return {'code': code, 'id': identity, 'sides': sides,
            'message': f'{identity} has space to review ({distances}). Check alignment and routing before tightening.'}


def measure_proportions(*, nodes, containers, edges=(), labels=(), marks=(), font_size=24):
    """Measure whitespace without altering geometry or making pass/fail decisions.

    Node records have id, parent, box, textBox, and optional outline and fontSize.
    Container records have id, parent, box, contentTop, and optional fontSize.
    Edge records have points (x, y pairs or dicts), and optional source, target, strokeWidth.
    Labels and extra marks (for example junctions) are sequences of boxes. Boxes
    are (x1, y1, x2, y2) tuples or dicts, in common logical coordinates. A missing
    textBox or contentTop skips the corresponding measurement, not the child box.

    Container gaps are clear horizontal or vertical bands across the content
    region. Each outer unoccupiedInset is its largest clear band on that side
    of the child envelope. Interior bands appear under gaps with a null side.
    """
    result = {'nodes': [], 'containers': [], 'notices': []}
    nodes, containers = tuple(nodes), tuple(containers)
    tracks, endpoints = _path_geometry(edges)
    routing_marks = [_box(box) for group in (labels, marks) for box in group]
    child_boxes = defaultdict(list)
    for shape in containers + nodes:
        if shape.get('parent'):
            child_boxes[shape['parent']].append(_box(shape.get('outline') or shape['box']))

    for node in nodes:
        if node.get('textBox') is None:
            continue
        identity = node['id']
        face, text = _box(node['box']), _box(node['textBox'])
        occupied = _port_envelope(face, text, endpoints[identity])
        insets, unused = _insets(face, text), _insets(face, occupied)
        result['nodes'].append({'id': identity, 'textInsets': _rounded(insets),
                                'unoccupiedInsets': _rounded(unused)})
        size = node.get('fontSize', font_size)
        horizontal = max(3 * size, (text.x2 - text.x1) / 2)
        notice = _inset_notice('node-excess-insets', identity, unused,
                               {'top': 1.25 * size, 'bottom': 1.25 * size,
                                'left': horizontal, 'right': horizontal})
        if notice:
            result['notices'].append(notice)

    for container in containers:
        identity, top = container['id'], container.get('contentTop')
        children = child_boxes[identity]
        if top is None or not children:
            continue
        frame = _box(container['box'])
        content = Box(frame.x1, top, frame.x2, frame.y2)
        if content.y2 - content.y1 <= EPSILON:
            continue
        gaps = list(_bands(content, children, tracks, routing_marks))
        unused = {side: max((gap['size'] for gap in gaps if gap['side'] == side), default=0)
                  for side in ('top', 'right', 'bottom', 'left')}
        rounded_gaps = [{**gap, **_rounded({key: gap[key] for key in ('start', 'end', 'size')})} for gap in gaps]
        result['containers'].append({'id': identity, 'childInsets': _rounded(_insets(content, _envelope(children))),
                                     'unoccupiedInsets': _rounded(unused), 'gaps': rounded_gaps})
        size = container.get('fontSize', font_size)
        notice = _inset_notice('container-excess-insets', identity, unused, dict.fromkeys(unused, 2.5 * size))
        if notice:
            result['notices'].append(notice)
        interior = [gap for gap in rounded_gaps if gap['side'] is None and gap['size'] > 3 * size + EPSILON]
        if interior:
            distances = ', '.join(f"{gap['axis']} {gap['size']:.1f}px" for gap in interior)
            result['notices'].append({'code': 'container-excess-gap', 'id': identity, 'gaps': interior,
                                      'message': f'{identity} has interior space to review ({distances}). '
                                                 'Check routing and alignment before bringing children closer.'})

    return result

"""Data-driven UML component diagrams. Authored geometry is numeric, never raw SVG."""
from collections import defaultdict
from html import escape as esc

from diagrams import BASIS_STYLES, BLOCK_MARK, LINES, ORIGINS, edge_basis, svg, width


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} 须为非空文字')
    return value


def _coords(values, count, field):
    if not isinstance(values, list) or len(values) != count or any(type(n) != int for n in values):
        raise ValueError(f'{field} 需要 {count} 个整数坐标')
    return tuple(values)


def _inside(a, b):
    x, y, w, h = a
    u, v, r, s = b
    return u <= x and v <= y and x+w <= u+r and y+h <= v+s


def _touch(a, b, pad=3):
    x, y, w, h = a
    u, v, r, s = b
    return x+w+pad > u and u+r+pad > x and y+h+pad > v and v+s+pad > y


def _wrap(value, span, size, field, limit=2):
    lines = ['']
    for ch in _text(value, field):
        if ch == '\n' or width(lines[-1]+ch)*size > span:
            lines.append('' if ch == '\n' else ch)
        else:
            lines[-1] += ch
    if len(lines) > limit or any(not s.strip() or width(s)*size > span for s in lines):
        raise ValueError(f'{field} 标签太长或有空行，请缩短或调整布局')
    return lines


def _front(box, hardware=False):
    x, y, w, h = box
    return (x, y-5, w+5, h+5) if hardware else box


def _node(box, key=None):
    x, y, w, h = box
    right, bottom = x+w, y+h
    mode = 'sys' if key is None else 'hardware'
    attr = '' if key is None else f' data-node="{esc(key)}"'
    return (f'<g class="uml-node uml-node-{mode}">'
            f'<polygon class="n-top" points="{x},{y} {x+5},{y-5} {right+5},{y-5} {right},{y}"/>'
            f'<polygon class="n-side" points="{right},{y} {right+5},{y-5} {right+5},{bottom-5} {right},{bottom}"/>'
            f'<rect class="n-front"{attr} x="{x}" y="{y}" width="{w}" height="{h}"/>')


def _component(key, value, box, detail, glyph):
    x, y, w, h = box
    name, desc, origin = value
    hardware = origin == '硬件'
    tone = ORIGINS[origin]
    if hardware:
        start = _node(box, key)
    else:
        start = (f'<g class="uml-comp uml-{tone}">'
                 f'<rect class="shadow" x="{x+3}" y="{y+3}" width="{w}" height="{h}"/>'
                 f'<rect class="body" data-node="{esc(key)}" x="{x}" y="{y}" width="{w}" height="{h}" '
                 f'fill="var(--uml-{tone}-bg)" stroke="var(--uml-{tone}-bd)"/>'
                 f'<use href="#{glyph}" x="{x+w-21}" y="{y+6}"/>')
    rows = []
    for cls, size, s, inset in [('name', 14 if hardware else 13, name, 14 if hardware else 50),
                                ('desc', 11.5, desc, 16), ('detail', 11, detail, 14)]:
        if cls == 'detail' and s is None:
            continue
        lines = _wrap(s, w-inset, size, f'boxes.{key} {cls}', 4 if cls == 'detail' else 2)
        rows.extend((cls, size, line) for line in lines)
    if h < len(rows)*18 + 6:
        raise ValueError(f'boxes.{key} 文字放不下，请增加高度或精简说明')
    middle = y+h/2 - (len(rows)-1)*9
    return start + ''.join(
        f'<text class="cmp-{cls}" text-anchor="middle" font-size="{size}" '
        f'x="{x+w/2}" y="{middle+i*18+size*.35+(2 if i else -2)}">{esc(s)}</text>'
        for i, (cls, size, s) in enumerate(rows)) + '</g>'


def _note(box, note, field):
    x, y, w, h = box
    right = x+w
    lines = _wrap(note.get('title'), w-31, 12, field+'.title', 1)
    lines += _wrap(note.get('text'), w-24, 11.3, field+'.text', 7)
    if h < 18*len(lines)+10:
        raise ValueError(f'{field}.box 批注高度不足')
    return (f'<g class="uml-note"><polygon points="{x},{y} {right-12},{y} {right},{y+12} '
            f'{right},{y+h} {x},{y+h}" fill="var(--amber-soft)" stroke="var(--amber-border)" stroke-width="1.2"/>'
            f'<polyline points="{right-12},{y} {right-12},{y+12} {right},{y+12}" '
            f'fill="none" stroke="var(--amber-border)"/>' + ''.join(
                f'<text x="{x+12}" y="{y+h/2-(len(lines)-1)*9+18*i+4}" '
                f'font-size="{11.3 if i else 12}" font-weight="{400 if i else 700}" '
                f'fill="var(--{"ink-secondary" if i else "amber"})">{esc(line)}</text>'
                for i, line in enumerate(lines)) + '</g>')


def _layout(item):
    """Legacy row layout. Give fan-in and fan-out edges separate ports in neighbor order."""
    boxes, ports, neighbors = {}, {}, defaultdict(list)
    for row, keys in enumerate(item['layout']):
        stride = 900/len(keys)
        w = min(354, stride-24)
        for j, key in enumerate(keys):
            boxes[key] = (20+(j+.5)*stride-w/2, 52+row*168, w, 82)
    for i, edge in enumerate(item['links']):
        if 'points' in edge or 'labelAt' in edge:
            raise ValueError(f'links[{i}] 指定连线坐标时还需填写 boxes、height')
        src, dst = edge['src'], edge['dst']
        for key, other in ((src, dst), (dst, src)):
            a, b, c, _ = boxes[other]
            neighbors[key, b > boxes[key][1]].append((a+c/2, edge.get('offset', 0), i))
    for (key, down), group in neighbors.items():
        x, y, w, h = boxes[key]
        for j, (_, offset, i) in enumerate(sorted(group)):
            if 'offset' not in item['links'][i]:
                offset = (j-(len(group)-1)/2)*min(144, (w-40)/max(1,len(group)-1))
            ports[key, i] = (x+w/2+offset, y+h if down else y)
    return boxes, ports, 154+(len(item['layout'])-1)*168


def _port(p, q, box, hardware, field):
    """Inputs address the front rectangle. Stop the stroke just outside a raised face."""
    x, y, w, h = box
    a, b = p
    u, v = q
    if x+8 <= a <= x+w-8 and a == u:
        if b == y and v < b:
            return a, b-(6 if hardware else 1)
        if b == y+h and v > b:
            return a, b+1
    if y+8 <= b <= y+h-8 and b == v:
        if a == x and u < a:
            return a-1, b
        if a == x+w and u > a:
            return a+(6 if hardware else 1), b
    raise ValueError(f'{field} 端点需落在对应组件边上，距角至少 8，且垂直于该边出入')


def _routes(edge, i, ports):
    if ports is None:
        field = f'links[{i}].points'
        points = edge.get('points')
        if not isinstance(points, list) or len(points) < 2:
            raise ValueError(f'{field} 至少需要两个端点')
        yield [_coords(p, 2, field) for p in points]
        return
    x, y = ports[edge['src'], i]
    u, v = ports[edge['dst'], i]
    if x == u:
        yield [(x,y), (u,v)]
    else:
        for shift in (0, 18, -18, 26, -26):
            bend = (y+v)/2 + shift
            yield [(x,y), (x,bend), (u,bend), (u,v)]


def _route(edge, i, ports, boxes, components, occupied, canvas):
    field = f'links[{i}].points'
    for points in _routes(edge, i, ports):
        for j, k, key in ((0, 1, edge['src']), (-1, -2, edge['dst'])):
            points[j] = _port(points[j], points[k], boxes[key], components[key][2]=='硬件', field)
        segments = []
        for (x,y), (u,v) in zip(points, points[1:]):
            segment = min(x,u), min(y,v), abs(x-u), abs(y-v)
            if (x == u) == (y == v) or not _inside(segment, canvas):
                raise ValueError(f'{field} 请用画布内的水平、垂直线段连接不同坐标')
            if any(_touch(segment, o, 1) for o in occupied+segments[:-1]):
                break
            segments.append(segment)
        else:
            if sum(segments[-1][2:]) >= (27 if edge.get('blocked') else 10):
                return points, segments
    raise ValueError(f'{field} 连线交叉、穿过组件或末段太短，请调整位置或拆图')


def _labels(segments, w, h, edge):
    """Put labels next to the line. Never hide another connector with a text backdrop."""
    for x, y, dx, dy in sorted(segments, key=lambda s: s[2]+s[3], reverse=True):
        for side in (-1, 1):
            if dx:
                yield x+dx/2, y+side*(h/2+6)
            else:
                sign = side if edge.get('offset', 0) < 0 else -side
                for factor in (.5, .33, .67):
                    yield x+sign*(w/2+9), y+dy*factor


def _head(kind):
    color = LINES[kind]
    end = 'Z' if kind == '记录' else ''
    return f'<path d="M1 1L9 5L1 9{end}" stroke="var(--{color})" stroke-width="1.35" fill="none"/>'


def _edge(edge, i, number, route, manual, free, occupied):
    points, segments = route
    field = f'links[{i}]'
    kind = edge['kind']
    color = LINES[kind]
    mid = f'cmp-{number}-{i}'
    style = f'stroke="var(--{color})" stroke-width="1.35"{BASIS_STYLES[edge_basis(edge, False)]}'
    coords = ' '.join(f'{x},{y}' for x,y in points)
    body = (f'<defs><marker id="{mid}" viewBox="0 0 10 10" markerWidth="10" markerHeight="10" '
            f'markerUnits="userSpaceOnUse" refX="9" refY="5" orient="auto">{_head(kind)}</marker></defs>'
            f'<g data-edge="{i}"><polyline points="{coords}" fill="none" {style} marker-end="url(#{mid})"/>')
    if edge.get('blocked'):
        (x,y),(u,v) = points[-2:]
        k = 19/(abs(x-u)+abs(y-v))
        body += (f'<g class="edge-blocked" aria-label="阻断" transform="translate({u+(x-u)*k} {v+(y-v)*k})">'
                 f'<circle r="6" fill="var(--surface)"/>{BLOCK_MARK}</g>')
    lines = _wrap(edge['label'], 265, 11.5, field+'.label')
    w, h = max(width(s) for s in lines)*11.5+3, 16*len(lines)
    candidates = [_coords(edge.get('labelAt'), 2, field+'.labelAt')] if manual else _labels(segments,w,h,edge)
    for x, y in candidates:
        rect = (x-w/2, y-h/2, w, h)
        if free(rect) and not any(_touch(rect, other) for other in occupied):
            occupied.append(rect)
            break
    else:
        raise ValueError(f'{field}.labelAt 标签超出空白区域，请调整位置或精简标签')
    body += '<g class="edge-label">' + ''.join(
        f'<text x="{x}" y="{y+4-(len(lines)-1)*8+j*16}" text-anchor="middle" '
        f'fill="var(--{color})" font-family="var(--mono)" font-size="11.5">{esc(s)}</text>'
        for j,s in enumerate(lines)) + '</g></g>'
    sample = ('<svg width="38" height="12" aria-hidden="true" style="margin-right:4px;vertical-align:-2px">'
              f'<path d="M1 6H36" {style}/><g transform="translate(27 1)">{_head(kind)}</g></svg>')
    return body, sample


def render_architecture(item, components, number):
    keys = [k for row in item['layout'] for k in row]
    if 'boxes' in item:
        if not isinstance(item['boxes'], dict) or set(item['boxes']) != set(keys):
            raise ValueError('boxes 请为 layout 中的每个组件指定且仅指定一个位置')
        boxes = {k:_coords(item['boxes'][k], 4, 'boxes.'+k) for k in keys}
        ports, height = None, item.get('height')
    else:
        if any(k in item for k in ('domains','notes','height')):
            raise ValueError('boxes 使用自定义域、批注或高度时需指定组件坐标')
        boxes, ports, height = _layout(item)
    if type(height) != int or not 100 <= height <= 1050:
        raise ValueError('height 图高须在 100–1050 之间，过长请拆图')
    canvas = (12, 39, 916, height-51)
    details = item.get('details', {})
    if not isinstance(details, dict) or any(k not in boxes or not isinstance(v,str) for k,v in details.items()):
        raise ValueError('details 应以图内组件键映射到补充文字')
    frame = _text(item.get('frame', item['title']), 'frame')
    toolbar = _text(item.get('toolbar', item['title']), 'toolbar')
    tab = max(306, 72+width(frame)*11.5)
    if tab > 928 or '\n' in frame:
        raise ValueError('frame 请提供较短的单行图框名')
    glyph = f'cmp-icon-{number}'
    parts = [f'<defs><g id="{glyph}"><rect class="uml-glyph" x="3" y="0" width="12" height="15"/>'
             '<rect class="uml-glyph" x="0" y="2.5" width="6" height="3.2"/>'
             '<rect class="uml-glyph" x="0" y="9.2" width="6" height="3.2"/></g></defs>',
             f'<rect x="6" y="6" width="928" height="{height-12}" fill="var(--surface)" stroke="var(--uml-line)" stroke-width="1.2"/>',
             f'<polygon points="6,6 {tab},6 {tab},24 {tab-12},34 6,34" fill="var(--inset)" stroke="var(--uml-line)" stroke-width="1.2"/>',
             '<text x="16" y="24" font-family="var(--mono)" font-size="11.5" fill="var(--ink)">'
             f'<tspan font-weight="700">cmp</tspan>  {esc(frame)}</text>']
    domains, occupied = [], []

    def free(rect):
        return _inside(rect, canvas) and all(not _touch(rect,d) or _inside(rect,d) for d in domains)

    def reserve(rect, field):
        if min(rect[2:]) <= 0 or not free(rect) or any(_touch(rect,o) for o in occupied):
            raise ValueError(f'{field} 图元越界或重叠，请调整坐标')
        occupied.append(rect)

    for group in ('domains','notes'):
        entries = item.get(group, [])
        if not isinstance(entries, list):
            raise ValueError(f'{group} 应为数组')
        for i, entry in enumerate(entries):
            field = f'{group}[{i}]'
            if not isinstance(entry, dict):
                raise ValueError(f'{field} 应为对象')
            box = _coords(entry.get('box'), 4, field+'.box')
            if group == 'notes':
                reserve(box, field)
                parts.append(_note(box, entry, field))
                continue
            x,y,w,h = box
            outer = _front(box, True)
            if not _inside(outer, canvas) or any(_touch(outer,d,8) for d in domains):
                raise ValueError(f'{field}.box 域越界或重叠')
            domains.append(box)
            name = '«node» ' + _text(entry.get('name'), field+'.name')
            reserve((x+14,y+6,width(name)*11.5+4,18), field+'.name')
            parts.append(_node(box)+f'<text x="{x+14}" y="{y+20}" font-family="var(--mono)" font-size="11.5" '
                         f'font-weight="700" fill="var(--ink)" text-decoration="underline">{esc(name)}</text></g>')
    used = {}
    for key in keys:
        origin = components[key][2]
        used[origin] = ORIGINS[origin]
        reserve(_front(boxes[key], origin=='硬件'), 'boxes.'+key)
        parts.append(_component(key, components[key], boxes[key], details.get(key), glyph))
    routes = []
    for i, edge in enumerate(item['links']):
        route = _route(edge, i, ports, boxes, components, occupied, canvas)
        routes.append(route)
        occupied.extend(route[1])
    samples = {}
    for i, edge in enumerate(item['links']):
        body, sample = _edge(edge, i, number, routes[i], ports is None, free, occupied)
        parts.append(body)
        kind, basis = edge['kind'], edge_basis(edge, False)
        name = kind if kind == basis else f'{kind} · {basis}'
        samples[name] = f'<span>{sample}{name}</span>'
    if any(edge.get('blocked') for edge in item['links']):
        samples['阻断'] = ('<span><svg width="14" height="12" aria-hidden="true">'
                           f'<g transform="translate(6 6)">{BLOCK_MARK}</g></svg>阻断</span>')
    legend = ''.join(f'<span class="uml-swatch"><i style="background:var(--uml-{tone}-bg);'
                     f'border-color:var(--uml-{tone}-bd)"></i>{origin}{" 组件" if origin in ("OEM","原生","芯片厂商") else ""}</span>'
                     for origin,tone in used.items())
    return (f'<div class="diagram-toolbar"><div class="diagram-title">{esc(toolbar)}</div>'
            f'<div class="uml-legend-bar">{legend}</div></div><div class="svg-canvas-wrap">'
            + svg('diagram', item['title'], height, parts) +
            f'</div><div class="seq-caption"><div class="seq-legend">{"".join(samples.values())}</div></div>')

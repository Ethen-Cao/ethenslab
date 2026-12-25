"""Inline report graphics. All inputs are text or symbolic identifiers."""
from html import escape as esc
from unicodedata import east_asian_width

ORIGINS = {"芯片厂商":"vendor", "OEM":"oem", "原生":"native", "硬件":"hardware", "待核实":"note"}
LINES = {"控制":"uml-line", "反馈":"accent", "记录":"accent", "推测":"amber", "恢复":"green", "故障":"red", "设计":"uml-line"}
BASIS_STYLES = {
    '设计': ' stroke-dasharray="0.2 4.3" stroke-linecap="round"',
    '实测': '',
    '推测': ' stroke-dasharray="6 4"',
}


def width(s):
    return sum(1 if east_asian_width(ch) in 'FW' else .61 for ch in s)


def label(x, y, value, span, size=13, color='ink', bold=False, mono=False, *, field='label'):
    """Wrap to fit, never omit the tail of a component or a timestamp."""
    lines = ['']
    for ch in value:
        if ch == '\n':
            lines.append('')
        elif width(lines[-1]+ch) * size > span - 7:
            lines.append(ch)
        else:
            lines[-1] += ch
    if len(lines) > 2:
        raise ValueError(f'{field} 图中标签超过两行，请缩短或拆图')
    y -= (len(lines)-1) * (size+3)/2
    return ''.join(
        f'<text x="{x}" y="{y+i*(size+3)+size*.35}" text-anchor="middle" fill="var(--{color})" '
        f'font-family="var(--{"mono" if mono else "sans"})" font-size="{size}" '
        f'font-weight="{650 if bold else 400}">{esc(line)}</text>'
        for i,line in enumerate(lines))


def svg(cls, title, height, parts):
    return (f'<svg class="{cls}-svg" viewBox="0 0 940 {height}" role="group" '
            f'aria-label="{esc(title)}">' + ''.join(parts) + '</svg>')


def timeline(events):
    """Group simultaneous observations on different lanes. The x axis is ordinal."""
    pages, start = [], 0
    while start < len(events):
        ticks, domains, pos = [], [], {}
        end = start
        while end < len(events):
            row = events[end]
            lane = row['domain']
            tick = row.get('tick') or row['at']
            new = not ticks or ticks[-1] != tick or (len(ticks)-1,lane) in pos
            if (new and len(ticks) >= 7) or (lane not in domains and len(domains) >= 6):
                break
            if new:
                ticks.append(tick)
            if lane not in domains:
                domains.append(lane)
            pos[len(ticks)-1,lane] = end
            end += 1
        groups=list(dict.fromkeys(domain.split(' · ')[0] for domain in domains))
        domains.sort(key=lambda domain: groups.index(domain.split(' · ')[0]))
        step = 748/len(ticks)
        height = 42 + 50*len(domains)
        parts = []
        for j,tick in enumerate(ticks):
            x=163+(j+.5)*step
            parts.append(f'<line x1="{x}" x2="{x}" y1="31" y2="{height-9}" stroke="var(--border)" stroke-dasharray="3 3"/>')
            idx=next(k for (c,_),k in pos.items() if c==j)
            parts.append(label(x,16,tick,step-3,11.5,'ink-muted',False,True,field=f'events[{idx}].at'))
        for j,domain in enumerate(domains):
            y=56+j*50
            if j:
                parts.append(f'<path d="M8 {y-25}H911" stroke="var(--border)" opacity=".65"/>')
            idx=next(k for (_,d),k in pos.items() if d==domain)
            if width(domain)*11.5 > 145:
                parts.append(label(82,y,domain,150,11.5,'ink',True,True,field=f'events[{idx}].domain'))
            else:
                parts.append(f'<text x="10" y="{y+4}" font-family="var(--mono)" font-weight="600" font-size="11.5" fill="var(--ink)">{esc(domain)}</text>')
        for (j,domain),i in pos.items():
            e=events[i]
            x,y=163+(j+.5)*step,56+50*domains.index(domain)
            color=LINES[e.get('kind','记录')]
            w=min(step-6,max(74, width(e['label'])*11.5+18))
            h=38 if width(e['label'])*11.5 > w-7 or '\n' in e['label'] else 28
            parts += [f'<g class="tl-item" tabindex="0" role="button" data-ev="{i}" aria-label="{esc(e["at"]+" "+domain+" "+e["label"])}">',
                      f'<rect x="{x-w/2}" y="{y-h/2}" width="{w}" height="{h}" rx="4" fill="var(--{color}-soft)" stroke="var(--{color})" stroke-width="1.2"/>',
                      label(x,y,e['label'],w,11.5,'ink',False,True,field=f'events[{i}].label'), '</g>']
        pages.append(svg('timeline','故障事件时序图，按时间从左到右阅读',height,parts).replace('0 0 940 ', '0 0 920 ',1))
        start=end
    return ''.join(pages)


def edge_basis(edge, seq):
    """A legacy solid sequence arrow alone does not imply an observation."""
    if 'basis' in edge:
        return edge['basis']
    if edge['kind'] in ('设计', '推测'):
        return edge['kind']
    return None if seq else '设计'


def line_style(kind, basis):
    pattern = BASIS_STYLES[basis] if basis is not None else ''
    return f'stroke="var(--{LINES[kind]})" stroke-width="1.65"{pattern}'


def arrow_head(kind, background):
    color = f'var(--{LINES[kind]})'
    # Records and feedback share a color. Only a record uses a hollow arrow.
    if kind == '记录':
        return (f'<path d="M.75 1L8.75 5L.75 9Z" fill="var(--{background})" '
                f'stroke="{color}" stroke-width="1.1"/>')
    return f'<path d="M0 0L10 5L0 10Z" fill="{color}"/>'


BLOCK_MARK = ('<path d="M-4 -4L4 4M4 -4L-4 4" stroke="var(--red)" '
              'stroke-width="2.2" stroke-linecap="round"/>')


def edge_legend(samples, blocked):
    # Keep sample SVGs at intrinsic size, independent of the print chart rules.
    entries = []
    for kind, basis in samples:
        name = kind if not basis or kind == basis else f'{kind} · {basis}'
        entries.append(
            '<span><svg width="38" height="12" aria-hidden="true" style="margin-right:4px;vertical-align:-2px">'
            f'<path d="M1 6H36" {line_style(kind, basis)}/>'
            f'<g transform="translate(27 1)">{arrow_head(kind, "surface")}</g></svg>{name}</span>')
    if blocked:
        entries.append(
            '<span><svg width="12" height="12" aria-hidden="true" style="margin-right:4px;vertical-align:-2px">'
            f'<g transform="translate(6 6)">{BLOCK_MARK}</g></svg>阻断</span>')
    return ''.join(entries)


def diagram(item, components, number):
    if item['type']=='architecture':
        from components import render_architecture
        return render_architecture(item,components,number)
    lanes, edges=item['layout'], item['links']
    if not 2 <= len(lanes) <= 9:
        raise ValueError('layout 时序图应有 2–9 条泳道')
    step = 808/len(lanes)
    xs = {k:120+(i+.5)*step for i,k in enumerate(lanes)}
    head=72 if any(max(width(t) for t in components[k][:2])*11.2>step-14 for k in lanes) else 50
    height=head+20+sum((30 if e.get('phase') else 0)+(44 if e['kind']=='注记' else 48) for e in edges)
    if height>1080:
        raise ValueError('links 图过长，请按阶段拆图')
    parts, used, samples = [], {}, {}
    if item.get('timeLabel'):
        parts.append(label(59,head/2+5,item['timeLabel'],110,11,'ink-muted',field='timeLabel'))
    for i,key in enumerate(lanes):
        name,desc,origin=components[key]
        tone=ORIGINS[origin]
        used[origin]=None
        x=xs[key]
        parts.append(f'<g class="seq-lane" data-kind="{tone}"><rect data-node="{esc(key)}" x="{x-step/2+4}" y="5" width="{step-8}" height="{head}" rx="4" fill="var(--uml-{tone}-bg)" stroke="var(--uml-{tone}-bd)" stroke-width="1.2"/>')
        parts.append(label(x,6+head*.29,name,step-9,11.2,'ink',True,True,field=f'layout[{i}] 名称'))
        parts.append(label(x,6+head*.71,desc,step-9,10.4,'ink-secondary',field=f'layout[{i}] 功能'))
        parts.append(f'</g><path d="M{x} {head+5}V{height-6}" stroke="var(--border-strong)" stroke-dasharray="4 4"/>')
    y=head+13
    blocked=local=False
    for i,edge in enumerate(edges):
        field=f'links[{i}]'
        if edge.get('phase'):
            parts.append(f'<rect x="5" y="{y}" width="930" height="25" fill="var(--inset)" rx="3"/>')
            if width(edge['phase'])*12>880:
                raise ValueError(field+'.phase 阶段名过长')
            parts.append(f'<text x="14" y="{y+17}" font-size="12" font-weight="650" fill="var(--ink)" font-family="var(--sans)">{esc(edge["phase"])}</text>')
            y+=30
        parts.append(label(59,y+20,edge.get('when',''),117,11,'ink-muted',False,True,field=field+'.when'))
        if edge['kind']=='注记':
            # No arrow for an unsent request, a negative observation, or a local state.
            note=edge['label']
            if edge.get('status'):
                note=edge['status']+' · '+note
            tone='amber' if edge.get('status') or edge.get('basis')=='推测' else 'accent'
            if edge.get('lane'):
                local=True
                x=xs[edge['lane']]
                direction=1 if x<524 else -1
                tx=x+direction*26
                align='start' if direction>0 else 'end'
                span=919-tx if direction>0 else tx-132
                if width(note)*11.5 > span or '\n' in note:
                    raise ValueError(field+'.label 记录过长，缩短或改为无 lane 的整行注记')
                parts.append(f'<g class="seq-note"><circle cx="{x}" cy="{y+20}" r="3.2" fill="var(--{tone})"/>'
                             f'<path d="M{x} {y+20}h{direction*20}" stroke="var(--{tone})" stroke-width="1.5"/>'
                             f'<text text-anchor="{align}" x="{tx}" y="{y+24}" font-size="11.5" font-weight="600" '
                             f'font-family="var(--mono)" fill="var(--{tone})">{esc(note)}</text></g>')
                y+=44
                continue
            parts.extend([f'<g class="seq-note"><path d="M130 {y+2}H904L916 {y+14}V{y+38}H130Z" stroke="var(--{tone}-border)" fill="var(--surface)"/>',
                          f'<path d="M904 {y+2}v12h12" fill="none" stroke="var(--{tone}-border)"/>',
                          label(520,y+20,note,752,11.6,tone,True,field=field+'.label'),'</g>'])
            y+=44
            continue
        kind=edge['kind']
        basis=edge_basis(edge,True)
        samples[kind,basis]=None
        x,u=xs[edge['src']],xs[edge['dst']]
        mid=f'm{number}-{i}'
        tx=max(268,min((x+u)/2,785))
        ty=y+15
        words=edge['label']
        w=min(290, max(width(t) for t in words.split('\n'))*11.6+12)
        lh=30 if '\n' in words or w-7 < width(words)*11.6 else 16
        parts.extend([f'<defs><marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">{arrow_head(kind,"inset-subtle")}</marker></defs>',
                      f'<g data-edge="{i}"><path d="M{x} {y+34}H{u}" {line_style(kind,basis)} marker-end="url(#{mid})"/>',
                      f'<g class="edge-label"><rect x="{tx-w/2}" y="{ty-lh/2}" width="{w}" height="{lh}" fill="var(--inset-subtle)"/>',
                      label(tx,ty,words,w,11.6,LINES[kind],kind in ('恢复','故障'),True,field=field+'.label'),'</g>'])
        if edge.get('blocked'):
            blocked=True
            parts.append(f'<g class="edge-blocked" aria-label="阻断" transform="translate({u+(17 if x>u else -17)} {y+34})"><circle r="6" fill="var(--inset-subtle)"/>{BLOCK_MARK}</g>')
        parts.append('</g>')
        y+=48
    legend=''.join(f'<span class="uml-swatch"><i style="background:var(--uml-{ORIGINS[k]}-bg);border-color:var(--uml-{ORIGINS[k]}-bd)"></i>{"OEM 组件" if k=="OEM" else k}</span>' for k in used)
    marks='<span style="color:var(--accent)">●　现场记录</span>' if local else ''
    title=esc(item.get('toolbar') or '调用时序')
    return (f'<div class="diagram-toolbar"><div class="diagram-title"><span class="diagram-badge">SEQUENCE</span>{title}</div>'
            f'<div class="uml-legend-bar">{legend}</div></div><div class="svg-canvas-wrap">'+
            svg('diagram',item['title'],height,parts)+
            f'</div><div class="seq-caption"><div class="seq-legend">{marks}{edge_legend(samples,blocked)}</div></div>')

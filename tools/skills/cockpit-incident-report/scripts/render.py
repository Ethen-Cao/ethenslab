#!/usr/bin/env python3
"""Render one incident JSON as an offline Chinese engineering review."""
import argparse
import base64
from decimal import Decimal, ROUND_HALF_UP
from html import escape as h
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from diagrams import diagram, timeline
from validation import LEVELS, validate

ROOT = Path(__file__).resolve().parent.parent
TITLES = ['问题背景与结论摘要','核心结论与验证状态','故障事件时序图','根因分析与链路拆解',
          '初步解决方案与行动项','排查假设与验证记录','原始证据与出处']


def prose(value):
    """Allow only paired inline code spans. All original markup stays inert."""
    return re.sub(r'`([^`\n]+)`', r'<code class="ic">\1</code>', h(value))


def excerpt(item):
    lines = item['text'].split('\n')
    highlights = set(item.get('highlight', []))
    return '\n'.join(f'<span class="ln-hl">{h(line)}</span>' if n in highlights else h(line)
                     for n, line in enumerate(lines, 1))


def refs(item):
    return ' '.join(f'<a class="source-link" href="#{k}">[{k}]</a>' for k in item.get('refs', []))


def trace(ids):
    return f'<span class="sym-idx">{" · ".join(ids)}</span> ' if ids else ''


def symptom(s):
    value = prose(s['text'])
    if s.get('gap'):
        value += '（尚未解释 · ' + h(s['gap']) + '）'
    if s.get('refs'):
        value += ' ' + refs(s)
    return f'<li><span class="sym-idx">{s["id"]}</span><span>{value}</span>{tag(s["source"])}</li>'


def tag(text, kind='neutral'):
    return f'<span class="tag tag-{kind}">{h(text)}</span>'


def section(num, content, extra=''):
    return (f'<section class="section" id="sec-{num:02}"><div class="sec-head"><div class="sec-title-wrap">'
            f'<span class="sec-index">{num:02}</span><h2>{TITLES[num-1]}</h2></div>{extra}</div>'
            f'{content or "<p>当前材料未提供相关记录。</p>"}</section>')


def block(title, content):
    return f'<div class="sub-block"><div class="sub-block-head">{h(title)}</div>{content}</div>'


def table(headers, rows, ident=''):
    attr=f' id="{ident}"' if ident else ''
    head=''.join(f'<th scope="col">{h(k)}</th>' for k in headers)
    return (f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
            f'<tbody{attr}>{"".join(rows)}</tbody></table></div>')


def css_string(value):
    # CSS-escape every character, including markup delimiters in a title.
    return '"' + ''.join('\\'+format(ord(c),'x')+' ' for c in value)+'"'


def attachment(name, folder, title):
    path=(folder/name).resolve()
    if not path.is_relative_to(folder):
        raise ValueError('插图须在本案 JSON 所在目录或其子目录内')
    raw=path.read_bytes()
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        mime='png'
    elif raw.startswith(b'\xff\xd8\xff'):
        mime='jpeg'
    else:
        raise ValueError('实证插图仅支持 PNG/JPEG')
    return f'<img class="evidence-image" alt="{h(title)}" src="data:image/{mime};base64,{base64.b64encode(raw).decode()}">'


def render(data, folder, *, strict=False):
    data, warnings = validate(data)
    for message in warnings:
        print('提示 · ' + message, file=sys.stderr)
    if strict and warnings:
        raise ValueError(f'严格检查发现 {len(warnings)} 处待复核项')
    meta=''.join(f'<tr><th scope="row">{h(k)}</th><td class="mono">{h(v)}</td></tr>' for k,v in data['meta'].items())
    evidence = {e['id']: e for e in data['evidence']}

    rows, cards, tiers=[], [], []
    for f in data['findings']:
        level=f['level']
        if level not in tiers:
            tiers.append(level)
        badge=tag(level,LEVELS[level])
        links=refs(f)
        identity=trace(([f['id']] if 'id' in f else []) + f.get('symptomRefs', []))
        domain=h(f['domain'])
        gap=f'<div>待核实 · {prose(f["gap"])}</div>' if f.get('gap') else ''
        rows.append(f'<tr data-tier="{level}"><td>{badge}</td><td class="mono">{domain}</td>'
                    f'<td>{identity}{prose(f["claim"])}</td><td>{prose(f["basis"])} {links}{gap}</td></tr>')
        if f.get('summary'):
            heading = f.get('summaryTitle') or f['claim']
            style='vc-amber' if level in ('强推断','待确认') else 'vc-blue'
            cards.append(f'<div class="verdict-card {style}"><div class="verdict-card-title"><span>{prose(heading)}</span>{badge}</div>'
                         f'<div class="verdict-card-body">{prose(f["summary"])} {links}</div></div>')
    symptoms=''.join(symptom(s) for s in data['symptoms'])
    verdict=f'<div class="verdict-box"><div class="verdict-lead">{prose(data["lead"])}</div>'
    if cards:
        verdict+='<div class="verdict-grid">'+''.join(cards)+'</div>'
    if data.get('boundary'):
        verdict+=f'<div class="verdict-foot">{prose(data["boundary"])}</div>'
    sections=[section(1,block('问题背景',f'<ul class="symptom-list">{symptoms}</ul>')+block('结论摘要',verdict+'</div>'))]
    buttons='<button type="button" class="filter-btn active" aria-pressed="true" data-tier="all">全部</button>'
    buttons+=''.join(f'<button type="button" class="filter-btn" aria-pressed="false" data-tier="{t}">{t}</button>' for t in tiers)
    sections.append(section(2,table(['验证状态','所属域','技术结论','关键实证 / 边界说明'],rows,'verdict-tbody'),
                            f'<div class="filter-bar no-print" id="verdict-filters">{buttons}</div>'))

    events=data.get('events',[])
    inspectors, records=[],[]
    for i,e in enumerate(events):
        links=refs(e)
        attr=f'{h(e["domain"])} · {e.get("kind","记录")}'
        text=prose(e['text'])
        inspectors.append(f'<template id="event-{i}"><div class="ins-k">时间</div><div class="mono">{h(e["at"])}</div>'
                          f'<div class="ins-k">所属域</div><div>{attr}</div><div class="ins-k">详情</div><div>{text}</div><div class="ins-k">依据</div><div>{links}</div></template>')
        records.append(f'<tr><td>{h(e["at"])}<div class="print-source">{attr}</div></td><td>{text} {links}</td></tr>')
    chart=''
    if events:
        chart=(f'<div class="svg-shell">{timeline(events)}</div>'+''.join(inspectors)+
               '<div class="inspector" id="tl-inspector" aria-live="polite"></div>'
               '<table class="print-only print-events"><thead><tr><th>时间与所属域</th><th>事件详情与依据</th></tr></thead>'
               '<tbody>'+''.join(records)+'</tbody></table>')
    sections.append(section(3,chart,tag('选择节点查看依据 · 间距不代表时长','accent') if events else ''))

    charts=[]
    for i,item in enumerate(data.get('diagrams',[]),1):
        graphic=''
        if item['type']!='text':
            try:
                graphic=diagram(item,data['components'],i)
            except ValueError as exc:
                raise ValueError(f'diagrams[{i-1}].{exc}') from exc
        caption='证据缺口 · '+item['gap'] if 'gap' in item else item['note']
        note=f'<div class="diagram-caption">{prose(caption)} {refs(item)}</div>'
        if item.get('principles'):
            tiles=''.join(f'<div class="arch-prin-item"><strong>{h(pr["title"])}</strong>{prose(pr["text"])}</div>'
                          for pr in item['principles'])
            graphic+=f'<div class="arch-principles">{tiles}</div>'
        charts.append(block(f'4.{i} '+item['title'],f'<div class="diagram-card">{graphic}{note}</div>'))
    intervals=data.get('intervals',[])
    if intervals:
        longest=max(b['seconds'] for b in intervals) or 1
        bars=[]
        for b in intervals:
            color='accent' if b['kind']=='观测' else 'bar-neutral'
            bars.append(f'<div class="budget-row"><div>{b["kind"]} · {prose(b["label"])} {refs(b)}</div>'
                        f'<div class="bar-track"><div class="bar-fill" style="background:var(--{color});width:{b["seconds"]/longest*100:.5f}%"></div></div>'
                        f'<div class="mono" style="text-align:right;font-weight:600">{b["seconds"]} s</div></div>')
        names = {'配置': '配置时限', '观测': '观测间隔'}
        kinds = {b['kind'] for b in intervals}
        heading = '与'.join(name for kind,name in names.items() if kind in kinds)
        charts.append(block(f'4.{len(charts)+1} {heading}','<div class="budget-grid">'+''.join(bars)+'</div>'))
    for g in data.get('series',[]):
        rows=g['rows']
        cells=[f'<tr><td class="mono">{i}</td><td class="mono">{r["start"]}</td><td class="mono">{r["end"]}</td><td class="mono">{r["seconds"]} s</td></tr>'
               for i,r in enumerate(rows,1)]
        grid=table(['序号',g['startLabel'],g['endLabel'],'间隔'],cells)
        start=g.get('compareFrom',1)
        values=[Decimal(str(r['seconds'])) for r in rows[start-1:]]
        avg=(sum(values)/len(values)).quantize(Decimal('0.001'),rounding=ROUND_HALF_UP)
        text=(f'第 {start}–{len(rows)} 笔间隔为 `{min(values)}–{max(values)} s`，平均约 `{avg} s`。' if len(values)>1 else '')
        if 'total' in g:
            text+=f'共 {g["total"]} 笔，表中列出 {len(rows)} 笔。'
        foot=f'<div class="diagram-caption">{prose(text+g.get("note",""))} {refs(g)}</div>'
        charts.append(block(f'4.{len(charts)+1} '+g['title'],grid+foot))
    analysis=f'<p class="callout callout-accent">{prose(data["analysis"])}</p>' if data.get('analysis') else ''
    sections.append(section(4,analysis+''.join(charts) or '链路缺少直接证据，待核实。'))

    actions=[]
    for i,a in enumerate(data.get('actions',[]),1):
        versions=''.join(f'<span>{label}　<strong class="mono">{h(a[key])}</strong></span>'
                         for key,label in [('version','版本'),('affectedVersion','故障版本'),('targetVersion','计划合入版本')]
                         if a.get(key))
        priority=a.get('priority','')
        badge=' · '.join(filter(None,[priority,a['category']]))
        color={'P0':'priority','P1':'accent'}.get(priority,'neutral')
        actions.append(f'<div class="action-row"><div>{tag(badge,color)}</div><div><h3>{i}. {h(a["title"])}</h3>'
                       f'<p>{trace(a.get("findingRefs"))}{prose(a["desc"])} {refs(a)}</p><div class="action-meta"><span>责任方　<strong>{h(a.get("owner") or "待确认")}</strong></span>'
                       f'<span>·</span><span>当前状态　<strong>{h(a.get("status") or "待确认")}</strong></span>{versions}</div></div></div>')
    sections.append(section(5,'<div class="action-list">'+''.join(actions)+'</div>' if actions else '<p>初步解决方案与责任方待确认。</p>'))
    tests=[]
    for t in data.get('checks',[]):
        result=t.get('result','')
        if t.get('execution','已执行') != '已执行':
            result=t['execution'] + (' · '+t['gap'] if t.get('gap') else '')
        lvl=t['level']
        tests.append(f'<tr><td>{trace(t.get("findingRefs"))}{prose(t["question"])}</td><td>{prose(t["method"])}</td><td>{prose(result)} {refs(t)}</td>'
                     f'<td>{tag(lvl,LEVELS[lvl])}</td></tr>')
    sections.append(section(6,table(['待验假设','验证方法','实测 / 查证结果','判定'],tests,'hypotheses-tbody') if tests else ''))

    drawers, paper=[],[]
    for i,(key,e) in enumerate(evidence.items()):
        title=f'<span class="ev-summary-left">{key} · {h(e["title"])}</span>{tag(e["kind"],"accent")}'
        body=f'<div class="source-line">{h(e["source"])}</div>'
        raw=e.get('text','')
        if raw:
            body+=f'<pre class="code-block">{excerpt(e)}</pre>'
        if e.get('reviewNote'):
            body+=f'<div class="review-note">{prose(e["reviewNote"])}</div>'
        if e.get('image'):
            try:
                body+=attachment(e['image'],folder,e['title'])
            except (ValueError, OSError) as exc:
                raise ValueError(f'evidence[{i}].image {exc}') from exc
        drawers.append(f'<details class="ev-drawer" id="{key}"{" open" if i==0 else ""}><summary>{title}</summary><div class="ev-body">{body}</div></details>')
        cls='long' if sum(1+len(line)//94 for line in raw.splitlines())>50 else 'short'
        paper.append(f'<article class="{cls}"><h3>{title}</h3>{body}</article>')
    compact = len(paper)<=5 and not any(e.get('image') for e in evidence.values()) and sum(
        len(e['text'].splitlines())+len(e['text'])/70 for e in evidence.values()) < 20
    sections.append(section(7,'<div id="evidence-stack" class="evidence-stack">'+''.join(drawers)+
                            '</div><div class="print-only print-evidence">'+''.join(paper)+'</div>'))
    if compact:
        sections[-1]=sections[-1].replace('class="section"','class="section compact-evidence"',1)
    values={'TITLE':h(data['title']),'DOC':h(data['doc']),'META':meta,'SECTIONS':'\n'.join(sections),
            'DOC_CSS':css_string(data['doc']),'TITLE_CSS':css_string(data.get('shortTitle') or data['title'])}
    shell=(ROOT/'assets'/'report.html').read_text(encoding='utf-8')
    return re.sub(r'@@([A-Z_]+)@@',lambda m:values[m[1]],shell)


if __name__ == '__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--strict', action='store_true', help='未覆盖、孤立证据或其他待复核项将阻止生成')
    ap.add_argument('case', type=Path)
    ap.add_argument('html', type=Path, nargs='?', help='省略时仅校验输入')
    args=ap.parse_args()
    try:
        case=json.loads(args.case.read_text(encoding='utf-8'))
        result=render(case,args.case.resolve().parent,strict=args.strict)
        if args.html:
            if args.html.suffix.lower() not in ('.html','.htm'):
                raise ValueError('输出应指定 .html 文件')
            with args.html.open('x',encoding='utf-8') as out:
                out.write(result)
        print('输入结构与引用检查通过，结论 %d 条，时间记录 %d 条，证据 %d 组。' %
              (len(case['findings']),len(case.get('events',[])),len(case['evidence'])))
    except (OSError,KeyError,ValueError,TypeError,AttributeError) as exc:
        ap.error(str(exc))

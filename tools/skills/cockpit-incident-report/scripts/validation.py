"""Validate an incident before rendering. Never infer facts or links from prose."""
from copy import deepcopy
import math
from decimal import Decimal
import re

from diagrams import BASIS_STYLES, LINES, ORIGINS, edge_basis

LEVELS = {'已证实':'proved', '强推断':'inferred', '待确认':'neutral', '已排除':'excluded'}
PENDING = ('强推断', '待确认')
NO_RESULT = {'未执行', '尚未核验', '未核验', '证据缺失', '待核验', '待确认', '尚未执行', '未检查', '未验证'}


def fail(path, message):
    raise ValueError(f'{path} {message}')


def text(value, path):
    if not isinstance(value, str) or not value.strip():
        fail(path, '应为非空文本')
    return value


def fields(row, path, required='', optional=''):
    if not isinstance(row, dict):
        fail(path or '根节点', '应为对象')
    required = required.split()
    for name in required + optional.split():
        key = f'{path}.{name}' if path else name
        if name in required:
            if name not in row:
                fail(key, '缺少必填字段')
            text(row[name], key)
        elif name in row and not isinstance(row[name], str):
            fail(key, '应为文本')


def choice(value, values, path):
    if not isinstance(value, str) or value not in values:
        fail(path, '可选值为 ' + '、'.join(values))


def array(value, path, required=False):
    if not isinstance(value, list) or (required and not value):
        fail(path, '应为非空数组' if required else '应为数组')
    return value


def items(data, key, required=False):
    for i, row in enumerate(array(data.get(key, []), key, required)):
        path = f'{key}[{i}]'
        if not isinstance(row, dict):
            fail(path, '应为对象')
        yield path, row


def index(data, key, prefix, warnings):
    """Only user-supplied IDs are valid targets. Positional legacy labels are display-only."""
    rows = list(items(data, key, True))
    result = {}
    for path, row in rows:
        if 'id' not in row and prefix != 'E':
            continue
        name = text(row.get('id'), path + '.id')
        if not re.fullmatch(prefix + r'[1-9][0-9]*', name) or name in result:
            fail(path + '.id', f'编号必须唯一，格式如 {prefix}1、{prefix}2')
        result[name] = row
    n = 1
    for path, row in rows:
        if 'id' not in row:
            warnings.append(f'{path}.id 缺少稳定编号，按旧格式展示')
            if prefix == 'S':
                while f'S{n}' in result:
                    n += 1
                row['id'] = f'S{n}'
                n += 1
    return result


def references(row, path, key, targets, required=False):
    loc = path + '.' + key if path else key
    values = array(row.get(key, []), loc, required)
    seen = set()
    for i, name in enumerate(values):
        if not isinstance(name, str) or name not in targets:
            fail(f'{loc}[{i}]', f'未定义的引用 {str(name)[:50]}')
        if name in seen:
            fail(f'{loc}[{i}]', '重复引用 ' + name)
        seen.add(name)
    return values


def check_components(data):
    components = data.get('components', {})
    if not isinstance(components, dict):
        fail('components', '应为组件对象')
    for key, value in components.items():
        path = f'components.{key}'
        text(key, 'components 的键')
        if not isinstance(value, list) or len(value) != 3:
            fail(path, '需要三项数组 [真实组件名, 中文功能, 来源]')
        text(value[0], path + '[0]')
        text(value[1], path + '[1]')
        choice(value[2], ORIGINS, path + '[2]')
    return components


def check_diagram(row, path, components, findings, warnings):
    seq = row['type'] == 'sequence'
    if not components:
        fail(path + '.layout', '绘图前需提供非空的顶层 components 对象')
    layout = array(row.get('layout'), path + '.layout', True)
    if seq and not 2 <= len(layout) <= 9:
        fail(path + '.layout', '时序图需要 2–9 条泳道')
    positions = {}
    for i, group in enumerate([layout] if seq else layout):
        p = path + '.layout' + ('' if seq else f'[{i}]')
        if not seq and not 1 <= len(array(group, p)) <= 4:
            fail(p, '架构图每行需要 1–4 个组件')
        for j, key in enumerate(group):
            if not isinstance(key, str) or key not in components or key in positions:
                fail(f'{p}[{j}]', '组件未定义或重复')
            positions[key] = i

    tracks = set()
    for j, link in enumerate(array(row.get('links'), path + '.links', True)):
        p = f'{path}.links[{j}]'
        fields(link, p, 'kind label', 'when phase status lane')
        if link['kind'] == '注记':
            if not seq or any(k in link for k in ('src', 'dst', 'points', 'blocked', 'labelAt')):
                fail(p + '.kind', '注记仅用于时序图，不能画作箭头')
            if 'lane' in link and link['lane'] not in positions:
                fail(p+'.lane','注记须指向本图泳道')
            if 'basis' in link:
                choice(link['basis'], BASIS_STYLES, p + '.basis')
            references(link, p, 'findingRefs', findings)
            continue
        if 'lane' in link:
            fail(p+'.lane','仅时序图注记可以指定单一泳道')
        fields(link, p, 'src dst')
        if link.get('status') or re.search('未见.{0,5}(?:发出|发送|补发)|未(?:再|观察到|补)?发送|未补发|没有发出',link['label']):
            fail(p+'.label','未观察到发送请用时序注记，不画阻断或调用箭头')
        choice(link['kind'], LINES, p + '.kind')
        src, dst = link['src'], link['dst']
        for side in ('src', 'dst'):
            if link[side] not in positions:
                fail(p + '.' + side, '组件不在图内')
        if src == dst:
            fail(p + '.dst', '起点和终点应不同')
        if not seq and 'boxes' not in row:
            if abs(positions[src] - positions[dst]) != 1:
                fail(p + '.dst', '架构连线应连接相邻两行')
            x = link.get('offset', 0)
            if type(x) is not int or abs(x) > 54:
                fail(p + '.offset', '须为 -54 到 54 的整数')
            track = (frozenset((src, dst)), x)
            if track in tracks:
                fail(p + '.offset', '同一链路的箭头需用不同偏移量错开')
            tracks.add(track)
        if 'blocked' in link and type(link['blocked']) is not bool:
            fail(p + '.blocked', '应为布尔值')
        kind = link['kind']
        basis = edge_basis(link, seq)
        if basis is None and 'basis' not in link:
            warnings.append(p + '.basis 旧时序线缺少依据类型，需确认是实测、推测还是设计')
        else:
            choice(basis, BASIS_STYLES, p + '.basis')
            if kind in ('设计', '推测') and basis != kind:
                fail(p + '.basis', '与 kind 冲突')
        if link.get('blocked') and basis not in ('推测', '实测'):
            fail(p + '.blocked', '请区分实测阻断或推测阻断')
        for k in references(link, p, 'findingRefs', findings):
            level = findings[k]['level']
            if basis == '实测' and level != '已证实':
                fail(p + '.basis', f'实测箭头与 {k} 的判定 {level} 不一致')
            if basis == '推测' and level not in PENDING:
                fail(p + '.basis', f'推测箭头与 {k} 的判定 {level} 不一致')


def review_wording(sentence, path, claims, warnings):
    """A narrow editorial warning only. Judging the underlying facts requires the reviewer."""
    if not sentence or not any(f['level'] in PENDING for f in claims):
        return
    for part in re.split(r'[。！？\n]', sentence):
        if (re.search('已证实|已确认|已查明|根因是|根因为|确定为|导致|必然|坐实', part)
                and not re.search('疑似|可能|推测|待确认|待核|不排除|尚|未能|未确认|未证实|无法|不能|假设|若|如果|或许|优先核查|是否', part)):
            warnings.append(path + ' 含确定性措辞，请对照关联结论的推断或待确认等级复核')
            break


def duration(row, p, pair=False):
    def number(k):
        n = row.get(k)
        if type(n) not in (int,float) or (type(n) is float and not math.isfinite(n)) or n < 0:
            fail(p+'.'+k,'须为有限非负数值')
        return Decimal(str(n))
    def clock(k):
        v = text(row.get(k),p+'.'+k)
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?', v):
            fail(p+'.'+k, '应为 HH:MM:SS 或附带 1–6 位小数')
        hh,mm,ss=v.split(':')
        return int(hh)*3600 + int(mm)*60 + Decimal(ss)
    seconds=number('seconds')
    if pair or 'start' in row or 'end' in row or 'startClock' in row or 'endClock' in row:
        for key in ('startClock','endClock'):
            if key in row:
                text(row[key],p+'.'+key)
        if row.get('startClock') != row.get('endClock'):
            fail(p+'.startClock','跨时钟数据需先对时，不能直接相减')
        delta=clock('end') - clock('start')
        if delta!=seconds:
            fail(p+'.seconds',f'与同日同域原始时差 {delta} s 不符')
    if 'rawValue' in row or 'rawUnit' in row:
        units={'s':1, 'ms':1000,'us':1000000,'μs':1000000,'µs':1000000}
        choice(row.get('rawUnit'),units,p+'.rawUnit')
        if number('rawValue')/units[row['rawUnit']] != seconds:
            fail(p+'.seconds','原始计数与秒数换算不符')


def validate(source):
    data = deepcopy(source)
    warnings = []
    fields(data, '', 'title doc lead', 'shortTitle boundary analysis')
    if not isinstance(data.get('meta'), dict) or not data['meta']:
        fail('meta', '请提供非空的头部信息对象')
    for key, value in data['meta'].items():
        text(key, 'meta 的键')
        text(value, f'meta.{key}')
    if len(data['lead'].replace('`','')) > 120:
        warnings.append('lead 超过 120 字，请保留现象与核心判断，细节移到结论表')
    evidence = index(data, 'evidence', 'E', warnings)
    symptoms = index(data, 'symptoms', 'S', warnings)
    findings = index(data, 'findings', 'F', warnings)
    used, covered = set(), set()

    def cite(row, path, required=True):
        used.update(references(row, path, 'refs', evidence, required))

    for p, e in items(data, 'evidence'):
        fields(e, p, 'title kind source', 'text image reviewNote')
        nums = array(e.get('highlight', []),p+'.highlight')
        n = len(e['text'].split('\n')) if e.get('text') else 0
        if any(type(i) is not int or not 1 <= i <= n for i in nums) or len(set(nums)) != len(nums):
            fail(p+'.highlight','须使用节选内不重复的行号，从 1 起算')
        if not e.get('image', '').strip() and not e.get('text', '').strip():
            fail(p, '需要 text 节选或 image 插图')
    for p, f in items(data, 'findings'):
        fields(f, p, 'domain claim basis level', 'summary summaryTitle gap')
        if f.get('summary'):
            title=f.get('summaryTitle','').strip().replace('`','')
            bare=re.sub(r'^(?:异常|问题|现象|结论|假设)[一二三四五六七八九0-9]*[ .·｜|：:]+','',title)
            squash=lambda x: re.sub(r'[\s·,，、/|｜+&-]+','',x).lower()
            if (not bare or len(title)>28 or squash(bare)==squash(f['domain'])
                    or bare in (f['level'],'根因分析','问题分析','结论摘要')
                    or re.fullmatch(r'[A-Za-z0-9_.]+(?:\s*[/·|+&]\s*[A-Za-z0-9_.]+)+',bare)):
                warnings.append(p+'.summaryTitle 需用独立的短标题写明问题点（不超过 28 字），请勿仅写域名、等级或栏目名')
        choice(f['level'], LEVELS, p + '.level')
        if f['level'] in PENDING:
            text(f.get('gap'), p + '.gap')
        cite(f, p)
        sn = references(f, p, 'symptomRefs', symptoms)
        if not sn:
            warnings.append(p + '.symptomRefs 尚未关联客户现象')
        covered.update(sn)
        if 'summaryLevel' in f and f['summaryLevel'] != f['level']:
            fail(p + '.summaryLevel', '摘要须沿用本条结论的 level')
        for key in ('claim', 'summary', 'summaryTitle'):
            review_wording(f.get(key), p + '.' + key, [f], warnings)
    for p, s in items(data, 'symptoms'):
        fields(s, p, 'source text', 'gap')
        cite(s, p, False)
        if s['id'] not in covered and not s.get('gap', '').strip():
            warnings.append(f'{p} {s["id"]} 未被结论覆盖，请关联或在 gap 说明尚未解释的原因')

    review_wording(data['title'], 'title', data['findings'], warnings)
    for field in ('lead', 'analysis'):
        ids = references(data, '', field+'FindingRefs', findings)
        claims = [findings[k] for k in ids] if ids else data['findings']
        review_wording(data.get(field), field, claims, warnings)
    for p, e in items(data, 'events'):
        fields(e, p, 'at domain label text', 'tick')
        kind = e.get('kind', '记录')
        choice(kind, ('记录', '故障', '恢复', '推测'), p + '.kind')
        cite(e, p)
        for key in references(e, p, 'findingRefs', findings):
            level = findings[key]['level']
            if level == '已排除' or (level in PENDING) != (kind == '推测'):
                fail(p + '.kind', f'事件与 {key} 的判定 {level} 不一致')
    components = check_components(data)
    for p, d in items(data, 'diagrams'):
        fields(d, p, 'type title', 'note gap toolbar frame timeLabel')
        for i, pr in enumerate(array(d.get('principles',[]), p+'.principles')):
            fields(pr,f'{p}.principles[{i}]','title text')
        choice(d['type'], ('architecture', 'sequence', 'text'), p + '.type')
        if 'gap' in d:
            if d['type'] != 'text' or any(k in d for k in ('note', 'links', 'layout')):
                fail(p + '.gap', '纯缺口仅适用于无 note、连线和布局的 text 项')
            text(d['gap'], p + '.gap')
            cite(d, p, False)
        else:
            text(d.get('note'), p + '.note')
            cite(d, p)
        if d['type'] != 'text':
            check_diagram(d, p, components, findings, warnings)
            for i, link in enumerate(d['links']):
                if 'refs' in link:
                    ids = references(link, f'{p}.links[{i}]', 'refs', evidence, True)
                    if not set(ids).issubset(d['refs']):
                        fail(f'{p}.links[{i}].refs', '连线证据需同时出现在图注 refs')
        ids = references(d, p, 'findingRefs', findings)
        for key in ('title','note'):
            review_wording(d.get(key), p+'.'+key, [findings[k] for k in ids], warnings)
    for p, b in items(data, 'intervals'):
        fields(b, p, 'label kind')
        choice(b['kind'], ('配置','观测'), p + '.kind')
        duration(b,p)
        cite(b, p)
    for p, group in items(data,'series'):
        fields(group,p,'title startLabel endLabel','note')
        rows=array(group.get('rows'),p+'.rows',True)
        for i,r in enumerate(rows):
            q=f'{p}.rows[{i}]'
            fields(r,q,'start end')
            duration(r,q,True)
        start=group.get('compareFrom',1)
        if type(start) is not int or not 1 <= start <= len(rows):
            fail(p+'.compareFrom','请填写起始样本序号，从 1 起算')
        if 'total' in group and (type(group['total']) is not int or group['total']<len(rows)):
            fail(p+'.total','母样本数不能小于列出的样本数')
        cite(group,p)
    for p, a in items(data, 'actions'):
        fields(a, p, 'category title desc', 'owner priority status version affectedVersion targetVersion')
        cite(a, p, False)
        ids = references(a, p, 'findingRefs', findings)
        if not ids:
            warnings.append(p + '.findingRefs 缺少对应的调查结论')
        for field in ('title', 'desc'):
            review_wording(a[field], p+'.'+field, [findings[k] for k in ids], warnings)
    for p, c in items(data, 'checks'):
        fields(c, p, 'question method level', 'result gap')
        choice(c['level'], LEVELS, p + '.level')
        result = c.get('result', '').strip().rstrip('。.')
        if 'execution' not in c and c['level'] == '待确认' and result in NO_RESULT:
            # Retain older pending rows without treating a placeholder as a test result.
            if result != '证据缺失':
                c['execution'] = '未执行'
            else:
                c['execution'] = '证据缺失'
                if not c.get('gap'):
                    warnings.append(p + '.gap 请标明缺失的证据')
                    c['gap'] = '缺失的证据范围待补充'
        state = c.get('execution', '已执行')
        choice(state, ('已执行', '未执行', '证据缺失'), p + '.execution')
        if state == '已执行':
            text(c.get('result'), p + '.result')
            if result in NO_RESULT:
                fail(p + '.result', '已执行的核验应填写实际结果，不能只写待核验状态')
            if 'gap' in c:
                fail(p + '.gap', '已执行项请在 result 中写明核验结果和边界')
        else:
            if c['level'] != '待确认':
                fail(p + '.level', '未执行或证据缺失只能标为待确认')
            if state == '证据缺失' or 'gap' in c:
                text(c.get('gap'), p + '.gap')
            if result and result not in NO_RESULT:
                fail(p + '.result', '未执行项不能填实测结论，请用 gap 写明缺口')
        cite(c, p, state == '已执行')
        for key in references(c, p, 'findingRefs', findings):
            if findings[key]['level'] != c['level']:
                fail(p + '.level', f'与同一命题 {key} 的判定不一致')
    for key in evidence:
        if key not in used:
            warnings.append(f'evidence {key} 没有被正文引用，请核查来源与关联')
    return data, warnings

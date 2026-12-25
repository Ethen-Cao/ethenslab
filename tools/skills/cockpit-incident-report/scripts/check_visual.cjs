#!/usr/bin/env node
// 仅检查可信的本地单文件报告。除显式指定的截图外，不写文件。
'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { parseArgs } = require('node:util');
const usage = '用法：node check_visual.cjs 目标.html [基准.html] [--screens 新目录]';

async function launch() {
  const runtime = path.join(os.homedir(), '.cache/codex-runtimes/codex-primary-runtime/dependencies/node');
  const paths = [process.cwd(), __dirname, path.dirname(path.dirname(process.execPath)), runtime];
  let chromium;
  try { chromium = require(require.resolve('playwright', { paths })).chromium; }
  catch { throw Error('无法加载 Playwright。请检查当前项目、NODE_PATH 或 Codex 运行时。'); }
  const names = process.env.CHROME_PATH ? [process.env.CHROME_PATH] :
    ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', chromium.executablePath()];
  const executablePath = names.flatMap(name => name.includes(path.sep) ? [path.resolve(name)] :
    (process.env.PATH || '').split(path.delimiter).map(dir => path.join(dir, name))).find(f => {
    try { fs.accessSync(f, fs.constants.X_OK); return fs.statSync(f).isFile(); } catch { return false; }
  });
  if (!executablePath) throw Error('找不到 Chrome / Chromium。请检查 CHROME_PATH。');
  return chromium.launch({ executablePath, headless: true, args: ['--disable-background-networking'] })
    .catch(() => { throw Error('Playwright 无法启动浏览器。请检查 CHROME_PATH 和无界面启动权限。'); });
}

// 1440 × 960 视口下的原版实测值。按元素职责比较，允许省略无数据的模块。
const fonts = {
  sans: '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif',
  mono: '"JetBrains Mono", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, "Liberation Mono", monospace'
};
const roles = {
  // 选择器、字号、字重、行高、字族、前景色
  正文: ['body', 14, 400, 23.1],
  标题: ['h1', 22, 700, 29.04],
  章节: ['main h2', 16.5, 700, 27.225],
  小节: ['.sub-block-head', 13, 700, 21.45],
  版本: ['.meta-table td', 13, 400, 18.85, 'mono'],
  现象: ['.symptom-list li', 13.5, 400, 22.275],
  总述: ['.verdict-lead', 14, 600, 21.7],
  摘要题: ['.verdict-card-title', 13, 700, 21.45],
  摘要文: ['.verdict-card-body', 12.8, 400, 21.12, 'sans', 'ink-secondary'],
  边界: ['.verdict-foot', 12.5, 400, 20, 'sans', 'ink-secondary'],
  表头: ['#sec-02 thead th', 11.5, 600, 18.975, 'mono', 'ink-muted'],
  领域: ['#verdict-tbody td:nth-child(2)', 12, 400, 19.8, 'mono'],
  结论: ['#verdict-tbody td:nth-child(3)', 13, 500, 21.45],
  实证: ['#verdict-tbody td:nth-child(4)', 12.5, 400, 20.625, 'sans', 'ink-secondary'],
  时序详情: ['#tl-inspector', 13, 400, 21.45],
  图题: ['.diagram-title', 13, 700, 21.45],
  图例: ['.uml-legend-bar', 12, 400, 19.8, 'sans', 'ink-secondary'],
  行动题: ['.action-row h3', 14, 600, 23.1],
  行动: ['.action-row p', 13, 400, 21.45, 'sans', 'ink-secondary'],
  假设: ['#sec-06 td:first-child', 13, 500, 21.45],
  证据题: ['#evidence-stack summary', 13.5, 600, 22.275],
  日志: ['.ev-body pre', 12, 400, 18.6, 'mono', 'code-ink']
};
const palette = 'bg surface inset inset-subtle border ink ink-secondary ink-muted accent red amber green code-bg code-ink uml-line uml-oem-bg uml-native-bg uml-vendor-bg uml-hardware-bg'.split(' ');
const colors = [
  'f8fafc ffffff f1f5f9 f8fafc e2e8f0 0f172a 334155 526479 0f4c81 b42318 92400e 166534 0f172a e2e8f0 506176 cbe4fc d5f2de fff1b6 e2e4e7',
  '0d1117 161b22 1c2128 131820 30363d e6edf3 c9d1d9 a5b3c4 58a6ff ff9891 f2bd78 80d4a0 090d13 e6edf3 9eafc2 103f6b 153f30 4a3c12 34373c'
].map(s => Object.fromEntries(s.split(' ').map((c, i) => [palette[i], '#' + c])));
const layout = { '.layout': '1280px', nav: '224px', main: '960px', 'main/gap': '28px',
  '.section/padding': '22px 26px', '.verdict-box/padding': '14px 16px', '.verdict-grid/gap': '12px',
  '.diagram-svg/minWidth': '780px', '.timeline-svg/minWidth': '780px' };

function measure({ roles, palette, layout, fonts }) {
  const all = q => [...document.querySelectorAll(q)];
  const css = q => document.querySelector(q) && getComputedStyle(document.querySelector(q));
  const ctx = document.createElement('canvas').getContext('2d');
  const hex = color => { ctx.fillStyle = 'transparent'; ctx.fillStyle = color; return ctx.fillStyle; };
  const entries = (list, fn) => Object.fromEntries(list.map(k => [k, fn(k)]));
  const text = entries(Object.keys(roles), k => [...new Set(all(roles[k][0]).map(e => {
    const s = getComputedStyle(e);
    const family = Object.keys(fonts).find(f => fonts[f] === s.fontFamily) || s.fontFamily;
    return [s.fontSize, s.fontWeight, s.lineHeight, family, hex(s.color)].join('/');
  }))]);
  const lead = document.querySelector('.verdict-lead');
  return {
    text, colors: entries(palette, k => hex(css('body').getPropertyValue('--' + k).trim())),
    backgrounds: entries(['body', '.section', '.verdict-box', '#sec-02 th', '.ev-body pre'],
      q => css(q) && hex(css(q).backgroundColor)),
    layout: entries(Object.keys(layout), k => {
      const [q, prop = 'width'] = k.split('/');
      return css(q)?.[prop];
    }),
    columns: all('#sec-02 thead th').map(e => e.offsetWidth),
    lines: lead && Math.round(lead.offsetHeight / parseFloat(getComputedStyle(lead).lineHeight)),
    cards: all('.verdict-card').length
  };
}

const hard = new Set(), warn = new Set();
// 实际回退字体随平台和中英文内容变化，只列出抽样结果，避免按字形差异拒稿。
async function platformFonts(page, name) {
  const session = await page.context().newCDPSession(page);
  await session.send('DOM.enable');
  await session.send('CSS.enable');
  const { root } = await session.send('DOM.getDocument', {depth:1});
  const sample = [];
  for (const key of ['标题','领域','结论','实证']) {
    const {nodeId} = await session.send('DOM.querySelector', {nodeId:root.nodeId, selector:roles[key][0]});
    if (!nodeId) continue;
    const {fonts} = await session.send('CSS.getPlatformFontsForNode', {nodeId});
    sample.push(key + ' ' + [...new Set(fonts.map(f => f.familyName))].join('+'));
  }
  console.log(name, '实际字体抽样', sample.join('，'));
  await session.detach();
}

function compare(result, reference, theme) {
  const mode = ['浅色', '深色'][theme];
  const expected = reference?.colors || colors[theme];
  const diff = (name, got, ref) => {
    if (got !== ref) hard.add(`${name} 实测 ${got}，基准 ${ref}`);
  };
  for (const k of palette) diff(`${mode} --${k}`, result.colors[k], expected[k]);
  for (const [q, k] of Object.entries({ body: 'bg', '.section': 'surface', '.verdict-box': 'inset-subtle',
    '#sec-02 th': 'inset', '.ev-body pre': 'code-bg' })) {
    if (result.backgrounds[q]) diff(`${mode} ${q} 背景`, result.backgrounds[q], reference?.backgrounds[q] || expected[k]);
  }
  for (const [k, [, px, weight, line, family = 'sans', token = 'ink']] of Object.entries(roles)) {
    const signatures = reference?.text[k].length ? reference.text[k] :
      [[px + 'px', weight, line + 'px', family, expected[token]].join('/')];
    if (!result.text[k].length && '正文 标题 章节 总述 表头 领域 结论 实证'.split(' ').includes(k))
      hard.add('缺少' + k);
    for (const s of result.text[k]) if (!signatures.includes(s)) diff(mode + ' ' + k, s, signatures.join(' 或 '));
  }
  if (theme) return;
  for (const [k, actual] of Object.entries(result.layout)) {
    if (actual === undefined && /^(\.verdict-grid|\.diagram-svg|\.timeline-svg)/.test(k)) continue;
    diff(k, actual, reference?.layout[k] || layout[k]);
  }
  const base = reference?.columns || [116, 154, 345, 289];
  const { columns, lines, cards } = result;
  console.log('02 列宽', columns.join('/'), '基准', base.join('/'), '总述行数', lines, '摘要卡数', cards);
  for (const k of ['领域', '结论', '实证']) console.log('02 ' + k, result.text[k].join(' | '));
  if (columns.length !== 4) hard.add('02 表头应为四列');
  else if (columns.some((w, i) => Math.abs(w - base[i]) > Math.max(40, base[i] * .25)))
    warn.add('02 列宽偏离基准，请检查领域换行和结论栏是否被挤压');
  if (lines > Math.max(2, reference?.lines || 1)) warn.add('01 总述超过两行，请检查是否可精简');
  if (cards > Math.max(2, reference?.cards || 2)) warn.add('01 摘要卡超过两张，请检查是否可按现象合并');
}

// 使用 SVG 自身坐标，兼容缩放与分组平移。文字按墨迹高度比较，避免把字体行距当成重叠。
function graphics() {
  const ctx = document.createElement('canvas').getContext('2d');
  const result = { hard: [], warn: [], counts: [] };
  const charts = document.querySelectorAll('.diagram-svg,.timeline-svg,.svg-canvas-wrap > svg,.svg-shell > svg');
  for (const svg of charts) {
    const section = svg.closest('section')?.id || 'svg';
    const index = 1 + result.counts.filter(c => c.startsWith(section + '/')).length;
    const prefix = section + '/' + index;
    const report = (message, level = 'hard') => result[level].push(prefix + ' ' + message);
    if (!svg.clientWidth || !svg.clientHeight) { report('图不可见'); continue; }
    const all = q => [...svg.querySelectorAll(q)].filter(e => !e.closest('defs,marker,clipPath') && e.getClientRects().length);
    const matrix = e => DOMMatrix.fromMatrix(svg.getScreenCTM().inverse().multiply(e.getScreenCTM()));
    const vb = svg.viewBox.baseVal;
    const box = e => {
      const b = e.getBBox(), m = matrix(e);
      if (e.matches('text') && e.getNumberOfChars() && !e.querySelector('tspan[y], tspan[dy]')) {
        const s = getComputedStyle(e);
        ctx.font = s.fontWeight + ' 100px ' + s.fontFamily;
        const ink = ctx.measureText(e.textContent), scale = parseFloat(s.fontSize) / 100;
        b.y = e.getStartPositionOfChar(0).y - ink.actualBoundingBoxAscent * scale;
        b.height = (ink.actualBoundingBoxAscent + ink.actualBoundingBoxDescent) * scale;
      }
      const a = m.transformPoint(b), z = m.transformPoint({x: b.x + b.width, y: b.y + b.height});
      return { e, x: Math.min(a.x,z.x), y: Math.min(a.y,z.y), r: Math.max(a.x,z.x), b: Math.max(a.y,z.y) };
    };
    const at = a => '(' + Math.round(a.x) + ',' + Math.round(a.y) + ')';
    const inside = (a, p, gap = 1) => p.x > a.x + gap && p.x < a.r - gap && p.y > a.y + gap && p.y < a.b - gap;
    const overlap = (a, b, gap = 1) => Math.min(a.r,b.r) - Math.max(a.x,b.x) > gap &&
      Math.min(a.b,b.b) - Math.max(a.y,b.y) > gap;
    const contains = (a,b) => inside(a,b,-1) && inside(a,{x:b.r,y:b.b},-1);
    const pairs = (items, msg) => items.forEach((a,i) => {
      for (const b of items.slice(i+1)) if (overlap(a,b)) report(msg + at(a) + ' / ' + at(b));
    });
    const labels = all('text').map(box);
    const rects = all('rect:not(.shadow)').map(box);
    const known = 'rect[data-node],.uml-comp rect.body,.uml-node-hardware .n-front,.seq-lane rect,.tl-item rect';
    let nodes = rects.filter(a => a.e.matches(known));
    // 旧扁平 SVG 只推断带边框、含文字且非容器的矩形。推断结果只作提示。
    const inferred = !nodes.length;
    if (inferred) nodes = rects.filter(a => a.b - a.y >= 30 && getComputedStyle(a.e).stroke !== 'none' &&
      !rects.some(b => b !== a && contains(a,b)) && labels.some(b => contains(a,b)));
    const shields = rects.filter(a => !nodes.includes(a) && a.b - a.y <= 50 && getComputedStyle(a.e).fill !== 'none');
    const tagSelector = '.edge-label,.edge-blocked,.legend,[data-legend],.uml-note:not(.uml-comp),.seq-note';
    const tags = all(tagSelector).map(box);
    pairs(labels, '文字重叠');
    pairs(tags, '标签或标记相互遮挡');
    pairs(nodes, '节点重叠');
    for (const a of [...labels,...nodes,...tags]) {
      if (vb.width && (a.x < vb.x-1 || a.y < vb.y-1 || a.r > vb.x+vb.width+1 || a.b > vb.y+vb.height+1))
        report('超出画布' + at(a));
    }
    for (const n of nodes) {
      for (const t of tags) if (overlap(n,t)) report('标签覆盖节点' + at(t) + ' / ' + at(n));
      for (const t of labels) if (overlap(n,t) && !contains(n,t))
        report('文字跨节点边界' + at(t) + ' / ' + at(n), inferred ? 'warn' : 'hard');
    }
    const edges = all('path,line,polyline').filter(e => {
      if (e.closest('.legend,[data-legend]')) return false;
      const s = getComputedStyle(e);
      return s.markerEnd !== 'none' || s.markerStart !== 'none';
    });
    for (const group of all('g[data-edge]')) {
      if (!edges.some(e => group.contains(e))) report('缺少箭头' + at(box(group)));
    }
    result.counts.push(prefix + ' ' + [nodes.length, labels.length, edges.length].join('/'));
    for (const [i,e] of edges.entries()) {
      const m = matrix(e), length = e.getTotalLength();
      const steps = Math.max(1,Math.min(10000,Math.ceil(length)));
      const pts = Array.from({length:steps+1}, (_,j) => m.transformPoint(e.getPointAtLength(length*j/steps)));
      const id = '连线' + (i+1) + at(pts[0]) + '→' + at(pts.at(-1));
      const marker = getComputedStyle(e).markerEnd.match(/#([^"')]+)/)?.[1];
      if (marker && !document.getElementById(marker)?.matches('marker')) report(id + ' 箭头未定义');
      if (!length) report(id + ' 零长度');
      if (vb.width && pts.some(p => p.x < vb.x-1 || p.y < vb.y-1 || p.x > vb.x+vb.width+1 || p.y > vb.y+vb.height+1))
        report(id + ' 超出画布');
      // 跳过正交折点附近至多一个跨段采样间隔。
      let oblique = 0;
      for (let j=1;j<pts.length;j++) {
        const a = pts[j-1], b = pts[j];
        oblique = Math.min(Math.abs(a.x-b.x), Math.abs(a.y-b.y)) > .01 ? oblique+1 : 0;
        if (oblique >= 3) { report(id + ' 非正交' + at(a)); break; }
      }
      for (const n of nodes) {
        if (inside(n,pts[0]) || inside(n,pts.at(-1))) continue;
        const hit = pts.find(p => inside(n,p));
        if (hit) report(id + ' 穿过无关节点' + at(n) + '，交点' + at(hit), inferred ? 'warn' : 'hard');
      }
      const owner = e.closest('[data-edge]');
      for (const tag of tags) {
        if (owner?.contains(tag.e) || (!owner && tag.e.matches('.edge-blocked'))) continue;
        if (pts.some(p => inside(tag,p))) report(id + ' 命中其他标签或图例' + at(tag));
      }
      for (const t of labels) {
        if (t.e.closest(tagSelector) || !pts.some(p => inside(t,p))) continue;
        if (!shields.some(a => contains(a,t) && e.compareDocumentPosition(a.e) & Node.DOCUMENT_POSITION_FOLLOWING))
          report(id + ' 穿过文字' + at(t), 'warn');
      }
    }
    const card = svg.closest('.diagram-card');
    const swatches = [...(card?.querySelectorAll('.uml-swatch i') || [])].map(e => getComputedStyle(e).backgroundColor);
    const fills = new Set(nodes.filter(n => !n.e.closest('.tl-item,.uml-ghost,.seq-lane[data-kind="domain"]')).map(n => getComputedStyle(n.e).fill));
    if (card && [...fills].some(c => !swatches.includes(c))) report('节点填色缺少对应图例', 'warn');
    const style = e => [getComputedStyle(e).stroke, getComputedStyle(e).strokeDasharray].join('/');
    const keys = [...(card?.querySelectorAll('.seq-legend svg > path') || [])].map(style);
    if (edges.some(e => e.closest('[data-edge]') && !keys.includes(style(e))))
      report('连线颜色或线型缺少对应图例', 'warn');
  }
  return result;
}

function interaction() {
  const all = q => [...document.querySelectorAll(q)], byId = id => document.getElementById(id);
  const issues = [];
  const toc = all('nav a[href^="#"]'), sections = all('main .section');
  if (!toc.length || toc.length !== sections.length || toc.some((a,i) => byId(a.hash.slice(1)) !== sections[i]))
    issues.push('目录与章节不对应');
  const rows = () => all('#verdict-tbody tr').filter(r => r.offsetHeight);
  const tiers = rows().map(r => r.cells[0]?.textContent.trim());
  const buttons = all('#verdict-filters button:not(:disabled)');
  if (!buttons.some(b => b.dataset.tier === 'all') || tiers.some(t => !buttons.some(b => b.textContent.trim() === t)))
    issues.push('02 缺少筛选按钮');
  for (const btn of buttons.filter(b => b.dataset.tier !== 'all').concat(buttons.filter(b => b.dataset.tier === 'all'))) {
    btn.click();
    const desired = tiers.filter(t => btn.dataset.tier === 'all' || btn.textContent.trim() === t);
    const actual = rows().map(r => r.cells[0]?.textContent.trim());
    if (!btn.classList.contains('active') || JSON.stringify(actual) !== JSON.stringify(desired)) issues.push('02 筛选结果不符');
  }
  const events = all('.tl-item');
  const records = all('#sec-03 template[id^="event-"]');
  if (records.length && records.length !== events.length) issues.push('03 时间节点数量与详情数量不一致');
  for (const [i,e] of events.entries()) {
    e.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    const text = byId('tl-inspector')?.textContent.trim();
    const source = byId('event-' + e.dataset.ev)?.content;
    if (!e.classList.contains('selected') || !text || (source && source.textContent.trim() !== text))
      issues.push('03 时间节点与详情不符 #' + (i+1));
  }
  const drawers = all('#evidence-stack details');
  if (!drawers.length) issues.push('07 缺少证据抽屉');
  if (drawers.length) for (let i=0;i<2;i++) {
    const open = !drawers.every(d => d.open);
    byId('btn-expand-ev')?.click();
    if (!drawers.every(d => d.open === open)) issues.push('07 证据展开或收起失败');
  }
  const links = all('a.source-link');
  if (links.some(a => !byId(a.hash.slice(1))?.matches('#evidence-stack details'))) issues.push('存在无效证据引用');
  const link = links.find(a => a.offsetHeight && a.getAttribute('href')?.startsWith('#'));
  if (link) {
    const d = byId(link.hash.slice(1));
    if (d) d.open = false;
    link.click();
    if (!d?.open) issues.push('证据链接未展开对应抽屉');
  }
  return { issues, counts: [toc.length, buttons.length, events.length, drawers.length, links.length] };
}

function responsive() {
  const issues = [], width = document.documentElement.scrollWidth;
  if (width > innerWidth + 1) issues.push('整页宽度溢出 ' + width);
  for (const e of document.querySelectorAll('.section,.rfc-header,.table-wrap,.verdict-box,.verdict-card,.action-row,.svg-shell,.svg-canvas-wrap,.diagram-card,.diagram-toolbar,.seq-caption,.ev-body,.ev-body pre,summary,#tl-inspector')) {
    if (!e.clientWidth || e.scrollWidth <= e.clientWidth + 2 || ['auto','scroll'].includes(getComputedStyle(e).overflowX)) continue;
    issues.push([e.closest('section')?.id, e.className || e.tagName, '溢出', e.scrollWidth - e.clientWidth].join(' '));
  }
  const grid = document.querySelector('.verdict-grid');
  if (grid?.children.length > 1 && getComputedStyle(grid).gridTemplateColumns.split(' ').length !== (innerWidth <= 960 ? 1 : 2))
    issues.push('01 摘要分栏异常');
  return issues.map(s => innerWidth + 'px ' + s);
}

async function capture(page, output, name) {
  // 长图截取时隐藏粘性工具栏，避免覆盖图内文字。
  for (const [section, q] of Object.entries({'01':'.verdict-box','02':'#sec-02 .table-wrap','03':'.timeline-svg','04':'.diagram-card'})) {
    const list = page.locator(q);
    for (let i=0; i<await list.count(); i++) {
      const el = list.nth(i);
      if (!await el.isVisible()) continue;
      const png = await el.screenshot({ animations:'disabled', style:'.topbar { visibility:hidden !important }', timeout:10000 });
      fs.writeFileSync(path.join(output, `${name}-${section}-${i+1}.png`), png, { flag: 'wx', mode: 0o600 });
    }
  }
}

async function inspect(browser, file, screens, name, reference) {
  const page = await browser.newPage({viewport:{width:1440,height:960}, offline:true, serviceWorkers:'block', acceptDownloads:false});
  await page.context().route('**/*', r => r.request().url() === file ? r.continue() : r.abort());
  page.on('pageerror', () => hard.add(name + ' 网页脚本执行出错'));
  await page.goto(file);
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all([...document.images].map(i => i.decode()));
  });
  const snapshot = () => page.evaluate(measure, { roles, palette, layout, fonts });
  const toggle = () => page.evaluate(() => document.getElementById('btn-theme')?.click());
  const light = await snapshot();
  await platformFonts(page, name).catch(() => warn.add(name + ' 无法抽样实际字体，已检查 CSS 字体栈'));
  await toggle();
  const dark = await snapshot();
  await toggle();
  if (light.colors.bg === dark.colors.bg || (await snapshot()).colors.bg !== light.colors.bg) hard.add(name + ' 主题切换异常');
  if (name === 'target') {
    compare(light, reference?.[0], 0);
    compare(dark, reference?.[1], 1);
    const graph = await page.evaluate(graphics);
    console.log('图中节点/文字/线', graph.counts.join('，') || '无图');
    graph.hard.forEach(s => hard.add(s));
    graph.warn.forEach(s => warn.add(s));
  }
  if (screens) await capture(page, screens, name);
  if (name === 'target') {
    const {issues, counts} = await page.evaluate(interaction);
    console.log('目录/筛选/时间节点/证据组/引用数', counts.join('/'));
    issues.forEach(s => hard.add(s));
    for (const width of [1440,1024,420]) {
      await page.setViewportSize({ width, height:960 });
      (await page.evaluate(responsive)).forEach(s => hard.add(s));
    }
  }
  await page.close();
  return [light,dark];
}

async function main() {
  const { positionals, values } = parseArgs({ allowPositionals: true,
    options: { screens: {type:'string'}, help: {type:'boolean'} } });
  if (values.help) return console.log(usage);
  if (!positionals.length || positionals.length > 2 || positionals.some(f => !/\.html?$/i.test(f) ||
    !fs.statSync(f, {throwIfNoEntry:false})?.isFile())) throw Error(usage);
  const [file, base] = positionals.map(f => pathToFileURL(fs.realpathSync(f)).href);
  if (values.screens) fs.mkdirSync(values.screens, { recursive:true, mode:0o700 });
  const browser = await launch();
  try {
    console.log('视觉基准', base ? '指定网页实测' : '内置实测值');
    const ref = base && await inspect(browser, base, values.screens, 'reference');
    await inspect(browser, file, values.screens, 'target', ref);
    for (const s of hard) console.error('[hard]', s);
    for (const s of warn) console.warn('[warn]', s);
    console.log('hard', hard.size, 'warn', warn.size, '请人工复核图例语义、箭头方向和实际字形。');
    if (hard.size) process.exitCode = 1;
  } finally { await browser.close(); }
}
main().catch(err => { console.error(err.message.split('\n')[0].slice(0,180)); process.exitCode = 1; });

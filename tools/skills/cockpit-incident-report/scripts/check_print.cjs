#!/usr/bin/env node
// 仅用于本地生成、已知可信的单文件报告。仅 --pdf 保留 PDF 文件。
'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { parseArgs } = require('node:util');
const { execFileSync } = require('node:child_process');

const usage = '用法：node check_print.cjs 本地报告.html [预览图目录] [--basic] [--pdf 新文件.pdf]';

function loadChromium() {
  // Node 也会查找 NODE_PATH。兼容从技能目录调用及使用运行时自带 Node。
  const runtime = path.join(os.homedir(), '.cache', 'codex-runtimes', 'codex-primary-runtime', 'dependencies', 'node');
  const paths = [process.cwd(), __dirname, path.dirname(path.dirname(process.execPath)), runtime];
  try {
    return require(require.resolve('playwright', { paths })).chromium;
  } catch (err) {
    throw Error(`无法加载 Playwright（${err.code || '请检查 Node.js 版本'}）。请在已安装 playwright 的项目目录运行，或将 NODE_PATH 指向其 node_modules。仅查打印页可加 --basic。`);
  }
}

function executable(name) {
  const dirs = name.includes(path.sep) ? [''] : (process.env.PATH || '').split(path.delimiter);
  for (const dir of dirs) {
    const file = path.resolve(dir, name);
    try {
      fs.accessSync(file, fs.constants.X_OK);
      if (fs.statSync(file).isFile()) return file;
    } catch { /* 继续查找 */ }
  }
}

function chromePath(chromium) {
  const names = process.env.CHROME_PATH ? [process.env.CHROME_PATH] :
    ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', chromium?.executablePath()];
  const file = names.filter(Boolean).map(executable).find(Boolean);
  if (!file) throw Error('找不到可执行的 Chrome / Chromium。请将 CHROME_PATH 指向浏览器可执行文件。');
  return file;
}

function convert(tool, args, input) {
  return execFileSync(tool, args, { input, maxBuffer: 32 * 1024 * 1024, stdio: 'pipe', env: { ...process.env, LC_ALL: 'C' } });
}
const compact = s => s.replace(/\s+/g, '');

function extract(pdf, errors) {
  const pages = convert('pdftotext', ['-layout', '-', '-'], pdf).toString().split('\f');
  if (!pages.at(-1).trim()) pages.pop();
  if (!pages.length || pages.some(p => !p.trim())) errors.add('存在空页或未提取到正文');
  return { pdf, texts: pages.map(compact) };
}

function preview({ pdf, texts }, output, headings) {
  // 仅输出页面内首尾标题，避免将原始日志写入控制台。
  if (output) fs.mkdirSync(output, { recursive: true, mode: 0o700 });
  texts.forEach((text, i) => {
    const labels = headings?.filter(h => text.includes(compact(h))).map(h => h.slice(0, 32));
    const title = labels && ([...new Set([labels[0], labels.at(-1)])].join(' → ') || '正文续页');
    console.log(i + 1, text.length, '字', title || '');
    if (output) {
      const n = String(i + 1);
      const png = convert('pdftoppm', ['-f', n, '-l', n, '-singlefile', '-scale-to', '1400', '-png', '-'], pdf);
      fs.writeFileSync(path.join(output, 'page-' + n.padStart(2, '0') + '.png'), png, { flag: 'wx', mode: 0o600 });
    }
  });
}

function basicCheck(file, output) {
  console.warn('基础模式仅检查一次打印。未验证网页交互、切换前后分页和文字一致性、记录完整性及宽度溢出。');
  const chrome = chromePath();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'incident-print-'));
  const temp = path.join(dir, 'report.pdf');
  let pdf;
  try {
    execFileSync(chrome, [
      '--headless', '--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND',
      '--no-first-run', '--no-pdf-header-footer', '--user-data-dir=' + path.join(dir, 'profile'),
      '--print-to-pdf=' + temp, file
    ], { stdio: 'pipe', timeout: 60000, cwd: dir });
    pdf = fs.readFileSync(temp);
  } catch (err) {
    throw Error(`Chrome 打印失败（${err.code || err.signal || err.status}）。请检查 CHROME_PATH、无界面启动权限及临时目录。`);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true, maxRetries: 3 });
  }
  const errors = new Set();
  const sample = extract(pdf, errors);
  const count = sample.texts.length;
  const info = convert('pdfinfo', ['-f', '1', '-l', String(count), '-'], pdf).toString();
  const sizes = [...info.matchAll(/^Page\s+\d+\s+size:\s+([\d.]+) x ([\d.]+) pts/gm)];
  if (sizes.length !== count || sizes.some(([, w, h]) => Math.abs(w - 595) > 2 || Math.abs(h - 842) > 2))
    errors.add('未能确认每页均为 A4 纵向，请检查 @page 设置和实际纸张尺寸');
  console.log('单次打印页数', count);
  preview(sample, output);
  if (errors.size) throw Error([...errors].join('，'));
  console.log('已核对 A4 纵向尺寸，每页均提取到文字。请人工核对图文分页和实证。');
  return pdf;
}

const state = page => page.evaluate(() => {
  const nodes = sel => [...document.querySelectorAll(sel)];
  return JSON.stringify([
    document.body.className, document.documentElement.dataset.theme, location.hash, scrollY,
    nodes('nav a, .filter-btn, .tl-item, #btn-theme, #btn-expand-ev').map(el =>
      [el.getAttribute('class'), el.getAttribute('aria-pressed'), el.getAttribute('aria-current')]),
    nodes('#verdict-tbody tr').map(el => el.hidden),
    nodes('#evidence-stack details').map(el => el.open)
  ]);
});

async function fullCheck(file, output) {
  const chromium = loadChromium();
  const browser = await chromium.launch({
    executablePath: chromePath(chromium),
    headless: true, args: ['--disable-background-networking']
  }).catch(() => { throw Error('Playwright 无法启动浏览器。请检查 CHROME_PATH、浏览器兼容性及无界面启动权限。'); });
  try {
    const page = await browser.newPage({ offline: true, serviceWorkers: 'block' });
    await page.route('**/*', r => r.request().url() === file ? r.continue() : r.abort());
    const errors = new Set();
    page.on('pageerror', () => errors.add('网页脚本执行出错'));
    await page.goto(file);
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all([...document.images].map(i => i.decode()));
    });
    const headings = await page.evaluate(() => {
      const anchors = [...document.querySelectorAll('nav a[href^="#"]')];
      if (!document.querySelector('main') || anchors.some(a => !document.getElementById(a.hash.slice(1))))
        throw Error('缺少报告主体或目录目标');
      return [...document.querySelectorAll('main h2, .sub-block-head, .print-evidence h3')]
        .map(el => el.textContent.trim()).filter(Boolean);
    });
    async function sample(printBackground) {
      await page.waitForTimeout(250);
      const before = await state(page);
      const pdf = await page.pdf({ format: 'A4', preferCSSPageSize: true, scale: 1, printBackground });
      if (before !== await state(page)) errors.add('打印改变了网页导航或交互状态');
      return extract(pdf, errors);
    }
    const first = await sample(false);
    await page.evaluate(() => {
      document.querySelector('#btn-theme')?.click();
      const filter = [...document.querySelectorAll('#verdict-filters [data-tier]')]
        .find(btn => !btn.disabled && btn.dataset.tier.toLowerCase() !== 'all');
      filter?.click();
      document.querySelector('#btn-expand-ev')?.click();
      const item = document.querySelector('.tl-item[data-ev]:not(.selected)');
      item?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    const second = await sample(true);
    const same = JSON.stringify(first.texts) === JSON.stringify(second.texts);
    console.log('A4 页数（默认 / 切换后）', first.texts.length, '/', second.texts.length, '逐页文字一致', same);
    if (!same) errors.add('两种打印状态的文字或分页不同');
    preview(first, output, headings);
    // 预检当前模板的 A4 可打印区域，实际分页仍以打印渲染为准。
    await page.emulateMedia({ media: 'print' });
    await page.setViewportSize({ width: Math.floor((210 - 22) * 96 / 25.4), height: 1016 });
    const visibleCounts = await page.evaluate(() => {
      const pairs = [
        ['#verdict-tbody tr', '#verdict-tbody tr'],
        ['#sec-03 template[id^="event-"]', '.print-events tbody tr'],
        ['#evidence-stack details', '.print-evidence article']
      ];
      return pairs.map(([a,b]) => [document.querySelectorAll(a).length,
        [...document.querySelectorAll(b)].filter(e => e.getClientRects().length).length]);
    });
    console.log('结论、时间记录、证据组（原始 / 打印可见）', visibleCounts);
    if (visibleCounts.some(([a,b]) => a !== b)) errors.add('检查缺失或重复的打印记录');
    const overflow = await page.evaluate(() => {
      const bad = [];
      for (const node of document.querySelectorAll('main, .section, .table-wrap, .svg-shell, .svg-canvas-wrap, .print-events, .print-evidence pre, .action-row')) {
        if (!node.clientWidth) continue;
        const { left, right } = node.getBoundingClientRect();
        if (node.scrollWidth > node.clientWidth + 2 || left < -2 || right > innerWidth + 2)
          bad.push([node.closest('section')?.id, node.className, node.clientWidth, node.scrollWidth]);
      }
      return bad;
    });
    console.log('打印区域宽度溢出', overflow.length, overflow.slice(0, 8));
    if (overflow.length) errors.add('检测到打印宽度溢出');
    if (errors.size) throw Error([...errors].join('，'));
    console.log('打印前后导航和交互状态一致。请查看预览图核对图文分页及实证完整性。');
    return first.pdf;
  } finally { await browser.close(); }
}

async function run() {
  if (!parseArgs) throw Error('请使用 Node.js 18.3 或更高版本运行打印检查。');
  const { positionals, values } = parseArgs({
    allowPositionals: true,
    options: { basic: { type: 'boolean' }, pdf: { type: 'string', multiple: true }, help: { type: 'boolean' } }
  });
  if (values.help) return console.log(usage);
  const [input, output] = positionals;
  const target = values.pdf?.[0];
  if (positionals.length > 2 || !/\.html?$/i.test(input) || !fs.statSync(input, { throwIfNoEntry: false })?.isFile() ||
      (values.pdf && (values.pdf.length !== 1 || !/\.pdf$/i.test(target)))) throw Error(usage);
  if (target && fs.existsSync(target)) throw Error('PDF 已存在，拒绝覆盖。请指定新文件名。');
  const tools = ['pdftotext'];
  if (values.basic) tools.push('pdfinfo');
  if (output) tools.push('pdftoppm');
  const missing = tools.filter(tool => !executable(tool));
  if (missing.length) throw Error(`缺少 ${missing.join('、')}。请安装 Poppler（如 poppler-utils）并检查 PATH。`);
  const file = pathToFileURL(fs.realpathSync(input)).href;
  const pdf = values.basic ? basicCheck(file, output) : await fullCheck(file, output);
  if (target) {
    fs.writeFileSync(target, pdf, { flag: 'wx', mode: 0o600 });
    console.log('已导出 PDF', target);
  }
}
run().catch(err => { console.error(err.message.split('\n')[0].slice(0, 180)); process.exitCode = 1; });

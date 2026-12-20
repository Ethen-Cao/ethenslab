'use strict';
// node browser.cjs <built site directory> [mount path, e.g. /ethenslab]
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const assert = require('node:assert/strict');
const { chromium } = require(require.resolve('playwright-core', {
  paths: [__dirname, path.join(os.homedir(), '.cache/codex-runtimes/codex-primary-runtime/dependencies/node')]
}));
if (!process.argv[2]) throw Error('Usage: node browser.cjs <built site directory> [/prefix]');
const root = fs.realpathSync(process.argv[2]);
const read = name => fs.readFileSync(path.join(root, name), 'utf8');
const prefix = (process.argv[3] ?? read('index.html').match(/data-site-root="([^"]+)"/)[1]).replace(/\/+$/, '');
if (prefix && !/^\/[\w/-]+$/.test(prefix)) throw Error('Expected an absolute mount path');
const origin = 'http://localhost:8159', home = prefix + '/';
const out = path.join(__dirname, 'ui', path.basename(root) + '-' + (prefix.slice(1).replaceAll('/', '-') || 'root'));
fs.mkdirSync(out, {recursive:true});
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kb-ui-'));
process.env.TMPDIR = tmp;
const start = Date.now(), desktop={width:1440,height:900}, narrow={width:390,height:844};
const docs = JSON.parse(read('kb-index.json')).documents;
const bySource = new Map(docs.map(d => [d.source_path,decodeURIComponent(d.url)]));
const byUrl = new Map(docs.map(d => [decodeURIComponent(d.url), d]));
const pages = new Map(), files = new Map(), aliases = new Map(), results = new Map();
const issue = (type, page, detail) => report.issues.push({type,page,detail});
const report = {
  root, prefix, documents:docs.length, pages:0, aliases:0, visited:0,
  viewports:[desktop,narrow], localRequests:0, blockedRequests:0, internalLinks:0, anchors:0,
  imageInstances:0, decodedImages:0, imageLayoutChecks:0, checks:[], screenshots:[], issues:[]
};
// Allow only actual regular files in this tree. No local HTTP server, symlinks or network fallbacks.
function collect(dir) {
  for (const entry of fs.readdirSync(dir, {withFileTypes:true})) {
    const full = path.join(dir,entry.name);
    if (entry.isDirectory()) { collect(full); continue; }
    if (!entry.isFile()) continue;
    const name = path.relative(root,full);
    const key = home + name;
    files.set(key,full);
    if (entry.name === 'index.html') files.set(key.slice(0,-10),full);
    if (!name.endsWith('.html')) continue;
    const source = read(name), url = key.replace(/\/index\.html$/, '/');
    if (source.includes('data-site-root=')) pages.set(url,full);
    else {
      const target = source.match(/<meta http-equiv="refresh" content="0; url=([^"]+)"/i)?.[1];
      if (target) aliases.set(url,decodeURIComponent(target));
    }
  }
}
function decode(s) { try {return decodeURIComponent(s);} catch {return s;} }
function relativeURL(url) {
  const u = new URL(url, origin);
  return u.origin === origin ? decode(u.pathname) : null;
}
async function context(browser, enabled) {
  const ctx = await browser.newContext({
    javaScriptEnabled:enabled, serviceWorkers:'block', offline:true,
    locale:'zh-CN', colorScheme:'light', viewport:desktop, reducedMotion:'reduce'
  });
  ctx.setDefaultTimeout(4800);
  ctx.setDefaultNavigationTimeout(15000);
  ctx.on('page',p=>p.on('pageerror',e=>issue('javascript',relativeURL(p.url()),e.message)));
  await ctx.route('**/*',async route=>{
    const req=route.request(), key=relativeURL(req.url()), file=files.get(key);
    if (!file) {
      let source;
      try { source=relativeURL(req.frame().url()); } catch {}
      report.blockedRequests++;
      issue(key ? 'missing-resource' : 'external-request',source,key || new URL(req.url()).origin);
      await route.abort('blockedbyclient');
      return;
    }
    report.localRequests++;
    await route.fulfill({path:file});
  });
  return ctx;
}
async function inspectDOM() {
  const all = selector => Array.from(document.querySelectorAll(selector));
  const urls = selector => all(selector).map(a => a.pathname);
  await document.fonts.ready;
  const images = await Promise.all(all('main img').map(async img=>{
    img.loading = 'eager';
    let error;
    try {
      await img.decode();
      if (!img.naturalWidth || !img.naturalHeight) error='zero dimensions';
    } catch(e) { error=e.message; }
    return {src:img.currentSrc || img.src, error, linked:!!img.closest('a'), zoom:!!img.closest('.zoom-image')};
  }));
  return {
    topic:!!document.querySelector('main .topic-list'),
    guide:document.querySelector('main .topic-guide')?.id,
    title:document.querySelector('main h1')?.textContent.trim(),
    siteRoot:document.documentElement.dataset.siteRoot,
    brand:urls('.brand-link')[0], crumb:urls('.breadcrumbs a').at(-1), active:urls('.kb-sidebar [aria-current=page]'),
    previous:urls('.series-card.prev')[0], next:urls('.series-card.next')[0], backlinks:urls('.backlink-card'),
    canonical:document.querySelector('link[rel=canonical]')?.href,
    links:all('a[href]').map(a=>a.href), ids:all('[id]').map(e=>e.id), images
  };
}
async function layout() {
  await new Promise(resolve => requestAnimationFrame(resolve));
  const main=document.querySelector('main'), doc=document.documentElement;
  const title=main?.querySelector('h1')?.getBoundingClientRect();
  const errors=[];
  const list=main.querySelector('.topic-list');
  if (list) {
    const visible=el=>el.getClientRects().length>0;
    const row=list.querySelector(':scope > h2');
    if (!visible(list) || row?.textContent.trim()!=='本专题收录文档' ||
        !list.querySelector(':scope > .hub-grid > a.hub-card') ||
        document.querySelector('.kb-outline, main .meta-strip, main .doc-lead, main .kb-footer') ||
        [...main.querySelectorAll('.topic-guide')].some(visible)) {
      errors.push({name:'topic-list'});
    }
  }
  for (const [name,el] of [['page',doc],['main',main]]) {
    if (el && el.scrollWidth > el.clientWidth + 2) {
      const limit=el.getBoundingClientRect().right;
      const candidates = [...el.querySelectorAll('h1,h2,h3,h4,p,figure,img,pre,.table-wrapper,.kb-header,.md-body,.kb-footer')].filter(
        x=>x.getBoundingClientRect().right>limit+2 && !x.closest('pre *, .table-wrapper *')
      ).slice(0,4).map(x=>x.tagName+'.'+x.className+' '+x.textContent.trim().slice(0,42));
      errors.push({name,scrollWidth:el.scrollWidth,clientWidth:el.clientWidth,candidates});
    }
  }
  // A successfully decoded SVG can still collapse inside a shrink-to-fit button.
  // Use the content box so padding alone cannot pass the visibility check.
  const images = [...main.querySelectorAll('img')];
  for (const img of images) {
    const style = getComputedStyle(img);
    const w = img.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const h = img.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
    if (w < 1 || h < 1 || style.visibility !== 'visible' || style.opacity === '0') {
      errors.push({name:'image-area', src:img.getAttribute('src'), contentWidth:w, contentHeight:h});
    }
  }
  if (!title?.width || !title.height || title.top>=innerHeight) errors.push({name:'title-position',top:title?.top});
  for (const el of document.querySelectorAll('details[data-wide]')) {
    if (el.open!==(innerWidth >= +el.dataset.wide)) errors.push({name:el.className,open:el.open});
  }
  return {errors, imageCount:images.length};
}
async function visitAll(ctx) {
  const pending=[...pages.keys()];
  await Promise.all(Array.from({length:Math.min(4,pending.length)},async()=>{
    const p=await ctx.newPage();
    while (pending.length) {
      const key=pending.shift();
      try {
        await p.setViewportSize(desktop);
        await p.goto(origin+key,{waitUntil:'load'});
        if (relativeURL(p.url())!==key) issue('unexpected-redirect',key,p.url());
        const data=await p.evaluate(inspectDOM);
        results.set(key,data);
        for (const size of [desktop,narrow]) {
          if (size===narrow) await p.setViewportSize(size);
          const {errors,imageCount}=await p.evaluate(layout);
          report.imageLayoutChecks+=imageCount;
          for(const item of errors) issue('layout',key,{width:size.width,...item});
        }
        report.visited++;
      } catch(e) { issue('visit',key,e.message); }
    }
    await p.close();
  }));
}
function validate() {
  const seenImages=new Set(), edges=new Map();
  for (const [key,d] of results) {
    const doc=byUrl.get(key);
    if (!d.title || (doc && doc.title!==d.title)) issue('heading',key,{expected:doc?.title,actual:d.title});
    if (d.siteRoot!==home || decode(d.brand)!==home) issue('site-root',key,d.siteRoot);
    if (d.canonical && decode(new URL(d.canonical).pathname)!==key) issue('canonical',key,d.canonical);
    if (key!==home) {
      if(decode(d.crumb)!==key || d.active.length!==1 || decode(d.active[0])!==key)
        issue('navigation',key,{active:d.active,crumb:d.crumb});
      if(doc) {
        const expected=d.topic ? [] : doc.referenced_by.map(name=>bySource.get(name)).sort();
        if(JSON.stringify(expected)!==JSON.stringify(d.backlinks.map(decode).sort())) issue('backlinks',key,{expected,actual:d.backlinks});
      }
    }
    for (const [field,reverse] of [['previous','next'],['next','previous']]) {
      if (d[field] && decode(results.get(decode(d[field]))?.[reverse])!==key) issue('series',key,{field,target:d[field]});
    }
    if (new Set(d.ids).size!==d.ids.length) issue('duplicate-id',key,d.ids.filter((id,i)=>d.ids.indexOf(id)!==i));
    const targets=new Set();
    for (const href of d.links) {
      let u;
      try {u=new URL(href);} catch {issue('invalid-link',key,href);continue;}
      if (u.origin!==origin) continue;
      report.internalLinks++;
      let dest=decode(u.pathname).replace(/\/index\.html$/, '/');
      if (!files.has(dest)) {issue('missing-link',key,href);continue;}
      dest=aliases.get(dest)||dest;
      if (pages.has(dest)) targets.add(dest);
      if (u.hash && pages.has(dest)) {
        const id=decode(u.hash.slice(1));
        report.anchors++;
        if (!results.get(dest)?.ids.includes(id)) issue('missing-anchor',key,href);
      }
    }
    edges.set(key,targets);
    for (const img of d.images) {
      report.imageInstances++;
      if (img.error) issue('image-decode',key,img);
      else { report.decodedImages++; seenImages.add(img.src); }
      if (img.linked===img.zoom) issue('image-action',key,img);
    }
  }
  report.uniqueImages=seenImages.size;
  const seen=new Set([home]);
  for (const key of seen) for(const dest of edges.get(key)||[]) seen.add(dest);
  for(const key of pages.keys()) if(!seen.has(key)) issue('unreachable',key,'No link path from the homepage');
}
async function scenarios(browser,ctx) {
  const p=await ctx.newPage();
  const sample = [...results.keys()].find(k=>k.includes('caraudio-23')) ||
    [...results.keys()].find(k=>k!==home && results.get(k).images.length) ||
    [...byUrl.keys()].find(k=>k!==home);
  const shot = async(page,name)=>{
    await page.screenshot({path:path.join(out,name+'.png'),animations:'disabled'});
    report.screenshots.push(name+'.png');
  };
  async function check(name,fn) {
    try { await fn(); report.checks.push(name); }
    catch(e) { issue(name,relativeURL(p.url()),e.message); }
  }
  await check('homepage',async()=>{
    await p.goto(origin+home);
    await shot(p,'home');
    await p.setViewportSize(narrow);
    await shot(p,'home-mobile');
    await p.setViewportSize(desktop);
  });
  await check('topic-pages',async()=>{
    report.topicPages=[...results.values()].filter(d=>d.topic).length;
    for(const [key,d] of results) {
      if(!d.topic)continue;
      if (key===home+'domains/' || key===home+'architecture/') {
        await p.goto(origin+key);
        await shot(p,'topic-'+key.split('/').at(-2));
      }
      if(!d.guide)continue;
      await p.goto(origin+key+'#'+d.guide);
      await p.locator('.topic-guide:visible').waitFor();
      assert(!await p.locator('.topic-list').isVisible());
      await p.locator('.topic-guide > a:last-child').click();
      await p.locator('.topic-list:visible').waitFor();
    }
    const domain=home+'domains/';
    if(results.get(domain)?.ids.includes('后排音频恢复')){
      await p.goto(origin+domain+'#后排音频恢复');
      await p.locator('#后排音频恢复:visible').waitFor();
    }
  });
  if (aliases.size) await check('legacy-redirect',async()=>{
    const [old,dest]=aliases.entries().next().value;
    await p.goto(origin+old+'?trial=1#section',{waitUntil:'commit'});
    await p.waitForURL(u=>decode(u.pathname)===dest && u.hash==='#section' && u.search==='?trial=1',{timeout:5000});
  });
  if(!sample) return;
  report.sample=sample;
  if (pages.has(home+'platform/ai/')) await check('sidebar-topic-toggle',async()=>{
    const platform = home+'platform/', ai = platform+'ai/';
    const link = key => p.locator('.kb-sidebar a[href="'+key+'"]');
    const branch = key => p.locator('.kb-sidebar a[href="'+key+'"] + details.nav-details');
    const isOpen = key => branch(key).evaluate(el=>el.open);
    const showSidebar = async()=>{
      const menu = p.locator('.kb-sidebar');
      if (!await menu.evaluate(el=>el.open)) await menu.locator(':scope > summary').click();
    };
    for (const size of [desktop,narrow]) {
      await p.setViewportSize(size);
      await p.goto(origin+sample);
      await showSidebar();
      await link(platform).click();
      await p.waitForURL(origin+platform);
      await showSidebar();
      assert(await isOpen(platform));
      const timeOrigin = await p.evaluate(()=>performance.timeOrigin);
      await link(platform).click();
      assert(!await isOpen(platform));
      assert(!await link(ai).isVisible());
      await link(platform).press('Enter');
      assert(await isOpen(platform));
      assert(await link(ai).isVisible());
      assert.equal(await p.evaluate(()=>performance.timeOrigin),timeOrigin);
      await link(ai).click();
      await p.waitForURL(origin+ai);
      await showSidebar();
      assert(await isOpen(ai));
      await link(ai).click();
      assert(!await isOpen(ai));
      assert(await isOpen(platform));
      await branch(ai).locator(':scope > summary').click();
      await link(ai).and(p.locator('[aria-expanded=true]')).waitFor();
      assert(await isOpen(ai));
    }
    await p.setViewportSize(desktop);
    if(results.get(home+'domains/')?.ids.includes('后排音频恢复')){
      await p.goto(origin+home+'domains/#后排音频恢复');
      await link(home+'domains/').click();
      await p.locator('.topic-list:visible').waitFor();
      assert.equal(new URL(p.url()).hash,'');
    }
  });
  await check('navigation',async()=>{
    await p.goto(origin+sample);
    await shot(p,'article');
    await p.setViewportSize(narrow);
    await p.locator('.kb-sidebar:not([open])').waitFor();
    await shot(p,'article-mobile');
    await p.locator('.kb-sidebar > summary').click();
    await p.locator('.kb-sidebar[open] [aria-current=page]').waitFor();
    await p.locator('.kb-sidebar > summary').click();
    await p.locator('.brand-link').click();
    assert.equal(relativeURL(p.url()),home);
  });
  await p.setViewportSize(desktop);
  await check('dark-mode',async()=>{
    await p.goto(origin+sample);
    const color=()=>p.evaluate(()=>getComputedStyle(document.documentElement).backgroundColor);
    const light=await color();
    await p.locator('#kb-theme-toggle').click();
    await p.reload();
    assert.equal(await p.locator('meta[name=color-scheme]').getAttribute('content'),'dark');
    assert.notEqual(await color(),light);
    await shot(p,'article-dark');
    await p.locator('#kb-theme-toggle').click();
    assert.equal(await color(),light);
  });
  await check('topic-menu',async()=>{
    await p.goto(origin+home);
    const menu=p.locator('details.topic-menu');
    await menu.locator('summary').click();
    assert.equal(await menu.locator('a:visible').count(), docs.some(d=>d.status==='draft') ? 11 : 10);
    await p.keyboard.press('Escape');
    assert.equal(await menu.getAttribute('open'),null);
  });
  await check('search',async()=>{
    await p.goto(origin+home);
    await p.keyboard.press('Control+k');
    const input=p.locator('#kb-search-input');
    await input.waitFor();
    await p.waitForFunction(()=>Array.isArray(window.KB_SEARCH_INDEX));
    const index=await p.evaluate(()=>window.KB_SEARCH_INDEX.map(d=>({url:d.url,title:d.title})));
    report.indexSize=index.length;
    assert.equal(index.length,docs.length);
    const indexed=new Set();
    for (const d of index) {
      const key=decode(prefix+d.url);
      if (indexed.has(key)||byUrl.get(key)?.title!==d.title) issue('search-index',key,d.title);
      indexed.add(key);
    }
    const first=p.locator('a.search-hit').first();
    const terms = ['qnx', 'vhal'];
    const matches = await p.evaluate(keys => window.KB_SEARCH_INDEX.filter(d => keys.every(q =>
      [d.title,d.tags,d.scope,d.section,d.type_label,d.description,d.text].join(' ').toLowerCase().includes(q)
    )).map(d=>d.url), terms);
    assert(matches.length > 0);
    const multiQuery = 'QNX   VHAL';
    await input.fill(multiQuery);
    await first.waitFor();
    const found = await p.locator('a.search-hit').evaluateAll(links=>links.map(el=>el.getAttribute('href')));
    assert.equal(found.length, Math.min(matches.length,50));
    assert(found.every(url=>matches.includes(url.slice(prefix.length).split('#')[0])));
    report.multiTermQuery = {text:multiQuery, matches:matches.length, urls:found};
    assert(await first.locator('mark.search-term').count() > 0);
    await input.fill('QNX <tag> & __unmatched');
    assert.equal(await p.locator('a.search-hit').count(),0);
    await input.fill(index[0].title);
    await first.waitFor();
    assert.equal((await first.locator('.search-hit-title').textContent()).trim(),index[0].title);
    await input.fill('browser-check-string-4bd1c9444c');
    await p.locator('#kb-search-results .search-message').waitFor();
    assert.equal(await p.locator('a.search-hit').count(),0);
    const query=await p.evaluate(()=>{
      const docs=window.KB_SEARCH_INDEX;
      for (const d of docs) {
        const deep=d.text.slice(1500).match(/[a-zA-Z][a-zA-Z0-9_]{11,}|[\u4e00-\u9fff]{12,18}/g)||[];
        for(const q of deep.slice(0,12)){
          if(d.text.indexOf(q)<1500) continue;
          const n=q.toLowerCase();
          if (docs.some(x=>[x.title,x.description,x.tags,x.scope,x.section,x.type_label].join(' ').toLowerCase().includes(n)||
            (x!==d && x.text.toLowerCase().includes(n)))) continue;
          return {q,url:d.url,offset:d.text.indexOf(q)};
        }
      }
      return {q:docs[0].title,url:docs[0].url,offset:0};
    });
    report.query=query;
    await input.fill(query.q);
    await first.waitFor();
    assert.equal(decode((await first.getAttribute('href')).split('#')[0]),decode(prefix+query.url));
    await shot(p,'search');
    await input.press('Enter');
    await p.waitForURL(u=>decode(u.pathname)===decode(prefix+query.url),{timeout:4500});
  });
  const examples=new Map();
  for(const [key,d] of results) for(const img of d.images) {
    if (!img.zoom || img.error) continue;
    const kind=(/-m\d+\.svg$/.test(img.src) ? 'mermaid' : /-p\d+\.svg$/.test(img.src) ? 'plantuml' : 'static');
    if(!examples.has(kind)) examples.set(kind,{key,src:img.src});
  }
  for (const [kind,{key,src}] of examples) await check('zoom-'+kind,async()=>{
    await p.goto(origin+key);
    const button=await p.locator('button.zoom-image').evaluateAll((items,src)=>items.findIndex(b=>b.querySelector('img').src===src),src);
    assert.ok(button>=0);
    await p.locator('button.zoom-image').nth(button).click();
    const img=p.locator('#kb-figure-dialog[open] img');
    await img.waitFor();
    await img.evaluate(i=>i.decode());
    assert.equal(await img.evaluate(i=>i.src),src);
    const width=()=>img.evaluate(i=>Math.min(i.width,i.height*i.naturalWidth/i.naturalHeight));
    const fit=await width();
    await shot(p,'figure-'+kind);
    await p.locator('[data-zoom=in]').click();
    assert.ok(await width()>fit*1.4);
    await p.locator('[data-zoom=fit]').click();
    assert.ok(Math.abs(await width()-fit)<2);
    await p.keyboard.press('Escape');
    await img.waitFor({state:'hidden'});
  });
  const no=await context(browser,false);
  await check('no-script',async()=>{
    const page=await no.newPage();
    await page.goto(origin+sample);
    const d=await page.evaluate(inspectDOM);
    assert.equal(d.title,results.get(sample).title);
    assert.ok(d.images.every(i=>!i.error && !i.zoom));
    await page.setViewportSize(narrow);
    await page.locator('.kb-sidebar > summary').click();
    await page.locator('.kb-sidebar[open] [aria-current=page]').waitFor();
    await shot(page,'no-script');
    await page.locator('.brand-link').click();
    assert.equal(relativeURL(page.url()),home);
  });
  await no.close();
}
(async()=>{
  let browser;
  try {
    collect(root);
    report.pages=pages.size;
    report.aliases=aliases.size;
    for(const d of docs) if(!pages.has(decode(d.url))) issue('manifest',d.source_path,d.url);
    for(const [alias,target] of aliases) if(!pages.has(target)) issue('legacy-target',alias,target);
    assert.ok(pages.has(home));
    browser=await chromium.launch({
      headless:true,chromiumSandbox:true,executablePath:process.env.KB_CHROME || '/opt/google/chrome/chrome',
      env:{...process.env,XDG_CONFIG_HOME:tmp,XDG_CACHE_HOME:tmp},
      args:['--disable-background-networking','--disable-dev-shm-usage','--disable-extensions','--host-resolver-rules=MAP * ~NOTFOUND']
    });
    report.browser=browser.version();
    const ctx=await context(browser,true);
    await visitAll(ctx);
    validate();
    await scenarios(browser,ctx);
    await ctx.close();
  } catch(e) { issue('fatal',root,e.stack); }
  finally {
    if(browser) await browser.close();
    fs.rmSync(tmp,{recursive:true,force:true});
    report.durationSeconds=(Date.now()-start)/1000;
    report.errors=report.issues.length;
    const file=path.join(out,'report.json');
    fs.writeFileSync(file,JSON.stringify(report,null,2)+'\n');
    console.log(JSON.stringify({...report,report:file,issues:report.issues.slice(0,8)},null,2));
    if(report.errors) process.exitCode=1;
  }
})();

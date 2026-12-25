#!/usr/bin/env node
/* Regression tests for article sizing, height messages and rendered proportions. */
import assert from 'node:assert/strict';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {resolve, join} from 'node:path';
import {buildDiagram} from './build-diagram.mjs';
import {skillRoot, fixtureOrigin, launchBrowser, openArticle, injectHelper, settleArticle, inspectFrames,
  auditArticle, articleMetrics, saveArticleScreenshots} from './verify-article.mjs';

const args = process.argv.slice(2), options = {};
for (let index = 0; index < args.length; index += 2) {
  if (!['--output', '--browser', '--repo'].includes(args[index]) || !args[index + 1]) {
    throw new Error('Usage: test-presentation.mjs --output /tmp/qa [--browser /path/to/chromium] [--repo /path/to/ethenslab]');
  }
  options[args[index].slice(2)] = args[index + 1];
}
if (!options.output) throw new Error('--output is required.');
const output = resolve(options.output);
await mkdir(output, {recursive: true});
const base = JSON.parse(await readFile(join(skillRoot, 'assets/base-model.json'), 'utf8'));
const aaos = JSON.parse(await readFile(join(skillRoot, 'assets/models/aaos-audio-overview.json'), 'utf8'));
const wide = structuredClone(base); wide.meta.id = 'qa-oversized-article'; wide.canvas.width = 2400;
// Keep the same technical view when switching between normal and compact layouts.
const compact = structuredClone(base);
compact.meta.id = 'qa-narrow-logging';
compact.canvas = {width: 348, height: 616};
for (const c of compact.containers) {
  c.w = compact.canvas.width - 2 * c.x;
  if (c.id === 'linux') c.h += 64;
  if (c.id === 'services') c.h += 40;
  if (c.id === 'kernel') { c.y += 48; c.h += 16; }
}
for (const n of compact.nodes) {
  n.x = 48; n.w = 252;
  if (n.id === 'journald') n.h += 40;
  else n.y += 48;
}
compact.edges[0].via = [{y: 456}, {x: 250}, {y: 354}, {x: 174}];
compact.edges[0].labelPosition = {x: 100, y: 354};

function proportionSpecimen(crossesRegion) {
  const y = crossesRegion ? 480 : 600;
  return {
    version: 2,
    meta: {id: 'proportions-layout', title: 'Proportions Layout Specimen', scope: 'subsystem',
      view: 'dataflow', colorMode: 'technical', specimen: true},
    canvas: {width: 1000, height: 760},
    sources: [],
    containers: [
      {id: 'shell', kind: 'group', title: 'Shared area', x: 16, y: 16, w: 968, h: 728},
      {id: 'region', kind: 'group', title: 'Independent region', parent: 'shell', x: 300, y: 132, w: 400, h: 420}
    ],
    nodes: [
      {id: 'worker', entityType: 'class', canonicalName: 'Worker', parent: 'region', x: 410, y: 224, w: 180, h: 110},
      {id: 'source', entityType: 'class', canonicalName: 'Producer', parent: 'shell', x: 56, y, w: 200, h: 64},
      {id: 'sink', entityType: 'class', canonicalName: 'Consumer', parent: 'shell', x: 744, y, w: 200, h: 64}
    ],
    edges: [{id: 'signal', from: 'source', to: 'sink', relation: 'transfer', fromSide: 'right', toSide: 'left'}]
  };
}

const artifacts = {};
for (const [name, model, presentation] of [['base', base, 'article'], ['compact', compact, 'article'], ['aaos', aaos, 'article'],
  ['wide', wide, 'article'], ['original', base, 'original'],
  ['route-through-region', proportionSpecimen(true), 'original'],
  ['route-outside-region', proportionSpecimen(false), 'original']]) {
  const path = join(output, `${name}.html`);
  await buildDiagram(model, path, {presentation});
  artifacts[name] = await readFile(path, 'utf8');
}
const browser = await launchBrowser(options.browser), results = [];
const check = async (name, test) => {
  try { const details = await test(); results.push({name, passed: true, details}); console.log(`PASS ${name}`); }
  catch (error) { results.push({name, passed: false, error: error.stack || error.message}); console.error(`FAIL ${name}: ${error.message}`); }
};
const requirePass = result => assert(result.ok, JSON.stringify({errors: result.errors, warnings: result.warnings}));
const hasError = (result, code) => result.errors.some(error => error.code === code);
const useArticle = async (settings, run) => {
  const session = await openArticle(browser, settings);
  try { return await run(session); } finally { await session.context.close(); }
};

try {
  await check('responsive-overview-preserves-view-and-frame', () => useArticle({
    diagrams: [artifacts.base], width: 960, narrowHTML: artifacts.compact, narrowBelow: 580
  }, async session => {
    const reports = [];
    for (const width of [960, 580, 579, 342, 960]) {
      await session.page.setViewportSize({width: width + 48, height: 900});
      await inspectFrames(session, width);
      const report = await auditArticle(session); requirePass(report);
      assert.equal(report.metrics.frames[0].id, width < 580 ? compact.meta.id : base.meta.id);
      if (width === 342) await saveArticleScreenshots(session, output, 'phone-logging');
      reports.push({width, metrics: report.metrics, presentation: report.diagrams[0].presentation});
    }
    return reports;
  }));

  // Explicit opt-in keeps a standalone skill installation independent of this repository.
  if (options.repo) await check('authored-a2dp-detail-and-service-overviews', async () => {
    const repo = resolve(options.repo);
    const name = '8397-a2dp-architecture';
    const article = join(repo, 'content/platform', name + '.md');
    const source = await readFile(article, 'utf8');
    const details = {}, files = {};
    for (const suffix of ['', '-overview', '-overview-narrow']) {
      const model = join(repo, 'design', name + suffix + '.diagram.json');
      const path = join(output, name + suffix + '.html');
      const result = await buildDiagram(model, path, {presentation: 'article'});
      details[suffix || 'detail'] = {model, path, id: result.model.meta.id};
      files[suffix] = await readFile(path, 'utf8');
    }
    const reports = [];
    for (const [view, width] of [['detail', 1200], ['detail', 390], ['services', 960], ['services', 390], ['services', 342]]) {
      const settings = view === 'detail' ? {diagrams: [files['']], width}
        : {diagrams: [files['-overview']], narrowHTML: files['-overview-narrow'], narrowBelow: 560, width};
      await useArticle(settings, async session => {
        const report = await auditArticle(session);
        if (view === 'detail' && width === 390) {
          assert(hasError(report, 'article-font-min'));
          assert(!report.warnings.length && report.errors.every(e => e.code === 'article-font-min'));
        } else requirePass(report);
        await saveArticleScreenshots(session, output, 'a2dp-' + view + '-' + width);
        reports.push({view, width, status: report.status, metrics: report.metrics, presentation: report.diagrams[0].presentation});
      });
    }
    const embeds = [...source.matchAll(/<iframe\b[^>]*\bsrc="([^"]+)"/gi)].map(match => match[1]);
    assert(embeds.some(src => src.includes(name)), 'Revisit the regression mapping after the article changes.');
    return {article, embeds, details, reports};
  });

  await check('proportion-advice-excludes-occupied-route-space', async () => {
    const measurements = [];
    for (const name of ['route-through-region', 'route-outside-region']) {
      await useArticle({diagrams: [artifacts[name]], width: 1200}, async session => {
        const report = await session.frames[0].evaluate(() => checkDiagram({quiet: true}));
        assert(report.ok && !report.warnings.length, JSON.stringify(report));
        const {nodes, containers, notices} = report.proportions;
        const node = nodes.find(item => item.id === 'worker');
        assert(node.textInsets.top > 35 && node.textInsets.bottom > 35);
        const nodeNotice = notices.find(item => item.code === 'node-excess-insets' && item.id === 'worker');
        assert(nodeNotice?.sides.includes('top') && nodeNotice.sides.includes('bottom'),
          'The over-tall node needs an advisory without failing geometry.');
        const region = containers.find(item => item.id === 'region');
        const regionNotice = notices.find(item => item.code === 'container-excess-insets' && item.id === 'region');
        measurements.push({region, regionNotice});
      });
    }
    const [through, outside] = measurements;
    assert.equal(through.region.childInsets.bottom, outside.region.childInsets.bottom);
    assert(through.region.unoccupiedInsets.bottom < 40 && !through.regionNotice,
      'A line whose endpoints are outside the region still occupies its bottom space.');
    assert.equal(outside.region.unoccupiedInsets.bottom, outside.region.childInsets.bottom);
    assert(outside.regionNotice?.sides.includes('bottom'), 'A line outside the region leaves its bottom space empty.');
    return measurements;
  });

  await check('compact-models-at-real-article-widths', async () => {
    const reports = [];
    for (const name of ['base', 'aaos']) for (const width of [1200, 960]) {
      await useArticle({diagrams: [artifacts[name]], width}, async session => {
        const report = await auditArticle(session); requirePass(report);
        await saveArticleScreenshots(session, output, `${name}-${width}`);
        reports.push({name, width, metrics: report.metrics, presentation: report.diagrams[0].presentation});
      });
    }
    return reports;
  });

  await check('aaos-binder-edges-connect-services-vertically', () => useArticle({diagrams: [artifacts.aaos], width: 820}, async session => {
    requirePass(await auditArticle(session));
    const routes = await session.frames[0].evaluate(() => {
      const {routes} = window.architectureGeometry;
      return [routes.focus, routes.carapi].map(({from, to, points}) => ({from, to, points}));
    });
    assert.deepEqual(routes.map(({from, to}) => [from, to]), [['am', 'as'], ['cam', 'cas']]);
    for (const {from, to, points} of routes) {
      assert.equal(points.length, 2, `${from} → ${to} must use one segment.`);
      const [start, end] = points;
      assert(start.x === end.x && start.y < end.y, `${from} → ${to} must go straight down.`);
    }
    return routes;
  }));

  await check('resize-updates-the-existing-iframe-height', () => useArticle({diagrams: [artifacts.aaos], width: 1200}, async session => {
    const before = await session.page.evaluate(articleMetrics);
    await session.page.setViewportSize({width: 960 + 48, height: 900});
    await settleArticle(session);
    const report = await auditArticle(session); requirePass(report);
    assert(report.metrics.frames[0].height < before.frames[0].height - 10, 'A narrower scaled diagram should reduce the iframe height.');
    return {before, after: report.metrics};
  }));

  await check('missing-helper-fails-then-late-and-duplicate-helper-recover', () => useArticle({diagrams: [artifacts.aaos], helper: false}, async session => {
    const absent = await auditArticle(session);
    assert(hasError(absent, 'frame-vertical-clipping'), 'A short iframe without the helper must fail.');
    await session.page.evaluate(() => {
      const original = window.addEventListener;
      window.__messageListenerCount = 0;
      window.addEventListener = function(type, ...rest) {
        if (type === 'message') window.__messageListenerCount++;
        return original.call(this, type, ...rest);
      };
    });
    await injectHelper(session); requirePass(await auditArticle(session));
    await injectHelper(session); requirePass(await auditArticle(session));
    const listeners = await session.page.evaluate(() => window.__messageListenerCount);
    assert.equal(listeners, 1, 'Loading the helper twice must register one message listener.');
    return {missingHelperErrors: absent.errors, listeners, recovered: await session.page.evaluate(articleMetrics)};
  }));

  await check('multiple-frames-reject-forged-messages-and-remain-isolated', () => useArticle({diagrams: [artifacts.base, artifacts.aaos]}, async session => {
    requirePass(await auditArticle(session));
    const rejections = await session.page.evaluate(() => {
      const frames = [...document.querySelectorAll('iframe')];
      const target = frames[0], origin = new URL(target.src).origin;
      const type = `${target.dataset.architectureDiagram}-height`;
      const heights = () => frames.map(frame => frame.style.height);
      const before = JSON.stringify(heights()), results = [];
      const reject = (name, data, source = target.contentWindow, messageOrigin = origin) => {
        window.dispatchEvent(new MessageEvent('message', {data, source, origin: messageOrigin}));
        results.push({name, rejected: JSON.stringify(heights()) === before});
      };
      reject('wrong-origin', {type, height: 444}, target.contentWindow, 'https://other.test');
      reject('opaque-origin', {type, height: 444}, target.contentWindow, 'null');
      reject('wrong-window', {type, height: 444}, window);
      reject('other-iframe', {type, height: 444}, frames[1].contentWindow);
      reject('null-source', {type, height: 444}, null);
      reject('wrong-type', {type: `${type}-other`, height: 444});
      for (const value of [null, '444', NaN, Infinity, -1, 0, 12001, undefined]) {
        reject(`invalid-height-${String(value)}`, {type, height: value});
      }
      reject('array-payload', [type, 444]);
      reject('null-payload', null);
      return results;
    });
    assert(rejections.every(result => result.rejected), JSON.stringify(rejections));
    const before = await session.page.evaluate(articleMetrics);
    await session.frames[0].evaluate(origin => {
      const root = document.querySelector('.architecture-document');
      const height = Math.ceil(root.getBoundingClientRect().bottom + scrollY
        + parseFloat(getComputedStyle(document.body).paddingBottom));
      parent.postMessage({type: `${architectureModel.meta.id}-height`, height: height + 40}, origin);
    }, fixtureOrigin);
    await session.page.waitForFunction(previous => document.querySelector('iframe').getBoundingClientRect().height > previous + 20,
      before.frames[0].height, {timeout: 2000});
    const changed = await session.page.evaluate(articleMetrics);
    assert.equal(changed.frames[1].height, before.frames[1].height, 'One child must not resize another frame.');
    await session.page.evaluate(origin => {
      const frame = document.querySelector('iframe');
      frame.contentWindow.postMessage({type: `${frame.dataset.architectureDiagram}-request-height`}, origin);
    }, fixtureOrigin);
    await settleArticle(session); requirePass(await auditArticle(session));
    return {rejections, before, changed};
  }));

  for (const [name, html, width] of [['oversized-canvas', artifacts.wide, 1200], ['phone-detail-view', artifacts.aaos, 390]]) {
    await check(`${name}-fails-the-actual-font-minimum`, () => useArticle({diagrams: [html], width}, async session => {
      const report = await auditArticle(session);
      assert(hasError(report, 'article-font-min'), JSON.stringify(report.errors));
      assert(report.diagrams[0].proportions.nodes.length, 'Fit failures still include logical proportion measurements.');
      await saveArticleScreenshots(session, output, name);
      return {errors: report.errors, metrics: report.metrics, presentation: report.diagrams[0].presentation};
    }));
  }

  await check('parent-transform-cannot-hide-small-screen-text', () => useArticle({diagrams: [artifacts.base]}, async session => {
    await session.page.locator('figure').evaluate(element => { element.style.transform = 'scale(.5)'; element.style.transformOrigin = 'top left'; });
    const report = await auditArticle(session);
    assert(hasError(report, 'host-scale'), JSON.stringify(report.errors));
    return {errors: report.errors, metrics: report.metrics};
  }));

  await check('html-legend-transform-fails-the-text-minimum', () => useArticle({diagrams: [artifacts.base]}, async session => {
    await session.frames[0].locator('.diagram-legend').evaluate(element => { element.style.transform = 'scale(.5)'; element.style.transformOrigin = 'top left'; });
    const report = await auditArticle(session);
    assert(hasError(report, 'article-font-min'), JSON.stringify(report.errors));
    return {errors: report.errors};
  }));

  await check('original-mode-still-rejects-forced-scaling', () => useArticle({diagrams: [artifacts.original], width: 1200}, async session => {
    const frame = session.frames[0];
    const before = await frame.evaluate(() => checkDiagram({quiet: true}));
    assert(before.ok && !before.warnings.length, JSON.stringify(before));
    await frame.locator('svg#architecture').evaluate(element => { element.style.width = '50%'; element.style.height = 'auto'; });
    const after = await frame.evaluate(() => checkDiagram({quiet: true}));
    assert(hasError(after, 'diagram-scaled'), JSON.stringify(after.errors));
    return {errors: after.errors};
  }));
} finally {
  await writeFile(join(output, 'presentation-report.json'), JSON.stringify({results}, null, 2));
  await browser.close();
}
const failed = results.filter(result => !result.passed);
console.log(`${results.length - failed.length}/${results.length} presentation regressions passed.`);
if (failed.length) process.exitCode = 1;

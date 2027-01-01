/** Offline browser regression check for the bundled recorder example. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {local} from './workspace.mjs';
import {dirname, join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {duration, pose} from './motion.mjs';
import {plan, stories} from './story.mjs';

const {values:{input, scene, fallback}} = parseArgs({options:{
  input:{type:'string'}, scene:{type:'string'}, fallback:{type:'boolean'},
}});
if (!input?.endsWith('.html')) throw Error('Usage: node viewer/check.mjs --input viewer.html [--scene scene.json] [--fallback]');
const expected = JSON.parse(readFileSync(scene ?? join(dirname(input), 'scene.json'), 'utf8'));
const virtual = expected.pickPorts ?? [];
const selectable = [...expected.parts, ...virtual];
const zh = expected.language === 'zh-CN';
const interfaces = expected.interfaces ?? [];
const url = pathToFileURL(input).href;
const {chromium} = local('playwright-core');
const options = process.env.CHROME_PATH ? {executablePath:process.env.CHROME_PATH} : {channel:'chrome'};
const desktop = {width:1280, height:720};
const issues = [];
const presets = ['orbit360', 'assembly', 'cinematic', 'arc'];
if (new Set(expected.groups.map(g => g.offset.join(','))).size > 1) presets.push('exploded-orbit');

async function open(browser, capture = false) {
  const target = url + (capture ? '?capture=1' : '');
  const viewport = capture ? {width:768, height:432} : desktop;
  const page = await browser.newPage({viewport, offline:true, hasTouch:!capture, serviceWorkers:'block'});
  page.setDefaultTimeout(90000);
  page.on('request', request => {
    if (request.url() !== target) issues.push('Unexpected request: ' + request.url());
  });
  page.on('pageerror', error => issues.push(error.message));
  page.on('console', message => {
    if (message.type() === 'error' && /THREE\.WebGLProgram|shader error/i.test(message.text())) {
      issues.push(message.text());
    }
  });
  await page.goto(target);
  await page.waitForFunction(() => window.assemblyReady || window.assemblyError, null, {timeout:90000});
  return page;
}

async function resize(page, width, height) {
  await page.setViewportSize({width, height});
  await page.waitForFunction(([w, h]) => {
    const c = document.querySelector('canvas');
    return c.width === w && c.height === h;
  }, [width, height]);
}

async function checkLabels(page) {
  const {ids, rects, width, top, bottom} = await page.evaluate(() => ({
    ids:Array.from(document.querySelectorAll('[data-group]'), node => node.dataset.group),
    rects:Array.from(document.querySelectorAll('#labels text'), node => node.getBoundingClientRect().toJSON()),
    width:innerWidth, top:document.querySelector('header').getBoundingClientRect().bottom,
    bottom:document.querySelector('footer').getBoundingClientRect().top,
  }));
  assert.deepEqual(ids.sort(), expected.groups.map(g => g.id).sort(), 'Missing group labels');
  for (const [i, a] of rects.entries()) {
    assert(a.left >= 0 && a.right <= width && a.top >= top && a.bottom <= bottom, 'Clipped or obscured label');
    for (const b of rects.slice(i + 1)) {
      assert(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom, 'Overlapping labels');
    }
  }
}

async function checkInterface(page, row) {
  const port = page.locator('#port');
  await port.selectOption(row.part);
  assert.equal(await page.locator('#part').inputValue(), row.part, 'Wrong assembly part for ' + row.ref);
  const channel = expected.channels.find(c => c.part === row.part);
  assert.equal(await page.locator('#channel').inputValue(), channel?.part ?? '', 'Stale channel contact');
  const info = page.locator('#portInfo');
  assert(await info.isVisible(), 'Missing panel interface details');
  const face = row.face === 'front' ? (zh ? '前面板' : 'Front') : (zh ? '后面板' : 'Rear');
  const state = {proposal:zh ? '建议方案' : 'Proposed', requirement:zh ? '需求' : 'Requirement',
    confirmed:zh ? '已确认' : 'Confirmed'}[row.status];
  const text = await info.textContent();
  for (const value of [row.ref, row.form, row.role, row.protocol, row.peer, row.mark,
    row.path?.join(' — '), face, state].filter(Boolean)) {
    assert(text.includes(value), 'Missing interface field for ' + row.ref);
  }
  const layout = await page.evaluate(() => {
    const visible = el => !el.hidden && el.offsetWidth > 0;
    const bounds = el => el.getBoundingClientRect();
    const rects = [...document.querySelectorAll('#portInfo, #choices select, #bar')].filter(visible).map(bounds);
    const info = document.querySelector('#portInfo');
    const top = bounds(document.querySelector('header')).bottom;
    return {
      fits:rects.every(a => a.left >= 0 && a.right <= innerWidth && a.top > top && a.bottom <= innerHeight),
      separate:rects.every((a, i) => rects.slice(i + 1).every(b => a.left >= b.right || a.right <= b.left ||
        a.top >= b.bottom || a.bottom <= b.top)),
      scrollable:info.scrollWidth === info.clientWidth && (info.scrollHeight <= info.clientHeight ||
        getComputedStyle(info).overflowY === 'auto'),
    };
  });
  assert(layout.fits && layout.separate && layout.scrollable, 'Interface controls overlap or clip ' + row.ref);
}

async function reviewTimeline(page, center, baseline) {
  const preset = page.locator('#preset'), timeline = page.locator('#timeline'), play = page.locator('#play');
  const previous = page.locator('#previous'), next = page.locator('#next');
  const index = async () => Number(await timeline.inputValue());
  const seek = frame => timeline.evaluate((el, i) => {
    el.value = i;
    el.dispatchEvent(new Event('input', {bubbles:true}));
  }, frame);
  const dark = () => page.evaluate(() => document.body.classList.contains('noir'));
  const names = await preset.locator('option').evaluateAll(options => options.map(o => o.value));
  assert.deepEqual(names, presets);
  for (const name of names) {
    const seconds = stories[name]?.seconds ?? duration;
    const last = 30 * seconds - 1;
    if (name !== 'orbit360') await preset.selectOption(name);
    else await next.click();
    await timeline.press('Home');
    assert.equal(await index(), 0);
    assert.equal(Number(await timeline.getAttribute('max')), last);
    assert(await previous.isDisabled() && await next.isEnabled());
    assert.equal(await dark(), name !== 'orbit360');
    const start = await center();
    await timeline.press('End');
    assert.equal(await index(), last);
    assert(await next.isDisabled() && await previous.isEnabled());
    assert(start.equals(await center()), 'Loop boundary mismatch in ' + name);
    await play.click();
    await page.clock.fastForward(1100);
    assert(await index() > 0 && await index() < 40, 'Play did not wrap at end of ' + name);
    const rect = await timeline.boundingBox();
    await page.mouse.move(rect.x + 10, rect.y + rect.height / 2);
    await page.mouse.down();
    await page.mouse.move(rect.x + rect.width * .42, rect.y + rect.height / 2);
    await page.mouse.up();
    const scrubbed = await index();
    assert(scrubbed > last * .3 && scrubbed < last * .5, 'Timeline did not seek in ' + name);
    assert.equal(await play.getAttribute('aria-pressed'), 'false');
    await page.clock.fastForward(1200);
    assert.equal(await index(), scrubbed, 'Scrubbing left the demo running');
    const sample = name === 'orbit360' ? pose : plan(expected, name, desktop.width / desktop.height);
    if (name === 'cinematic') {
      const i = Math.round(last * 8.35 / seconds);
      assert(sample(i / last).dissolve, 'Check must exercise a camera dissolve');
      await seek(i);
    }
    if (name === 'arc' || name === 'exploded-orbit') {
      const expectedProgress = name === 'arc' ? 0 : 1;
      const mid = Math.round(last / 2);
      await seek(mid - 30);
      assert.equal(Number(await page.locator('#progress').inputValue()), expectedProgress);
      const before = await center();
      await seek(mid + 30);
      assert.equal(Number(await page.locator('#progress').inputValue()), expectedProgress);
      assert(!before.equals(await center()), 'Camera did not move during the hold in ' + name);
    }
    const i = await index(), still = await center();
    assert(!still.equals(start), 'Timeline did not update the camera in ' + name);
    assert(Math.abs(Number(await page.locator('#progress').inputValue()) - sample(i / last).progress) < .001,
      'Timeline and export assembly progress disagree in ' + name);
    await next.click();
    assert.equal(await index(), i + 1);
    await previous.click();
    assert.equal(await index(), i);
    assert(still.equals(await center()), 'Frame stepping changed the revisited image in ' + name);
    await play.click();
    await page.clock.fastForward(1000);
    assert(Math.abs(await index() - i - 30) <= 1, 'Resume lost the selected frame in ' + name);
  }
  await page.locator('#reset').click();
  assert(!await dark() && baseline.equals(await center()), 'Story lighting or camera leaked into manual view');
  assert.equal(await index(), 0);
}

async function review(page) {
  assert.equal(await page.evaluate(() => window.assemblyError), undefined);
  assert.equal(await page.title(), expected.title);
  assert.equal(await page.locator('html').getAttribute('lang'), expected.language ?? 'en');
  assert.equal(await page.locator('#concept').isVisible(), expected.concept);
  const progress = page.locator('#progress');
  const value = async () => Number(await progress.inputValue());
  const center = () => page.screenshot({clip:{x:420, y:220, width:440, height:280}});
  const baseline = await center();
  // Slow software rendering can consume the whole transition in one real
  // frame. Drive the browser clock, while retaining the actual hit and toggle.
  const epoch = Date.UTC(2026, 0, 1);
  await page.clock.install({time:new Date(epoch)});
  await page.clock.pauseAt(new Date(epoch + 60000));
  await page.locator('canvas').click();
  await page.clock.fastForward(560);
  const [from, to] = await page.evaluate(() => {
    const slider = document.querySelector('#progress');
    const before = +slider.value;
    document.querySelector('#toggle').click();
    return [before, +slider.value];
  });
  assert(from > 0 && from < 1 && from === to, 'Reverse jumped: ' + from + ' to ' + to);
  await page.clock.fastForward(200);
  assert(await value() > 0 && await value() < from, 'Reverse did not travel towards closed');
  await page.clock.fastForward(1600);
  assert.equal(await value(), 0, 'Reverse did not return to the assembled pose');
  const play = page.locator('#play');
  await play.click();
  await page.clock.fastForward(6000);
  const rear = await center();
  assert(!rear.equals(baseline), 'Demo did not orbit the product');
  await play.click();
  assert.equal(await play.getAttribute('aria-pressed'), 'false');
  await page.clock.fastForward(4000);
  assert(rear.equals(await center()), 'Paused demo moved');
  await play.click();
  await page.clock.fastForward(8100);
  assert.equal(await value(), 1, 'Resume lost the demo position');
  await checkLabels(page);
  await page.mouse.move(640, 360);
  await page.mouse.down();
  await page.mouse.move(680, 360);
  await page.mouse.up();
  assert.equal(await play.getAttribute('aria-pressed'), 'false', 'Drag did not stop playback');
  await page.clock.fastForward(4000);
  assert.equal(await value(), 1, 'Playback continued after takeover');
  await play.click();
  await page.clock.fastForward(3000);
  await page.locator('#reset').click();
  assert.equal(await play.getAttribute('aria-pressed'), 'false');
  assert(baseline.equals(await center()), 'Reset left a cinematic camera active');
  await reviewTimeline(page, center, baseline);
  await page.clock.resume();
  await page.emulateMedia({reducedMotion:'reduce'});
  await progress.press('PageUp');
  assert(await value() > 0 && await value() < 1, 'Slider did not pause between layers');
  await progress.press('End');
  await checkLabels(page);
  const names = page.locator('#names');
  const labelled = await center();
  await names.click();
  assert.equal(await names.getAttribute('aria-pressed'), 'false');
  assert.equal(await page.locator('[data-group]').count(), 0);
  if (expected.studio?.guides?.length) {
    assert(!labelled.equals(await center()), 'Guide overlay did not change with labels');
  }
  await names.click();
  assert(labelled.equals(await center()), 'Restoring labels and guides changed the pose');
  await progress.press('Home');
  await page.mouse.move(640, 360);
  await page.mouse.down();
  await page.mouse.move(720, 400, {steps:3});
  await page.mouse.up();
  const rotated = await center();
  assert(!rotated.equals(baseline) && await value() === 0, 'Drag did not orbit cleanly');
  await page.mouse.wheel(0, -300);
  assert(!(await center()).equals(rotated) && await value() === 0, 'Wheel did not zoom cleanly');
  await page.click('#reset');

  const first = expected.channels[0]?.part;
  const macro = expected.studio?.macro ?? virtual.find(p => p.id === first)?.housing ?? first;
  if (macro) {
    await page.click('#macro');
    const subject = expected.parts.find(p => p.id === macro);
    const count = expected.detailParts?.flatMap(id => {
      const sub = virtual.filter(p => p.housing === id);
      return sub.length ? sub : [id];
    }).length;
    const hint = count ? (zh ? count + ' 个接口特写' : 'Detail · ' + count + ' ports') : subject.label + ' · ' + subject.id;
    assert.equal(await page.textContent('#hint'), hint);
    assert(!(await center()).equals(baseline), 'Detail did not focus on the configured part');
    await page.click('#macro');
    assert(baseline.equals(await center()), 'Detail did not return to assembly');
  }
  await page.click('#inspect');
  const parts = page.locator('#part');
  const port = page.locator('#port');
  assert.equal(await port.isVisible(), interfaces.length > 0);
  const ports = await port.locator('optgroup option').evaluateAll(options => options.map(o => o.value));
  assert.deepEqual(ports.sort(), interfaces.map(row => row.part).sort(), 'Interface list differs from source');
  const ids = await parts.locator('optgroup option').evaluateAll(options => options.map(o => o.value));
  assert.deepEqual(ids.sort(), selectable.map(p => p.id).sort(), 'Part list does not match source instances');
  await page.locator('canvas').click();
  assert(ids.includes(await parts.inputValue()), 'Picking did not resolve a mesh to its parent instance');
  await parts.selectOption('');
  const samples = new Set([interfaces[0], interfaces.find(row => /RJ-?45/i.test(row.form)),
    interfaces.find(row => row.face === 'rear'),
    ...virtual.filter((p, i) => i < 2 || !virtual.slice(0, i).some(q => q.housing === p.housing))
      .map(p => interfaces.find(row => row.part === p.id))].filter(Boolean));
  for (const row of samples) {
    await checkInterface(page, row);
    if (virtual.some(p => p.id === row.part)) {
      const [x, y] = await page.evaluate(() => [innerWidth / 2,
        (document.querySelector('header').getBoundingClientRect().bottom + 6 +
          document.querySelector('footer').getBoundingClientRect().top - 8) / 2]);
      await page.mouse.click(x, y);
      assert.equal(await parts.inputValue(), row.part, 'Wrong STEP aperture: ' + row.part);
    }
    await parts.selectOption('');
    assert.equal(await port.inputValue(), '');
    assert(await page.locator('#portInfo').isHidden(), 'Stale interface after clearing part');
    await parts.selectOption(row.part);
    assert.equal(await port.inputValue(), row.part, 'Part did not select its interface');
  }
  await parts.selectOption('');
  const choices = page.locator('#channel');
  assert.equal(await choices.locator('option').count(), expected.channels.length + 1);
  const views = [];
  for (const row of expected.channels) {
    await choices.selectOption(row.part);
    const part = selectable.find(p => p.id === row.part);
    assert.equal(await parts.inputValue(), row.part, 'Contact selected the wrong assembly instance');
    assert.equal(await port.inputValue(), ports.includes(row.part) ? row.part : '', 'Stale interface after contact selection');
    assert.equal(await page.textContent('#hint'), part.label + ' · ' + row.part);
    assert.equal(await choices.locator('option:checked').textContent(), [row.channel, row.connector, row.contact].join(' · '));
    if (part.housing) {
      // The inspection centre must pick the contact through its real opening,
      // without falling back to the surrounding body or the rear of the case.
      const [x, y] = await page.evaluate(() => [innerWidth / 2,
        (document.querySelector('header').getBoundingClientRect().bottom + 6 +
          document.querySelector('footer').getBoundingClientRect().top - 8) / 2]);
      await page.mouse.click(x, y);
      assert.equal(await parts.inputValue(), row.part, 'Obstructed contact: ' + row.part);
    }
    const detail = await center();
    assert(!views.some(image => image.equals(detail)), 'Duplicate focus view for ' + row.part);
    views.push(detail);
  }
  if (expected.channels.length) {
    const first = expected.channels[0].part;
    await parts.selectOption(first);
    assert.equal(await choices.inputValue(), first);
    assert(views[0].equals(await center()), 'Part and contact selections disagree');
    await progress.press('End');
    assert.equal(await parts.inputValue(), first, 'Moving the assembly cleared the active part');
    assert.equal(await page.locator('[data-group]').count(), 0, 'Labels obscured detail');
    await progress.press('Home');
    assert(views[0].equals(await center()), 'Focus drift after a full cycle');
  }
  await page.click('#reset');
  assert(await page.locator('#portInfo').isHidden(), 'Interface still present after reset');
  const button = page.locator('#toggle');
  for (let i = 0; i < 20; i++) {
    // Exercise pointer hit testing at both ends of the series. For the
    // intervening cycles run the same handlers, one per animation frame,
    // without waiting for extra layout stability frames under SwiftShader.
    for (const goal of [1, 0]) {
      if (i === 0 || i === 19) await button.click();
      else await button.evaluate(el => new Promise(resolve => {
        requestAnimationFrame(() => { el.click(); resolve(); });
      }));
      assert.equal(await value(), goal, 'Unexpected pose during cycle ' + (i + 1));
    }
    if (virtual.length && !(i % 4)) assert(baseline.equals(await center()), 'STEP assembly drift');
  }
  assert(baseline.equals(await center()), 'Image drift after repeated assembly');

  await resize(page, 390, 844);
  await page.touchscreen.tap(195, 422);
  assert.equal(await value(), 1, 'Tap did not expand');
  await checkLabels(page);
  await resize(page, 844, 390);
  await checkLabels(page);
  if (interfaces.length) {
    await page.click('#inspect');
    await checkInterface(page, interfaces.at(-1));
    await page.click('#inspect');
  }
  await resize(page, 320, 568);
  await checkLabels(page);
  const controlsFit = await page.evaluate(() => {
    const controls = [...document.querySelectorAll('#transport > *')].map(n => n.getBoundingClientRect());
    return controls.every((r, i) => r.width > 0 && r.height > 0 && r.top > 0 && r.bottom <= innerHeight &&
      r.left >= (controls[i - 1]?.right ?? 0) && r.right <= innerWidth);
  });
  assert(controlsFit, 'Timeline controls overlap or clip at 320px');
  assert((await page.locator('#timeline').boundingBox()).width >= 44, 'Scrubber too narrow at 320px');
  if (interfaces.length) {
    await page.click('#inspect');
    await checkInterface(page, interfaces[0]);
  }
  await page.click('#reset');
  const region = {clip:{x:40, y:170, width:240, height:240}};
  const original = await page.screenshot(region);
  const cdp = await page.context().newCDPSession(page);
  const touch = (type, coords) => cdp.send('Input.dispatchTouchEvent', {
    type, touchPoints:coords.map(([x, y], id) => ({id, x, y})),
  });
  await touch('touchStart', [[120, 250], [200, 300]]);
  await touch('touchMove', [[90, 230], [230, 330]]);
  await touch('touchEnd', []);
  assert(!(await page.screenshot(region)).equals(original) && await value() === 0, 'Pinch toggled or did not zoom');
}

function checkDepth({depth}, shot) {
  assert(depth?.safe && depth.bits > 0 && depth.stepUm > 0 &&
    depth.nearMm > 0 && depth.nearMm < depth.closestMm &&
    depth.closestMm <= depth.farthestMm && depth.farthestMm < depth.farMm,
    'Invalid assembly clipping planes at ' + shot);
  if (depth.gapUm !== null) assert(depth.levels >= 4, 'Insufficient ink separation at ' + shot);
}

async function reviewFrames(page) {
  assert.equal(await page.evaluate(() => window.assemblyError), undefined);
  assert.equal(await page.locator('#concept').isVisible(), expected.concept);
  const shots = [];
  const samples = [0, 3.1, 6, 8.9, 11.5, 14, 15.5, 17, duration];
  const {width, height} = page.viewportSize();
  for (const seconds of samples) {
    const frame = pose(seconds / duration);
    const stats = await page.evaluate(frame => {
      window.renderAssembly(frame, true);
      return window.assemblyStats;
    }, frame);
    assert(stats.near > stats.far && stats.far > 0, 'Perspective ruler reversed at ' + seconds);
    checkDepth(stats, seconds);
    assert(stats.gridBytes > 0 && stats.gridBytes <= (stats.compact ? 12e6 : 40e6), 'Voxel budget exceeded');
    const [left, top, right, bottom] = stats.bounds;
    assert(left >= 0 && top >= 0 && right <= width && bottom <= height && left < right && top < bottom,
      'Product out of frame at ' + seconds);
    if (frame.labelAlpha === 0) assert.equal(stats.labelBoxes.length, 0, 'Premature group labels');
    if (frame.labelAlpha === 1 && expected.groups.length <= 12) {
      assert.equal(stats.labelBoxes.length, expected.groups.length, 'Missing cinematic labels');
      for (const [i, box] of stats.labelBoxes.entries()) {
        assert(box.x >= 0 && box.y >= 0 && box.x + box.w <= width && box.y + box.h <= height,
          'Cinematic label clipped');
        for (const b of stats.labelBoxes.slice(i + 1)) {
          assert(box.x + box.w <= b.x || b.x + b.w <= box.x || box.y + box.h <= b.y || b.y + b.h <= box.y,
            'Overlapping cinematic labels');
        }
      }
    }
    shots.push({stats, pixels:await page.screenshot()});
  }
  const [closed, rightSide, rear, leftSide, separating, open, hold, , end] = shots;
  assert(Math.cos(closed.stats.az) > .999 && Math.cos(rear.stats.az) < -.999 &&
    Math.sin(rightSide.stats.az) > .9 && Math.sin(leftSide.stats.az) < -.9,
    'Orbit missed the front, right, rear or left side of the product');
  // Connector inspection is independent of the full-assembly presentation.
  const detail = await page.evaluate(() => {
    window.renderAssembly({detail:1}, true);
    return window.assemblyStats;
  });
  const first = expected.channels[0]?.part;
  const macro = expected.studio?.macro ?? virtual.find(p => p.id === first)?.housing ?? first;
  const housing = expected.parts.find(p => p.id === macro)?.housing ?? macro;
  const contacts = expected.detailParts?.flatMap(id => {
    const ports = virtual.filter(p => p.housing === id);
    return ports.length ? ports : [expected.parts.find(p => p.id === id)];
  }) ?? selectable.filter(p => p.housing && p.housing === housing);
  // The same central ray must reach each actual port, including slots whose
  // contacts are off-axis. Keep the gold-pin requirement for legacy coax.
  checkDepth(detail, 'detail');
  const hits = detail.pins ?? [];
  assert.deepEqual(hits.map(h => [h.part, h.id]), contacts.map(p => [p.id, p.id]),
    'The macro shot must reach each port through its own opening');
  const slots = new Set(['usb_a_stack', 'rj45_dual', 'rj45_quad']);
  let visiblePins = 0;
  for (const [i, port] of contacts.entries()) {
    const independentCoax = /^(mini_|fakra_)/.test(port.spec) || expected.channels.some(c => c.part === port.id);
    if (port.mountedStep || virtual.includes(port) || slots.has(port.spec) || (expected.detailParts && !independentCoax)) {
      assert(hits[i].material, 'Missing socket surface: ' + port.id);
    } else {
      assert.equal(hits[i].material, 'gold', 'Obstructed metal pin: ' + port.id);
      visiblePins++;
    }
  }
  assert(open.pixels.equals(hold.pixels), 'Animated grain or lighting during the still hold');
  assert(closed.pixels.equals(end.pixels), 'Video did not return to the original closed frame');
  assert(!open.pixels.equals(separating.pixels), 'Opening transition did not move');
  assert.equal(closed.stats.axes, 0, 'Contact guides visible in assembled pose');
  const offsets = new Map(expected.groups.map(g => [g.id, g.offset[2]]));
  const parts = new Map(expected.parts.map(p => [p.id, p]));
  const guides = (expected.studio?.guides ?? []).filter(({lower, upper}) => {
    const a = parts.get(lower), b = parts.get(upper);
    return b.bounds[0][2] + offsets.get(b.group) - a.bounds[1][2] - offsets.get(a.group) >= 1;
  });
  assert.equal(open.stats.axes, guides.length, 'Guide count disagrees with separated supports');
  const groups = expected.groups;
  if (groups.length > 1 && groups.length <= 12) {
    const pairs = groups.flatMap((g, i) => groups.slice(i + 1).map(h => [g, h]));
    const overlap = ([a, b]) => a.bounds[0].every((v, k) =>
      v <= b.bounds[1][k] && a.bounds[1][k] >= b.bounds[0][k]);
    if (pairs.some(overlap)) assert(closed.stats.peers > 0, 'Missing closed contact shading');
    // Only require complete disengagement when every translated group
    // has ample clearance relative to its full span on at least one axis.
    const span = Math.max(...groups.flatMap(g => g.bounds[1].map((v, k) => v - g.bounds[0][k])));
    const separated = ([a, b]) => a.offset.some((v, k) =>
      Math.max(a.bounds[0][k] + v - b.bounds[1][k] - b.offset[k],
        b.bounds[0][k] + b.offset[k] - a.bounds[1][k] - v) > span * .13);
    if (pairs.every(separated)) assert.equal(open.stats.peers, 0, 'Stale cross-layer shading');
  }
  return {sampled:shots.length, visiblePins, visiblePorts:hits.length, gridBytes:closed.stats.gridBytes, guides:open.stats.axes,
    closedPeers:closed.stats.peers, openPeers:open.stats.peers};
}

const browser = await chromium.launch({...options, headless:true, args:['--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
let frames;
try {
  const capturePage = await open(browser, true);
  frames = await reviewFrames(capturePage);
  await capturePage.close();
  const page = await open(browser);
  await review(page);
  await page.close();
} finally {
  await browser.close();
}
if (fallback) {
  const disabled = await chromium.launch({...options, headless:true, args:['--disable-webgl']});
  try {
    const page = await open(disabled);
    const image = page.locator('#poster');
    assert(await image.isVisible(), 'Missing fallback images');
    assert.equal((await image.getAttribute('alt')).includes(zh ? '概念模型' : 'Concept model'), expected.concept);
    await image.evaluate(img => img.decode());
    const before = await image.screenshot();
    await page.click('#toggle');
    await image.evaluate(img => img.decode());
    assert(!before.equals(await image.screenshot()), 'Static preview did not change');
  } finally {
    await disabled.close();
  }
}
assert.deepEqual(issues, []);
console.log(JSON.stringify({parts:expected.parts.length, contacts:expected.channels.length, interfaces:interfaces.length, frames,
  timeline:presets,
  macro:expected.studio?.macro ?? expected.channels[0]?.part, cycles:20, touch:'emulated', fallback:!!fallback}));

import {loadAssembly} from './model.js';
import {duration as demoSeconds, pose} from './motion.mjs';
import {plan, stories} from './story.mjs';

const $ = selector => document.querySelector(selector);
const data = JSON.parse($('#model').textContent);
$('#model').remove();
const zh = data.language === 'zh-CN';
const tr = (english, chinese) => zh ? chinese : english;
document.documentElement.lang = data.language ?? 'en';
const capture = new URLSearchParams(location.search).has('capture');
document.body.classList.toggle('capture', capture);
document.body.classList.toggle('engineering', data.studio?.photography === 'engineering');
document.title = $('h1').textContent = data.title;
$('#variant').textContent = capture && data.title.includes(data.variant) ? '' : data.variant ?? '';
$('#concept').hidden = !data.concept;
const canvas = $('canvas'), slider = $('#progress'), toggle = $('#toggle'), status = $('#status');
const channel = $('#channel');
const port = $('#port'), info = $('#portInfo');
const interfaces = new Map((data.interfaces ?? []).map(row => [row.part, row]));
const hint = $('#hint'), labels = $('#labels'), footer = $('footer');
const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));
const explode = tr('Explode', '展开'), assemble = tr('Assemble', '合拢');
const conceptLabel = tr('Concept model', '概念模型');
$('#concept').textContent = conceptLabel;
if (zh) {
  canvas.setAttribute('aria-label', '可旋转、缩放和分解的三维装配模型');
  $('nav').setAttribute('aria-label', '视图控制');
  slider.setAttribute('aria-label', '分解进度');
  status.textContent = '正在加载三维模型…';
  for (const [id, name] of [['port','面板接口'], ['part','全部零件'], ['channel','通道接点']]) {
    $('#' + id).setAttribute('aria-label', name);
    $('#' + id + ' option').textContent = name;
  }
}
function button(id, name, title) {
  const node = $('#' + id);
  node.querySelector('span').textContent = name;
  node.title = title;
  node.setAttribute('aria-label', title);
}
if (zh) {
  button('macro', '特写', '查看特写');
  button('inspect', '零件', '查看零件');
  button('names', '标注', '展开时显示分层标注');
  button('reset', '复位', '复位视图');
}
if (interfaces.size) {
  button('inspect', tr('Ports & parts', '接口与零件'), tr('Inspect interfaces and parts', '查看接口与零件'));
  document.body.classList.add('directory');
  port.hidden = false;
  for (const face of ['front', 'rear']) {
    const group = document.createElement('optgroup');
    group.label = face === 'front' ? tr('Front', '前面板') : tr('Rear', '后面板');
    for (const row of interfaces.values()) {
      if (row.face === face) group.append(new Option(row.ref + ' · ' + row.role, row.part));
    }
    if (group.childElementCount) port.append(group);
  }
}

// Only display the selected terminal's own data. Neither connector shape nor
// a shared housing implies a protocol, peer or wiring assignment.
function showInterface(row) {
  info.replaceChildren();
  info.hidden = !row;
  port.value = row?.part ?? '';
  if (!row) return;
  const add = (parent, tag, value) => {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
  };
  const summary = add(info, 'div', '');
  summary.className = 'summary wide';
  add(summary, 'strong', row.ref);
  add(summary, 'b', row.role);
  add(summary, 'small', {
    proposal:tr('Proposed', '建议方案'), requirement:tr('Requirement', '需求'),
    confirmed:tr('Confirmed', '已确认'),
  }[row.status]);
  function field(key, value, wide = false) {
    if (!value) return;
    const item = add(info, 'div', '');
    if (wide) item.className = 'wide';
    add(item, 'span', key);
    item.append(value);
  }
  field(tr('Connector', '连接器'), row.form);
  field(tr('Panel', '安装面'), row.face === 'front' ? tr('Front', '前面板') : tr('Rear', '后面板'));
  field(tr('Mark', '丝印'), row.mark);
  field(tr('Protocol', '协议'), row.protocol);
  field(tr('Peer', '对端'), row.peer, true);
  field(tr('Path', '路径'), row.path?.join(' — '), true);
  info.scrollTop = 0;
}

function fallback(error) {
  console.error(error);
  window.assemblyError = String(error);
  canvas.hidden = true;
  labels.hidden = true;
  if (!data.posters) {
    status.textContent = tr('Unable to load the 3D assembly. Use a WebGL 2 browser or open the supplied stills or video.',
      '无法显示三维模型。请使用支持 WebGL 2 的浏览器，或查看配套图片和视频。');
    return;
  }
  const img = $('#poster');
  let open = false;
  document.body.classList.add('static');
  img.hidden = footer.hidden = false;
  status.hidden = true;
  hint.textContent = (data.concept ? conceptLabel : tr('3D unavailable', '三维视图不可用')) +
    tr(' · Static previews', ' · 静态预览');
  function show() {
    img.src = 'data:image/png;base64,' + data.posters[Number(open)];
    img.alt = [data.title, data.concept ? conceptLabel : '', open ? tr('Exploded', '爆炸图') : tr('Assembled', '整机图')]
      .filter(Boolean).join(' · ');
    toggle.textContent = open ? assemble : explode;
    open = !open;
  }
  toggle.onclick = img.onclick = show;
  show();
}

function svg(tag, attributes, text) {
  const obj = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attributes)) obj.setAttribute(key, value);
  if (text) obj.textContent = text;
  labels.append(obj);
  return obj;
}

const fontSize = () => Math.max(12, Math.min(canvas.clientWidth, canvas.clientHeight) * .023);
const measure = document.createElement('canvas').getContext('2d');
const labelFont = zh ? getComputedStyle(document.body).fontFamily : 'Arial';
function annotate(groups, alpha) {
  labels.replaceChildren();
  if (!alpha) return;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const unit = fontSize(), margin = unit * 1.5, row = unit * 1.83;
  const top = Math.max(margin, $('header').getBoundingClientRect().bottom + unit);
  const bottom = Math.min(h - margin, capture ? h : footer.getBoundingClientRect().top - unit);
  const ordered = groups.filter(g => g.x > 0 && g.x < w && g.y > 0 && g.y < h).sort((a, b) => a.y - b.y);
  if (!ordered.length) return;
  const key = w <= h;
  const available = bottom - (key ? Math.ceil(ordered.length / 2) * row : 0);
  const rows = key ? ordered.length : Math.max(...[-1, 1].map(side => ordered.filter(g => g.side === side).length));
  if (available - top < row * (rows - 1)) return;
  labels.style.opacity = alpha;
  labels.style.font = measure.font = '600 ' + unit + 'px ' + labelFont;
  const ink = '#102e40', accent = '#007f90';
  const textStyle = {fill:ink, stroke:'#f3f6f8', 'stroke-width':unit * .25, 'paint-order':'stroke',
    'dominant-baseline':'central'};
  const fit = (text, width) => {
    if (measure.measureText(text).width <= width) return text;
    let s = Array.from(text);
    while (s.length && measure.measureText(s.join('') + '…').width > width) s.pop();
    return s.join('') + '…';
  };
  // Arrange each column independently. Prefer the closest free row outside
  // the projected product, with leaders ending just before the text.
  if (!key) {
    for (const side of [-1, 1]) {
      const column = ordered.filter(g => g.side === side);
      let next = top;
      for (const [i, g] of column.entries()) {
        const limit = available - row * (column.length - i - 1);
        const desired = clamp(g.y - unit, next, limit);
        const fromEdge = x => side < 0 ? x : w - x;
        const anchor = fromEdge(g.x);
        const minSpace = Math.min(measure.measureText(g.label).width, w * .22) + margin + 1.5 * unit;
        const freeSpace = y => Math.min(anchor, ...groups
          .filter(p => y >= (p.top ?? 0) - unit && y <= p.bottom + unit)
          .map(p => side < 0 ? p.left : w - p.right));
        const ys = [desired];
        for (let j = 1; j <= 6; j++) ys.push(clamp(desired - j * unit, next, limit), clamp(desired + j * unit, next, limit));
        const room = y => freeSpace(y) >= minSpace;
        const clear = y => groups.every(p => p === g ||
          (side < 0 ? p.left >= g.x : p.right <= g.x) ||
          y < p.top - unit * .7 || y > p.bottom + unit * .7);
        const y = ys.find(candidate => room(candidate) && clear(candidate)) ?? ys.find(room) ?? desired;
        next = y + row;
        const space = clamp(freeSpace(y) - unit, Math.min(minSpace, anchor - unit), w * .265);
        const name = fit(g.label, Math.max(unit, space - margin - unit * .6));
        const tip = fromEdge(Math.max(margin + unit, space));
        const bend = g.x + side * Math.min(Math.abs(tip - g.x) * .7, Math.abs(g.y - y));
        svg('polyline', {points:[[g.x,g.y],[bend,y],[tip,y]].join(' '), fill:'none',
          stroke:accent, 'stroke-width':Math.max(1.1, unit * .061), 'stroke-linejoin':'round'});
        svg('circle', {cx:g.x, cy:g.y, r:unit * .18, fill:accent, stroke:'#fff', 'stroke-width':unit * .085, 'data-group':g.id});
        svg('text', {...textStyle, x:tip + side * unit * .48, y, 'text-anchor':side < 0 ? 'end' : 'start'}, name);
      }
    }
    return;
  }
  let next = top;
  for (const [i, g] of ordered.entries()) {
    const y = clamp(g.y, next, available - row * (ordered.length - i - 1));
    next = y + row;
    const edge = g.side < 0 ? margin : w - margin;
    const bend = g.x + g.side * Math.abs(y - g.y);
    const points = [[g.x, g.y], [bend, y], [edge, y]];
    svg('polyline', {points:points.join(' '), fill:'none', stroke:accent, 'stroke-width':Math.max(1.2, unit * .064)});
    svg('circle', {cx:g.x, cy:g.y, r:unit * .195, fill:accent, stroke:'#fff', 'stroke-width':unit * .092, 'data-group':g.id});
    svg('circle', {cx:edge, cy:y, r:unit * .74, fill:accent});
    svg('text', {x:edge, y, fill:'#fff', 'text-anchor':'middle', 'dominant-baseline':'central'}, String(i + 1));
    const ly = bottom - (Math.ceil(ordered.length / 2) - 1 - Math.floor(i / 2)) * row;
    const lx = margin + (i % 2) * (w - margin) / 2;
    svg('text', {...textStyle, x:lx, y:ly, fill:accent}, String(i + 1));
    svg('text', {...textStyle, x:lx + unit * 1.36, y:ly}, fit(g.label, (w - margin) / 2 - 2.6 * unit));
  }
}

async function main() {
  const model = await loadAssembly(canvas, data);
  const defaults = () => ({progress:0, yaw:0, pitch:0, zoom:1, detail:0, faceYaw:0, facePitch:0,
    cinematic:false, labelAlpha:undefined, clock:undefined, story:undefined});
  const view = defaults();
  const part = $('#part'), macro = $('#macro'), play = $('#play');
  const preset = $('#preset'), timeline = $('#timeline'), previous = $('#previous'), next = $('#next');
  const demos = [
    ['orbit360', tr('Orbit 360°', '整机环绕')],
    ['assembly', tr('Assembly', '分层拆装')],
    ['cinematic', tr('Cinematic', '产品特写')],
    ['arc', tr('Arc', '弧形环绕')],
  ];
  if (data.groups.some(g => g.offset.some((v, i) => v !== data.groups[0].offset[i]))) {
    demos.push(['exploded-orbit', tr('Exploded orbit', '分层环绕')]);
  }
  for (const [id, name] of demos) preset.add(new Option(name, id));
  if (zh) {
    preset.setAttribute('aria-label', '演示分镜');
    timeline.setAttribute('aria-label', '演示帧');
    previous.setAttribute('aria-label', previous.title = '上一帧');
    next.setAttribute('aria-label', next.title = '下一帧');
  }
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let target = 1, animation, focusAnimation, inspect = false, showNames = true, selected;
  const fps = 30;
  let playback, frameIndex = 0, take, takeAspect, takePreset, manualZoom = 1, manualAngles;
  status.hidden = true;
  $('nav').hidden = footer.hidden = false;
  macro.hidden = !model.macro;
  if (data.studio?.guides?.length) {
    const names = $('#names');
    names.title = tr('Show group labels and alignment guides', '展开时显示分层标注和装配对位线');
    names.setAttribute('aria-label', names.title);
  }
  channel.hidden = !data.contacts.length;
  if (!capture) {
    for (const entry of data.contacts) {
      const name = [entry.channel, entry.connector, entry.contact].join(' · ');
      channel.add(new Option(name, entry.part));
    }
    for (const group of data.groups) {
      const items = document.createElement('optgroup');
      items.label = group.label;
      for (const item of [...data.parts, ...data.pickPorts].filter(p => p.group === group.id)) {
        items.append(new Option(item.label + ' · ' + item.id, item.id));
      }
      part.append(items);
    }
  }
  function focus(id, instant = false) {
    cancelAnimationFrame(focusAnimation);
    const from = view.detail, to = id ? 1 : 0;
    macro.setAttribute('aria-pressed', !inspect && !!id);
    document.body.classList.toggle('detail', !inspect && !!id);
    if (id || instant) {
      selected = model.select(id, inspect);
      view.faceYaw = view.facePitch = 0;
    }
    channel.value = data.contacts.some(c => c.part === id) ? id : '';
    part.value = id || '';
    showInterface(inspect && interfaces.get(id));
    view.zoom = 1;
    const start = performance.now();
    const duration = instant || reduced.matches ? 0 : Math.abs(to - from) * 460;
    function frame(now) {
      const t = duration ? clamp((now - start) / duration, 0, 1) : 1;
      view.detail = from + (to - from) * (t * t * (3 - 2 * t));
      if (!id && t === 1) selected = model.select(null);
      render();
      if (t < 1) focusAnimation = requestAnimationFrame(frame);
    }
    frame(start);
  }
  channel.onchange = () => focus(channel.value || null);
  port.onchange = () => focus(port.value || null);
  part.onchange = () => focus(part.value || null);
  const count = data.detailParts?.reduce((n, id) =>
    n + Math.max(1, data.pickPorts.filter(port => port.housing === id).length), 0);
  function render(record = false) {
    const fade = view.labelAlpha ?? clamp((view.progress - .79) / .16, 0, 1);
    const guides = showNames ? view.cinematic ? 1 : (1 - view.detail) * clamp((1.24 - view.zoom) / .2, 0, 1) : 0;
    const alpha = fade * guides;
    slider.value = view.progress;
    $('output').value = Math.round(view.progress * 100) + '%';
    toggle.textContent = target === 1 ? explode : assemble;
    hint.textContent = selected && !inspect && count ? tr('Detail · ' + count + ' ports', count + ' 个接口特写') :
      selected ? selected.label + ' · ' + selected.id :
      inspect ? tr('Tap a part or choose one above', '点击零件或从上方列表中选择') :
      (innerWidth <= 640 ? tr('Tap to toggle · Drag to orbit · Pinch to zoom', '轻触开合 · 拖动旋转 · 双指缩放') :
        tr('Click to toggle  ·  Drag to orbit  ·  Scroll or pinch to zoom', '点击模型开合　·　拖动旋转　·　滚轮或双指缩放'));
    document.body.classList.toggle('noir', !!view.story);
    document.body.style.setProperty('--backplate', view.story?.detail ? 1 : clamp((view.zoom - 1 + view.detail) / .3, 0, 1));
    const pose = {...view, guides};
    if (!capture) {
      const h = canvas.clientHeight;
      const key = canvas.clientWidth <= h ? fontSize() * 1.83 * Math.ceil(data.groups.length / 2) * alpha : 0;
      const top = $('header').getBoundingClientRect().bottom + 6;
      const bottom = footer.getBoundingClientRect().top - key - 8;
      pose.zoom *= clamp((bottom - top) / (h * .8), .3, 1);
      pose.offsetY = (h - bottom - top) / 2;
      // Store the secondary camera first. Both views share the exact same
      // mechanism state, lighting and normalized clock, as in video.mjs.
      if (view.story?.dissolve) {
        const {dissolve, ...primary} = view.story;
        const {shifts, progress, light} = primary;
        model.draw({...pose, story:{...dissolve, shifts, progress, light, blend:'store'}}, false, 0);
        pose.story = {...primary, blend:dissolve.weight};
      }
    }
    const result = model.draw(pose, record, alpha);
    const {points, anchors} = result;
    manualZoom = (result.manualZoom ?? pose.zoom) * view.zoom / pose.zoom;
    manualAngles = result.manualAngles;
    annotate(anchors, alpha);
    if (record) {
      window.assemblyStats.labelBoxes = Array.from(labels.querySelectorAll('text'), node => {
        const {x, y, width:w, height:h} = node.getBoundingClientRect();
        return {x, y, w, h};
      });
    }
    return points;
  }
  function pause() {
    cancelAnimationFrame(playback);
    playback = undefined;
    play.setAttribute('aria-pressed', 'false');
    button('play', tr('Play', '演示'), view.clock !== undefined ? tr('Resume demo', '继续演示') : tr('Play demo', '播放演示'));
  }
  function takeOver() {
    if (view.clock === undefined) return;
    view.cinematic = false;
    view.clock = undefined;
    view.zoom = view.story?.detail ? 1 : manualZoom;
    view.story = undefined;
    pause();
    updateTime(0);
    const {yaw, pitch, openYaw, openPitch} = data.camera;
    if (manualAngles) [view.yaw, view.pitch] = manualAngles;
    view.yaw -= yaw + view.progress * (openYaw - yaw);
    view.pitch -= pitch + view.progress * (openPitch - pitch);
    view.labelAlpha = undefined;
  }
  function updateTime(index) {
    frameIndex = index;
    const seconds = stories[preset.value]?.seconds ?? demoSeconds;
    const count = fps * seconds;
    timeline.max = count - 1;
    timeline.value = index;
    previous.disabled = !index;
    next.disabled = index === count - 1;
    const time = (index / (count - 1) * seconds).toFixed(2) + ' / ' + seconds + 's';
    const frames = (index + 1) + ' / ' + count;
    $('#time span').textContent = time;
    $('#time small').textContent = '#' + frames;
    timeline.setAttribute('aria-valuetext', time + ', ' + tr('Frame ', '帧 ') + frames);
  }
  function showFrame(index) {
    updateTime(index);
    const clock = index / Number(timeline.max);
    if (preset.value === 'orbit360') Object.assign(view, defaults(), pose(clock));
    else {
      const aspect = canvas.clientWidth / canvas.clientHeight;
      if (takePreset !== preset.value || takeAspect !== aspect) {
        take = plan(data, preset.value, aspect);
        takePreset = preset.value;
        takeAspect = aspect;
      }
      const story = take(clock);
      Object.assign(view, defaults(), {clock, story, progress:story.progress, labelAlpha:0});
    }
    target = view.progress > .5 ? 0 : 1;
    render();
  }
  function seek(index) {
    pause();
    cancelAnimationFrame(animation);
    cancelAnimationFrame(focusAnimation);
    if (inspect || selected) {
      inspectMode(false);
      focus(null, true);
    }
    showFrame(index);
  }
  updateTime(0);
  pause();
  preset.onchange = () => seek(0);
  timeline.onpointerdown = pause;
  timeline.oninput = () => seek(Number(timeline.value));
  previous.onclick = () => seek(frameIndex - 1);
  next.onclick = () => seek(frameIndex + 1);
  play.onclick = () => {
    if (playback !== undefined) return pause();
    if (view.clock === undefined) seek(0);
    play.setAttribute('aria-pressed', 'true');
    button('play', tr('Pause', '暂停'), tr('Pause demo', '暂停演示'));
    const start = performance.now(), initial = frameIndex, count = Number(timeline.max) + 1;
    function tick(now) {
      const index = (initial + Math.floor(Math.max(0, now - start) * fps / 1000)) % count;
      if (index !== frameIndex) showFrame(index);
      playback = requestAnimationFrame(tick);
    }
    playback = requestAnimationFrame(tick);
  };
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && playback !== undefined) pause();
  });
  function animate() {
    takeOver();
    cancelAnimationFrame(animation);
    const from = view.progress, to = target;
    target = 1 - to;
    const start = performance.now();
    const duration = reduced.matches ? 0 : 1600 * Math.abs(to - from);
    function frame(now) {
      const t = duration ? clamp((now - start) / duration, 0, 1) : 1;
      view.progress = from + (to - from) * t;
      render();
      if (t < 1) animation = requestAnimationFrame(frame);
    }
    frame(start);
  }
  function inspectMode(value) {
    inspect = value;
    document.body.classList.toggle('inspect', value);
    $('#inspect').setAttribute('aria-pressed', value);
    $('#choices').hidden = !value;
  }
  $('#inspect').onclick = () => {
    takeOver();
    inspectMode(!inspect);
    focus(null);
  };
  macro.onclick = () => {
    takeOver();
    const active = macro.getAttribute('aria-pressed') === 'true';
    inspectMode(false);
    focus(active ? null : model.macro);
  };
  $('#names').onclick = () => {
    showNames = !showNames;
    $('#names').setAttribute('aria-pressed', showNames);
    render();
  };
  $('#reset').onclick = () => {
    takeOver();
    cancelAnimationFrame(animation);
    target = 1;
    Object.assign(view, defaults());
    inspectMode(false);
    focus(null, true);
  };
  toggle.onclick = animate;
  slider.oninput = () => {
    takeOver();
    cancelAnimationFrame(animation);
    view.progress = Number(slider.value);
    target = view.progress > .5 ? 0 : 1;
    render();
  };

  const pointers = new Map();
  const gap = () => {
    const [a, b] = pointers.values();
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  let tap = false;
  canvas.onpointerdown = event => {
    if (event.button !== 0) return;
    if (playback !== undefined) pause();
    canvas.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, {x:event.clientX, y:event.clientY});
    tap = pointers.size === 1;
  };
  canvas.onpointermove = event => {
    const point = pointers.get(event.pointerId);
    if (!point) return;
    const dx = event.clientX - point.x, dy = event.clientY - point.y;
    if (tap && Math.hypot(dx, dy) <= 5) return;
    takeOver();
    tap = false;
    const previous = pointers.size === 2 && gap();
    point.x += dx;
    point.y += dy;
    if (pointers.size === 1) {
      const speed = 4 / Math.min(canvas.clientWidth, canvas.clientHeight);
      if (selected?.face) {
        view.faceYaw -= dx * speed;
        view.facePitch = clamp(view.facePitch + dy * speed, -1.65, 1.52);
      } else {
        view.yaw -= dx * speed;
        view.pitch = clamp(view.pitch + dy * speed, -2.1, 1.45);
      }
    } else if (previous) view.zoom = clamp(view.zoom * gap() / previous, .55, 5);
    render();
  };
  canvas.onpointerup = event => {
    const point = pointers.get(event.pointerId);
    if (!pointers.delete(event.pointerId) || !tap || Math.hypot(point.x - event.clientX, point.y - event.clientY) > 5) return;
    const part = model.pick(event.clientX, event.clientY);
    if (inspect) {
      focus(part);
    } else if (part) animate();
  };
  canvas.onpointercancel = canvas.onlostpointercapture = event => {
    if (pointers.delete(event.pointerId)) tap = false;
  };
  canvas.onwheel = event => {
    event.preventDefault();
    takeOver();
    view.zoom = clamp(view.zoom * Math.exp(-event.deltaY * (event.deltaMode ? .04 : .0015)), .55, 5);
    render();
  };

  await document.fonts.ready;
  window.addEventListener('resize', () => !capture && view.story ? showFrame(frameIndex) : render());
  render();
  if (capture) {
    window.renderAssembly = (pose, record = false) => {
      Object.assign(view, defaults(), pose);
      return render(record);
    };
  }
  window.assemblyReady = true;
}
main().catch(fallback);

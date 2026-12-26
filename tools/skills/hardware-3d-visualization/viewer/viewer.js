import {loadAssembly} from './model.js';

const $ = selector => document.querySelector(selector);
const data = JSON.parse($('#model').textContent);
$('#model').remove();
const capture = new URLSearchParams(location.search).has('capture');
document.body.classList.toggle('capture', capture);
document.title = $('h1').textContent = data.title;
$('#variant').textContent = data.variant ?? '';
$('#concept').hidden = !data.concept;
const canvas = $('canvas'), slider = $('#progress'), toggle = $('#toggle'), status = $('#status');
const channel = $('#channel');
const hint = $('#hint'), labels = $('#labels'), footer = $('footer');
const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));

function fallback(error) {
  console.error(error);
  window.assemblyError = String(error);
  canvas.hidden = true;
  labels.hidden = true;
  if (!data.posters) {
    status.textContent = 'Unable to load the 3D assembly. Use a WebGL 2 browser or open the supplied stills or video.';
    return;
  }
  const img = $('#poster');
  let open = false;
  document.body.classList.add('static');
  img.hidden = footer.hidden = false;
  status.hidden = true;
  hint.textContent = data.concept ? 'Concept model · Static previews' : '3D unavailable · Static previews';
  function show() {
    img.src = 'data:image/png;base64,' + data.posters[Number(open)];
    img.alt = [data.title, data.concept ? 'Concept model' : '', open ? 'Exploded' : 'Assembled']
      .filter(Boolean).join(' · ');
    toggle.textContent = open ? 'Assemble' : 'Explode';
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

const fontSize = () => Math.max(12, Math.min(canvas.clientWidth, canvas.clientHeight) * .026);
const measure = document.createElement('canvas').getContext('2d');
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
  if (available - top < row * (ordered.length - 1)) return;
  labels.style.opacity = alpha;
  labels.style.font = measure.font = '600 ' + unit + 'px Arial';
  const ink = '#102e40', accent = '#007f90';
  const textStyle = {fill:ink, stroke:'#f3f6f8', 'stroke-width':unit * .25, 'paint-order':'stroke',
    'dominant-baseline':'central'};
  const fit = (text, width) => {
    if (measure.measureText(text).width <= width) return text;
    let s = Array.from(text);
    while (s.length && measure.measureText(s.join('') + '…').width > width) s.pop();
    return s.join('') + '…';
  };
  let next = top;
  for (const [i, g] of ordered.entries()) {
    const y = clamp(g.y - (key ? 0 : unit * 1.55), next, available - row * (ordered.length - i - 1));
    next = y + row;
    const edge = g.side < 0 ? margin : w - margin;
    const tip = edge + g.side * (key ? 0 : unit * .18);
    const end = key ? y : y + unit * .55;
    const bend = g.x + g.side * Math.abs(end - g.y);
    const points = [[g.x, g.y], [bend, end], [tip, end]];
    svg('polyline', {points:points.join(' '), fill:'none', stroke:accent, 'stroke-width':Math.max(1.2, unit * .064)});
    svg('circle', {cx:g.x, cy:g.y, r:unit * .195, fill:accent, stroke:'#fff', 'stroke-width':unit * .092, 'data-group':g.id});
    if (key) {
      svg('circle', {cx:edge, cy:y, r:unit * .74, fill:accent});
      svg('text', {x:edge, y, fill:'#fff', 'text-anchor':'middle', 'dominant-baseline':'central'}, String(i + 1));
      const ly = bottom - (Math.ceil(ordered.length / 2) - 1 - Math.floor(i / 2)) * row;
      const lx = margin + (i % 2) * (w - margin) / 2;
      svg('text', {...textStyle, x:lx, y:ly, fill:accent}, String(i + 1));
      svg('text', {...textStyle, x:lx + unit * 1.36, y:ly}, fit(g.label, (w - margin) / 2 - 2.6 * unit));
    } else {
      const space = g.side < 0 ? g.left - margin : w - margin - g.right;
      const name = fit(g.label, Math.max(space - unit * .5, w * .18));
      svg('text', {...textStyle, x:edge, y:y - unit * .26, 'text-anchor':g.side < 0 ? 'start' : 'end'}, name);
    }
  }
}

async function main() {
  const model = await loadAssembly(canvas, data);
  const defaults = () => ({progress:0, yaw:0, pitch:0, zoom:1, detail:0, faceYaw:0, facePitch:0});
  const view = defaults();
  const part = $('#part'), macro = $('#macro');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let target = 1, animation, focusAnimation, inspect = false, showNames = true, selected;
  status.hidden = true;
  $('nav').hidden = footer.hidden = false;
  macro.hidden = !model.macro;
  if (data.studio?.guides?.length) {
    const names = $('#names');
    names.title = 'Show group labels and alignment guides';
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
      for (const item of data.parts.filter(p => p.group === group.id)) {
        items.append(new Option(item.label + ' · ' + item.id, item.id));
      }
      part.append(items);
    }
  }
  function focus(id, instant = false) {
    cancelAnimationFrame(focusAnimation);
    const from = view.detail, to = id ? 1 : 0;
    macro.setAttribute('aria-pressed', !inspect && !!id);
    if (id || instant) {
      selected = model.select(id, inspect);
      view.faceYaw = view.facePitch = 0;
    }
    channel.value = data.contacts.some(c => c.part === id) ? id : '';
    part.value = id || '';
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
  part.onchange = () => focus(part.value || null);
  function render(record = false) {
    const fade = clamp((view.progress - .79) / .16, 0, 1);
    const guides = showNames ? (1 - view.detail) * clamp((1.24 - view.zoom) / .2, 0, 1) : 0;
    const alpha = fade * guides;
    slider.value = view.progress;
    $('output').value = Math.round(view.progress * 100) + '%';
    toggle.textContent = target === 1 ? 'Explode' : 'Assemble';
    hint.textContent = selected ? selected.label + ' · ' + selected.id :
      inspect ? 'Tap a part or choose one above' :
      (innerWidth <= 640 ? 'Tap to toggle · Drag to orbit · Pinch to zoom' :
        'Click to toggle  ·  Drag to orbit  ·  Scroll or pinch to zoom');
    document.body.style.setProperty('--backplate', clamp((view.zoom - 1 + view.detail) / .3, 0, 1));
    const pose = {...view, guides};
    if (!capture) {
      const h = canvas.clientHeight;
      const key = canvas.clientWidth <= h ? fontSize() * 1.83 * Math.ceil(data.groups.length / 2) * alpha : 0;
      const top = $('header').getBoundingClientRect().bottom + 6;
      const bottom = footer.getBoundingClientRect().top - key - 8;
      pose.zoom *= clamp((bottom - top) / (h * .8), .3, 1);
      pose.offsetY = (h - bottom - top) / 2;
    }
    const {points, anchors} = model.draw(pose, record, alpha);
    annotate(anchors, alpha);
    return points;
  }
  function animate() {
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
    inspectMode(!inspect);
    focus(null);
  };
  macro.onclick = () => {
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
    cancelAnimationFrame(animation);
    target = 1;
    Object.assign(view, defaults());
    inspectMode(false);
    focus(null, true);
  };
  toggle.onclick = animate;
  slider.oninput = () => {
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
    canvas.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, {x:event.clientX, y:event.clientY});
    tap = pointers.size === 1;
  };
  canvas.onpointermove = event => {
    const point = pointers.get(event.pointerId);
    if (!point) return;
    const dx = event.clientX - point.x, dy = event.clientY - point.y;
    if (tap && Math.hypot(dx, dy) <= 5) return;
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
    view.zoom = clamp(view.zoom * Math.exp(-event.deltaY * (event.deltaMode ? .04 : .0015)), .55, 5);
    render();
  };

  await document.fonts.ready;
  window.addEventListener('resize', () => render());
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

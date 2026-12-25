#!/usr/bin/env node
/* Measure a native diagram in the locally installed Draw.io renderer at 100%. */
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {parseArgs} = require('node:util');

const defaultAsar = '/opt/drawio/resources/app.asar';

function readAsarWebapp(archive) {
  const descriptor = fs.openSync(archive, 'r');
  try {
    const prefix = Buffer.alloc(16);
    if (fs.readSync(descriptor, prefix, 0, prefix.length, 0) !== prefix.length) {
      throw new Error('Draw.io ASAR header is incomplete');
    }
    const dataStart = 8 + prefix.readUInt32LE(4);
    const headerLength = prefix.readUInt32LE(12);
    const size = fs.fstatSync(descriptor).size;
    if (dataStart > size || headerLength < 2 || headerLength > dataStart - prefix.length) {
      throw new Error('Draw.io ASAR header has invalid bounds');
    }
    const header = Buffer.alloc(headerLength);
    if (fs.readSync(descriptor, header, 0, header.length, prefix.length) !== header.length) {
      throw new Error('Draw.io ASAR index is incomplete');
    }
    const index = JSON.parse(header);
    const webapp = ['drawio', 'src', 'main', 'webapp'].reduce((entry, part) => entry?.files?.[part], index);
    function read(relativePath) {
      const entry = relativePath.split('/').reduce((parent, part) => parent?.files?.[part], webapp);
      const offset = Number(entry?.offset);
      if (!Number.isSafeInteger(offset) || offset < 0 || !Number.isSafeInteger(entry?.size)
          || entry.size <= 0 || dataStart + offset + entry.size > size) {
        throw new Error(`Could not locate ${relativePath} in Draw.io ASAR`);
      }
      const asset = Buffer.alloc(entry.size);
      if (fs.readSync(descriptor, asset, 0, entry.size, dataStart + offset) !== entry.size) {
        throw new Error(`Draw.io ASAR asset is incomplete: ${relativePath}`);
      }
      return asset.toString('utf8');
    }
    return {script: read('js/app.min.js'), css: read('mxgraph/css/common.css'), styleXml: read('styles/default.xml')};
  } finally {
    fs.closeSync(descriptor);
  }
}

function localWebapp(options) {
  if (!options['drawio-webapp']) {
    const archive = options['drawio-asar'] || defaultAsar;
    if (!fs.existsSync(archive)) throw new Error(`Draw.io archive not found at ${archive}. Pass --drawio-asar or --drawio-webapp.`);
    return readAsarWebapp(archive);
  }
  const read = name => fs.readFileSync(path.join(options['drawio-webapp'], name), 'utf8');
  return {script: read('js/app.min.js'), css: read('mxgraph/css/common.css'), styleXml: read('styles/default.xml')};
}

// This function runs inside Chromium with Draw.io's Graph and mxGraph globals.
async function measureLayout({xml, pageName, styleXml}) {
  function parse(source) {
    if (/<!DOCTYPE|<!ENTITY/i.test(source)) throw new Error('DTD and entity declarations are unsupported');
    const document = new DOMParser().parseFromString(source, 'application/xml');
    if (document.querySelector('parsererror')) throw new Error('Could not parse Draw.io XML');
    return document.documentElement;
  }

  const root = parse(xml);
  let model = root;
  let page = 'graph';
  if (root.localName === 'mxfile') {
    const pages = [...root.children].filter(diagram => diagram.localName === 'diagram')
      .map((diagram, i) => ({
        diagram, name: diagram.getAttribute('name') || diagram.getAttribute('id') || `page-${i + 1}`
      }));
    const match = pageName ? pages.filter(item => item.name === pageName) : pages.slice(0, 1);
    if (match.length !== 1) throw new Error(pageName ? `No unique page named "${pageName}"` : 'No diagram pages found');
    const selected = match[0];
    page = selected.name;
    const payload = selected.diagram.textContent.trim();
    model = [...selected.diagram.children].find(child => child.localName === 'mxGraphModel')
      || parse(payload.startsWith('<') ? payload : Graph.decompress(payload.replace(/\s/g, '')));
  } else if (pageName && pageName !== page) {
    throw new Error(`No page named "${pageName}"`);
  }
  if (model.localName !== 'mxGraphModel') throw new Error('Expected a Draw.io mxGraphModel');

  const surface = document.getElementById('drawio-audit');
  const graph = new Graph(surface);
  const defaultStyle = parse(styleXml);
  new mxCodec(defaultStyle.ownerDocument).decode(defaultStyle, graph.getStylesheet());
  for (const entry of (model.getAttribute('extFonts') || '').split('|').filter(Boolean)) {
    const separator = entry.indexOf('^');
    if (separator > 0) {
      const family = entry.slice(0, separator), url = entry.slice(separator + 1);
      // The browser page is offline. Load self-contained fonts as Draw.io does.
      if (/^data:/i.test(url)) graph.addExtFont(family, url);
    }
  }
  const cells = graph.getModel();
  new mxCodec(model.ownerDocument).decode(model, cells);
  const view = graph.getView();
  view.scaleAndTranslate(1, 0, 0);
  graph.refresh();
  await document.fonts.ready;
  graph.refresh();
  await document.fonts.ready;

  const canvas = surface.querySelector('svg');
  if (!canvas || view.scale !== 1 || view.translate.x || view.translate.y) {
    throw new Error('Draw.io did not paint an untransformed SVG at 100% zoom');
  }
  const inverse = canvas.getScreenCTM().inverse();
  const envelope = boxes => [
    Math.min(...boxes.map(box => box[0])), Math.min(...boxes.map(box => box[1])),
    Math.max(...boxes.map(box => box[2])), Math.max(...boxes.map(box => box[3]))
  ];
  const stateBox = ({x, y, width, height}) => [x, y, x + width, y + height];
  const validBox = box => box?.every(Number.isFinite) && box[2] > box[0] && box[3] > box[1];
  function toGraphBox(rect) {
    const points = [
      [rect.left, rect.top], [rect.right, rect.top], [rect.left, rect.bottom], [rect.right, rect.bottom]
    ].map(([x, y]) => new DOMPoint(x, y).matrixTransform(inverse));
    return envelope(points.map(({x, y}) => [x, y, x, y]));
  }
  const result = {page, nodes: [], containers: [], edges: [], labels: [], marks: [], text: [], errors: []};
  const issue = (id, message) => result.errors.push({id, message});

  function labelRects(state) {
    const label = state.text?.node;
    // SVG export fallback text coexists with the primary foreignObject in some versions.
    const active = label?.querySelector('foreignObject') || label;
    if (!active) return [];
    const walker = document.createTreeWalker(active, NodeFilter.SHOW_TEXT);
    const runs = [];
    while (walker.nextNode()) {
      const text = walker.currentNode;
      const start = text.data.search(/\S/);
      if (start === -1) continue;
      const style = getComputedStyle(text.parentElement);
      const fontSize = parseFloat(style.fontSize);
      if (style.visibility !== 'visible' || style.display === 'none' || !(fontSize > 0)) continue;
      const range = document.createRange();
      range.setStart(text, start);
      range.setEnd(text, text.data.trimEnd().length);
      const boxes = [...range.getClientRects()].map(toGraphBox).filter(validBox);
      if (!boxes.length) continue;
      const box = envelope(boxes);
      let clipping = false;
      if (active.localName === 'foreignObject') {
        for (let ancestor = text.parentElement; ancestor && ancestor !== active; ancestor = ancestor.parentElement) {
          const bounds = toGraphBox(ancestor.getBoundingClientRect());
          if (!validBox(bounds)) continue;
          const {overflowX, overflowY} = getComputedStyle(ancestor);
          const clips = value => value === 'clip' || value === 'hidden' || value === 'scroll' || value === 'auto';
          clipping ||= (clips(overflowX) && (box[0] < bounds[0] - 1 || box[2] > bounds[2] + 1))
            || (clips(overflowY) && (box[1] < bounds[1] - 1 || box[3] > bounds[3] + 1));
        }
      }
      const block = text.parentElement.closest(active.localName === 'foreignObject' ? 'div, p' : 'text');
      runs.push({box, fontSize, clipping, block});
    }
    return runs;
  }

  function visibleRuns(cell, state) {
    const runs = labelRects(state);
    const label = graph.getLabel(cell);
    if (!runs.length && typeof label === 'string' && label.trim()) {
      const plain = graph.isHtmlLabel(cell)
        ? new DOMParser().parseFromString(label, 'text/html').body.textContent : label;
      if (plain.trim()) issue(cell.id, 'Could not measure the rendered label');
    }
    if (runs.some(run => run.clipping)) issue(cell.id, 'The renderer clips visible label text');
    return runs;
  }

  function recordRuns(cell, runs, within, isNode) {
    if (!runs.length) return;
    const primaryBlock = runs[0].block;
    for (const {fontSize, box, block} of runs) {
      const kind = isNode && block === primaryBlock ? 'node' : 'other';
      result.text.push({id: cell.id, kind, fontSize, box, ...(within ? {within} : {})});
    }
  }

  const drawn = Object.values(cells.cells).filter(cell => cell.isVertex() || cell.isEdge())
    .map(cell => ({cell, state: view.getState(cell)})).filter(item => item.state);
  const isSemanticNode = cell => cell.value?.nodeType === Node.ELEMENT_NODE && cell.value.hasAttribute('entityType');
  // A memory stack's semantic node owns its separately rendered front face.
  const faces = new Map(drawn.filter(({cell}) => isSemanticNode(cell.parent || {})
      && cell.id === `${cell.parent.id}-front`).map(item => [item.cell.parent.id, item]));
  const openHeaders = new Set();

  for (const {cell, state} of drawn) {
    const {id} = cell;
    if (cell.parent && faces.has(cell.parent.id)) continue;
    const parent = cell.parent?.id || null;
    const outline = stateBox(state);
    if (cell.isEdge()) {
      const points = (state.absolutePoints || []).filter(Boolean).map(({x, y}) => [x, y]);
      if (points.length >= 2) {
        result.edges.push({id, points, strokeWidth: Number(state.style.strokeWidth) || 1,
          source: state.visibleSourceState?.cell.id || cell.source?.id || null,
          target: state.visibleTargetState?.cell.id || cell.target?.id || null});
      }
      const runs = visibleRuns(cell, state);
      if (runs.length) {
        const labelBox = state.text.boundingBox && stateBox(state.text.boundingBox);
        result.labels.push(validBox(labelBox) ? labelBox : envelope(runs.map(run => run.box)));
        recordRuns(cell, runs, null, false);
      }
      continue;
    }

    const face = faces.get(id) || {cell, state};
    const runs = visibleRuns(face.cell, face.state);
    const textBox = runs.length ? envelope(runs.map(run => run.box)) : null;
    const fontSize = runs[0]?.fontSize || Number(state.style.fontSize) || 24;
    const plainText = state.style.shape === 'text' || cell.style?.split(';').includes('text');
    if (cell.parent?.isEdge() || String(state.style.edgeLabel) === '1' || (plainText && id.startsWith('label-'))) {
      if (textBox) {
        const labelBox = state.text.boundingBox && stateBox(state.text.boundingBox);
        result.labels.push(validBox(outline) ? outline : validBox(labelBox) ? labelBox : textBox);
      }
      recordRuns(cell, runs, validBox(outline) ? outline : null, false);
      continue;
    }

    const nativeGroup = cell.value?.nodeType === Node.ELEMENT_NODE && cell.value.hasAttribute('kind');
    const container = !isSemanticNode(cell) && (nativeGroup || cell.getChildCount() > 0
      || String(state.style.container) === '1' || state.style.shape === 'swimlane');
    if (container && validBox(outline)) {
      // A swimlane draws its native header divider at startSize. Other
      // frames have an open header whose end is the actual rendered label.
      const isSwimlane = state.style.shape === 'swimlane';
      const start = isSwimlane ? graph.getStartSize(cell) : null;
      const header = start?.height > 0 ? outline[1] + start.height : null;
      const textBounds = state.text?.boundingBox;
      const textBottom = textBounds ? textBounds.y + textBounds.height : textBox?.[3];
      const contentTop = header ?? textBottom ?? null;
      result.containers.push({id, parent, box: outline, contentTop, fontSize});
      const within = isSwimlane && start?.width > 0
        ? [outline[0], outline[1], outline[0] + start.width, outline[3]]
        : header == null ? outline : [outline[0], outline[1], outline[2], header];
      if (!isSwimlane) openHeaders.add(id);
      recordRuns(cell, runs, within, false);
    } else if ((textBox && !plainText || isSemanticNode(cell)) && validBox(outline)) {
      const box = stateBox(face.state);
      result.nodes.push({id, parent, box, textBox, fontSize, ...(face.cell !== cell ? {outline} : {})});
      recordRuns(face.cell, runs, box, true);
    } else {
      if (textBox) recordRuns(cell, runs, validBox(outline) ? outline : null, false);
      if (textBox && !validBox(outline)) result.marks.push(textBox);
      else if (validBox(outline) && (textBox || state.style.fillColor !== 'none' || state.style.strokeColor !== 'none')) {
        result.marks.push(outline);
      }
    }
  }
  const firstChildTop = new Map();
  for (const {parent, box, outline} of [...result.containers, ...result.nodes]) {
    if (openHeaders.has(parent)) {
      firstChildTop.set(parent, Math.min(firstChildTop.get(parent) ?? Infinity, (outline || box)[1]));
    }
  }
  for (const run of result.text) {
    if (firstChildTop.has(run.id)) {
      const [left, top, right, bottom] = run.within;
      run.within = [left, top, right, Math.max(top, Math.min(bottom, firstChildTop.get(run.id)))];
    }
  }
  return result;
}

async function main() {
  const {values: options, positionals} = parseArgs({
    allowPositionals: true,
    options: {page: {type: 'string'}, browser: {type: 'string'}, help: {type: 'boolean'},
      'drawio-asar': {type: 'string'}, 'drawio-webapp': {type: 'string'}}
  });
  const usage = 'Usage: node capture-drawio-layout.cjs FILE.drawio [--page NAME] [--drawio-asar PATH | --drawio-webapp DIR] [--browser PATH]';
  if (options.help) {
    process.stdout.write(`${usage}\n`);
    return;
  }
  if (positionals.length !== 1 || (options['drawio-asar'] && options['drawio-webapp'])) throw new Error(usage);
  let chromium;
  try {
    ({chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright'));
  } catch {
    throw new Error('Playwright is unavailable. Use a local installation via PLAYWRIGHT_MODULE or NODE_PATH.');
  }
  const file = fs.readFileSync(positionals[0]);
  const sourceSha256 = createHash('sha256').update(file).digest('hex');
  const {script, css, styleXml} = localWebapp(options);
  const browser = await chromium.launch({
    headless: true, chromiumSandbox: true,
    ...(options.browser ? {executablePath: options.browser} : {})
  });
  try {
    const page = await browser.newPage({viewport: {width: 1600, height: 1000}, deviceScaleFactor: 1, colorScheme: 'light'});
    await page.route('**/*', route => route.abort());
    await page.setContent(`<!doctype html>
      <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'; font-src data:; img-src data:">
      <style>html,body{margin:0} #drawio-audit{position:relative}</style><div id="drawio-audit"></div>`);
    await page.addStyleTag({content: css});
    await page.addScriptTag({content: "var urlParams={}, mxLoadResources=false, mxLoadStylesheets=false, mxBasePath='mxgraph';"});
    await page.addScriptTag({content: script});
    const layout = await page.evaluate(measureLayout, {xml: file.toString('utf8'), pageName: options.page, styleXml});
    process.stdout.write(`${JSON.stringify({sourceSha256, ...layout}, null, 2)}\n`);
  } finally {
    await browser.close();
  }
}
main().catch(error => {
  process.stderr.write(`${error.message}\n`);
  process.exitCode = 1;
});

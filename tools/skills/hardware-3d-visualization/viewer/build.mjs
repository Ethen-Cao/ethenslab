import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {local, webModules} from './workspace.mjs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';

const {values: {input, out, fallback}} = parseArgs({options: {
  input: {type: 'string'}, out: {type: 'string'}, fallback: {type: 'boolean'},
}});
if (!input || !out?.endsWith('.html')) {
  throw Error('Usage: node viewer/build.mjs --input DIR --out view.html [--fallback]');
}

const here = dirname(fileURLToPath(import.meta.url));
const esbuild = local('esbuild');
const read = name => readFileSync(join(input, name));
const {version, title, variant, concept, camera, groups, parts, channels = [], studio,
  language, interfaces, detailParts, pickPorts = []} = JSON.parse(read('scene.json'));
const binary = read('product.glb');
if (binary.toString('ascii', 0, 4) !== 'glTF' || binary.readUInt32LE(4) !== 2 ||
    binary.readUInt32LE(8) !== binary.length || binary.toString('ascii', 16, 20) !== 'JSON') {
  throw Error('Invalid GLB 2.0 header');
}
const gltf = JSON.parse(binary.toString('utf8', 20, 20 + binary.readUInt32LE(12)));
if ([...gltf.buffers, ...(gltf.images ?? [])].some(item => item.uri && !item.uri.startsWith('data:'))) {
  throw Error('The GLB must not reference external resources');
}
if (version !== 1 || typeof concept !== 'boolean' || !groups?.length || !parts?.length ||
    ![camera.yaw, camera.pitch, camera.openYaw, camera.openPitch, camera.fov].every(Number.isFinite) ||
    camera.fov <= 0 || camera.fov >= 180) {
  throw Error('Invalid scene.json version, camera or assembly');
}
// Only pass public presentation fields. In particular, omit the requirements and evidence trail.
const nodes = new Map();
for (const [index, node] of gltf.nodes.entries()) {
  const id = node.extras?.instance_id || node.name;
  if (nodes.has(id)) throw Error('Duplicate GLB node: ' + id);
  nodes.set(id, index);
}
const groupIds = new Set();
const vector = v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
const layers = groups.map(({id, label, offset, bounds, interval}) => {
  if (!nodes.has(id) || groupIds.has(id) || !vector(offset) || bounds?.length !== 2 ||
      !bounds.every(vector) || bounds[0].some((v, i) => v > bounds[1][i]) ||
      interval?.length !== 2 || !(0 <= interval[0] && interval[0] < interval[1] && interval[1] <= 1)) {
    throw Error('Invalid group or GLB mismatch: ' + id);
  }
  groupIds.add(id);
  return {id, label, offset, bounds, interval, node: nodes.get(id)};
});
const seen = new Set();
const instances = parts.map(({id, group, label, face, housing, bounds}) => {
  const node = nodes.get(id);
  if (node == null || seen.has(id) || !groupIds.has(group) || !gltf.nodes[nodes.get(group)].children?.includes(node)) {
    throw Error('Invalid part or GLB parent mismatch: ' + id);
  }
  if (face !== undefined && !['front', 'rear'].includes(face)) throw Error('Invalid contact face: ' + id);
  // The offline shot planner frames boards and ports using the original mm bounds.
  if (!Array.isArray(bounds) || bounds.length !== 2 || !bounds.every(vector) ||
      bounds[0].some((v, i) => v > bounds[1][i])) throw Error('Invalid part bounds: ' + id);
  if (housing !== undefined && (!face || !parts.some(p => p.id === housing && p.id !== id &&
      !p.housing && p.group === group && p.face === face))) throw Error('Invalid contact housing: ' + id);
  seen.add(id);
  return {id, group, label, node, face, housing, bounds};
});
if (nodes.size !== groupIds.size + seen.size) throw Error('Unexpected nodes in product.glb');
// Logical apertures on a shared STEP housing have no corresponding GLB nodes.
const physical = new Map(parts.map(p => [p.id, p]));
const ports = pickPorts.map(({id, label, housing, group, face, bounds}) => {
  const parent = physical.get(housing);
  if (!parent?.mountedStep || parent.housing || !face || face !== parent.face || group !== parent.group ||
      typeof id !== 'string' || !id || seen.has(id) || nodes.has(id) || typeof label !== 'string' ||
      !Array.isArray(bounds) || bounds.length !== 2 || !bounds.every(vector) ||
      bounds[0].some((v, i) => v >= bounds[1][i] || v < parent.bounds[0][i] - 1e-4 ||
        bounds[1][i] > parent.bounds[1][i] + 1e-4)) {
    throw Error('Invalid STEP aperture: ' + id);
  }
  seen.add(id);
  return {id, group, face, housing, label, bounds};
});
const contacts = channels.map(({part, channel, connector, contact}) => {
  if (!seen.has(part)) throw Error('Missing channel contact: ' + part);
  return {part, channel, connector, contact};
});
const {yaw, pitch, openYaw, openPitch, fov} = camera;
const data = {title, variant, concept, camera: {yaw, pitch, openYaw, openPitch, fov},
  groups: layers, parts: instances, pickPorts: ports, contacts, glb: binary.toString('base64')};
const byPart = new Map([...physical, ...ports.map(p => [p.id, p])]);
if (language !== undefined) {
  if (!['zh-CN', 'en'].includes(language)) throw Error('Invalid viewer language');
  data.language = language;
}
if (interfaces !== undefined) {
  if (!Array.isArray(interfaces)) throw Error('Invalid interface list');
  const assigned = new Set();
  const label = s => typeof s === 'string' && s.trim().length > 0;
  // Do not embed internal source records, reviewer notes or unrecognised properties.
  data.interfaces = interfaces.map(({part, ref, form, role, protocol, peer, status, face, mark, path}, i) => {
    if (assigned.has(part) || ![part, ref, form, role].every(label) ||
        !['front', 'rear'].includes(face) || face !== byPart.get(part)?.face ||
        !['proposal', 'requirement', 'confirmed'].includes(status) ||
        [protocol, peer, mark].some(s => s !== undefined && !label(s)) ||
        (path !== undefined && (!Array.isArray(path) || !path.length || !path.every(label)))) {
      throw Error('Invalid interface or mounting face at index ' + i);
    }
    assigned.add(part);
    return {part, ref, form, role, protocol, peer, status, face, mark, path};
  });
}
if (detailParts !== undefined) {
  const face = byPart.get(studio?.macro)?.face;
  if (!Array.isArray(detailParts) || detailParts.length < 2 || !face ||
      detailParts[0] !== studio.macro || new Set(detailParts).size !== detailParts.length ||
      detailParts.some(id => physical.get(id)?.face !== face)) {
    throw Error('Detail parts must start with the macro target and share its mounting face');
  }
  data.detailParts = detailParts;
}
// Match the still renderer on older assemblies with no studio block.
{
  const {closed, open, macro, photography = 'product', finishes = {}, guides = []} = studio ?? {};
  for (const preset of [closed, open]) {
    if (preset !== undefined && !['studio', 'engineering', 'exploded'].includes(preset)) {
      throw Error('Unknown studio lighting preset: ' + preset);
    }
  }
  if (macro != null && !physical.has(macro)) throw Error('Unknown macro target: ' + macro);
  if (!['product', 'macro', 'engineering', 'precision'].includes(photography)) {
    throw Error('Invalid photography preset');
  }
  const table = photography !== 'engineering'
    ? JSON.parse(readFileSync(join(here, '../assets/photography.json'), 'utf8')) : {};
  if (photography === 'precision') {
    const extra = JSON.parse(readFileSync(join(here, '../assets/finishes-gateway.json'), 'utf8'));
    for (const [name, overrides] of Object.entries(extra)) table[name] = {...table[name], ...overrides};
  }
  if (photography !== 'engineering') {
    const vehicle = JSON.parse(readFileSync(join(here, '../assets/finishes-vehicle.json'), 'utf8'));
    for (const [name, overrides] of Object.entries(vehicle)) {
      if (Object.hasOwn(finishes, name)) table[name] = {...table[name], ...overrides};
    }
  }
  const surfaces = (gltf.materials ?? []).flatMap(({name}) => {
    const base = Object.hasOwn(finishes, name) ? finishes[name] : null;
    const profile = Object.hasOwn(table, name) ? table[name] : null;
    if (!base && !profile) return [];
    const {grain = 1, spread = 0, depth = 0, stretch = [1, 1, 1]} = {...base, ...profile};
    if (![grain, spread, depth].every(Number.isFinite) || grain <= 0 || spread < 0 || depth < 0 ||
        !vector(stretch) || stretch.some(v => v <= 0)) throw Error('Invalid finish: ' + name);
    const surface = {grain, spread, depth, stretch};
    for (const key of ['mottle', 'coat', 'coatRoughness', 'roughness', 'pitch', 'anisotropy']) {
      if (Number.isFinite(profile?.[key])) surface[key] = profile[key];
    }
    if (profile?.brushAxis) {
      if (!vector(profile.brushAxis) || Math.hypot(...profile.brushAxis) < 1e-6) throw Error('Invalid brush direction: ' + name);
      const [x, y, z] = profile.brushAxis;
      surface.brushAxis = [x, z, -y]; // part millimetres to GLB axes
    }
    return [[name, surface]];
  });
  data.studio = {closed, open, macro, photography, finishes:Object.fromEntries(surfaces)};
  // Only checked support-to-hole contacts supplied by the assembly validator.
  // No inference from the centres of overlapping boxes or component names.
  const byGroup = new Map(layers.map((g, i) => [g.id, i]));
  if (!Array.isArray(guides)) throw Error('Invalid guide list');
  data.studio.guides = guides.map(({xy, lower, upper}) => {
    const a = byPart.get(lower), b = byPart.get(upper);
    const owners = [a, b].map(p => byGroup.get(p?.group));
    const fits = p => p?.bounds?.length === 2 && p.bounds.every(vector) &&
      xy.every((v, i) => p.bounds[0][i] <= v && v <= p.bounds[1][i]);
    if (!Array.isArray(xy) || xy.length !== 2 || !xy.every(Number.isFinite) ||
        !fits(a) || !fits(b) || owners[0] === owners[1] ||
        owners.some(i => layers[i].offset[0] || layers[i].offset[1]) ||
        Math.abs(a.bounds[1][2] - b.bounds[0][2]) > .01) {
      throw Error('Guide requires matching vertical support and board contacts');
    }
    return {owners, lower:[...xy, a.bounds[1][2]], upper:[...xy, b.bounds[0][2]]};
  });
}
if (fallback) data.posters = ['hero.png', 'exploded.png'].map(name => read(name).toString('base64'));

const result = await esbuild.build({
  entryPoints: [join(here, 'viewer.js')], platform: 'browser', bundle: true, format: 'iife',
  target: 'es2020', write: false, minify: true, charset: 'utf8', legalComments: 'inline',
  nodePaths: [webModules],
});
const license = readFileSync(join(dirname(local.resolve('three')), '../LICENSE'), 'utf8');
const html = readFileSync(join(here, 'index.html'), 'utf8') +
  '\n<!-- Three.js\n' + license + '-->\n<script type="application/json" id="model">' +
  JSON.stringify(data).replaceAll('<', '\\u003c') + '</script>\n<script>' +
  result.outputFiles[0].text + '</script>\n</body></html>\n';
mkdirSync(dirname(out), {recursive: true});
writeFileSync(out, html);
console.log(out);

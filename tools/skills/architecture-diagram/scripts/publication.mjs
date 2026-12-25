/* Public projection of a validated v2 model. Never serialize the source model directly. */
import {readFile} from 'node:fs/promises';
import {basename} from 'node:path';
import {isDeepStrictEqual} from 'node:util';

export function modelFromHTML(html) {
  const source = html.match(/<script\b[^>]*\bid="diagram-model"[^>]*>([\s\S]*?)<\/script>/i)?.[1];
  if (!source) throw new Error('Input must be a generated architecture diagram with a diagram-model script.');
  return JSON.parse(source);
}

export function publicModel(source) {
  const model = structuredClone(source);
  const ids = new Map();
  model.sources = model.sources.map(({id, kind}, index) => {
    const ref = 'ref-' + (index + 1);
    ids.set(id, ref);
    return {id: ref, title: 'Reference ' + (index + 1), locator: ref, ...(kind ? {kind} : {})};
  });
  for (const item of [model.deployment, ...model.containers, ...model.nodes, ...model.edges]) {
    if (item?.evidence) item.evidence = item.evidence.map(id => ids.get(id));
  }
  for (const edge of model.edges) {
    if (edge.keepAnchor) edge.anchorReason = 'Port placement documented in the source model';
    else delete edge.anchorReason;
  }
  return model;
}

// Match workstation paths and repository locations without rejecting /dev, /sys or /proc.
const risks = [
  ['local path', /(?:^|[\s("'=,:\[])(?:~?\/(?:home|Users|root|tmp|private|mnt|media|workspace|Volumes|opt|srv|var\/tmp)\/|~\/|[a-z]:[\\\/]|\\\\[^\\]+\\|file:\/)/i],
  ['repository or network URL', /(?:\b(?:https?|ssh|git|smb):\/\/|git@[\w.-]+:)/i]
];

export async function readDeniedTerms(path) {
  if (!path) return [];
  return (await readFile(path, 'utf8')).split(/\r?\n/).map(line => line.trim())
    .filter(line => line && !line.startsWith('#'));
}

export function checkPublication(model, output, deniedTerms = []) {
  if (!isDeepStrictEqual(model, publicModel(model))) {
    throw new Error('Unredacted evidence or port notes in HTML. Rebuild from the local source model.');
  }
  const terms = deniedTerms.map(term => term.toLowerCase());
  function inspect(value, field) {
    if (typeof value === 'string') {
      const risk = risks.find(([, pattern]) => pattern.test(value));
      if (risk || terms.some(term => value.toLowerCase().includes(term))) {
        throw new Error('Publication blocked at ' + field + ' (' + (risk?.[0] || 'restricted term') + ').');
      }
    } else if (value && typeof value === 'object') {
      for (const [key, child] of Object.entries(value)) inspect(child, field + '.' + key);
    }
  }
  inspect(model, 'model');
  inspect(basename(output), 'output filename');
}

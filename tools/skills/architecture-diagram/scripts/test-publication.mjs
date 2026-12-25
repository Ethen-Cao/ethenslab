#!/usr/bin/env node
import assert from 'node:assert/strict';
import {mkdtemp, readFile, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {buildDiagram} from './build-diagram.mjs';
import {modelFromHTML, checkPublication, readDeniedTerms} from './publication.mjs';

const out = await mkdtemp(join(tmpdir(), 'architecture-publication-'));
const model = JSON.parse(await readFile(new URL('../assets/base-model.json', import.meta.url)));
const id = 'unpublished-project';
model.sources[0] = {...model.sources[0], id, title: 'Confidential work', locator: '/home/example/dev/file.cpp'};
model.sources.push({id: 'private-remote', title: 'Remote', locator: 'ssh://git@private.invalid/secret'});
model.deployment.evidence = [id];
model.containers[0].evidence = ['private-remote'];
model.nodes.forEach(n => { n.evidence = [id]; });
Object.assign(model.edges[0], {evidence: [id, 'private-remote'], keepAnchor: true, anchorReason: 'Private port note'});
const original = structuredClone(model);
for (const presentation of ['original', 'article']) {
  const path = join(out, presentation + '.html');
  await buildDiagram(model, path, {presentation, deniedTerms: [id]});
  const html = await readFile(path, 'utf8');
  for (const secret of [id, 'private-remote', 'Confidential work', 'Private port note', '/home/example', 'private.invalid']) {
    assert(!html.includes(secret));
  }
  const clean = modelFromHTML(html);
  checkPublication(clean, path);
  assert.deepEqual(model, original);
  assert.deepEqual(clean.deployment.evidence, [clean.sources[0].id]);
  assert.deepEqual(clean.containers[0].evidence, [clean.sources[1].id]);
  assert.deepEqual(clean.nodes[0].evidence, [clean.sources[0].id]);
  assert.deepEqual(clean.edges[0].evidence, clean.sources.map(s => s.id));
  assert.equal(clean.edges[0].label, '/dev/kmsg');
  assert.throws(() => checkPublication(model, path), /Unredacted/);
}
const target = join(out, 'protected.html');
await writeFile(target, 'original file');
for (const description of ['/home/user/dir', 'file:///mnt/code', 'C:\\Users\\dev', 'git@internal.test:repo', 'https://internal.test/main', 'Project-Z']) {
  const input = structuredClone(model);
  input.nodes[0].description = description;
  await assert.rejects(buildDiagram(input, target, {deniedTerms: ['project-z']}), /Publication blocked/);
  assert.equal(await readFile(target, 'utf8'), 'original file');
}
const denyFile = join(out, 'terms.txt'), input = join(out, 'input.json');
await writeFile(denyFile, '# private markers\n  jOuRnAlD \n');
await writeFile(input, JSON.stringify(model));
const deniedTerms = await readDeniedTerms(denyFile);
assert.deepEqual(deniedTerms, ['jOuRnAlD']);
await assert.rejects(buildDiagram(input, target, {presentation: 'article', deniedTerms}), /restricted term/);
const published = modelFromHTML(await readFile(join(out, 'original.html'), 'utf8'));
assert.throws(() => checkPublication(published, 'diagram.html', deniedTerms), /restricted term/);
assert.throws(() => checkPublication(published, 'project-z.html', ['PROJECT-Z']), /restricted term/);
assert.equal(await readFile(target, 'utf8'), 'original file');
await assert.rejects(buildDiagram(input, input), /differ/);
console.log('Publication checks passed for original and article HTML, local evidence, private terms and protected inputs.');

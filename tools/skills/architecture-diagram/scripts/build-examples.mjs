#!/usr/bin/env node
import {readdir, readFile, mkdtemp, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {resolve, dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {buildDiagram} from './build-diagram.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../assets');
const args = process.argv.slice(2);
if (args.length && (args.length !== 1 || args[0] !== '--check')) throw new Error('Usage: node scripts/build-examples.mjs [--check]');
const check = args.includes('--check');
const files = (await readdir(join(root, 'models'))).filter(f => f.endsWith('.json')).sort();
const pairs = files.map(file => ['models/' + file, 'architecture_diagrams/' + file.replace(/\.json$/, '.html')]);
pairs.push(['base-model.json', 'base-template.html']);
const scratch = check ? await mkdtemp(join(tmpdir(), 'architecture-template-check-')) : null;
try {
  const stale = [];
  for (const [source, output] of pairs) {
    const target = join(root, output), trial = join(scratch || root, output);
    const {model, report} = await buildDiagram(join(root, source), trial);
    if (!model.meta.exampleKind || report.warnings.length) {
      throw new Error(source + ' needs an explicit exampleKind and zero warnings. ' + JSON.stringify(report.warnings));
    }
    if (check) {
      const actual = await readFile(target, 'utf8').catch(err => { if (err.code !== 'ENOENT') throw err; });
      if (actual !== await readFile(trial, 'utf8')) stale.push(output);
    }
  }
  if (check) {
    const expected = new Set(pairs.map(([, path]) => path));
    for (const file of await readdir(join(root, 'architecture_diagrams'))) {
      if (file.endsWith('.html') && !expected.has('architecture_diagrams/' + file)) stale.push(file + ' (missing model)');
    }
    if (stale.length) throw new Error('Template drift. Rebuild or review: ' + stale.join(', '));
  }
  console.log((check ? 'Verified' : 'Built') + ' base-template and ' + files.length + ' reference examples.');
} finally {
  if (scratch) await rm(scratch, {recursive: true, force: true});
}

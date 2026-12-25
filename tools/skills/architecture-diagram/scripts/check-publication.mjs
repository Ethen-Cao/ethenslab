#!/usr/bin/env node
/* Read-only check of generated standalone architecture artifacts, including older v2 output. */
import {readFile} from 'node:fs/promises';
import {checkPublication, readDeniedTerms, modelFromHTML} from './publication.mjs';
import contract from '../assets/model.js';

const args = process.argv.slice(2);
const index = args.indexOf('--deny-file');
const file = index < 0 ? undefined : args.splice(index, 2)[1];
if (!args.length || (index >= 0 && !file) || args.some(path => path.startsWith('--'))) {
  console.error('Usage: node scripts/check-publication.mjs [--deny-file file] diagram.html [...]');
  process.exitCode = 2;
} else {
  const terms = await readDeniedTerms(file);
  for (const [i, path] of args.entries()) {
    try {
      const html = await readFile(path, 'utf8');
      const model = modelFromHTML(html);
      const result = contract.validate(model);
      if (!result.ok) throw new Error('Invalid v2 model (' + result.errors.map(error => error.code).join(', ') + ').');
      checkPublication(model, path, terms);
      console.log('Artifact ' + (i + 1) + ' passed.');
    } catch (error) {
      console.error('Artifact ' + (i + 1) + ' failed. ' + error.message);
      process.exitCode = 1;
    }
  }
}

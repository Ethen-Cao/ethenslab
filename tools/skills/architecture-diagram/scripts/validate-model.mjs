#!/usr/bin/env node
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
const {validate} = createRequire(import.meta.url)('../assets/model.js');

const args = process.argv.slice(2);
const files = args.filter(value => !value.startsWith('--'));
const phase = args.includes('--semantic') ? 'semantic' : 'full';
if (files.length !== 1 || args.length !== (phase === 'semantic' ? 2 : 1)) {
  console.error('Usage: node scripts/validate-model.mjs <model.json> [--semantic]');
  process.exitCode = 2;
} else {
  try {
    const model = JSON.parse(await readFile(files[0], 'utf8'));
    const report = validate(model, {phase});
    console.log(JSON.stringify({phase, ...report}, null, 2));
    if (!report.ok) process.exitCode = 1;
  } catch (error) {
    console.error(`Cannot read model JSON: ${error.message}`);
    process.exitCode = 2;
  }
}

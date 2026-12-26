// Produce one portable HTML page, including the very same scorer used by the CLI.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
const load = (name) => readFileSync(new URL(name, import.meta.url), 'utf8');
const { pin, synthetic } = JSON.parse(load('evidence/report.json'));
const core = load('src/goodput.mjs').replace(/^export /gm, '');
const html = load('src/explorer.html')
  .replace('/*__CORE__*/', () => core)
  .replace("'__GOODPUT_EVIDENCE__'", () => JSON.stringify({ pin, contract: synthetic.A.contract }));
if (process.argv.includes('--check')) assert.equal(load('index.html'), html);
else writeFileSync(new URL('index.html', import.meta.url), html);

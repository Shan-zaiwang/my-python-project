// Print input tallies for diagnose-series. No external inputs or dependencies.
// Each number here is an integer. Times in the constructors are milliseconds.
import { readFileSync } from 'node:fs';
import { readContract } from '../src/goodput.mjs';
import { makeTally } from '../src/tally.mjs';

const file = (path) => readFileSync(new URL('../' + path, import.meta.url), 'utf8');
const contract = readContract(file('cards/joint.md'));
const joint = JSON.parse(file('evidence/report.json')).report.joint;

const finish = (first, gap, tokens) => ({
  status: 'ok',
  output_tokens: tokens,
  ttft_us: first * 1000,
  latency_us: (first + (tokens - 1) * gap) * 1000,
});

function emit(six) {
  const requests = [...Array(94).fill(finish(80, 20, 6)), ...six].map((row, i) => ({
    id: 'request-' + (i + 1),
    ...row,
  }));
  const run = { offered: 100, duration_us: 1_000_000, requests };
  console.log(JSON.stringify(makeTally(run, contract, joint)));
}

// Both runs have six late completions with identical output lengths, two late
// starts, three late decodes and three late ends. In run 2 each late start
// also misses the decode limit.
for (const separate of [true, false]) {
  const short = finish(280, separate ? 20 : 40, 6);
  const long = finish(150, separate ? 40 : 20, 21);
  emit([short, short, finish(80, 60, 6), finish(150, 20, 21), long, long]);
}
// No change to completion latency flags can restore any of these six rows.
emit(Array(6).fill({ status: 'timeout' }));

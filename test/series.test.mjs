import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fromVllm, readContract } from '../src/goodput.mjs';
import { read, root } from '../src/pack.mjs';
import { makeTally, reviewSeries } from '../src/tally.mjs';

const file = (name) => join(root, 'examples', name);
const limits = readContract(readFileSync(join(root, 'cards/joint.md'), 'utf8'));
const { joint } = read(join(root, 'evidence/report.json')).report;
const example = readFileSync(file('two-runs.jsonl'), 'utf8');
const [a, b] = ['a', 'b'].map((id) => read(file(id + '.tally.json')));
const lines = (...values) => values.map((v) => JSON.stringify(v)).join('\n');
const review = (text) => reviewSeries(text, limits, joint);
const fromRowArrays = (record) => makeTally(fromVllm(record), limits, joint);

test('pooling the example hides a miss even under an identical contract', () => {
  assert.deepEqual(
    example
      .trimEnd()
      .split('\n')
      .map((s) => fromRowArrays(JSON.parse(s))),
    [a, b],
  );
  assert.equal(a.decision.good + b.decision.good, 190);
  const result = review(lines(a, b).replace('\n', '\r\n') + '\r\n');
  assert.deepEqual(result.decision, {
    rule: 'every submitted run',
    met: 1,
    total: 2,
    verdict: 'misses',
  });
  assert.deepEqual(
    result.runs.map((r) => [r.run, r.decision.good]),
    [
      [1, 96],
      [2, 94],
    ],
  );
  assert.equal(review(lines(a, a)).decision.verdict, 'meets');
  assert.deepEqual(review(lines(b)).basis, b.basis);
});

test('every line must reconcile with the same verified card', () => {
  for (const bad of [
    '',
    '\n',
    lines(a) + '\n\n',
    lines(a) + '\n{private',
    lines(a, b, null),
    lines(a, { ...b, contract: { ...limits, target_bp: 1 } }),
    lines(a, { ...b, basis: { ...b.basis, query: 'private' } }),
    lines(a, { ...b, decision: a.decision }),
    lines(a, { ...b, offered: 200 }),
  ]) {
    assert.throws(() => review(bad), /^(Error: )?(Empty tally series|Invalid tally at line \d+)$/);
  }
});

const python = [process.env.PYTHON, 'python3', 'python']
  .filter(Boolean)
  .find(
    (cmd) =>
      spawnSync(cmd, ['-I', '-c', 'import sys; sys.exit(sys.version_info < (3,10))']).status === 0,
  );
const optional = { skip: python ? false : 'Python 3.10+ unavailable' };
function produce(input) {
  return spawnSync(python, ['-I', join(root, 'vllm_tally.py')], { encoding: 'utf8', input });
}

test('standalone Python and Node agree on the shipped pair and boundary cases', optional, () => {
  const one = {
    num_prompts: 1,
    completed: 1,
    failed: 0,
    duration: 1,
    ttfts: [0.2],
    latencies: [0.35],
    output_lens: [6],
    errors: [''],
  };
  const records = [
    ...example
      .trimEnd()
      .split('\n')
      .map((s) => JSON.parse(s)),
    one,
    { ...one, latencies: [0.350001] },
    { ...one, ttfts: [0.2000005], latencies: [0.3500005] },
    { ...one, output_lens: [1], generated_texts: ['private response'] },
    {
      ...one,
      completed: 0,
      failed: 1,
      errors: ['private error'],
      ttfts: [null],
      latencies: [null],
      output_lens: [0],
    },
  ];
  const cp = produce(lines(...records));
  assert.equal(cp.status, 0, cp.stderr);
  assert.equal(cp.stderr, '');
  assert.doesNotMatch(cp.stdout, /private/);
  const out = cp.stdout
    .trimEnd()
    .split('\n')
    .map((s) => JSON.parse(s));
  assert.deepEqual(out, records.map(fromRowArrays));
  assert.equal(review(cp.stdout).runs.length, records.length);
});

test('a bad final run cannot leak the log or leave earlier results on stdout', optional, () => {
  const ok = example.split('\n')[0];
  const x = JSON.parse(ok);
  for (const bad of [
    '',
    ok + '\n\n',
    ok + '\n{private',
    lines(x, { ...x, errors: ['private'] }),
    lines(x, { ...x, duration: true }),
    lines(x, { ...x, failed: 1 }),
    lines(x, { ...x, output_lens: x.output_lens.map(() => 0) }),
    lines(x, { ...x, latencies: x.latencies.map(() => 1e25) }),
    ok + '\n' + ok.replace('{', '{"completed":100,'),
    ok + '\n' + ok.replace('{', '{"private":NaN,'),
  ]) {
    const p = produce(bad);
    assert.equal(p.status, 1);
    assert.equal(p.stdout, '');
    assert.match(p.stderr, /^Invalid detailed input at line [12]\. No tallies exported\.\s*$/);
  }
});

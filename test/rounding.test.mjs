import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fromVllm, readContract } from '../src/goodput.mjs';
import { read, root } from '../src/pack.mjs';
import { makeTally } from '../src/tally.mjs';

const fixture = read(join(root, 'examples/rounding.json'));
const stable = readFileSync(join(root, 'examples/two-runs.jsonl'), 'utf8').trimEnd();
const limits = readContract(readFileSync(join(root, 'cards/joint.md'), 'utf8'));
const { joint } = read(join(root, 'evidence/report.json')).report;
const python = ['python3', 'python'].find(
  (name) =>
    spawnSync(name, ['-I', '-c', 'import sys; sys.exit(sys.version_info < (3,10))']).status === 0,
);
const optional = { skip: python ? false : 'Python 3.10+ unavailable' };
const exportRows = (input, args = ['--check-rounding']) =>
  spawnSync(python, ['-I', join(root, 'vllm_tally.py'), ...args], { encoding: 'utf8', input });

function row(first, finish, n = 2, err = '') {
  return {
    num_prompts: 1,
    completed: err ? 0 : 1,
    failed: err ? 1 : 0,
    duration: 1,
    ttfts: [first],
    latencies: [finish],
    output_lens: [n],
    errors: [err],
    generated_texts: ['PRIVATE'],
  };
}

function rejected(input, pattern, status = 2) {
  const p = exportRows(input);
  assert.equal(p.status, status, p.stderr);
  assert.equal(p.stdout, '');
  assert.match(p.stderr, pattern);
  assert.doesNotMatch(p.stderr, /PRIVATE/);
}

test('the same 19/20 can describe different requests at a rounding boundary', () => {
  // Compare binary64 seconds in the order used by vLLM, at this pack's limits.
  const raw = fixture.ttfts.map(
    (f, i) =>
      f <= 0.2 &&
      (fixture.latencies[i] - f) / (fixture.output_lens[i] - 1) <= 0.03 &&
      fixture.latencies[i] <= 0.5,
  );
  const run = fromVllm(fixture);
  const normalized = run.requests.map(
    (r) =>
      r.ttft_us <= 200000 &&
      r.latency_us - r.ttft_us <= (r.output_tokens - 1) * 30000 &&
      r.latency_us <= 500000,
  );
  assert.deepEqual(raw, [false, true, ...Array(18).fill(true)]);
  assert.deepEqual(normalized, [true, false, ...Array(18).fill(true)]);
  assert.deepEqual(makeTally(run, limits, joint).decision, {
    good: 19,
    required: 19,
    verdict: 'meets',
  });
});

test('a cancelling pair stops the whole export even after two good inputs', optional, () => {
  const input = [
    stable,
    JSON.stringify({ ...fixture, generated_texts: Array(20).fill('PRIVATE') }),
  ].join('\n');
  const p = exportRows(input, []);
  assert.equal(p.status, 0);
  assert.equal(JSON.parse(p.stdout.trimEnd().split('\n').at(-1)).decision.good, 19);
  assert.doesNotMatch(p.stdout, /PRIVATE/);
  rejected(
    input,
    /^Rounding conflict at line 3: changed rows=2, ttft=1, tpot=1, e2e=0, timely only in seconds=1, timely only in microseconds=1\. No tallies exported\.\s*$/,
  );
});

test('detect a changed limit even when another miss already excludes the row', optional, () => {
  rejected(
    JSON.stringify(row(0.2000004, 0.6, 21)),
    /changed rows=1, ttft=1, tpot=0, e2e=0, timely only in seconds=0, timely only in microseconds=0/,
  );
  rejected(JSON.stringify(row(0.2000004, 0.5000004, 20)), /changed rows=1, ttft=1, tpot=0, e2e=1/);
  rejected(
    JSON.stringify(row(0.1, 0.5000004, 21)),
    /e2e=1, timely only in seconds=0, timely only in microseconds=1/,
  );
  rejected(
    JSON.stringify(row(0.0156305, 0.0456305)),
    /tpot=1, e2e=0, timely only in seconds=1, timely only in microseconds=0/,
  );
});

test(
  'stable seconds preserve every byte of normal output, including one token and failure',
  optional,
  () => {
    const input = [
      stable,
      ...[
        row(0.125, 0.125, 1),
        row(0.2, 0.35, 6),
        row(0.13, 0.5, 20),
        row(0.2, 0.7, 3),
        row(null, null, 0, 'PRIVATE'),
      ].map((r) => JSON.stringify(r)),
    ].join('\n');
    const p = exportRows(input),
      normal = exportRows(input, []);
    assert.equal(p.status, 0, p.stderr);
    assert.equal(normal.status, 0);
    assert.equal(p.stderr, '');
    assert.equal(p.stdout, normal.stdout);
    assert.doesNotMatch(p.stdout, /PRIVATE/);
    assert.equal(p.stdout.trimEnd().split('\n').length, 7);
  },
);

test(
  'strict export rejects invalid original clocks and malformed data before reporting counts',
  optional,
  () => {
    for (const data of [
      row(0.1250003, 0.125, 1),
      row(0.1, 1.0000003, 3),
      { ...fixture, completed: 18 },
      { ...fixture, ttfts: [] },
    ]) {
      rejected(
        stable + '\n' + JSON.stringify(data),
        /^Invalid detailed input at line 3\. No tallies exported\.\s*$/,
        1,
      );
    }
    const p = exportRows(stable, ['--check-rounding', 'PRIVATE']);
    assert.equal(p.status, 1);
    assert.equal(p.stdout, '');
    assert.doesNotMatch(p.stderr, /PRIVATE/);
  },
);

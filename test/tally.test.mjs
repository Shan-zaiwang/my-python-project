import assert from 'node:assert/strict';
import { test } from 'node:test';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { audit, example, fromVllm, readContract } from '../src/goodput.mjs';
import { read, root } from '../src/pack.mjs';
import { makeTally, reviewTally } from '../src/tally.mjs';

const contract = readContract(readFileSync(join(root, 'cards/joint.md'), 'utf8'));
const { joint, bounds } = read(join(root, 'evidence/report.json')).report;
const make = (run) => makeTally(run, contract, joint);
const review = (tally) => reviewTally(tally, contract, joint);

test('the two tallies preserve exactly the pairing information needed for the decision', () => {
  const a = make(example('A'));
  const b = make(example('B'));
  assert.deepEqual(a, read(join(root, 'examples/a.tally.json')));
  assert.deepEqual(b, read(join(root, 'examples/b.tally.json')));
  const left = review(a),
    right = review(b);
  assert.deepEqual(left.counts, right.counts);
  assert.deepEqual(left.interval, right.interval);
  assert.deepEqual(left.interval, { lower: 94, upper: 96, required: 95, verdict: 'undetermined' });
  assert.deepEqual([a.completedByMiss['ttft+tpot'], b.completedByMiss['ttft+tpot']], [2, 0]);
  assert.deepEqual([left.goodput_rps, right.goodput_rps], [19.2, 18.8]);
  assert.equal(left.decision.verdict, 'meets');
  assert.equal(right.decision.verdict, 'misses');
  assert.throws(() => review({ ...a, completedByMiss: b.completedByMiss }), /Decision/);
  // Both internally consistent tallies have the same public citation. Neither
  // the receipt nor the tally alone establishes which run actually happened.
  assert.deepEqual(left.basis, right.basis);
});

test('each of the eight completed masks and three unsuccessful outcomes contributes once', () => {
  const run = { duration_us: 1_000_000, offered: 11, requests: [] };
  for (const firstLate of [true, false]) {
    for (const decodeLate of [true, false]) {
      for (const totalLate of [true, false]) {
        const ttft_us = firstLate ? 205_000 : 50_000;
        const span = totalLate ? 580_000 : 80_000;
        run.requests.push({
          id: 'private-' + run.requests.length,
          status: 'ok',
          ttft_us,
          latency_us: ttft_us + span,
          output_tokens: decodeLate ? 2 : 21,
        });
      }
    }
  }
  for (const status of ['error', 'timeout', 'dropped'])
    run.requests.push({ id: 'private-' + status, status });
  const tally = make(run);
  assert.deepEqual(Object.values(tally.completedByMiss), Array(8).fill(1));
  assert.deepEqual(Object.values(tally.failures), [1, 1, 1]);
  const got = review(tally);
  assert.deepEqual(got.counts, { offered: 11, successful: 8, ttftMet: 4, tpotMet: 4, e2eMet: 4 });
  assert.equal(got.decision.required, 11);
  assert.equal(got.decision.good, 1);
  assert(!JSON.stringify(tally).includes('private-'));
  run.requests.reverse();
  assert.deepEqual(make(run), tally);
});

test('the reader rejects changed citations, limits, missing or extra fields and invalid counts', () => {
  const a = make(example('A'));
  const bad = [
    null,
    [],
    { ...a, version: 'unknown' },
    { ...a, id: 'do-not-log' },
    { ...a, duration_us: Infinity },
    { ...a, offered: 99 },
    { ...a, offered: 0 },
    { ...a, basis: { ...a.basis, cite: bounds.cite } },
    { ...a, basis: { ...a.basis, objectId: bounds.objectId } },
    { ...a, contract: { ...a.contract, target_bp: 0 } },
    { ...a, failures: { error: 0, dropped: 0 } },
    { ...a, failures: { ...a.failures, timeout: -1 } },
    { ...a, completedByMiss: { ...a.completedByMiss, ttft: 0.5 } },
    { ...a, completedByMiss: { ...a.completedByMiss, none: '96' } },
    { ...a, completedByMiss: { ...a.completedByMiss, extra: 0 } },
    { ...a, decision: { ...a.decision, note: 'do-not-log' } },
    { ...a, decision: { ...a.decision, required: 1 } },
    { ...a, decision: { ...a.decision, verdict: 'misses' } },
  ];
  for (const input of bad)
    assert.throws(
      () => review(input),
      (err) => !err.message.includes('do-not-log'),
    );
  assert.throws(() => reviewTally(a, contract, bounds), /citation/);
});

test('a one-token success, an all-error run and a dropped cohort agree with the full audit', () => {
  const data = {
    num_prompts: 2,
    completed: 1,
    failed: 1,
    duration: 2.5,
    output_lens: [1, 0],
    ttfts: [0.05, 0],
    latencies: [0.06, 0],
    errors: ['', 'private failure'],
    generated_texts: ['private output', ''],
  };
  for (const run of [
    fromVllm(data),
    fromVllm({ ...data, completed: 0, failed: 2, errors: ['private error', 'private error'] }),
    example('B', 'drop'),
  ]) {
    const full = audit(run, contract);
    const tally = make(run);
    const got = review(tally);
    assert.deepEqual(got.counts, full.counts);
    assert.deepEqual(got.interval, full.interval);
    assert.deepEqual(got.decision, {
      good: full.good,
      required: full.interval.required,
      verdict: full.verdict,
    });
    assert.equal(got.goodput_rps, full.goodput_rps);
    assert(!JSON.stringify(tally).includes('private'));
  }
});

test('the CLI emits only the tally and refuses row output, custom policies and unsafe diagnostics', () => {
  const home = mkdtempSync(join(tmpdir(), 'tally-test-'));
  try {
    const file = join(home, 'private-path.json');
    const run = example('A');
    run.requests[0].id = 'private-identifier';
    run.requests[1].prompt = 'private text';
    writeFileSync(file, JSON.stringify(run));
    const invoke = (...args) =>
      spawnSync(process.execPath, [join(root, 'audit.mjs'), 'trace', file, '--tally', ...args], {
        encoding: 'utf8',
      });
    const ok = invoke();
    assert.equal(ok.status, 0);
    assert.deepEqual(JSON.parse(ok.stdout), make(run));
    assert(!/private/.test(ok.stdout + ok.stderr));
    const invalid = [invoke('--rows'), invoke('--contract', file)];
    writeFileSync(file, '{"private payload":bad}');
    invalid.push(invoke());
    rmSync(file);
    invalid.push(invoke());
    for (const cp of invalid) {
      assert.equal(cp.status, 1);
      assert.equal(cp.stdout, '');
      assert(!cp.stderr.includes('private'));
    }
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

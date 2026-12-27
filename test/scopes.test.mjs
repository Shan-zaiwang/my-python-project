import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { readContract } from '../src/goodput.mjs';
import { read, root } from '../src/pack.mjs';
import { reviewSeries } from '../src/tally.mjs';

const joint = read(join(root, 'evidence/report.json')).report.joint;
const limits = readContract(readFileSync(join(root, 'cards/joint.md'), 'utf8'));
const base = read(join(root, 'examples/a.tally.json'));
const asText = (items) => items.map((r) => JSON.stringify(r)).join('\n');
const review = (input, contract = limits) =>
  reviewSeries(input, contract, joint, { diagnose: true });
const fields = ['ttft', 'tpot', 'e2e', 'error', 'timeout', 'dropped'];
const flags = (mask) => fields.filter((_, i) => mask & (1 << i));

test('equal per-limit counts and equal totals, different single-flag ceilings', () => {
  const raw = execFileSync(process.execPath, [join(root, 'examples/scopes.mjs')], {
    encoding: 'utf8',
  });
  const lines = raw.trim().split('\n');
  const { diagnosis, ...normal } = review(raw);
  const { binding, ...saved } = read(join(root, 'examples/scopes.review.json'));
  assert.deepEqual(saved, { ...normal, diagnosis });
  assert(readFileSync(join(root, 'README.md'), 'utf8').includes(binding.compositionRoot));
  assert.deepEqual(normal, reviewSeries(raw, limits, joint));
  assert.deepEqual(normal.runs[0].counts, normal.runs[1].counts);
  assert.deepEqual(
    normal.runs.map((r) => r.decision.good),
    [94, 94, 94],
  );
  assert.equal(normal.decision.verdict, 'misses');
  assert.deepEqual(
    diagnosis.ceilings.map((x) => x.oneFlag.ttft),
    [96, 94, 94],
  );
  assert.deepEqual(
    diagnosis.ceilings.map((x) => x.latencyOnly),
    [100, 100, 94],
  );
  assert.deepEqual(
    diagnosis.ceilings.map((x) => x.oneFlag.timeout),
    [94, 94, 100],
  );
  assert.equal(review(lines[0]).diagnosis.singleFlagBlockers.ttft, null);
  assert.deepEqual(diagnosis.singleFlagBlockers.ttft, {
    run: 2,
    good: 94,
    best: 94,
    required: 95,
    shortBy: 1,
  });
  assert.equal(diagnosis.latencyOnlyBlocker.run, 3);
  assert.deepEqual(
    diagnosis.minimal.map((x) => x.flags),
    [
      ['tpot', 'timeout'],
      ['e2e', 'timeout'],
    ],
  );
  assert.deepEqual(
    diagnosis.minimal.map((x) => x.proof.map((y) => y.run)),
    [
      [1, 3],
      [1, 3],
    ],
  );
});

test('an already passing series has exactly one minimal scope, the empty set', () => {
  const { diagnosis } = review(asText([base, base]));
  assert.deepEqual(diagnosis.minimal, [{ flags: [], proof: [] }]);
  assert.equal(diagnosis.latencyOnlyBlocker, null);
  assert.deepEqual(Object.values(diagnosis.singleFlagBlockers), Array(6).fill(null));
});

test('diagnosis never bypasses the regular tally and citation checks', () => {
  const changed = structuredClone(base);
  changed.basis.query = 'not part of the contract';
  const changedCount = structuredClone(base);
  changedCount.completedByMiss.ttft++;
  const extra = { ...base, request_id: 'private example' };
  for (const record of [changed, changedCount, extra]) {
    assert.throws(() => review(asText([base, record])), { message: 'Invalid tally at line 2' });
  }
  assert.throws(() => review(''), { message: 'Empty tally series' });
});

// Independent oracle: expand small cohorts back to individual flag lists and
// ask whether every recorded flag of each row may be removed. Do not use the
// production subset aggregation or infer coverage from the marginal counts.
const events = [
  'none',
  'ttft',
  'tpot',
  'e2e',
  'ttft+tpot',
  'ttft+e2e',
  'tpot+e2e',
  'ttft+tpot+e2e',
  'error',
  'timeout',
  'dropped',
];
const needed = (rows, policy) => Math.ceil((rows.length * policy.target_bp) / 10000);
function tally(rows, policy) {
  const example = structuredClone(base);
  example.contract = policy;
  example.offered = rows.length;
  for (const obj of [example.completedByMiss, example.failures]) {
    for (const name of Object.keys(obj)) obj[name] = rows.filter((s) => s === name).length;
  }
  const good = example.completedByMiss.none,
    required = needed(rows, policy);
  example.decision = { good, required, verdict: good >= required ? 'meets' : 'misses' };
  return example;
}
function check(runs, target_bp) {
  const contract = { ...limits, target_bp };
  const { diagnosis } = review(asText(runs.map((rows) => tally(rows, contract))), contract);
  const forecast = (allowed) => {
    for (const [i, rows] of runs.entries()) {
      const best = rows.filter(
        (s) => s === 'none' || s.split('+').every((label) => allowed.includes(label)),
      ).length;
      const required = needed(rows, contract);
      if (best < required)
        return {
          run: i + 1,
          good: rows.filter((s) => s === 'none').length,
          best,
          required,
          shortBy: required - best,
        };
    }
    return null;
  };
  assert.equal(diagnosis.testedScopes, 64);
  for (const [index, rows] of runs.entries()) {
    const single = (flag) => rows.filter((s) => s === 'none' || s === flag).length;
    const entry = diagnosis.ceilings[index];
    assert.equal(entry.run, index + 1);
    assert.equal(entry.required, needed(rows, contract));
    for (const label of fields) assert.equal(entry.oneFlag[label], single(label));
    assert.equal(entry.latencyOnly, rows.filter((s) => !fields.slice(3).includes(s)).length);
  }
  for (let i = 0; i < 64; i++) {
    const allowed = flags(i);
    const covered = diagnosis.minimal.some((p) =>
      p.flags.every((label) => allowed.includes(label)),
    );
    assert.equal(covered, forecast(allowed) === null);
  }
  for (const label of fields)
    assert.deepEqual(diagnosis.singleFlagBlockers[label], forecast([label]));
  assert.deepEqual(diagnosis.latencyOnlyBlocker, forecast(fields.slice(0, 3)));
  const seen = new Set();
  for (const { flags: keys, proof } of diagnosis.minimal) {
    const key = [...keys].sort().join('|');
    assert(!seen.has(key));
    seen.add(key);
    assert.equal(proof.length, keys.length);
    for (const [i, without] of keys.entries()) {
      const witness = forecast(keys.filter((k) => k !== without));
      assert(witness);
      assert.deepEqual(proof[i], { without, ...witness });
    }
  }
  return diagnosis;
}

test('all scopes match row enumeration on every two-event cohort and mixed-length series', () => {
  for (let a = 0; a < events.length; a++) {
    for (let b = a; b < events.length; b++) {
      const pair = [events[a], events[b]];
      check([pair], 5000);
      check([pair], 10000);
      check(
        [
          ['none', ...pair],
          [events[(a + 1) % 11], events[(b + 2) % 11]],
        ],
        6667,
      );
    }
  }
  check([events, events.slice(8)], 0);
  check([events, events.slice(8)], 10000);
});
test('inclusion-minimal can include both a singleton and a larger alternative', () => {
  const d = check([['ttft', 'tpot+e2e']], 5000);
  assert.deepEqual(
    d.minimal.map((r) => r.flags),
    [['ttft'], ['tpot', 'e2e']],
  );
});
test('a billion offers require no expansion and a single lost row counts', () => {
  const row = tally(['none'], limits);
  row.offered = 1_000_000_000;
  row.completedByMiss.none = 949_999_999;
  row.failures.dropped = 50_000_001;
  row.decision = { good: 949_999_999, required: 950_000_000, verdict: 'misses' };
  const { diagnosis } = review(asText([row]));
  assert.equal(diagnosis.latencyOnlyBlocker.shortBy, 1);
  assert.deepEqual(
    diagnosis.minimal.map((p) => p.flags),
    [['dropped']],
  );
});

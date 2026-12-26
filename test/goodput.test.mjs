import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFileSync } from 'node:fs';
import { audit, bound, checkContract, example, fromVllm, readContract } from '../src/goodput.mjs';

const contract = readContract(readFileSync(new URL('../cards/joint.md', import.meta.url), 'utf8'));
const row = { id: 'single', status: 'ok', output_tokens: 2, ttft_us: 200000, latency_us: 230000 };
function run(changes = {}, props = {}) {
  return { offered: 1, duration_us: 1000000, requests: [{ ...row, ...changes }], ...props };
}

test('same complete marginal samples, same workload, opposite joint decisions', () => {
  const input = ['A', 'B'].map((k) => example(k));
  const [a, b] = input.map((r) => audit(r, contract, true));
  assert.deepEqual(
    input[0].requests.map((r) => [r.id, r.start_us, r.output_tokens]),
    input[1].requests.map((r) => [r.id, r.start_us, r.output_tokens]),
  );
  for (const run of input) {
    assert.equal(Math.max(...run.requests.map((r) => r.start_us + r.latency_us)), run.duration_us);
  }
  for (const col of ['ttft_us', 'tpot_us', 'latency_us']) {
    const sorted = (r) => r.details.map((d) => d[col]).sort((x, y) => x - y);
    assert.deepEqual(sorted(a), sorted(b));
  }
  const gaps = (r) =>
    r.details.flatMap((d) => Array(d.output_tokens - 1).fill(d.tpot_us)).sort((x, y) => x - y);
  assert.equal(gaps(a).length, 500);
  assert.deepEqual(gaps(a), gaps(b));
  assert.equal(a.output_tokens_per_s, 120);
  assert.equal(a.throughput_rps, 20);
  assert.deepEqual(a.counts, b.counts);
  assert.deepEqual(a.interval, { lower: 94, upper: 96, required: 95, verdict: 'undetermined' });
  assert.deepEqual(a.interval, b.interval);
  assert.deepEqual([a.good, b.good], [96, 94]);
  assert.deepEqual([a.goodput_rps, b.goodput_rps], [19.2, 18.8]);
  assert.deepEqual([a.verdict, b.verdict], ['meets', 'misses']);
  assert.deepEqual(
    a.details.filter((d) => !d.pass).map((d) => d.id),
    ['r001', 'r003', 'r004', 'r006'],
  );
});

test('enumerate all pairings of the basic triple subject to the total histogram', () => {
  const choices = [20, 40, 60],
    witnesses = [];
  for (const x of choices)
    for (const y of choices)
      for (const z of choices) {
        const gaps = [x, y, z],
          first = [80, 180, 280];
        if (new Set(gaps).size !== 3) continue;
        const totals = first.map((f, i) => f + 5 * gaps[i]);
        if ([...totals].sort((a, b) => a - b).join() !== '280,380,480') continue;
        witnesses.push(
          gaps.filter((g, i) => first[i] <= 200 && g <= 30 && totals[i] <= 500).length,
        );
      }
  assert.deepEqual(witnesses.sort(), [0, 1]);
});

test('the count-only interval is sharp for every triple of subset sizes up to five successes', () => {
  const popcount = (x) => x.toString(2).replaceAll('0', '').length;
  for (let s = 0; s <= 5; ++s) {
    const extent = 1 << s;
    const seen = new Map();
    for (let x = 0; x < extent; ++x)
      for (let y = 0; y < extent; ++y)
        for (let z = 0; z < extent; ++z) {
          const key = [x, y, z].map(popcount).join();
          const [lo, hi] = seen.get(key) || [Infinity, -Infinity];
          const joint = popcount(x & y & z);
          seen.set(key, [Math.min(lo, joint), Math.max(hi, joint)]);
        }
    assert.equal(seen.size, (s + 1) ** 3);
    for (const [key, [lo, hi]] of seen) {
      const [ttftMet, tpotMet, e2eMet] = key.split(',').map(Number);
      const a = bound({ offered: s + 1, successful: s, ttftMet, tpotMet, e2eMet }, 5000);
      assert.deepEqual([a.lower, a.upper], [lo, hi]);
      assert.equal(
        a.verdict,
        lo >= a.required ? 'meets' : hi < a.required ? 'misses' : 'undetermined',
      );
    }
  }
});

test('a faster mean does not repair disjoint failures', () => {
  const a = audit(example('A'), contract),
    b = audit(example('B', 'faster'), contract);
  for (const c of ['ttft', 'tpot', 'e2e']) assert(b[c].mean_us < a[c].mean_us);
  assert(b.goodput_rps < a.goodput_rps);
});

test('the six lost rows count even when every survivor passes', () => {
  const s = audit(example('B', 'drop'), contract);
  assert.deepEqual([s.counts.successful, s.good, s.counts.offered], [94, 94, 100]);
  assert.equal(s.verdict, 'misses');
  assert.equal(s.failures.dropped, 6);
  assert.equal(s.interval.upper, 94);
});

test('one token and all-failure cohorts have no measured TPOT', () => {
  const one = audit(run({ output_tokens: 1, latency_us: 499999 }), contract);
  assert.equal(one.good, 1);
  assert.deepEqual(one.tpot, { n: 0, mean_us: null, p95_us: null });
  const fail = audit(
    {
      duration_us: 1,
      offered: 3,
      requests: ['error', 'dropped', 'timeout'].map((status) => ({ id: status, status })),
    },
    contract,
  );
  assert.equal(fail.goodput_rps, 0);
  assert.deepEqual(fail.failures, { error: 1, timeout: 1, dropped: 1 });
  assert.equal(fail.ttft.p95_us, null);
  assert.equal(fail.interval.verdict, 'misses');
});

test('inclusive limits and exact fractional token time decisions', () => {
  assert.equal(audit(run(), contract).good, 1);
  const miss = audit(run({ latency_us: 500001, output_tokens: 11 }), contract, true);
  assert.deepEqual(miss.details[0].misses, ['tpot', 'e2e']);
  assert.equal(audit(run({ latency_us: 500000, output_tokens: 11 }), contract).good, 1);
  assert.equal(audit(run({ ttft_us: 200001 }), contract).good, 0);
  assert.equal(audit(run({ latency_us: 290001, output_tokens: 4 }), contract).good, 0);
  assert.equal(audit(example('B'), { ...contract, target_bp: 9400 }).verdict, 'meets');
  assert.equal(audit(example('B'), { ...contract, target_bp: 9401 }).verdict, 'misses');
});

test('inconsistent and missing measurements stop the run', () => {
  for (const changes of [
    { start_us: null },
    { start_us: 900000 },
    { ttft_us: -1 },
    { id: '' },
    { id: ' a' },
    { latency_us: 199999 },
    { latency_us: Infinity },
    { ttft_us: 0.9 },
    { output_tokens: 0 },
    { output_tokens: '2' },
    { status: 'unknown' },
    { output_tokens: 2 ** 53 },
  ])
    assert.throws(() => audit(run(changes), contract));
  for (const props of [{ offered: 2 }, { duration_us: 0 }, { offered: 2, requests: [row, row] }]) {
    assert.throws(() => audit(run({}, props), contract));
  }
  assert.throws(() => checkContract({ ...contract, target_bp: 10001 }));
  assert.throws(() => checkContract({ ...contract, unit: 'ms' }));
  assert.throws(() => readContract('missing'));
  assert.throws(() =>
    bound({ offered: 1, successful: 1, ttftMet: 1, tpotMet: 2, e2eMet: 1 }, 9500),
  );
});

const saved = {
  duration: 2,
  num_prompts: 3,
  completed: 2,
  failed: 1,
  ttfts: [0.2, 0.05, 0],
  latencies: [0.23, 0.051, 0],
  output_lens: [2, 1, 0],
  generated_texts: ['not-public', '', ''],
  errors: ['', '', 'sensitive-message'],
};
test('vLLM converts once at the boundary, discards raw text, keeps errors', () => {
  const x = fromVllm(saved);
  const a = audit(x, contract);
  assert.equal(a.good, 2);
  assert.equal(a.goodput_rps, 1);
  assert.equal(a.ttft.p95_us, 200000);
  assert.equal(a.tpot.p95_us, 30000);
  assert.equal(a.failures.error, 1);
  assert(!/sensitive-message|not-public/.test(JSON.stringify(x)));
});

test('reject incompatible or aggregate-only benchmark exports', () => {
  for (const delta of [
    { duration: -1 },
    { failed: 0 },
    { completed: 0 },
    { latencies: undefined },
    { ttfts: [0] },
    { output_lens: [0, 1, 0] },
    { errors: ['', '', ''] },
    { ttfts: [null, 0.1, 0] },
  ])
    assert.throws(() => fromVllm({ ...saved, ...delta }));
});

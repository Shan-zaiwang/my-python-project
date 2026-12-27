// A local publisher sees rows. A reviewer gets only disjoint counts and a reference
// to a public contract. The Knolo citation covers retrieval, never the counts.
import { isDeepStrictEqual } from 'node:util';
import { audit, bound, checkContract } from './goodput.mjs';
import { scopeReview } from './scopes.mjs';

const limits = ['ttft', 'tpot', 'e2e'];
const buckets = Array.from(
  { length: 8 },
  (_, mask) => limits.filter((_, bit) => mask & (1 << bit)).join('+') || 'none',
);
const failures = ['error', 'timeout', 'dropped'];

function basis({ query, objectId, cite }) {
  return { query, objectId, cite };
}

export function makeTally(run, contract, joint) {
  const { counts, details, failures, good, interval, verdict } = audit(run, contract, true);
  const completedByMiss = Object.fromEntries(buckets.map((key) => [key, 0]));
  for (const row of details) {
    if (row.status !== 'ok') continue;
    const key = limits.filter((limit) => row.misses.includes(limit)).join('+') || 'none';
    completedByMiss[key]++;
  }
  return {
    version: 'goodput-tally-v1',
    basis: basis(joint),
    contract,
    duration_us: run.duration_us,
    offered: counts.offered,
    completedByMiss,
    failures,
    decision: { good, required: interval.required, verdict },
  };
}

// Do not echo untrusted strings, malformed files, extra keys, request IDs or paths.
function requireValue(ok, reason) {
  if (!ok) throw new Error(reason);
}

function exactKeys(obj, keys) {
  requireValue(
    obj !== null &&
      typeof obj === 'object' &&
      !Array.isArray(obj) &&
      Object.keys(obj).length === keys.length &&
      keys.every((key) => Object.hasOwn(obj, key)),
    'Unexpected or missing tally fields',
  );
}

function readCounts(source, keys, max) {
  exactKeys(source, keys);
  return keys.map((key) => {
    const n = source[key];
    requireValue(Number.isSafeInteger(n) && n >= 0 && n <= max, 'Invalid bucket count');
    return n;
  });
}

const sum = (xs) => xs.reduce((a, b) => a + b, 0);

export function reviewTally(input, contract, joint) {
  checkContract(contract);
  exactKeys(input, [
    'version',
    'basis',
    'contract',
    'duration_us',
    'offered',
    'completedByMiss',
    'failures',
    'decision',
  ]);
  requireValue(input.version === 'goodput-tally-v1', 'Unknown tally version');
  requireValue(isDeepStrictEqual(input.basis, basis(joint)), 'Wrong contract citation');
  requireValue(isDeepStrictEqual(input.contract, contract), 'Wrong contract limits');
  const { offered, duration_us: duration } = input;
  requireValue(
    Number.isSafeInteger(offered) && offered > 0 && offered <= 1_000_000_000,
    'Invalid offered count',
  );
  requireValue(Number.isSafeInteger(duration) && duration > 0, 'Invalid duration');
  const cells = readCounts(input.completedByMiss, buckets, offered);
  const losses = readCounts(input.failures, failures, offered);
  const successful = sum(cells);
  requireValue(successful + sum(losses) === offered, 'Bucket totals do not match offered count');
  // Passing a limit means its miss bit is clear. These marginal counts alone
  // cannot in general determine how many rows have mask zero.
  const [ttftMet, tpotMet, e2eMet] = limits.map((_, bit) =>
    sum(cells.filter((_, mask) => !(mask & (1 << bit)))),
  );
  const counts = { offered, successful, ttftMet, tpotMet, e2eMet };
  const interval = bound(counts, contract.target_bp);
  const good = cells[0];
  const required = Number((BigInt(offered) * BigInt(contract.target_bp) + 9999n) / 10000n);
  const verdict = good >= required ? 'meets' : 'misses';
  const decision = { good, required, verdict };
  requireValue(isDeepStrictEqual(input.decision, decision), 'Decision disagrees with tally');
  return { decision, counts, interval, goodput_rps: good / (duration / 1e6), basis: basis(joint) };
}

// Validate before writing a single byte of a result image. All free text
// (including keys) belongs to the fixed schema, never to the benchmark log.
function checkedSeries(text, contract, joint, project) {
  const lines = text.split(/\r?\n/);
  if (lines.at(-1) === '') lines.pop();
  requireValue(lines.length > 0, 'Empty tally series');
  return lines.map((line, index) => {
    try {
      const row = JSON.parse(line);
      return project(index + 1, row, reviewTally(row, contract, joint));
    } catch {
      throw new Error('Invalid tally at line ' + (index + 1));
    }
  });
}

// One short table per file, safely within the box's 80-line window. Formatting
// and JSON property order cannot change the pin. Run order and multiplicity can.
export function runTables(text, contract, joint) {
  const rows = checkedSeries(text, contract, joint, (run, row) =>
    [
      run,
      row.offered,
      row.duration_us,
      ...buckets.map((k) => row.completedByMiss[k]),
      ...failures.map((k) => row.failures[k]),
    ].join(' '),
  );
  const header = [
    '# Submitted benchmark runs',
    '',
    'One line per run, in order. The eight completion columns group missed limits.',
    'A one-token reply has no decode gap. Failed requests remain in the denominator.',
    '',
    ['run', 'offered', 'duration_us', ...buckets, ...failures].join(' '),
  ];
  const tables = [];
  for (let i = 0; i < rows.length; i += 64) {
    tables.push([...header, ...rows.slice(i, i + 64), ''].join('\n'));
  }
  return tables;
}

// One contract retrieval can serve a whole sweep. Review each operating point
// independently. Pooling 96/100 and 94/100 would hide the second miss.
export function reviewSeries(text, contract, joint, { diagnose = false } = {}) {
  const scopes = diagnose && scopeReview(limits, failures);
  const runs = checkedSeries(
    text,
    contract,
    joint,
    (run, row, { decision, counts, interval, goodput_rps }) => {
      if (scopes) scopes.observe(run, row, decision);
      return { run, decision, counts, interval, goodput_rps };
    },
  );
  const met = runs.filter((row) => row.decision.verdict === 'meets').length;
  return {
    decision: {
      rule: 'every submitted run',
      met,
      total: runs.length,
      verdict: met === runs.length ? 'meets' : 'misses',
    },
    basis: basis(joint),
    contract,
    runs,
    ...(scopes && { diagnosis: scopes.finish() }),
  };
}

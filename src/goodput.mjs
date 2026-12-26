// Pure functions shared by the CLI and the offline explorer. All times are in µs.
function requireThat(ok, why) {
  if (!ok) throw new Error(why);
}

function integer(x, name, low = 0, high = Number.MAX_SAFE_INTEGER) {
  requireThat(Number.isSafeInteger(x) && x >= low && x <= high, 'Invalid ' + name);
  return x;
}

export function checkContract(c) {
  requireThat(
    c &&
      typeof c === 'object' &&
      Object.keys(c).sort().join(',') === 'e2e_us,target_bp,tpot_us,ttft_us',
    'Invalid contract keys',
  );
  for (const name of ['ttft_us', 'tpot_us', 'e2e_us']) integer(c[name], name);
  integer(c.target_bp, 'target_bp', 0, 10000);
  return c;
}

export function readContract(text) {
  const blocks = [...text.matchAll(/^\x60{3}json\r?\n([\s\S]*?)^\x60{3}\s*$/gm)];
  requireThat(blocks.length === 1, 'Expected exactly one contract in the retrieved card');
  return checkContract(JSON.parse(blocks[0][1]));
}

export function bound({ offered, successful, ttftMet, tpotMet, e2eMet }, targetBp) {
  integer(offered, 'offered', 1, 1_000_000_000);
  integer(successful, 'successful', 0, offered);
  integer(targetBp, 'target_bp', 0, 10000);
  const counts = [ttftMet, tpotMet, e2eMet];
  counts.forEach((n) => integer(n, 'pass count', 0, successful));
  const lower = Math.max(0, ttftMet + tpotMet + e2eMet - 2 * successful);
  const upper = Math.min(...counts);
  const required = Math.ceil((offered * targetBp) / 10000);
  const verdict = lower >= required ? 'meets' : upper < required ? 'misses' : 'undetermined';
  return { lower, upper, required, verdict };
}

function describe(xs) {
  if (xs.length === 0) return { n: 0, mean_us: null, p95_us: null };
  xs.sort((a, b) => a - b);
  return {
    n: xs.length,
    mean_us: xs.reduce((a, b) => a + b, 0) / xs.length,
    p95_us: xs[Math.ceil((95 * xs.length) / 100) - 1],
  };
}

// Keep fractional TPOT as a ratio for decisions. A single-token reply has no decode gap.
function evaluate(row, contract, duration, index) {
  const where = ' at row ' + (index + 1);
  requireThat(
    row &&
      typeof row === 'object' &&
      typeof row.id === 'string' &&
      row.id.trim().length > 0 &&
      row.id === row.id.trim(),
    'Missing or invalid id' + where,
  );
  const sent = integer(
    row.start_us === undefined ? 0 : row.start_us,
    'start_us' + where,
    0,
    duration,
  );
  if (row.status !== 'ok') {
    requireThat(['error', 'timeout', 'dropped'].includes(row.status), 'Unknown status' + where);
    return { id: row.id, status: row.status, pass: false, misses: [row.status] };
  }
  const tokens = integer(row.output_tokens, 'output_tokens' + where, 1);
  const e2e = integer(row.latency_us, 'latency_us' + where, 0, duration - sent);
  const first = integer(row.ttft_us, 'ttft_us' + where, 0, e2e);
  const gaps = tokens - 1;
  const span = e2e - first;
  const misses = [];
  if (first > contract.ttft_us) misses.push('ttft');
  if (gaps && BigInt(span) > BigInt(contract.tpot_us) * BigInt(gaps)) misses.push('tpot');
  if (e2e > contract.e2e_us) misses.push('e2e');
  return {
    id: row.id,
    status: 'ok',
    pass: misses.length === 0,
    misses,
    ttft_us: first,
    tpot_us: gaps ? span / gaps : null,
    latency_us: e2e,
    output_tokens: tokens,
  };
}

export function audit(run, contract, includeRows = false) {
  checkContract(contract);
  const offered = integer(run.offered, 'offered', 1, 1_000_000_000);
  const duration = integer(run.duration_us, 'duration_us', 1);
  requireThat(
    Array.isArray(run.requests) && run.requests.length === offered,
    'Reconcile offered count and request rows before measuring',
  );
  const ids = new Set();
  const counts = { offered, successful: 0, ttftMet: 0, tpotMet: 0, e2eMet: 0 };
  const failures = { error: 0, timeout: 0, dropped: 0 };
  const ttfts = [],
    tpots = [],
    latencies = [],
    details = [];
  let good = 0,
    outputTokens = 0;
  for (const [i, row] of run.requests.entries()) {
    const d = evaluate(row, contract, duration, i);
    requireThat(!ids.has(d.id), 'Duplicate request id at row ' + (i + 1));
    ids.add(d.id);
    if (includeRows) details.push(d);
    if (d.status !== 'ok') {
      failures[d.status]++;
      continue;
    }
    counts.successful++;
    if (!d.misses.includes('ttft')) counts.ttftMet++;
    if (!d.misses.includes('tpot')) counts.tpotMet++;
    if (!d.misses.includes('e2e')) counts.e2eMet++;
    if (d.pass) good++;
    outputTokens = integer(outputTokens + d.output_tokens, 'total output tokens');
    ttfts.push(d.ttft_us);
    latencies.push(d.latency_us);
    if (d.tpot_us !== null) tpots.push(d.tpot_us);
  }
  const interval = bound(counts, contract.target_bp);
  const seconds = duration / 1e6;
  return {
    contract: { ...contract },
    seconds,
    counts,
    failures,
    interval,
    good,
    verdict: good >= interval.required ? 'meets' : 'misses',
    attainment: good / offered,
    goodput_rps: good / seconds,
    throughput_rps: counts.successful / seconds,
    output_tokens_per_s: outputTokens / seconds,
    ttft: describe(ttfts),
    tpot: describe(tpots),
    e2e: describe(latencies),
    ...(includeRows ? { details } : {}),
  };
}

// Small constructive witness. A and B permute only the five equal token gaps in each triple.
export function example(which, mode = 'same') {
  requireThat(
    ['A', 'B'].includes(which) && ['same', 'faster', 'drop'].includes(mode),
    'Unknown example',
  );
  const a = which === 'A';
  const requests = Array.from({ length: 100 }, (_, i) => {
    const head = { id: 'r' + String(i + 1).padStart(3, '0'), start_us: 48000 * i };
    if (!a && mode === 'drop' && i < 6) return { ...head, status: 'dropped' };
    const fast = !a && mode === 'faster' && i < 99;
    const firstMs = i < 6 ? [80, 180, 280][i % 3] : i === 99 ? 148 : fast ? 40 : 80;
    const gapMs = i < 6 ? (a ? [60, 20, 40] : [40, 60, 20])[i % 3] : fast ? 10 : 20;
    return {
      ...head,
      status: 'ok',
      ttft_us: firstMs * 1000,
      output_tokens: 6,
      latency_us: (firstMs + 5 * gapMs) * 1000,
    };
  });
  return { offered: requests.length, duration_us: 5_000_000, requests };
}

function secondsToUs(s, field) {
  requireThat(typeof s === 'number' && Number.isFinite(s) && s >= 0, 'Invalid ' + field);
  return integer(Math.round(s * 1e6), field);
}

// Only read the numerical columns and classify errors in memory. Never print error strings.
export function fromVllm(x) {
  const n = integer(x.num_prompts, 'num_prompts', 1, 1_000_000_000);
  for (const field of ['ttfts', 'latencies', 'output_lens', 'errors']) {
    requireThat(
      Array.isArray(x[field]) && x[field].length === n,
      'Need aligned ' + field + ' for every offered request. Use --save-detailed.',
    );
  }
  let completed = 0;
  const requests = Array.from({ length: n }, (_, i) => {
    const id = 'row-' + (i + 1);
    requireThat(typeof x.errors[i] === 'string', 'Invalid error indicator at ' + id);
    if (x.errors[i].length !== 0) return { id, status: 'error' };
    completed++;
    return {
      id,
      status: 'ok',
      output_tokens: integer(x.output_lens[i], 'output_lens at ' + id, 1),
      ttft_us: secondsToUs(x.ttfts[i], 'ttfts at ' + id),
      latency_us: secondsToUs(x.latencies[i], 'latencies at ' + id),
    };
  });
  requireThat(
    completed === x.completed && (x.failed === undefined || n - completed === x.failed),
    'Status counts conflict with errors. Inspect the run before use.',
  );
  return { offered: n, duration_us: secondsToUs(x.duration, 'duration'), requests };
}

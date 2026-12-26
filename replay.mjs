import assert from 'node:assert/strict';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { audit, example, readContract } from './src/goodput.mjs';
import { reviewSeries, reviewTally } from './src/tally.mjs';
import { build, cli, digest, mount, prove, read, retrieve, root, write } from './src/pack.mjs';

const [mode = 'verify', destination, ...extra] = process.argv.slice(2);
const recording = mode === 'record';
const series = mode === 'review-series';
const reviewing = series || mode === 'review';
const log = reviewing ? console.error : console.log;
if (extra.length || !(recording || reviewing ? destination : mode === 'verify' && !destination)) {
  console.error(
    'Usage: node replay.mjs [verify | record NEW_DIRECTORY | review TALLY.json | review-series TALLIES.jsonl]',
  );
  process.exit(2);
}
const dir = recording ? resolve(destination) : join(root, 'evidence');
if (recording && existsSync(dir)) throw new Error('Choose a new receipt directory');
const home = mkdtempSync(join(tmpdir(), 'goodput-'));
try {
  const built = build(home);
  const image = join(dir, 'files.v5'),
    policy = join(dir, 'policy.json');
  const pin = built.pin;
  const working = recording ? join(home, 'result') : dir;
  if (recording) {
    mkdirSync(working);
    copyFileSync(built.image, join(working, 'files.v5'));
    copyFileSync(built.policy, join(working, 'policy.json'));
    write(join(working, 'pin.json'), pin);
  } else {
    assert.deepEqual(read(join(dir, 'pin.json')), pin, 'Source rebuild changed the pin');
    assert.equal(digest(image), pin.sha256, 'Snapshot differs from the rebuilt image');
    assert.deepEqual(read(policy), read(built.policy));
  }
  const mountedImage = join(working, 'files.v5');
  const config = mount(home, mountedImage, join(working, 'policy.json'), pin);
  const cards = await retrieve(home, config, pin);
  const report = {};
  for (const [name, card] of Object.entries(cards)) {
    const file = join(working, name + '.receipt.json');
    if (recording) {
      const out = cli(
        home,
        'receipt',
        'export',
        card.receiptId,
        '--config',
        config,
        '--redact',
        '--out',
        file,
      );
      assert.equal(out.ok, true);
    }
    const { verify, cite } = prove(home, file, mountedImage, pin, card);
    report[name] = { query: card.query, objectId: card.objectId, pages: card.pages, verify, cite };
    log(name, '·', card.pages, 'page(s) ·', verify.integrity, '·', verify.decision);
  }
  const contract = readContract(cards.joint.text);
  const A = audit(example('A'), contract);
  const B = audit(example('B'), contract);
  assert.deepEqual(A.counts, B.counts);
  assert.deepEqual(A.interval, B.interval);
  assert.deepEqual([A.good, B.good, A.verdict, B.verdict], [96, 94, 'meets', 'misses']);
  assert.equal(A.interval.verdict, 'undetermined');
  const result = { pin, report, synthetic: { A, B } };
  if (recording) {
    write(join(working, 'report.json'), result);
    mkdirSync(dir);
    const files = [
      'pin.json',
      'policy.json',
      'files.v5',
      'report.json',
      ...Object.keys(cards).map((k) => k + '.receipt.json'),
    ];
    for (const name of files) copyFileSync(join(working, name), join(dir, name));
  } else {
    assert.deepEqual(read(join(dir, 'report.json')), result);
  }
  if (reviewing) {
    // Only the verifier reads the tally. No private file or path enters the MCP exchange.
    let input;
    try {
      input = series ? readFileSync(destination, 'utf8') : read(destination);
    } catch {
      throw new Error('Cannot read tally JSON');
    }
    const review = (series ? reviewSeries : reviewTally)(input, contract, report.joint);
    console.log(JSON.stringify(review, null, 2));
    process.exitCode = review.decision.verdict === 'meets' ? 0 : 1;
  } else {
    log('Verified queries support the contract. Recomputed separately on synthetic requests:');
    log('A 96/100 · 19.2 good requests/s  |  B 94/100 · 18.8 good requests/s');
    log('Separate pass counts give [94, 96]. Target 95/100 is undetermined without pairing.');
  }
} catch (error) {
  if (!reviewing) throw error;
  console.error('Review failed:', error.message);
  process.exitCode = 2;
} finally {
  rmSync(home, { recursive: true, force: true });
}

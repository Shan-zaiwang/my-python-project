import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { digest, linkReceipt, queries, read, readCard, root } from '../src/pack.mjs';
import { readContract, audit, example } from '../src/goodput.mjs';

const file = (name) => join(root, 'evidence', name);
const pin = read(file('pin.json'));
const proof = read(file('report.json'));

test('all five recorded queries bind to the expected card and bundle bytes', () => {
  assert.equal(pin.sha256, digest(file('files.v5')));
  assert.deepEqual(proof.pin, pin);
  assert.deepEqual(Object.keys(proof.report), Object.keys(queries));
  assert.deepEqual(
    readdirSync(join(root, 'cards')).sort(),
    Object.keys(queries)
      .map((k) => k + '.md')
      .sort(),
  );
  for (const [name, query] of Object.entries(queries)) {
    const card = proof.report[name];
    const path = file(name + '.receipt.json');
    assert.equal(card.query, query);
    linkReceipt(read(path), card, pin);
    assert.equal(card.cite.bundleSha256, 'sha256-' + digest(path));
    assert.equal(card.verify.receiptId, read(path).receipt.receiptId);
    assert.equal(card.verify.decision, 'allow');
  }
});

test('a valid bundle for a different question cannot stand in for joint', () => {
  assert.throws(() => linkReceipt(read(file('bounds.receipt.json')), proof.report.joint, pin));
  assert.throws(() =>
    linkReceipt(read(file('joint.receipt.json')), proof.report.joint, {
      ...pin,
      stateRoot: 'other',
    }),
  );
});

test('read past the first 1600-byte excerpt to reach the contract', async () => {
  const raw = readFileSync(join(root, 'cards', 'joint.md'), 'utf8');
  const content = Buffer.from(
    'source: cards/joint.md\nlocator: lines 1-' + raw.split('\n').length + '\n\n' + raw.trim(),
  );
  const hit = {
    imageId: 'goodput',
    objectId: proof.report.joint.objectId,
    stateRoot: pin.stateRoot,
  };
  assert.throws(() => readContract(content.subarray(0, 1600).toString()));
  async function chunk(tool, { start }) {
    assert.equal(tool, 'knolo_get');
    const end = Math.min(content.length, start + 1600);
    return { ...hit, content: content.subarray(start, end).toString(), start, end };
  }
  const { text, pages } = await readCard(root, 'joint', chunk, hit);
  assert.equal(pages, 2);
  const c = readContract(text);
  for (const k of ['A', 'B']) assert.deepEqual(audit(example(k), c), proof.synthetic[k]);
  await assert.rejects(
    readCard(root, 'joint', async () => ({ ...hit, start: 0, end: 0, content: '' }), hit),
    /byte range/,
  );
  await assert.rejects(
    readCard(
      root,
      'joint',
      async (...args) => ({ ...(await chunk(...args)), stateRoot: 'wrong' }),
      hit,
    ),
  );
});

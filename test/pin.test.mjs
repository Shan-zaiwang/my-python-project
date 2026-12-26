import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { readContract } from '../src/goodput.mjs';
import { read, root } from '../src/pack.mjs';
import { runTables } from '../src/tally.mjs';

const joint = read(join(root, 'evidence/report.json')).report.joint;
const contract = readContract(readFileSync(join(root, 'cards/joint.md'), 'utf8'));
const [a, b] = ['a', 'b'].map((name) => read(join(root, 'examples', name + '.tally.json')));
const rows = (...values) => values.map((row) => JSON.stringify(row)).join('\n');
const material = (text) => runTables(text, contract, joint);
const original = material(rows(a, b));

test('result image inputs are canonical aggregate rows, independent of key order and line endings', () => {
  const reversed = {
    ...a,
    completedByMiss: Object.fromEntries(Object.entries(a.completedByMiss).reverse()),
  };
  assert.deepEqual(material(rows(reversed, b).replace('\n', '\r\n') + '\r\n'), original);
  assert.deepEqual(original[0].trim().split('\n').slice(-2), [
    '1 100 5000000 96 0 2 2 0 0 0 0 0 0 0',
    '2 100 5000000 94 2 4 0 0 0 0 0 0 0 0',
  ]);
});

test('changing order, multiplicity, duration or a non-passing bucket changes the image inputs', () => {
  const c = { ...a, completedByMiss: { ...a.completedByMiss, tpot: 1, e2e: 1 } };
  for (const group of [
    [a],
    [a, a],
    [b, a],
    [a, b, b],
    [{ ...a, duration_us: 4999999 }, b],
    [c, b],
  ]) {
    assert.notDeepEqual(material(rows(...group)), original);
  }
});

test('numeric tables cover runs beyond the first file with no repeated header rows counted', () => {
  const pages = material(rows(...Array.from({ length: 129 }, (_, i) => (i % 2 ? b : a))));
  assert.equal(pages.length, 3);
  for (const page of pages) assert.ok(page.split('\n').length <= 80);
  const indices = pages.flatMap((page) =>
    page
      .split('\n')
      .filter((s) => /^\d/.test(s))
      .map((s) => +s.split(' ')[0]),
  );
  assert.deepEqual(
    indices,
    Array.from({ length: 129 }, (_, i) => i + 1),
  );
});

test('extra private text and stale decisions never enter a numeric image', () => {
  for (const bad of [
    { ...a, prompt: 'keep private' },
    { ...a, decision: b.decision },
    { ...a, basis: { ...a.basis, query: 'keep private' } },
  ]) {
    assert.throws(() => material(rows(a, bad)), { message: 'Invalid tally at line 2' });
  }
});

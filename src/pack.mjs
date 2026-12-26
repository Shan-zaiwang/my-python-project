// The public contract and local run tables live in separate images. No agent history.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';

export const root = resolve(import.meta.dirname, '..');
export const queries = {
  joint: 'identical histograms goodput',
  bounds: 'overlap threshold counts',
  clock: 'streaming latency clock',
  cohort: 'failures timeouts offered',
  replay: 'scope receipt decision',
};
export const read = (file) => JSON.parse(readFileSync(file, 'utf8'));
export const write = (file, value) => writeFileSync(file, JSON.stringify(value, null, 2) + '\n');
export const digest = (file) => createHash('sha256').update(readFileSync(file)).digest('hex');
const bin = (pkg, cmd) => join(root, 'node_modules', '@knolo', pkg, 'bin', cmd + '.mjs');

// Keep registry settings, agent credentials, and home discovery out of the child environment.
function processOptions(home) {
  const env = { HOME: home, USERPROFILE: home, GROK_HOME: home };
  for (const key of ['PATH', 'SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR', 'LANG']) {
    if (process.env[key]) env[key] = process.env[key];
  }
  return { cwd: home, env };
}

function command(home, executable, args) {
  const cp = spawnSync(process.execPath, [executable, ...args], {
    ...processOptions(home),
    encoding: 'utf8',
    timeout: 60000,
  });
  if (cp.error) throw cp.error;
  if (cp.status !== 0) throw new Error(args[0] + ' failed: ' + cp.stderr + cp.stdout);
  return cp.stdout.trim();
}

export const cliText = (home, ...args) => command(home, bin('cli', 'knolo'), args);
export const cli = (home, ...args) => JSON.parse(cliText(home, ...args));

export function build(home, tables = null) {
  const inputs = join(home, 'cards'),
    out = join(home, 'out'),
    share = join(home, 'share');
  mkdirSync(inputs);
  if (tables) {
    // A separate local image. Only the generated numeric tables enter it.
    for (const [i, text] of tables.entries()) {
      writeFileSync(join(inputs, 'runs-' + (i + 1) + '.md'), text);
    }
  } else {
    for (const name of Object.keys(queries)) {
      const file = name + '.md';
      const text = readFileSync(join(root, 'cards', file), 'utf8').replaceAll('\r\n', '\n');
      writeFileSync(join(inputs, file), text);
    }
  }
  const config = join(home, 'box.json');
  write(config, {
    grokHome: home,
    output: out,
    agentId: 'publisher',
    agents: ['publisher'],
    autoRebuild: false,
    scopes: {
      files: { roots: [inputs] },
      skills: { roots: [] },
      memory: { roots: [] },
      transcripts: { roots: [] },
    },
  });
  const box = (...args) =>
    JSON.parse(command(home, bin('box', 'knolo-box'), [...args, '--config', config]));
  box('build');
  const pins = read(join(out, 'pins.json'));
  assert.deepEqual(pins.skipped, []);
  const { sha256, stateRoot } = pins.scopes.files;
  if (!tables) {
    const result = box('export', '--out', share, '--license', 'Apache-2.0');
    assert.equal(result.ok, true);
    assert.deepEqual(result.findings, []);
    assert.deepEqual(result.overrides, []);
    assert.equal(result.images.length, 1);
    const exported = result.images[0];
    assert.equal(exported.scope, 'files');
    assert.equal(exported.chunks, Object.keys(queries).length);
    assert.equal(exported.sha256, sha256);
    assert.equal(exported.stateRoot, stateRoot);
  }
  const image = join(tables ? out : share, 'files.v5');
  assert.equal(digest(image), sha256);
  const verified = cli(home, 'verify', image);
  assert.equal(verified.verified, true);
  assert.equal(verified.stateRoot, stateRoot);
  return { image, policy: join(out, 'policy.json'), pin: { sha256, stateRoot } };
}

export function mount(home, image, policy, pin) {
  const config = join(home, 'mcp.json');
  const audit = join(home, 'audit');
  mkdirSync(audit);
  const report = cli(
    home,
    'mount',
    'add',
    'sha256:' + pin.sha256,
    '--path',
    image,
    '--policy',
    policy,
    '--config',
    config,
    '--id',
    'goodput',
    '--agent',
    'reviewer',
    '--audit-dir',
    audit,
  );
  assert.equal(report.ok, true);
  assert.equal(report.stateRoot, pin.stateRoot);
  return config;
}

// One in-flight request, one stdio process. Ignore server notifications, verify reply IDs.
async function withMcp(home, config, action) {
  const child = spawn(process.execPath, [bin('mcp', 'knolo-mcp'), '--config', config], {
    ...processOptions(home),
    stdio: ['pipe', 'pipe', 'inherit'],
  });
  const ended = new Promise((resolveExit, reject) => {
    child.once('error', reject);
    child.once('close', resolveExit);
  });
  const timer = setTimeout(() => child.kill(), 60000);
  const stream = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  let seq = 0;
  const send = (msg) => child.stdin.write(JSON.stringify({ jsonrpc: '2.0', ...msg }) + '\n');
  async function rpc(method, params) {
    const id = ++seq;
    send({ id, method, params });
    while (true) {
      const { value, done } = await stream.next();
      assert(!done, 'MCP server stopped before replying');
      const m = JSON.parse(value);
      if (m.id === undefined) continue;
      assert.equal(m.id, id);
      if (m.error) throw new Error(m.error.message);
      return m.result;
    }
  }
  try {
    const hello = await rpc('initialize', {
      protocolVersion: '2025-11-25',
      capabilities: {},
      clientInfo: { name: 'goodput-replay', version: '1.0.0' },
    });
    assert.equal(hello.protocolVersion, '2025-11-25');
    send({ method: 'notifications/initialized' });
    const result = await action(async (name, args) => {
      const reply = await rpc('tools/call', { name, arguments: args });
      if (reply.isError) throw new Error(name + ': ' + reply.content[0].text);
      return reply.structuredContent;
    });
    child.stdin.end();
    assert.equal(await ended, 0);
    return result;
  } finally {
    clearTimeout(timer);
    if (child.exitCode === null) child.kill();
  }
}

// knolo_get defaults to 1600 bytes. The policy block is deliberately beyond that first page.
// For these five single-chunk cards the checked-in source defines the expected full length.
export async function readCard(home, name, tool, hit) {
  const file = 'cards/' + name + '.md';
  const raw = readFileSync(join(home, file), 'utf8');
  const expected =
    'source: ' + file + '\nlocator: lines 1-' + raw.split('\n').length + '\n\n' + raw.trim();
  const size = Buffer.byteLength(expected);
  const { imageId, objectId, stateRoot } = hit;
  let text = '',
    start = 0,
    pages = 0;
  while (start < size) {
    const page = await tool('knolo_get', { imageId, objectId, stateRoot, start });
    assert.equal(page.objectId, objectId);
    assert.equal(page.imageId, imageId);
    assert.equal(page.stateRoot, stateRoot);
    assert.equal(page.start, start);
    assert(page.end > start && page.end <= size, 'Bad evidence byte range');
    assert.equal(Buffer.byteLength(page.content), page.end - start);
    text += page.content;
    start = page.end;
    pages++;
  }
  assert.equal(text, expected);
  return { text, pages };
}

export async function retrieve(home, config, pin) {
  return withMcp(home, config, async (tool) => {
    const verified = await tool('knolo_verify', { imageId: 'goodput' });
    assert.equal(verified.results.length, 1);
    const [v] = verified.results;
    assert(v.valid && v.byteSha256 === pin.sha256 && v.stateRoot === pin.stateRoot);
    const cards = {};
    for (const [name, query] of Object.entries(queries)) {
      const res = await tool('knolo_search', { query, imageIds: ['goodput'] });
      assert.equal(res.hits.length, 1, query);
      assert.equal(res.receipts.length, 1);
      const [hit] = res.hits;
      assert.equal(hit.imageId, 'goodput');
      assert.equal(hit.stateRoot, pin.stateRoot);
      const { text, pages } = await readCard(home, name, tool, hit);
      cards[name] = {
        text,
        query,
        pages,
        objectId: hit.objectId,
        receiptId: res.receipts[0].receiptId,
      };
    }
    return cards;
  });
}

// A valid receipt for another question must never be substituted for the intended one.
export function linkReceipt(bundle, card, pin) {
  const r = bundle.receipt;
  assert.equal(bundle.pack.byteSha256, pin.sha256);
  assert.equal(bundle.pack.stateRoot, pin.stateRoot);
  assert.equal(bundle.redacted.caller, true);
  assert(!Object.hasOwn(r, 'caller'));
  assert.equal(r.query, card.query);
  assert.equal(r.imageId, 'goodput');
  assert.equal(r.match, 'all');
  assert.equal(r.hitCount, 1);
  assert.deepEqual(
    r.queryResult.plan.textQuery.terms,
    card.query.split(' ').map((text) => ({ text, phrase: false })),
  );
  assert.deepEqual(r.authorization.allowedHits, [{ objectId: card.objectId, kind: 'chunk' }]);
  assert.equal(r.authorization.decision, 'allow');
}

export function prove(home, file, image, pin, card) {
  const verify = cli(home, 'receipt', 'verify', file, '--pack', image);
  assert.equal(verify.ok, true);
  assert.equal(verify.integrity, 'record-and-replay');
  assert.equal(verify.decision, 'allow');
  linkReceipt(read(file), card, pin);
  const cite = cli(home, 'receipt', 'cite', file, '--pack', image);
  assert.equal(cite.bundleSha256, 'sha256-' + digest(file));
  assert.equal(cite.pack.byteSha256, pin.sha256);
  assert.equal(cite.pack.stateRoot, pin.stateRoot);
  return { verify, cite };
}

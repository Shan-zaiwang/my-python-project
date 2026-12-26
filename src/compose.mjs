// Bind exactly the submitted counts to their contract using Knolo's native
// composition. All paths read by the CLI point into our own local build.
import assert from 'node:assert/strict';
import { constants, copyFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { build, cli, cliText, digest, read, write } from './pack.mjs';
import { runTables } from './tally.mjs';

export function pinSeries(home, text, contract, joint, saveTo) {
  const tables = runTables(text, contract, joint);
  const work = join(home, 'series');
  mkdirSync(work);
  try {
    const host = build(work, tables);
    assert.equal(cli(work, 'inspect', host.image).objects, tables.length);
    const upstream = join(home, 'share', 'files.v5');
    const expected = joint.cite.pack;
    assert.equal(digest(upstream), expected.byteSha256);

    const members = join(work, 'members.json');
    const dir = join(work, 'composition');
    const file = join(dir, 'attestation.json');
    write(members, {
      format: 'composition-members-1',
      version: 1,
      members: [{ alias: 'contract', kind: 'v5-image', path: upstream }],
    });
    const invoke = (...args) => cliText(work, ...args);
    // Both create commands print the digest followed by a local output path.
    const create = (...args) => invoke(...args).split(/\r?\n/, 1)[0];
    const compositionRoot = create(
      'compose',
      'create',
      '--members',
      members,
      '--host',
      host.image,
      '--out',
      dir,
    );
    assert.match(compositionRoot, /^sha256-[0-9a-f]{64}$/);
    assert.equal(invoke('compose', 'verify', dir), 'VERIFIED');
    const record = read(join(dir, 'composition.json'));
    assert.equal(record.compositionRoot, compositionRoot);
    assert.equal(record.host.stateRoot, host.pin.stateRoot);
    assert.equal(record.members.length, 1);
    assert.equal(record.members[0].alias, 'contract');
    assert.equal(record.members[0].stateRoot, expected.stateRoot);
    assert.equal(digest(join(dir, 'members', 'contract.knolo')), expected.byteSha256);
    assert.equal(digest(join(dir, 'host.knolo')), host.pin.sha256);

    const attestationRoot = create(
      'attest',
      'create',
      '--composition',
      dir,
      '--subject',
      'composition',
      '--statement',
      'cited',
      '--out',
      file,
    );
    assert.equal(invoke('attest', 'verify', file, '--composition', dir), 'VERIFIED');
    const attestation = read(file);
    assert.equal(attestation.attestationRoot, attestationRoot);
    assert.equal(attestation.compositionRoot, compositionRoot);
    assert.equal(attestation.statement, 'cited');
    assert.equal(attestation.signature, undefined);
    if (saveTo) {
      // The destination must be new. No environment, paths, raw rows or audits.
      mkdirSync(saveTo, { mode: 0o700 });
      mkdirSync(join(saveTo, 'members'), { mode: 0o700 });
      for (const name of [
        'host.knolo',
        'members/contract.knolo',
        'bundle.json',
        'composition.json',
        'attestation.json',
      ]) {
        copyFileSync(join(dir, name), join(saveTo, name), constants.COPYFILE_EXCL);
      }
    }
    return { compositionRoot, runs: host.pin, contract: expected, attestation };
  } catch {
    throw new Error(
      'Could not bind series. Check the Knolo install and use a new output directory.',
    );
  }
}

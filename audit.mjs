import { readFileSync } from 'node:fs';
import { audit, bound, checkContract, example, fromVllm, readContract } from './src/goodput.mjs';
import { makeTally } from './src/tally.mjs';

const load = (file) => JSON.parse(readFileSync(file, 'utf8'));
const args = process.argv.slice(2);
const usage =
  'Usage: node audit.mjs [demo | sample A|B | trace FILE | vllm FILE | counts FILE] [--contract FILE] [--rows] or node audit.mjs trace|vllm FILE --tally';
function flag(name, size) {
  const idx = args.indexOf(name);
  if (idx === -1) return;
  const values = args.splice(idx, size);
  if (values.length !== size) throw new Error(usage);
  return values.at(-1);
}

const tally = args.includes('--tally');
try {
  flag('--tally', 1);
  const rows = Boolean(flag('--rows', 1));
  const contractPath = flag('--contract', 2);
  if (
    tally &&
    (rows ||
      contractPath !== undefined ||
      !['trace', 'vllm'].includes(args[0]) ||
      args.length !== 2)
  ) {
    throw new Error(usage);
  }
  const contract = contractPath
    ? checkContract(load(contractPath))
    : readContract(readFileSync(new URL('cards/joint.md', import.meta.url), 'utf8'));
  const [command = 'demo', path] = args;
  const emit = (x) => console.log(JSON.stringify(x, null, 2));
  if (command === 'demo' && args.length <= 1) {
    emit(Object.fromEntries(['A', 'B'].map((k) => [k, audit(example(k), contract, rows)])));
  } else if (command === 'sample' && args.length === 2) {
    emit(example(path));
  } else if (command === 'counts' && args.length === 2) {
    emit(bound(load(path), contract.target_bp));
  } else if (['trace', 'vllm'].includes(command) && args.length === 2) {
    const input = load(path);
    const run = command === 'vllm' ? fromVllm(input) : input;
    if (tally) {
      const joint = load(new URL('evidence/report.json', import.meta.url)).report.joint;
      emit(makeTally(run, contract, joint));
    } else {
      emit(audit(run, contract, rows));
    }
  } else {
    throw new Error(usage);
  }
} catch (error) {
  if (tally && error.message !== usage)
    console.error('Cannot make tally. Validate the input locally with audit.mjs without --tally.');
  else console.error(error instanceof SyntaxError ? 'Invalid JSON input' : error.message);
  process.exitCode = 1;
}

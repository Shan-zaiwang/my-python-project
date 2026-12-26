import { readFileSync } from 'node:fs';
import { audit, bound, checkContract, example, fromVllm, readContract } from './src/goodput.mjs';

const load = (file) => JSON.parse(readFileSync(file, 'utf8'));
const args = process.argv.slice(2);
const usage =
  'Usage: node audit.mjs [demo | sample A|B | trace FILE | vllm FILE | counts FILE] [--contract FILE] [--rows]';
function flag(name, size) {
  const idx = args.indexOf(name);
  if (idx === -1) return;
  const values = args.splice(idx, size);
  if (values.length !== size) throw new Error(usage);
  return values.at(-1);
}

try {
  const rows = Boolean(flag('--rows', 1));
  const contractPath = flag('--contract', 2);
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
    emit(audit(command === 'vllm' ? fromVllm(input) : input, contract, rows));
  } else {
    throw new Error(usage);
  }
} catch (error) {
  console.error(error instanceof SyntaxError ? 'Invalid JSON input' : error.message);
  process.exitCode = 1;
}

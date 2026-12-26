# Goodput Replay reviewer guide

## Review a result without sharing the log

After the [one-time install](README.md#try-it), an operator can share a small count table with an agent that cannot see the raw requests. Compare the sample tallies for [A](examples/a.tally.json) and [B](examples/b.tally.json). Then run either command locally.

```sh
node replay.mjs review examples/a.tally.json
node replay.mjs review examples/b.tally.json
```

The first prints a JSON decision of `meets` and exits 0. The second prints `misses` and exits 1. Both have exactly the same citation and separate pass counts. Only the distribution across **combinations** of missed limits differs. Failed verification or invalid input exits 2. Diagnostics go to stderr.

To make a tally on the system holding the private data, use the default contract and a [detailed vLLM export](#bring-a-trace) or a native trace. Only share the resulting file if its aggregate counts and duration can be disclosed.

```sh
node audit.mjs vllm my-traces/result.json --tally > result.tally.json
node audit.mjs trace my-traces/native.json --tally > native.tally.json
```

* **Producer** — Each successful row goes into exactly one of eight buckets, from `none` through `ttft+tpot+e2e`. Errors, timeouts and dropped requests have their own counts. No row IDs, paths, prompts, generations or error text enter the tally. Creation uses the bundled contract and citation without installing dependencies.
* **Reviewer** — `review` rebuilds the pack, verifies the receipts and reads the limits over MCP. It checks the citation and limits, reconciles the buckets against the offered count, reconstructs each marginal count, and independently recomputes the decision. A stale decision, mismatched citation or extra field fails closed.
* **Scope** — A tally lets someone check the arithmetic of a claim. A consistent invented table could pass. Neither the tally nor the retrieval receipt authenticates observations, guarantees anonymity, or establishes that two workloads are comparable.

### A Python benchmark host and a separate reviewer

**Pooling the two runs gives 190/200 and hides a miss.** A reviewer who requires every run to pass can check the two results in one Knolo session.

On the benchmark host, copy just [vllm_tally.py](vllm_tally.py). It uses Python 3.10+ and the standard library. The [vLLM writer](https://github.com/vllm-project/vllm/blob/8215411643d993d06e1fbcc9b0806f58b68cdfef/vllm/benchmarks/serve.py#L2576-L2605) with `--save-detailed --append-result` appends one result per line. Try this [two-run synthetic input](examples/two-runs.jsonl) before using a private file.

```sh
python3 -I vllm_tally.py < examples/two-runs.jsonl > counts.jsonl
```

Only transfer `counts.jsonl` if the counts, durations and run order are shareable. On the reviewer's machine, after installing dependencies, run

```sh
node replay.mjs review-series counts.jsonl
```

One run meets the target and the other misses it, so the command exits 1. It verifies the pack once and checks every line against the retrieved contract. Each line is also valid input to `review`. The every-run rule is a reviewer choice. The citation refers to the per-request limits and target. A retrieval receipt alone cannot tell you which run list a reviewer received.

The exporter expects one compact object per line with integer counts and token lengths. A malformed run stops export before any summaries are printed. Keep the input and output files separate. The [cross-checks](test/series.test.mjs) run during `npm test` when Python 3.10+ is on the path.

## Save and inspect a composition

`pin-series` checks the same contract and tally schema as `review-series`. It prints the Knolo composition root on stdout and exits 0 when binding succeeds, even if a run misses its target. Save this value in a trusted place. To keep Knolo's native files as well, supply a new directory. Run these commands where the tools and `counts.jsonl` are available.

```sh
node replay.mjs pin-series counts.jsonl ../run-evidence
node node_modules/@knolo/cli/bin/knolo.mjs compose verify ../run-evidence
node node_modules/@knolo/cli/bin/knolo.mjs attest verify ../run-evidence/attestation.json --composition ../run-evidence
```

The **host** image contains [numeric tables](src/tally.mjs) with the run number, offered count, duration in microseconds, eight mutually exclusive groups of completed requests and three failure counts. Each table has up to 64 runs so the rows and header fit one 80-line Knolo Box chunk. The **contract** member is the unchanged five-card image. The [composition step](src/compose.mjs) checks both images and verifies an unsigned `cited` attestation. This follows Knolo’s [compose and attest guide](https://github.com/HiveForensics-AI/knolo-core/blob/main/docs/guides/compose-packs.md).

A reviewer needs only the count file, the independently retained root and this project. In a later session use `node replay.mjs review-series counts.jsonl YOUR_SAVED_ROOT`, substituting the recorded `sha256-…` value. It rebuilds the composition locally and compares the result before printing a decision. Exit 0 means every run passed, 1 means at least one missed, and 2 indicates invalid input, a different root or a verification failure. Without the root, the command checks the supplied tallies without checking continuity.

The root covers the validated values and their order. Whitespace and JSON key order do not matter. It cannot identify the operator, verify the raw measurements or detect omissions that predate the pin. Knolo's `compose verify` alone checks the files in the directory. Use `review-series` with the saved root to check a fresh count file against the original series.

## What the agent verifies

1. [Rebuild](src/pack.mjs) a V5 image from exactly five public files. The export checks run without overrides. Memory, transcripts and skills have empty input roots.
2. Check the bytes and state root against the [pin](evidence/pin.json), then mount the shipped image through `@knolo/mcp` on stdio. Search for each question and fetch its authorized hit. The contract spans two `knolo_get` pages at the default 1,600-byte limit. The reader follows byte offsets and compares the retrieved text with its source.
3. Run `knolo receipt verify` and `knolo receipt cite` for each shipped redacted query bundle. Match the stored terms and authorized object to the live query. A valid receipt for a different question is insufficient.
4. Read the limits from the retrieved contract and [recompute](src/goodput.mjs) the per-request decisions. The [report](evidence/report.json) keeps the query proofs and the computed results separate.

| MCP query | Card | Portable receipt |
|:--|:--|:--|
| identical histograms goodput | [Witness and contract](cards/joint.md) | [joint](evidence/joint.receipt.json) |
| overlap threshold counts | [Intersection bounds](cards/bounds.md) | [bounds](evidence/bounds.receipt.json) |
| streaming latency clock | [Measurement boundaries](cards/clock.md) | [clock](evidence/clock.receipt.json) |
| failures timeouts offered | [Population and failures](cards/cohort.md) | [cohort](evidence/cohort.receipt.json) |
| scope receipt decision | [What a receipt covers](cards/replay.md) | [replay](evidence/replay.receipt.json) |

```text
files.v5   7fa49461fe1081fbde1a421681066c3a334e0906c89529732521841f4332424b
stateRoot  sha256-95e6fa727ab165ba7cd712d51cd4080620556416bf18efa738643d54dd1ecd79
```

To check one receipt directly or produce a fresh set in a new directory, use the following commands.

```sh
node node_modules/@knolo/cli/bin/knolo.mjs receipt verify evidence/joint.receipt.json --pack evidence/files.v5
node node_modules/@knolo/cli/bin/knolo.mjs receipt cite evidence/joint.receipt.json --pack evidence/files.v5
node replay.mjs record ../new-evidence
```

A fresh run keeps the image pin. New receipt IDs and timestamps change the bundle hashes. A receipt verifies the recorded query and policy decision. The request data, completeness of the measurement, correctness of generated answers and real deployment performance require separate evidence.

## Bring a trace

For a local vLLM run use `vllm bench serve --save-result --save-detailed` with your own benchmark options, then supply the resulting single JSON object. The [vLLM metric definitions](https://docs.vllm.ai/en/v0.35.0/benchmarking/cli/) and [result writer](https://github.com/vllm-project/vllm/blob/8215411643d993d06e1fbcc9b0806f58b68cdfef/vllm/benchmarks/serve.py) describe the conventions.

```sh
node audit.mjs vllm my-traces/result.json
node audit.mjs sample A > sample.json
node audit.mjs trace sample.json --rows
```

The adapter expects seconds in `duration`, `ttfts` and `latencies`, plus `num_prompts`, `completed`, `output_lens` and `errors`. Each array must align with the offered count. An empty error string means success. Optional `failed` and the completion count must agree. Each time is rounded to the nearest microsecond once. Use one streamed text generation per prompt. Unsupported shapes, zero-token successes and missing rows are rejected. The code ignores prompt and response content. Keep raw files private.

For the native format set `offered`, `duration_us` and `requests`. Each request needs a unique string `id` and status `ok`, `error`, `timeout` or `dropped`. Successful rows need integer `ttft_us`, `latency_us` and positive `output_tokens`. Optional `start_us` is measured from the observation start. Duration covers the full run, including drain. One-token replies skip TPOT. P95 uses nearest rank. Timeouts and drops stay in the denominator. Upstream omissions absent from both the log and the declared total cannot be detected.

For aggregate counts only, run `node audit.mjs counts counts.json` on an object such as `{"offered":100,"successful":100,"ttftMet":98,"tpotMet":96,"e2eMet":100}`. For custom limits append `--contract policy.json` with the four integer fields in [the default contract](cards/joint.md). The target is in basis points. Custom results are separate from the pinned demonstration.

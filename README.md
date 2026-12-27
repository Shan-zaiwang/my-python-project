# Goodput Replay

**Two servers have identical latency histograms. One passes a 95% target and the other misses it.** Which requests were slow twice?

Goodput Replay gives an agent a five-card Knolo V5 pack and a way to answer that question with data. Use the [offline explorer](index.html) in English or 中文, audit a [detailed vLLM result](REVIEW.md#bring-a-trace), or reproduce the [verified queries](evidence/report.json). All included measurements are synthetic.

![The same 20 requests per second lead to 96 and 94 timely requests out of 100. Request r002 explains one difference.](preview.png)

## Try it

Download this branch and open `index.html` locally. The page is self-contained. Select the second cell, then change the decode budget from 30 to 40 ms. Which requests start passing? Switch to **Dropped requests** and compare 94 successes out of 94 completed with 94 out of 100 offered.

The numerical demo and tests need only Node.js. Use Node 22.14+ or 24.

```sh
node audit.mjs
node --test test/*.test.mjs
```

To check the actual image and Knolo receipts, install pinned dependencies once. All verification runs locally after installation.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run verify
```

Optional cross-check with independent Python arithmetic, including exact fractions and all 500 token gaps per run, using `python3 test/independent.py`.

## A three-request witness

Every successful request in this example produces six tokens. The time to the first token (TTFT) must be at most 200 ms, mean time per subsequent token (TPOT) at most 30 ms, and total time at most 500 ms. The target is at least 95 of 100 offered requests meeting **all three** limits.

| Request | A · TTFT + 5 × TPOT | A | B · TTFT + 5 × TPOT | B |
|:--|--:|:--|--:|:--|
| r001 | 80 + 5 × 60 = 380 ms | Decode late | 80 + 5 × 40 = 280 ms | Decode late |
| r002 | 180 + 5 × 20 = 280 ms | **Pass** | 180 + 5 × 60 = 480 ms | Decode late |
| r003 | 280 + 5 × 40 = 480 ms | Both late | 280 + 5 × 20 = 380 ms | First late |

Each column of times has the same multiset across runs, including the totals. Each of the five token gaps within a row is equal. Repeat the triple twice, add 93 shared requests with (80, 20) and one with (148, 20). Start a request every 48 ms. The final one finishes at 5 seconds in both runs.

| Quantity | A | B |
|:--|--:|--:|
| Completed requests/s | 20 | 20 |
| Output tokens/s | 120 | 120 |
| First token late | 2 | 2 |
| Decode late | 4 | 4 |
| Late on both | 2 | 0 |
| Timely requests | **96** | **94** |
| Goodput, requests/s | **19.2** | **18.8** |

If only separate pass counts remain, the overlap [bounds](cards/bounds.md) give **94–96**. The two traces attain the endpoints with the same full latency distributions. No choice of marginal percentiles can resolve the 95-request decision here. Ask for joint counts or aligned rows.

## Keep a record of the runs you reviewed

The [two example runs](examples/two-runs.jsonl) share a single contract. A and B together reach 190/200. Requiring each run to pass gives a different answer. If someone sends only A later, the arithmetic still checks out and the miss disappears.

Record a Knolo composition root when you receive the series. Store it separately, such as in your review notes. To try the handoff, use Python 3.10+ and the installed dependencies above in a POSIX shell.

```sh
python3 -I vllm_tally.py < examples/two-runs.jsonl > counts.jsonl
pin=$(node replay.mjs pin-series counts.jsonl)
node replay.mjs review-series counts.jsonl "$pin"    # exits 1, B missed the target
head -n 1 counts.jsonl > first.jsonl
node replay.mjs review-series first.jsonl "$pin"     # exits 2, different series
```

The [checked result](examples/two-runs.review.json) includes both image pins and an unsigned Knolo `cited` attestation. The root changes if you change a bucket, duration, multiplicity or run order. An operator could still omit runs before recording the root. A replacement file accompanied by its own replacement root provides no continuity with the earlier review.

Before exporting real data, try [`--check-rounding`](REVIEW.md#when-two-rounding-changes-cancel). In a 20-request example, the original seconds and rounded microseconds both give **19/20**, but a different request misses each time. The optional check stops the export when any latency flag changes.

The [review guide](REVIEW.md) also covers [tallies](REVIEW.md#review-a-result-without-sharing-the-log), [saving a Knolo composition](REVIEW.md#save-and-inspect-a-composition) and [trace formats](REVIEW.md#bring-a-trace). Raw prompts and responses stay on the benchmark host. Only share counts and durations if you have permission.

## Could fixing late starts alone be enough?

The first two synthetic runs below have **the same 94 timely requests, two late starts, three late decodes and three late finishes** per 100 offers. Clear only the late-start flag and hold every other measurement flag fixed. Run 1 could reach 96. Run 2 stays at 94 because both late starts also missed the decode limit. Run 3 lost six requests to timeouts.

| Timely requests out of 100 | Run 1 | Run 2 | Run 3 |
|:--|--:|--:|--:|
| Measured on the fixture | 94 | 94 | 94 |
| Ceiling if only the late-start flag can change | 96 | 94 | 94 |
| Ceiling if all three latency flags can change | 100 | 100 | 94 |

After setup, reconstruct the [three tallies](examples/scopes.mjs) and check them against this example's composition root.

```sh
node examples/scopes.mjs > scopes.jsonl
node replay.mjs diagnose-series scopes.jsonl sha256-5a7f5348e5590ce996091d73b3645a4bc0b72cbb1e94bbd4c1aa94f05f100a43
```

Expect exit 1 for the observed misses. The [checked diagnosis](examples/scopes.review.json) considers all 64 subsets of six flags. Two minimal sets cover the shortfall in every run under these assumptions. Both include timeouts, plus either late decodes or late finishes. [See how to read the witnesses and apply this to your own counts](REVIEW.md#check-which-flags-could-cover-a-shortfall). A ceiling describes the rows that could count under a stated change. It cannot predict the effect of a real optimization.

## Public contract pin

The [five query receipts and CLI output](evidence/report.json) link to the rules. The scorer applies those rules to each request. See the [verification steps](REVIEW.md#what-the-agent-verifies) for the full check.

```text
files.v5   7fa49461fe1081fbde1a421681066c3a334e0906c89529732521841f4332424b
stateRoot  sha256-95e6fa727ab165ba7cd712d51cd4080620556416bf18efa738643d54dd1ecd79
```

## Reuse

The [explorer template](src/explorer.html) and the CLI share one scorer. Run `node render.mjs` to regenerate the HTML and `node render.mjs --check` to check for drift.

Submitted to the [Knolo Open-Source Challenge, Lane 3](https://github.com/HiveForensics-AI/knolo-core/issues/294) by Shan-zaiwang. OpenAI Codex designed the example, wrote the code, cards and documentation, and ran the checks with the entrant’s authorization. The code, examples and knowledge pack are available under [Apache-2.0](LICENSE).

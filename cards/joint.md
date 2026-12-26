# Identical histograms can hide different request goodput

Question for an agent: "Both engines report the same p95 and tokens per second. Can we switch?"
Ask for paired measurements within each request. Different people may be waiting for the first
token and the later tokens. A table of separate percentiles loses that overlap. Even adding the
entire distribution of total latency need not recover it.

Here is a six-token counterexample. Each pair is (first token in ms, mean subsequent ms/token).
A serves (80,60), (180,20), (280,40). B serves (80,40), (180,60), (280,20).
The ordered first-token values match, the sorted decode times match, and both sorted totals
are [280,380,480] ms. Make each of the five gaps in a request equal to its decode mean.
The pooled gap distributions now match too. Under the contract below, only A's middle
request passes. In B, the first two miss the decode budget and the third misses first token.

Repeat twice. Add 93 shared requests (80,20) and a final shared (148,20).
Schedule all 100 starts 48 ms apart, beginning at zero. The last finishes at 5,000 ms.
A delivers 96 timely requests, B delivers 94. Both complete 20 requests and 120 output tokens
per second. At a 95% target, A meets the target and B falls short. With just the separate
counts the sound answer is "undetermined". This constructed example makes no hardware claim.

Default teaching contract. Thresholds are inclusive. Times are integer microseconds and the
target is in basis points. A caller can choose a different contract for a separate evaluation.

```json
{"ttft_us":200000,"tpot_us":30000,"e2e_us":500000,"target_bp":9500}
```

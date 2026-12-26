# Keep failures and timeouts in the offered denominator

For a fixed replay declare the full count and elapsed observation time, including the final drain.
Let G count completed requests meeting every latency budget. Report G / offered as attainment,
G / seconds as request goodput and successes / seconds as completion throughput. Keep failed,
dropped and timed-out requests in the offered count with no latency pass. Include zero successful
requests. Exclude a run with missing records until the offered manifest can be reconciled.

A candidate that drops the six slow requests may advertise 94/94 among survivors. It still served
only 94/100 within budget. An upstream drop invisible to the input cannot be recovered by a tool.
Report the boundary. A completed response does not by itself establish task correctness.

Before attributing a difference, match the hardware, model revision, decoding policy, prompt
and output mix, arrival process, concurrency limits, clock boundaries and warm-up policy.
Check quality separately. Inspect repeated seeds before extrapolating. A fast window or a
threshold-crossing example alone says nothing about sustainable capacity.

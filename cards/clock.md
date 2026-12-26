# Measure streaming latency on one client clock

Use one client clock per request. Let F be elapsed time to the first nonempty token, L elapsed
time to completion and T the number of output tokens. Keep one row per offered request.
On a success require T >= 1 and 0 <= F <= L. Reject incoherent rows. Check first-token and
end-to-end limits against F and L. When T > 1 compare L-F <= (T-1) times the decode limit.
This avoids rounding time per output token (TPOT) before deciding. At T=1 there is no
subsequent token. Skip that check and exclude the request from the TPOT distribution.

An average hides stalls. Delivery can batch tokens, so a stream chunk need not be a token.
A pooled inter-chunk gap percentile answers a different question. Without actual gaps, do not
infer the worst stall from TPOT. If a client includes teardown in L, label that boundary.
To include queueing before send, measure it separately and state the clock origin.

For the saved-result adapter, client latency and TTFT are in seconds. Convert each timestamp
duration to the nearest microsecond once. Report the rounding policy on boundary cases.
Reference for the metric convention: https://docs.vllm.ai/en/v0.35.0/benchmarking/cli/

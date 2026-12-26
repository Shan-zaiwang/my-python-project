# Bound the overlap from separate threshold counts

When the report lost row identity, do not match independently sorted columns. Ask how many
successful requests passed each limit on the same cohort. Let N be the offered count, S the
successful count and a, b, c the counts meeting first-token, decode and end-to-end limits
among successes. Count a one-token success as passing the decode gate.

The number meeting all three is at least max(0, a+b+c-2S) and at most min(a,b,c).
The upper bound follows by containment. For the lower bound, at most (S-a)+(S-b)+(S-c)
successful requests can miss any gate. Subtract that from S, allowing for zero.

Compare these counts to ceil(N * target_bp / 10000). If the lower bound reaches the target,
the count is sufficient. If the upper bound misses it, it is insufficient. Otherwise request
the joint rows or the intersection count. Never multiply pass rates without a model of dependence.

For S=N=100 and (a,b,c)=(98,96,100), the interval is [94,96]. The companion six-token
construction reaches both endpoints while preserving every latency histogram. Additional
constraints can narrow the interval in other datasets. A handful of rounded percentiles
generally does not even supply a, b and c.

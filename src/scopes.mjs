// Only feed validated, mutually exclusive counts to this calculation.
// A scope is a set of flags that may change. All other flags stay as recorded.
// For each scope keep one run proving insufficiency, if one exists.
export function scopeReview(limits, failures) {
  const labels = [...limits, ...failures];
  const names = (mask) => labels.filter((_, i) => mask & (1 << i));
  const size = 1 << labels.length;
  const latency = (1 << limits.length) - 1;
  const blocked = Array(size).fill(null);
  const current = new Float64Array(size);
  const ceilings = [];

  function observe(run, row, { good, required }) {
    // The empty subset contains the requests already meeting every limit.
    // Each non-completion occupies exactly one separate slot.
    current.fill(0);
    for (let k = 0; k <= latency; k++) {
      current[k] = row.completedByMiss[names(k).join('+') || 'none'];
    }
    failures.forEach((key, i) => {
      current[1 << (limits.length + i)] = row.failures[key];
    });
    // Sum over subsets. A joint TTFT + TPOT miss contributes only to scopes
    // containing both flags. These integer sums never exceed the offered count.
    for (let bit = 1; bit < size; bit *= 2) {
      for (let scope = 0; scope < size; scope++) {
        if (scope & bit) current[scope] += current[scope ^ bit];
      }
    }
    ceilings.push({
      run,
      good,
      required,
      oneFlag: Object.fromEntries(labels.map((name, i) => [name, current[1 << i]])),
      latencyOnly: current[latency],
    });
    for (let scope = 0; scope < size; scope++) {
      if (current[scope] < required && !blocked[scope]) {
        blocked[scope] = {
          run,
          good,
          best: current[scope],
          required,
          shortBy: required - current[scope],
        };
      }
    }
  }

  function finish() {
    const minimal = [];
    for (let scope = 0; scope < size; scope++) {
      if (blocked[scope]) continue;
      const proof = [];
      for (let i = 0; i < labels.length; i++) {
        if (!(scope & (1 << i))) continue;
        const witness = blocked[scope ^ (1 << i)];
        if (!witness) break;
        proof.push({ without: labels[i], ...witness });
      }
      // Feasibility can only increase when more flags are allowed to change.
      // Thus all immediate deletions failing proves inclusion minimality.
      const flags = names(scope);
      if (proof.length === flags.length) minimal.push({ flags, proof });
    }
    return {
      assumption:
        'Count rows only if every miss is in scope. Selected losses become timely completions. All other flags and targets stay fixed.',
      testedScopes: size,
      ceilings,
      singleFlagBlockers: Object.fromEntries(labels.map((name, i) => [name, blocked[1 << i]])),
      latencyOnlyBlocker: blocked[latency],
      minimal,
    };
  }
  return { observe, finish };
}

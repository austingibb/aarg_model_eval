export function percentile(values, p) {
  const xs = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (!xs.length) return null;
  if (xs.length === 1) return xs[0];
  const index = (xs.length - 1) * p;
  const lo = Math.floor(index), hi = Math.ceil(index);
  return xs[lo] + (xs[hi] - xs[lo]) * (index - lo);
}

export function roundSummary(values) {
  const xs = values.filter(Number.isFinite);
  if (!xs.length) return { count: 0, average: null, median: null, p25: null, p75: null, max: null };
  return {
    count: xs.length,
    average: xs.reduce((a, b) => a + b, 0) / xs.length,
    median: percentile(xs, .5),
    p25: percentile(xs, .25),
    p75: percentile(xs, .75),
    max: Math.max(...xs)
  };
}

export function balatroProgress(attempts, active, planned) {
  const finished = attempts.filter(x => Number.isFinite(x.final_round));
  const completed = finished.length;
  return {
    attempts,
    completed,
    wins: finished.filter(x => x.run_won).length,
    rounds: roundSummary(finished.map(x => x.final_round)),
    planned,
    currentRun: active ? Math.min(completed + 1, planned || completed + 1) : Math.min(completed, planned || completed),
    active: active || null
  };
}

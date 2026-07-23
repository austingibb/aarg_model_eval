import test from "node:test";
import assert from "node:assert/strict";
import { balatroProgress, percentile, roundSummary } from "./metrics.js";

test("percentiles use linear interpolation", () => {
  assert.equal(percentile([], .5), null);
  assert.equal(percentile([7], .25), 7);
  assert.equal(percentile([1, 2, 7, 10], .25), 1.75);
  assert.equal(percentile([1, 2, 7, 10], .75), 7.75);
});

test("round summary ignores invalid and active values", () => {
  assert.deepEqual(roundSummary([1, 3, null, NaN]), {
    count: 2, average: 2, median: 2, p25: 1.5, p75: 2.5, max: 3
  });
});

test("terminal Balatro attempts count even when run_completed is false", () => {
  const attempts=[
    { run_completed:false, run_won:false, final_round:15, finish_reason:"consecutive_error_calls" }
  ];
  const active={ round:1, seed:"B4R8T6Y" };
  assert.deepEqual(balatroProgress(attempts,active,5),{
    attempts,
    completed:1,
    wins:0,
    rounds:{ count:1, average:15, median:15, p25:15, p75:15, max:15 },
    planned:5,
    currentRun:2,
    active
  });
});

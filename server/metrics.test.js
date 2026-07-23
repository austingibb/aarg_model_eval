import test from "node:test";
import assert from "node:assert/strict";
import { percentile, roundSummary } from "./metrics.js";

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

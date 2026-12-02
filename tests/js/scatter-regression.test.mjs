import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget } from "./load-widget.mjs";

const { math, validate, defaults } = loadWidget("scatter-regression");
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("perfect line: slope 2, intercept 0, R2 = 1", () => {
  const f = math.linearFit([[1, 2], [2, 4], [3, 6]]);
  near(f.a, 2);
  near(f.b, 0);
  near(f.r2, 1);
  near(f.sse, 0);
});

test("hand-computed fit on four points", () => {
  // x̄ = 1.5, ȳ = 2.75, Sxx = 5, Sxy = 5.5, SST = 8.75
  const f = math.linearFit([[0, 1], [1, 3], [2, 2], [3, 5]]);
  near(f.a, 1.1);
  near(f.b, 1.1);
  near(f.sst, 8.75);
  near(f.sse, 2.7);
  near(f.r2, 6.05 / 8.75);
  near(f.r2, 1 - f.sse / f.sst);
  near(f.r2, f.r * f.r);
  near(f.residuals[0], -0.1);
  near(f.residuals[2], -1.3);
});

test("residuals sum to zero and SSE is their sum of squares", () => {
  const f = math.linearFit([[1, 3], [2, 1], [4, 8], [5, 4], [9, 12]]);
  near(f.residuals.reduce((s, r) => s + r, 0), 0);
  near(f.residuals.reduce((s, r) => s + r * r, 0), f.sse);
});

test("moving a point refits the line (outlier drags the slope)", () => {
  const pts = [[1, 1], [2, 2], [3, 3], [4, 4]];
  const before = math.linearFit(pts);
  const after = math.linearFit([[1, 1], [2, 2], [3, 3], [4, 10]]);
  near(before.r2, 1);
  assert.ok(after.a > before.a);
  assert.ok(after.r2 < 1);
});

test("constant y: slope 0, R2 defined as 1 when SST = 0", () => {
  const f = math.linearFit([[1, 5], [2, 5], [3, 5]]);
  near(f.a, 0);
  near(f.r2, 1);
});

test("all x equal: slope undefined (NaN), no throw", () => {
  const f = math.linearFit([[2, 1], [2, 4]]);
  assert.ok(Number.isNaN(f.a));
});

test("niceDomain pads and covers the data", () => {
  const [lo, hi] = math.niceDomain([3, 7, 12]);
  assert.ok(lo <= 3 && hi >= 12);
});

test("validate rejects bad params", () => {
  assert.throws(() => validate({ ...defaults, points: [[1, 1]] }), /scatter-regression/);
  assert.throws(() => validate({ ...defaults, points: [[1, 1], [1, 2]] }), /scatter-regression/); // no x variance
  assert.throws(() => validate({ ...defaults, points: [[1, 1], [2, "a"]] }), /scatter-regression/);
});

test("sse(points, a, b) of the least-squares line equals linearFit().sse; the flat mean line has SSE = SST", () => {
  const pts = [[0, 1], [1, 3], [2, 2], [3, 5]];
  const f = math.linearFit(pts);
  near(math.sse(pts, f.a, f.b), f.sse);
  near(math.sse(pts, 0, 2.75), f.sst);
  // least squares really is the minimum: nudging the slope increases the SSE
  assert.ok(math.sse(pts, f.a + 0.1, f.b) > f.sse);
  assert.ok(math.sse(pts, f.a, f.b - 0.1) > f.sse);
});

test("UI strings follow lang (fr: n/d for an undefined number)", () => {
  const { math } = loadWidget("scatter-regression");
  assert.equal(math.strings("fr").na, "n/d");
  assert.equal(math.strings("en").na, "n/a");
});

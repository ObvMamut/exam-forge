import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget } from "./load-widget.mjs";

const { math, validate, defaults } = loadWidget("boxplot");
// values from the vm context have a foreign Array prototype: compare as plain JSON
const eq = (a, b) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b);
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("quantile matches numpy default (linear interpolation, method 7)", () => {
  // numpy.percentile([1,2,3,4], [25, 50, 75]) -> [1.75, 2.5, 3.25]
  const s = [1, 2, 3, 4];
  near(math.quantile(s, 0.25), 1.75);
  near(math.quantile(s, 0.5), 2.5);
  near(math.quantile(s, 0.75), 3.25);
  near(math.quantile(s, 0), 1);
  near(math.quantile(s, 1), 4);
});

test("fiveNumber with Tukey fences (1.5 IQR) and an outlier", () => {
  const f = math.fiveNumber([100, 1, 2, 3, 4, 5, 6, 7, 8, 9]); // unsorted on purpose
  near(f.q1, 3.25);
  near(f.median, 5.5);
  near(f.q3, 7.75);
  near(f.iqr, 4.5);
  near(f.lowerFence, -3.5);
  near(f.upperFence, 14.5);
  assert.equal(f.whiskerLow, 1);
  assert.equal(f.whiskerHigh, 9);
  eq(f.outliers, [100]);
  assert.equal(f.min, 1);
  assert.equal(f.max, 100);
});

test("fiveNumber does not mutate its input", () => {
  const v = [3, 1, 2];
  math.fiveNumber(v);
  eq(v, [3, 1, 2]);
});

test("single value and no outliers", () => {
  const f = math.fiveNumber([5]);
  assert.equal(f.median, 5);
  assert.equal(f.iqr, 0);
  eq(f.outliers, []);
});

test("whiskers stop at the most extreme point inside the fences", () => {
  const f = math.fiveNumber([-30, 10, 11, 12, 13, 14, 15]);
  eq(f.outliers, [-30]);
  assert.equal(f.whiskerLow, 10);
  assert.equal(f.whiskerHigh, 15);
});

test("validate rejects bad params", () => {
  assert.throws(() => validate({ ...defaults, groups: [] }), /boxplot/);
  assert.throws(() => validate({ ...defaults, groups: [{ label: "a", values: [] }] }), /boxplot/);
  assert.throws(() => validate({ ...defaults, groups: [{ label: "a", values: [1, NaN] }] }), /boxplot/);
});

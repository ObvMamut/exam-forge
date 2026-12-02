import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("cross-validation");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);
const sorted = (a) => Array.from(a).sort((x, y) => x - y);

test("sidecar matches defaults", () => {
  for (const k of loadMeta("cross-validation").required) assert.ok(k in w.defaults);
});

test("holdout split respects the proportion p and partitions the data", () => {
  const s = m.holdoutSplit(40, 0.7, m.mulberry32(1));
  assert.equal(s.train.length, 28);
  assert.equal(s.test.length, 12);
  assert.deepEqual(sorted([...s.train, ...s.test]), Array.from({ length: 40 }, (_, i) => i));
  const odd = m.holdoutSplit(11, 0.5, m.mulberry32(1));
  assert.equal(odd.train.length + odd.test.length, 11);
  // never an empty side
  assert.equal(m.holdoutSplit(10, 0.999, m.mulberry32(1)).test.length, 1);
  assert.equal(m.holdoutSplit(10, 0.001, m.mulberry32(1)).train.length, 1);
});

test("different seeds give different splits, same seed the same", () => {
  const a = m.holdoutSplit(30, 0.5, m.mulberry32(1)).test;
  const b = m.holdoutSplit(30, 0.5, m.mulberry32(1)).test;
  const c = m.holdoutSplit(30, 0.5, m.mulberry32(2)).test;
  assert.deepEqual(Array.from(a), Array.from(b));
  assert.notDeepEqual(Array.from(a), Array.from(c));
});

test("k-fold: each point is tested exactly once, fold sizes differ by at most 1", () => {
  const folds = m.kfoldSplits(23, 5, m.mulberry32(3));
  assert.equal(folds.length, 5);
  const all = folds.flatMap((f) => Array.from(f.test));
  assert.deepEqual(sorted(all), Array.from({ length: 23 }, (_, i) => i));
  const sizes = folds.map((f) => f.test.length);
  assert.ok(Math.max(...sizes) - Math.min(...sizes) <= 1);
  for (const f of folds) {
    assert.equal(f.train.length + f.test.length, 23);
    assert.ok(f.train.every((i) => !f.test.includes(i)));
  }
});

test("kNN classifier", () => {
  const X = [[0, 0], [0, 1], [5, 5], [5, 6]];
  const Y = [0, 0, 1, 1];
  assert.equal(m.knnPredict(X, Y, [0.2, 0.3], 1), 0);
  assert.equal(m.knnPredict(X, Y, [4.9, 5.2], 3), 1);
  assert.equal(m.errorRate([0, 1, 1, 0], [0, 1, 0, 0]), 0.25);
});

test("1-NN has zero training error but positive test error on overlapping classes", () => {
  const d = m.makeData(60, 8);
  let trainErrs = 0, testErrs = 0;
  for (let r = 0; r < 20; r++) {
    const s = m.holdoutSplit(60, 0.7, m.mulberry32(100 + r));
    const e = m.evaluate(d, s, 1);
    trainErrs += e.trainErr;
    testErrs += e.testErr;
  }
  assert.equal(trainErrs, 0);
  assert.ok(testErrs / 20 > 0.03, `mean test err ${testErrs / 20}`);
});

test("evaluate reports sizes and errors in [0,1]", () => {
  const d = m.makeData(40, 3);
  const e = m.evaluate(d, m.holdoutSplit(40, 0.5, m.mulberry32(1)), 3);
  assert.ok(e.testErr >= 0 && e.testErr <= 1);
  assert.equal(e.pred.length, 20);
  close(e.testErr, m.errorRate(e.pred, Array.from(m.holdoutSplit(40, 0.5, m.mulberry32(1)).test, (i) => d.y[i])));
});

test("mean and sd", () => {
  close(m.mean([1, 2, 3, 4]), 2.5);
  close(m.sd([1, 2, 3, 4]), Math.sqrt(5 / 3));
  assert.equal(m.sd([5]), 0);
});

test("validate", () => {
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /cross-validation/);
  assert.throws(() => w.validate({ ...w.defaults, p: 1 }), /cross-validation/);
  assert.throws(() => w.validate({ ...w.defaults, p: 0 }), /cross-validation/);
  assert.throws(() => w.validate({ ...w.defaults, mode: "loo" }), /cross-validation/);
  assert.throws(() => w.validate({ ...w.defaults, folds: 1 }), /cross-validation/);
});

import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("logistic-threshold");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("sidecar matches defaults", () => {
  for (const k of loadMeta("logistic-threshold").required) assert.ok(k in w.defaults);
});

test("logistic values and stability", () => {
  close(m.logistic(0), 0.5);
  close(m.logistic(2), 1 / (1 + Math.exp(-2)));
  close(m.logistic(-3) + m.logistic(3), 1);
  assert.equal(m.logistic(1000), 1);
  assert.equal(m.logistic(-1000), 0);
});

test("decision boundary is x = -a/b where pi = 1/2", () => {
  close(m.boundary(-4, 2), 2);
  close(m.prob(-4, 2, m.boundary(-4, 2)), 0.5);
  close(m.boundary(3, -1.5), 2);
  assert.equal(m.boundary(1, 0), null);
});

test("general threshold t shifts the boundary to (logit(t) - a)/b", () => {
  const x = m.boundary(-4, 2, 0.8);
  close(x, (Math.log(4) + 4) / 2);
  close(m.prob(-4, 2, x), 0.8);
});

test("predict and error rate", () => {
  assert.equal(m.predict(0, 1, 1), 1);
  assert.equal(m.predict(0, 1, -1), 0);
  close(m.errorRate(0, 1, [-1, 1, 2], [0, 1, 0]), 1 / 3);
  close(m.errorRate(0, 1, [-1, 1, 2], [0, 1, 1]), 0);
  close(m.errorRate(0, 1, [-1, 1, 2], [0, 1, 1], 0.9), 2 / 3);
});

test("log-likelihood is maximal near the generating parameters", () => {
  const d = m.makeData(400, -8, 1.6, 0, 10, 4);
  const at = (a, b) => m.logLik(a, b, d.x, d.y);
  assert.ok(at(-8, 1.6) > at(-3, 0.6));
  assert.ok(at(-8, 1.6) > at(-8, 0.4));
  assert.ok(at(-8, 1.6) > at(-2, 1.6));
});

test("maximum-likelihood fit recovers the generating parameters", () => {
  const d = m.makeData(4000, -8, 1.6, 0, 10, 12);
  const f = m.fit(d.x, d.y);
  assert.ok(Math.abs(f.a - -8) < 0.8, `a ${f.a}`);
  assert.ok(Math.abs(f.b - 1.6) < 0.16, `b ${f.b}`);
  assert.ok(m.logLik(f.a, f.b, d.x, d.y) >= m.logLik(-8, 1.6, d.x, d.y) - 1e-6);
  assert.ok(Math.abs(m.boundary(f.a, f.b) - 5) < 0.3);
});

test("makeData is reproducible, in range, and labels follow the model", () => {
  const d1 = m.makeData(50, -8, 1.6, 0, 10, 2);
  const d2 = m.makeData(50, -8, 1.6, 0, 10, 2);
  assert.deepEqual(Array.from(d1.x), Array.from(d2.x));
  assert.deepEqual(Array.from(d1.y), Array.from(d2.y));
  assert.ok(d1.x.every((v) => v >= 0 && v <= 10));
  assert.ok(d1.y.every((v) => v === 0 || v === 1));
  const big = m.makeData(3000, -8, 1.6, 0, 10, 2);
  // far left is almost all class 0, far right almost all class 1
  const left = big.y.filter((_, i) => big.x[i] < 2);
  const right = big.y.filter((_, i) => big.x[i] > 8);
  assert.ok(left.reduce((s, v) => s + v, 0) / left.length < 0.05);
  assert.ok(right.reduce((s, v) => s + v, 0) / right.length > 0.95);
});

test("validate", () => {
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /logistic-threshold/);
  assert.throws(() => w.validate({ ...w.defaults, a: "x" }), /logistic-threshold/);
  assert.throws(() => w.validate({ ...w.defaults, threshold: 1 }), /logistic-threshold/);
});

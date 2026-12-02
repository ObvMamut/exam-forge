import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("monte-carlo");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("sidecar matches defaults", () => {
  for (const k of loadMeta("monte-carlo").required) assert.ok(k in w.defaults);
});

test("g(u) = sqrt(1-u^2) integrates to pi/4", () => {
  close(m.g("quarter-circle", 0.6), 0.8);
  close(m.exact("quarter-circle"), Math.PI / 4);
  for (const name of Object.keys(m.FUNCTIONS)) {
    close(m.simpson((u) => m.g(name, u), 0, 1, 2000), m.exact(name), 1e-5);
  }
});

test("running statistics match the batch mean and sample sd", () => {
  const s = m.runningStats([1, 2, 3, 4]);
  close(s.mean[3], 2.5);
  close(s.sd[3], Math.sqrt(5 / 3));
  close(s.half[3], (1.96 * Math.sqrt(5 / 3)) / 2);
  close(s.mean[0], 1);
  assert.equal(s.half[0], Infinity); // one point: no spread estimate yet
});

test("hit-or-miss darts estimate theta; the band shrinks like 1/sqrt(n)", () => {
  const rng = m.mulberry32(5);
  const darts = m.throwDarts("quarter-circle", 20000, rng);
  assert.equal(darts.u.length, 20000);
  const s = m.runningStats(darts.hit);
  const est = s.mean[19999];
  assert.ok(Math.abs(est - Math.PI / 4) < 4 * s.half[19999] / 1.96, `${est}`);
  assert.ok(Math.abs(est - Math.PI / 4) < 0.02);
  const ratio = s.half[19999] / s.half[4999];
  assert.ok(Math.abs(ratio - 0.5) < 0.05, `ratio ${ratio}`);
});

test("hit-or-miss variance is theta(1-theta)", () => {
  const darts = m.throwDarts("quarter-circle", 20000, m.mulberry32(9));
  const s = m.runningStats(darts.hit);
  const p = s.mean[19999];
  close(s.sd[19999] * s.sd[19999], p * (1 - p), 1e-3);
});

test("mean-of-g estimator is also consistent and has smaller variance", () => {
  const darts = m.throwDarts("quarter-circle", 20000, m.mulberry32(5));
  const sMean = m.runningStats(darts.gu);
  assert.ok(Math.abs(sMean.mean[19999] - Math.PI / 4) < 0.01);
  const sHit = m.runningStats(darts.hit);
  assert.ok(sMean.sd[19999] < sHit.sd[19999]);
});

test("validate", () => {
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /monte-carlo/);
  assert.throws(() => w.validate({ ...w.defaults, fn: "nope" }), /monte-carlo/);
  assert.throws(() => w.validate({ ...w.defaults, nMax: 5 }), /monte-carlo/);
});

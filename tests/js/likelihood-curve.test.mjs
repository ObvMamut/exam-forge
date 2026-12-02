import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("likelihood-curve");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("sidecar matches defaults", () => {
  for (const k of loadMeta("likelihood-curve").required) assert.ok(k in w.defaults);
});

test("Bernoulli log-likelihood and MLE", () => {
  const x = [1, 0, 1, 1];
  close(m.logLik("bernoulli", x, 0.5), 4 * Math.log(0.5));
  close(m.logLik("bernoulli", x, 0.75), 3 * Math.log(0.75) + Math.log(0.25));
  close(m.mle("bernoulli", x), 0.75);
});

test("Poisson log-likelihood keeps the log-factorial constant", () => {
  const x = [2, 0, 3];
  close(m.logLik("poisson", x, 2), 5 * Math.log(2) - 6 - Math.log(2) - Math.log(6));
  close(m.mle("poisson", x), 5 / 3);
});

test("normal-mean log-likelihood (sigma = 1)", () => {
  const x = [1, 2, 3];
  close(m.logLik("normal", x, 2), -1.5 * Math.log(2 * Math.PI) - 1);
  close(m.mle("normal", x), 2);
});

test("the MLE is the argmax of the curve for every family", () => {
  for (const fam of ["bernoulli", "poisson", "normal"]) {
    const theta = fam === "bernoulli" ? 0.3 : 2;
    const x = m.sample(fam, theta, 60, m.mulberry32(7));
    const [lo, hi] = m.thetaRange(fam, theta);
    const mle = m.mle(fam, x);
    const best = m.logLik(fam, x, mle);
    for (let i = 0; i <= 200; i++) {
      const t = lo + ((hi - lo) * i) / 200;
      assert.ok(m.logLik(fam, x, t) <= best + 1e-9, `${fam} at ${t}`);
    }
  }
});

test("samples are reproducible and unbiased-ish", () => {
  const a = m.sample("bernoulli", 0.3, 5, m.mulberry32(3));
  const b = m.sample("bernoulli", 0.3, 5, m.mulberry32(3));
  assert.deepEqual(Array.from(a), Array.from(b));
  const big = m.sample("bernoulli", 0.3, 4000, m.mulberry32(1));
  assert.ok(Math.abs(m.mle("bernoulli", big) - 0.3) < 0.04);
  const pois = m.sample("poisson", 2, 4000, m.mulberry32(1));
  assert.ok(Math.abs(m.mle("poisson", pois) - 2) < 0.1);
  const nor = m.sample("normal", 1.5, 4000, m.mulberry32(1));
  assert.ok(Math.abs(m.mle("normal", nor) - 1.5) < 0.1);
});

test("the support interval narrows as n grows (curve sharpens)", () => {
  for (const fam of ["bernoulli", "poisson", "normal"]) {
    const theta = fam === "bernoulli" ? 0.4 : 2;
    const x = m.sample(fam, theta, 200, m.mulberry32(11));
    const [lo, hi] = m.thetaRange(fam, theta);
    const w10 = m.supportInterval(fam, x.slice(0, 10), lo, hi);
    const w200 = m.supportInterval(fam, x, lo, hi);
    assert.ok(w200[1] - w200[0] < (w10[1] - w10[0]) / 2, fam);
    const mle = m.mle(fam, x);
    assert.ok(w200[0] <= mle && mle <= w200[1]);
  }
});

test("validate", () => {
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /likelihood-curve/);
  assert.throws(() => w.validate({ ...w.defaults, family: "cauchy" }), /likelihood-curve/);
  assert.throws(() => w.validate({ ...w.defaults, n: 0 }), /likelihood-curve/);
  assert.throws(() => w.validate({ ...w.defaults, n: w.defaults.nMax + 1 }), /likelihood-curve/);
});

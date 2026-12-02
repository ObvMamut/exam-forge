import test from "node:test";
import assert from "node:assert/strict";

// arrays built inside the vm context have another realm's prototypes: compare via JSON
const plain = v => JSON.parse(JSON.stringify(v));
const same = (a, b) => assert.deepEqual(plain(a), plain(b));
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("pdf-cdf-quantile");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test("erf against known values", () => {
  close(m.erf(0), 0, 1e-6);
  close(m.erf(1), 0.8427007929, 2e-7);
  close(m.erf(-1), -0.8427007929, 2e-7);
  close(m.erf(2), 0.9953222650, 2e-7);
  close(m.erf(6), 1, 1e-9);
});

test("normal cdf: Phi(1.96) ~ 0.975, symmetry, standard values", () => {
  const P = { mu: 0, sigma: 1 };
  close(m.cdf("normal", P, 1.96), 0.975, 1e-4);
  close(m.cdf("normal", P, 0), 0.5, 1e-7);
  close(m.cdf("normal", P, 1), 0.8413447, 1e-6);
  close(m.cdf("normal", P, -1.5) + m.cdf("normal", P, 1.5), 1, 1e-7);
  close(m.cdf("normal", { mu: 10, sigma: 2 }, 14), m.cdf("normal", P, 2), 1e-12);
});

test("normal pdf", () => {
  close(m.pdf("normal", { mu: 0, sigma: 1 }, 0), 1 / Math.sqrt(2 * Math.PI));
  close(m.pdf("normal", { mu: 3, sigma: 2 }, 3), 1 / (2 * Math.sqrt(2 * Math.PI)));
});

test("exponential pdf / cdf / quantile", () => {
  const P = { lambda: 2 };
  close(m.pdf("exponential", P, 0), 2);
  close(m.pdf("exponential", P, -1), 0);
  close(m.cdf("exponential", P, 1), 1 - Math.exp(-2));
  close(m.cdf("exponential", P, -3), 0);
  close(m.quantile("exponential", P, 0.5), Math.LN2 / 2);
});

test("uniform pdf / cdf / quantile", () => {
  const P = { a: 2, b: 6 };
  close(m.pdf("uniform", P, 3), 0.25);
  close(m.pdf("uniform", P, 7), 0);
  close(m.cdf("uniform", P, 3), 0.25);
  close(m.cdf("uniform", P, 1), 0);
  close(m.cdf("uniform", P, 9), 1);
  close(m.quantile("uniform", P, 0.75), 5);
});

test("normal quantile: z_0.975 ~ 1.96 and round trip", () => {
  const P = { mu: 0, sigma: 1 };
  close(m.quantile("normal", P, 0.975), 1.959964, 1e-4);
  close(m.quantile("normal", P, 0.5), 0, 1e-8);
  for (const p of [0.001, 0.1, 0.5, 0.9, 0.999])
    close(m.cdf("normal", { mu: 1, sigma: 3 }, m.quantile("normal", { mu: 1, sigma: 3 }, p)), p, 1e-9);
});

test("pdf integrates to the cdf difference (numerical check)", () => {
  for (const [d, P, lo, hi] of [
    ["normal", { mu: 1, sigma: 2 }, -2, 3],
    ["exponential", { lambda: 1.5 }, 0.2, 2],
    ["uniform", { a: 0, b: 4 }, 1, 3],
  ]) {
    const n = 4000; let s = 0;
    for (let i = 0; i < n; i++) s += m.pdf(d, P, lo + (i + 0.5) * (hi - lo) / n) * (hi - lo) / n;
    close(s, m.cdf(d, P, hi) - m.cdf(d, P, lo), 1e-6);
  }
});

test("support and plotting range", () => {
  const r = m.plotRange("normal", { mu: 5, sigma: 2 });
  close(r[0], 5 - 4 * 2); close(r[1], 5 + 4 * 2);
  same(m.plotRange("uniform", { a: 1, b: 3 }).map(v => +v.toFixed(6)), [0.6, 3.4]);
  const re = m.plotRange("exponential", { lambda: 1 });
  assert.equal(re[0], 0); assert.ok(re[1] >= 5);
});

test("validate / sidecar", () => {
  const meta = loadMeta("pdf-cdf-quantile");
  same(meta.required, ["dist"]);
  for (const k of meta.required) assert.ok(k in w.defaults);
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /pdf-cdf-quantile/);
  assert.throws(() => w.validate({ ...w.defaults, dist: "cauchy" }), /pdf-cdf-quantile/);
  assert.throws(() => w.validate({ ...w.defaults, sigma: 0 }), /pdf-cdf-quantile/);
  assert.throws(() => w.validate({ ...w.defaults, dist: "exponential", lambda: -1 }), /pdf-cdf-quantile/);
  assert.throws(() => w.validate({ ...w.defaults, dist: "uniform", a: 3, b: 1 }), /pdf-cdf-quantile/);
  assert.throws(() => w.validate({ ...w.defaults, p: 1 }), /pdf-cdf-quantile/);
});

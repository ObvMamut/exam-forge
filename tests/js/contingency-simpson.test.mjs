import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget } from "./load-widget.mjs";

const { math, validate, defaults } = loadWidget("contingency-simpson");
// values from the vm context have a foreign Array prototype: compare as plain JSON
const eq = (a, b) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b);
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

// Kidney-stone data (Charig et al. 1986): A = open surgery, B = percutaneous.
const kidney = [
  { label: "small", a: { success: 81, total: 87 }, b: { success: 234, total: 270 } },
  { label: "large", a: { success: 192, total: 263 }, b: { success: 55, total: 80 } },
];

test("rate", () => {
  near(math.rate({ success: 81, total: 87 }), 81 / 87);
  assert.ok(Number.isNaN(math.rate({ success: 0, total: 0 })));
});

test("pooling sums successes and totals over the strata", () => {
  const p = math.pool(kidney);
  eq(p.a, { success: 273, total: 350 });
  eq(p.b, { success: 289, total: 350 });
});

test("Simpson reversal: A wins inside each stratum, B wins pooled", () => {
  const r = math.analyse(kidney);
  eq(r.strata.map((s) => s.winner), ["a", "a"]);
  assert.equal(r.pooledWinner, "b");
  assert.equal(r.reversal, true);
});

test("pooled rate is the size-weighted mean of the stratum rates", () => {
  const r = math.analyse(kidney);
  const w = r.weights.a; // share of A's patients in each stratum
  near(w[0] + w[1], 1);
  const mix = w[0] * r.strata[0].rateA + w[1] * r.strata[1].rateA;
  near(mix, r.pooled.rateA);
  near(r.pooled.rateA, 273 / 350);
});

test("no reversal when pooled and strata agree", () => {
  const consistent = [
    { label: "x", a: { success: 9, total: 10 }, b: { success: 5, total: 10 } },
    { label: "y", a: { success: 6, total: 10 }, b: { success: 3, total: 10 } },
  ];
  const r = math.analyse(consistent);
  assert.equal(r.pooledWinner, "a");
  assert.equal(r.reversal, false);
});

test("no reversal when strata disagree with each other", () => {
  const mixed = [
    { label: "x", a: { success: 9, total: 10 }, b: { success: 5, total: 10 } },
    { label: "y", a: { success: 1, total: 10 }, b: { success: 3, total: 10 } },
  ];
  assert.equal(math.analyse(mixed).reversal, false);
});

test("defaults exhibit the paradox", () => {
  assert.equal(math.analyse(defaults.strata).reversal, true);
});

test("validate rejects bad params", () => {
  assert.throws(() => validate({ ...defaults, strata: [] }), /contingency-simpson/);
  assert.throws(
    () => validate({ ...defaults, strata: [{ label: "x", a: { success: 5, total: 3 }, b: { success: 1, total: 2 } }] }),
    /contingency-simpson/,
  );
});

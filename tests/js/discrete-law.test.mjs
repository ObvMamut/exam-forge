import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget } from "./load-widget.mjs";

const { math, validate, defaults } = loadWidget("discrete-law");
// values from the vm context have a foreign Array prototype: compare as plain JSON
const eq = (a, b) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b);
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

const die = { values: [1, 2, 3, 4, 5, 6], probs: [1, 1, 1, 1, 1, 1].map((x) => x / 6) };

test("fair die: E = 7/2, V = 35/12", () => {
  near(math.expectation(die.values, die.probs), 3.5);
  near(math.variance(die.values, die.probs), 35 / 12);
  near(math.stdDev(die.values, die.probs), Math.sqrt(35 / 12));
});

test("Bernoulli(0.3): E = p, V = p(1-p)", () => {
  near(math.expectation([0, 1], [0.7, 0.3]), 0.3);
  near(math.variance([0, 1], [0.7, 0.3]), 0.21);
});

test("Koenig-Huygens: V = E[X^2] - E[X]^2", () => {
  const v = [0, 1, 2, 5];
  const p = [0.1, 0.4, 0.3, 0.2];
  const ex2 = math.expectation(v.map((x) => x * x), p);
  const e = math.expectation(v, p);
  near(math.variance(v, p), ex2 - e * e);
  near(math.secondMoment(v, p), ex2);
});

test("normalize turns weights into probabilities", () => {
  eq(math.normalize([1, 1, 2]), [0.25, 0.25, 0.5]);
  near(math.normalize([0, 0]).reduce((s, x) => s + x, 0), 1); // degenerate -> uniform
});

test("cdf accumulates", () => {
  const c = math.cdf(die.probs);
  near(c[2], 0.5);
  near(c[5], 1);
});

test("defaults are a valid law", () => {
  near(defaults.probs.reduce((s, x) => s + x, 0), 1, 1e-9);
});

test("validate rejects bad params", () => {
  assert.throws(() => validate({ ...defaults, probs: [0.5, 0.2] }), /discrete-law/); // length mismatch
  assert.throws(() => validate({ values: [0, 1], probs: [0.5, 0.4] }), /discrete-law/); // sum != 1
  assert.throws(() => validate({ values: [0, 1], probs: [1.5, -0.5] }), /discrete-law/);
  assert.throws(() => validate({ values: [0, 0], probs: [0.5, 0.5] }), /discrete-law/); // duplicate values
});

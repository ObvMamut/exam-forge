import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget } from "./load-widget.mjs";

const { math, validate, defaults } = loadWidget("histogram");
// values from the vm context have a foreign Array prototype: compare as plain JSON
const eq = (a, b) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b);
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("equal-width bins over [min, max], last bin closed on the right", () => {
  const h = math.histogram([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 5);
  assert.equal(h.edges.length, 6);
  near(h.edges[0], 1);
  near(h.edges[1], 2.8);
  near(h.edges[5], 10);
  eq(h.counts, [2, 2, 2, 2, 2]); // 10 lands in the last bin
});

test("counts sum to n and density integrates to 1", () => {
  const data = [1, 1, 2, 2.5, 3, 7, 7.2, 9, 9.5, 12, 12, 12];
  const h = math.histogram(data, 4);
  assert.equal(h.counts.reduce((s, c) => s + c, 0), data.length);
  const area = h.density.reduce((s, d) => s + d * h.width, 0);
  near(area, 1);
});

test("explicit range ignores values outside it", () => {
  const h = math.histogram([-5, 0, 1, 2, 3, 50], 3, { min: 0, max: 3 });
  assert.equal(h.counts.reduce((s, c) => s + c, 0), 4);
});

test("constant data gets a non-degenerate range", () => {
  const h = math.histogram([4, 4, 4], 3);
  assert.ok(h.width > 0);
  assert.equal(h.counts.reduce((s, c) => s + c, 0), 3);
});

test("Sturges rule: ceil(log2 n) + 1", () => {
  assert.equal(math.sturges(100), 8);
  assert.equal(math.sturges(8), 4);
  assert.equal(math.sturges(1), 1);
});

test("niceTicks returns round, ordered ticks covering the range", () => {
  const t = math.niceTicks(0, 47, 5);
  eq(t, [0, 10, 20, 30, 40, 50]);
});

test("validate rejects bad params", () => {
  assert.throws(() => validate({ ...defaults, data: [] }), /histogram/);
  assert.throws(() => validate({ ...defaults, data: [1, "a"] }), /histogram/);
  assert.throws(() => validate({ ...defaults, bins: 0 }), /histogram/);
  assert.throws(() => validate({ ...defaults, bins: 2.5 }), /histogram/);
});

test("UI strings follow lang (fr uses the course vocabulary, unknown falls back to en)", () => {
  assert.equal(math.strings("fr").bins, "Classes\u202f: ");
  assert.equal(math.strings("fr").density, "Densité");
  assert.equal(math.strings("fr").aria.replace("{n}", 30), "Histogramme de 30 valeurs");
  assert.equal(math.strings("en").aria.replace("{n}", 30), "Histogram of 30 values");
  assert.equal(math.strings("de"), math.strings("en"));
  assert.equal(defaults.lang, "en");
});

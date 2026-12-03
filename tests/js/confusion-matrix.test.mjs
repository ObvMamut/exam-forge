import test from "node:test";
import assert from "node:assert/strict";
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("confusion-matrix");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("sidecar matches defaults", () => {
  for (const k of loadMeta("confusion-matrix").required) assert.ok(k in w.defaults);
});

test("counts from labels (1 = positive)", () => {
  const actual = [1, 1, 1, 0, 0, 0, 0, 1];
  const pred = [1, 0, 1, 0, 1, 0, 0, 1];
  const c = m.fromLabels(actual, pred);
  assert.equal(c.tp, 3);
  assert.equal(c.fn, 1);
  assert.equal(c.fp, 1);
  assert.equal(c.tn, 3);
});

test("error rate and companion metrics", () => {
  const c = { tp: 40, fp: 10, fn: 20, tn: 130 };
  close(m.total(c), 200);
  close(m.errorRate(c), 30 / 200);
  close(m.accuracy(c), 170 / 200);
  close(m.errorRate(c) + m.accuracy(c), 1);
  close(m.sensitivity(c), 40 / 60);
  close(m.specificity(c), 130 / 140);
  close(m.precision(c), 40 / 50);
  assert.ok(Number.isNaN(m.precision({ tp: 0, fp: 0, fn: 1, tn: 1 })));
});

test("tally sequence replays exactly the counts, in a reproducible order", () => {
  const c = { tp: 4, fp: 2, fn: 3, tn: 6 };
  const seq = m.sequence(c, m.mulberry32(1));
  assert.equal(seq.length, 15);
  assert.deepEqual({ ...m.tallyAt(seq, 15) }, c);
  assert.deepEqual({ ...m.tallyAt(seq, 0) }, { tp: 0, fp: 0, fn: 0, tn: 0 });
  assert.equal(m.total(m.tallyAt(seq, 7)), 7);
  assert.deepEqual(Array.from(seq), Array.from(m.sequence(c, m.mulberry32(1))));
  assert.notDeepEqual(Array.from(seq), Array.from(m.sequence(c, m.mulberry32(2))));
});

test("validate", () => {
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /confusion-matrix/);
  assert.throws(() => w.validate({ ...w.defaults, tp: -1 }), /confusion-matrix/);
  assert.throws(() => w.validate({ ...w.defaults, tp: 0.5 }), /confusion-matrix/);
  assert.throws(() => w.validate({ tp: 0, fp: 0, fn: 0, tn: 0 }), /confusion-matrix/);
});

test("UI strings follow lang (fr: taux d'erreur, matrice de confusion)", () => {
  const fr = w.math.strings("fr"), en = w.math.strings("en");
  assert.equal(fr.aria, "Matrice de confusion");
  assert.equal(fr.errorRate, "taux d'erreur");
  assert.equal(fr.reset, "Réinitialiser");
  assert.deepEqual([fr.pos, fr.neg], ["Positif", "Négatif"]);
  assert.equal(fr.rowTitle, "Classe réelle"); // the rows are the true class, and say so
  assert.equal(en.rowTitle, "True class");
  assert.equal(en.colTitle, "Predicted class");
  assert.equal(en.errorRate, "error rate");
  assert.equal(w.math.strings("de"), en);
  assert.throws(() => w.validate({ ...w.defaults, lang: "xx" }), /lang/);
});

test("labels: the class names as a pair, or any label by key", () => {
  w.validate({ ...w.defaults, labels: ["Spam", "Ham"] });
  w.validate({ ...w.defaults, labels: { pos: "Spam", rowTitle: "Truth", TP: "VP" } });
  assert.throws(() => w.validate({ ...w.defaults, labels: ["Spam"] }), /labels/);
  assert.throws(() => w.validate({ ...w.defaults, labels: { row: "x" } }), /unknown labels key\(s\) row; valid keys: pos, neg, rowTitle/);
  assert.throws(() => w.validate({ ...w.defaults, decimal: ";" }), /decimal/);
});

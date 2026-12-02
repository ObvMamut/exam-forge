import test from "node:test";
import assert from "node:assert/strict";

// arrays built inside the vm context have another realm's prototypes: compare via JSON
const plain = v => JSON.parse(JSON.stringify(v));
const same = (a, b) => assert.deepEqual(plain(a), plain(b));
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("kmeans-stepper");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test("mulberry32 is seeded and in [0,1)", () => {
  const a = m.mulberry32(42), b = m.mulberry32(42), c = m.mulberry32(43);
  const sa = [a(), a(), a()], sb = [b(), b(), b()];
  same(sa, sb);
  assert.notDeepEqual(plain(sa), plain([c(), c(), c()]));
  for (const v of sa) assert.ok(v >= 0 && v < 1);
});

test("makeData is reproducible and sized n", () => {
  const p1 = m.makeData(7, 40, 3), p2 = m.makeData(7, 40, 3);
  assert.equal(p1.length, 40);
  same(p1, p2);
  assert.notDeepEqual(plain(p1), plain(m.makeData(8, 40, 3)));
});

test("assign picks the nearest centre", () => {
  same(m.assign([[0, 0], [10, 10], [4, 4]], [[1, 1], [9, 9]]), [0, 1, 0]);
});

test("update gives centroids and keeps empty clusters in place", () => {
  const c = m.update([[0, 0], [2, 0], [10, 0]], [0, 0, 1], [[9, 9], [9, 9], [5, 5]]);
  same(c[0], [1, 0]);
  same(c[1], [10, 0]);
  same(c[2], [5, 5]);
});

const pts = [[0, 0], [2, 0], [10, 0], [12, 0]];
test("dintra / dtotal on a hand example, with Huygens", () => {
  const labels = [0, 0, 1, 1], centers = [[1, 0], [11, 0]];
  close(m.dintra(pts, labels, centers), 4);
  close(m.dtotal(pts), 104);
  // Huygens: Dtotal = Dintra + Dinter, Dinter = sum n_c |g_c - g|^2 = 100
  close(m.dtotal(pts) - m.dintra(pts, labels, centers), 100);
});

test("kmeansStep = assign then update", () => {
  const r = m.kmeansStep(pts, [[0, 0], [2, 0]]);
  same(r.labels, [0, 1, 1, 1]);
  same(r.centers, [[0, 0], [8, 0]]);
  const r2 = m.kmeansStep(pts, r.centers);
  same(r2.labels, [0, 0, 1, 1]);
  same(r2.centers, [[1, 0], [11, 0]]);
});

test("Lloyd iterations never increase D_intra and converge", () => {
  const data = m.makeData(7, 60, 3);
  let centers = m.initCenters(data, 3, m.mulberry32(7));
  let prev = Infinity, labels = null, converged = false;
  for (let i = 0; i < 100; i++) {
    const r = m.kmeansStep(data, centers);
    const d = m.dintra(data, r.labels, r.centers);
    assert.ok(d <= prev + 1e-9, `D_intra rose at iter ${i}: ${d} > ${prev}`);
    if (labels && r.labels.every((l, j) => l === labels[j])) { converged = true; break; }
    prev = d; labels = r.labels; centers = r.centers;
  }
  assert.ok(converged);
  assert.ok(m.dintra(data, labels, centers) < m.dtotal(data));
});

test("initCenters returns k distinct data points, deterministically", () => {
  const data = m.makeData(3, 20, 3);
  const c = m.initCenters(data, 3, m.mulberry32(3));
  assert.equal(c.length, 3);
  assert.equal(new Set(c.map(String)).size, 3);
  same(c, m.initCenters(data, 3, m.mulberry32(3)));
});

test("validate / sidecar", () => {
  const meta = loadMeta("kmeans-stepper");
  same(meta.required, ["k"]);
  for (const k of meta.required) assert.ok(k in w.defaults);
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /kmeans-stepper/);
  assert.throws(() => w.validate({ ...w.defaults, k: 1 }), /kmeans-stepper/);
  assert.throws(() => w.validate({ ...w.defaults, k: 6 }), /kmeans-stepper/);
  assert.throws(() => w.validate({ ...w.defaults, points: [[0, 0]] }), /kmeans-stepper/);
  w.validate({ ...w.defaults, points: [[0, 0], [1, 1], [5, 5], [6, 6]], k: 2 });
});

test("readout stats right after an assign step use the centroids of the new clusters", () => {
  const centers = [[0, 0], [2, 0]]; // not centroids of the labelling below
  const labels = m.assign(pts, centers);
  same(labels, [0, 1, 1, 1]);
  // stale value (old centres) is NOT D_intra
  close(m.dintra(pts, labels, centers), 164);
  const s = m.stats(pts, labels, centers);
  close(s.dIntra, 56); // cluster {0}: 0 ; cluster {2,10,12}: mean 8 -> 36 + 4 + 16
  close(s.dTotal, 104);
  close(s.ratio, 56 / 104);
  // and it equals D_intra computed explicitly from the centroids
  close(s.dIntra, m.dintra(pts, labels, m.update(pts, labels, centers)));
});

test("true D_intra never increases across assign and update half-steps", () => {
  const data = m.makeData(7, 60, 3);
  let centers = m.initCenters(data, 3, m.mulberry32(8)), prev = Infinity;
  for (let i = 0; i < 12; i++) {
    const labels = m.assign(data, centers);
    const afterAssign = m.stats(data, labels, centers).dIntra;
    assert.ok(afterAssign <= prev + 1e-9, `assign ${i}: ${afterAssign} > ${prev}`);
    centers = m.update(data, labels, centers);
    const afterUpdate = m.stats(data, labels, centers).dIntra;
    assert.ok(afterUpdate <= afterAssign + 1e-9, `update ${i}`);
    prev = afterUpdate;
  }
});

import test from "node:test";
import assert from "node:assert/strict";

// arrays built inside the vm context have another realm's prototypes: compare via JSON
const plain = v => JSON.parse(JSON.stringify(v));
const same = (a, b) => assert.deepEqual(plain(a), plain(b));
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("newton-stepper");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test("expression parser", () => {
  const f = m.compileExpr("x^2 - 2*x + exp(-x)", ["x"]);
  close(f(1), 1 - 2 + Math.exp(-1));
  assert.throws(() => m.compileExpr("x +", ["x"]), /newton-stepper/);
});

test("numeric derivatives are accurate", () => {
  const f = x => x ** 3;
  close(m.deriv(f, 2), 12, 1e-5);
  close(m.deriv2(f, 2), 12, 1e-3);
});

test("newtonStep on x^2-2", () => {
  const f = x => x * x - 2, df = x => 2 * x;
  close(m.newtonStep(f, df, 3), 3 - 7 / 6);
  assert.equal(m.newtonStep(f, df, 0), null); // flat tangent
});

test("root mode converges quadratically to sqrt 2", () => {
  const f = x => x * x - 2, df = x => 2 * x;
  const it = m.newtonRun(f, df, 3, 8);
  close(it[0], 3);
  close(it[it.length - 1], Math.SQRT2, 1e-12);
  const e = it.map(x => Math.abs(x - Math.SQRT2));
  assert.ok(e[3] < e[2] ** 2 * 1.0 + 1e-15); // error roughly squares
});

test("run stops at a flat tangent", () => {
  const it = m.newtonRun(x => x * x + 1, x => 2 * x, 0, 5);
  same(it, [0]);
});

test("minimum mode uses f'/f''", () => {
  // f = x^2 + exp(-x): f' = 2x - e^-x = 0 near 0.35173
  const f = x => x * x + Math.exp(-x);
  const g = m.derivFns(f, null, null, "min");
  const it = m.newtonRun(g.g, g.dg, 2, 10);
  close(it[it.length - 1], 0.3517337112, 1e-6);
  // quadratic: one step lands on the vertex
  const q = x => (x - 3) ** 2 + 1;
  const gq = m.derivFns(q, null, null, "min");
  close(m.newtonStep(gq.g, gq.dg, -10), 3, 1e-4);
});

test("derivFns uses supplied analytic derivatives when given", () => {
  const f = x => x * x - 2;
  const g = m.derivFns(f, x => 2 * x, null, "root");
  assert.equal(g.g(3), 7);
  assert.equal(g.dg(3), 6);
});

test("tangent line and its zero", () => {
  const t = m.tangentAt(x => x * x - 2, x => 2 * x, 3);
  close(t.slope, 6); close(t.y0, 7); close(t.zero, 3 - 7 / 6);
});

test("quadratic model vertex equals the Newton step on f'", () => {
  const f = x => x * x * x * x - 3 * x;
  const g = m.derivFns(f, null, null, "min");
  const x = 1.5;
  const mod = m.quadModel(f, x);
  close(mod.vertex, m.newtonStep(g.g, g.dg, x), 1e-3);
});

test("validate / sidecar", () => {
  const meta = loadMeta("newton-stepper");
  same(meta.required, ["f", "x0"]);
  for (const k of meta.required) assert.ok(k in w.defaults);
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /newton-stepper/);
  assert.throws(() => w.validate({ ...w.defaults, mode: "max" }), /newton-stepper/);
  assert.throws(() => w.validate({ ...w.defaults, f: "x +" }), /newton-stepper/);
  assert.throws(() => w.validate({ ...w.defaults, x0: "a" }), /newton-stepper/);
});

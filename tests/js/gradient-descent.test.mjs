import test from "node:test";
import assert from "node:assert/strict";

// arrays built inside the vm context have another realm's prototypes: compare via JSON
const plain = v => JSON.parse(JSON.stringify(v));
const same = (a, b) => assert.deepEqual(plain(a), plain(b));
import { loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("gradient-descent");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test("expression parser with two variables", () => {
  const f = m.compileExpr("x^2 + 5*y^2", ["x", "y"]);
  close(f(1, 2), 21);
  assert.throws(() => m.compileExpr("x + z", ["x", "y"]), /gradient-descent/);
});

test("numeric gradient", () => {
  const f = (x, y) => x * x + 5 * y * y;
  const g = m.numGrad(f, [1, 2]);
  close(g[0], 2, 1e-6); close(g[1], 20, 1e-6);
});

test("gradStep: x - gamma f'(x)", () => {
  const grad = p => [2 * p[0]];
  close(m.gradStep(grad, [5], 0.1)[0], 4);
});

test("1D x^2: contraction for gamma<1, oscillation at 1, divergence beyond", () => {
  const grad = p => [2 * p[0]];
  const conv = m.gradRun(grad, [5], 0.1, 50);
  assert.ok(Math.abs(conv[50][0]) < 1e-3);
  close(conv[1][0], 4);
  const osc = m.gradRun(grad, [5], 1, 6);
  same(osc.map(p => p[0]), [5, -5, 5, -5, 5, -5, 5]);
  const div = m.gradRun(grad, [5], 1.1, 30);
  assert.ok(Math.abs(div[30][0]) > 5 * 100);
});

test("diverged flag", () => {
  assert.equal(m.diverged([1e12], [1]), true);
  assert.equal(m.diverged([NaN], [1]), true);
  assert.equal(m.diverged([3], [1]), false);
});

test("2D anisotropic quadratic: critical step is 2/L (L = largest curvature)", () => {
  const f = m.compileExpr("x^2 + 5*y^2", ["x", "y"]);
  const grad = p => m.numGrad(f, p);
  const L = m.lipschitz(f, [1, 1]);
  close(L, 10, 1e-3);
  const ok = m.gradRun(grad, [1, 1], 1.9 / L, 400);
  assert.ok(Math.hypot(...ok[400]) < 1e-3);
  const bad = m.gradRun(grad, [1, 1], 2.1 / L, 200);
  assert.ok(Math.hypot(...bad[200]) > 1e3);
});

test("contour segments of a circle lie on the level set", () => {
  const f = (x, y) => x * x + y * y;
  const segs = m.contourSegments(f, -2, 2, -2, 2, 40, 40, 1);
  assert.ok(segs.length > 20);
  for (const [x1, y1, x2, y2] of segs) {
    close(Math.hypot(x1, y1), 1, 0.02);
    close(Math.hypot(x2, y2), 1, 0.02);
  }
  assert.equal(m.contourSegments(f, -2, 2, -2, 2, 40, 40, 100).length, 0);
});

test("validate / sidecar", () => {
  const meta = loadMeta("gradient-descent");
  same(meta.required, ["f", "x0"]);
  for (const k of meta.required) assert.ok(k in w.defaults);
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /gradient-descent/);
  w.validate({ ...w.defaults, f: "x^2 + 5*y^2", x0: [1, 1] });
  assert.throws(() => w.validate({ ...w.defaults, f: "x^2 + 5*y^2", x0: 1 }), /gradient-descent/); // y undefined
  assert.throws(() => w.validate({ ...w.defaults, x0: [1, 2, 3] }), /gradient-descent/);
  assert.throws(() => w.validate({ ...w.defaults, f: "x +" }), /gradient-descent/);
  assert.throws(() => w.validate({ ...w.defaults, gamma: -1 }), /gradient-descent/);
});

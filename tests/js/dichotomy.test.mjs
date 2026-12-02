import test from "node:test";
import assert from "node:assert/strict";

// arrays built inside the vm context have another realm's prototypes: compare via JSON
const plain = v => JSON.parse(JSON.stringify(v));
const same = (a, b) => assert.deepEqual(plain(a), plain(b));
import vm from "node:vm";
import path from "node:path";
import { readFileSync } from "node:fs";
import { WIDGETS_DIR, loadWidget, loadMeta } from "./load-widget.mjs";

const w = loadWidget("dichotomy");
const m = w.math;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test("expression parser: precedence, unary minus, power, functions, constants", () => {
  const f = (s, ...a) => m.compileExpr(s, ["x"])(...a);
  close(f("1 + 2*3", 0), 7);
  close(f("-x^2", 3), -9);
  close(f("2^3^2", 0), 512);
  close(f("2^-1", 0), 0.5);
  close(f("(1+2)*x - 4/2", 5), 13);
  close(f("sin(pi/2) + exp(0) + sqrt(x)", 16), 6);
  close(f("x**2", 4), 16);
  close(f("1.5e1 + .5", 0), 15.5);
});

test("expression parser rejects garbage and unknown names", () => {
  assert.throws(() => m.compileExpr("x +", ["x"]), /dichotomy/);
  assert.throws(() => m.compileExpr("x $ 2", ["x"]), /dichotomy/);
  assert.throws(() => m.compileExpr("foo(x)", ["x"]), /dichotomy/);
  assert.throws(() => m.compileExpr("y + 1", ["x"]), /dichotomy/);
  assert.throws(() => m.compileExpr("(x", ["x"]), /dichotomy/);
  assert.throws(() => m.compileExpr("process.exit()", ["x"]), /dichotomy/);
});

test("bisectStep halves the bracket keeping the sign change", () => {
  const f = x => x * x - 2;
  const s = m.bisectStep(f, 1, 2);
  close(s.m, 1.5);
  same([s.a, s.b], [1, 1.5].map((v, i) => (i === 0 ? 1 : 1.5)));
  const s2 = m.bisectStep(f, s.a, s.b);
  same([s2.a, s2.b], [1.25, 1.5]);
});

test("bisectRun: width halves every step and converges to the root", () => {
  const f = x => x * x - 2;
  const tr = m.bisectRun(f, 1, 2, 30);
  assert.equal(tr.length, 31);
  for (let i = 0; i < tr.length; i++) close(tr[i].b - tr[i].a, 1 / 2 ** i, 1e-12);
  close(tr[30].m, Math.SQRT2, 1e-8);
  for (const s of tr) assert.ok(f(s.a) * f(s.b) <= 0);
});

test("bisectRun handles a root hit exactly at the midpoint and decreasing f", () => {
  const tr = m.bisectRun(x => 1 - x, 0, 2, 5);
  close(tr[0].m, 1);
  assert.equal(tr[1].b - tr[1].a, 0);
  const tr2 = m.bisectRun(x => 3 - x, 0, 10, 40);
  close(tr2[40].m, 3, 1e-8);
});

test("an endpoint that is a root is returned at once and stays", () => {
  const tr = m.bisectRun(x => x, 0, 1, 3);
  for (const t of tr.slice(1)) { close(t.a, 0); close(t.b, 0); close(t.m, 0); }
  const tr2 = m.bisectRun(x => x - 1, 0, 1, 3);
  for (const t of tr2.slice(1)) { close(t.a, 1); close(t.b, 1); close(t.m, 1); }
  const s = m.bisectStep(x => x - 1, 0, 1);
  assert.strictEqual(s.fm, 0);
});

test("validate / sidecar", () => {
  const meta = loadMeta("dichotomy");
  same(meta.required, ["f", "a", "b"]);
  for (const k of meta.required) assert.ok(k in w.defaults);
  w.validate(w.defaults);
  assert.throws(() => w.validate({}), /dichotomy/);
  assert.throws(() => w.validate({ ...w.defaults, a: 2, b: 3 }), /dichotomy/); // no sign change
  assert.throws(() => w.validate({ ...w.defaults, a: 2, b: 1 }), /dichotomy/);
  assert.throws(() => w.validate({ ...w.defaults, f: "x +" }), /dichotomy/);
  w.validate({ ...w.defaults, f: "x", a: 0, b: 1 }); // endpoint root is accepted
});

// Minimal fake DOM: enough for mount() to build its tree, so we can read the visible text.
function fakeDocument() {
  const node = (tag) => {
    const n = {
      tag, children: [], attrs: {}, style: {}, _text: "", listeners: {},
      setAttribute(k, v) { n.attrs[k] = String(v); },
      appendChild(c) { n.children.push(c); return c; },
      addEventListener(ev, fn) { n.listeners[ev] = fn; },
      remove() {},
      get textContent() { return n._text + n.children.map((c) => c.textContent).join(""); },
      set textContent(v) { n._text = String(v); n.children = []; },
    };
    return n;
  };
  return { createElement: node, createElementNS: (ns, tag) => node(tag) };
}
function mountedText(lang, extra = {}) {
  const registry = {};
  const context = vm.createContext({
    ForgeWidgets: { register(n, def) { registry[n] = def; } }, Math, console, document: fakeDocument(),
  });
  vm.runInContext(readFileSync(path.join(WIDGETS_DIR, "dichotomy.js"), "utf8"), context);
  const d = registry.dichotomy;
  const params = { ...d.defaults, lang, ...extra };
  const host = context.document.createElement("div");
  d.mount(host, params, { onStep() {}, onPlay() {}, reducedMotion: false }).destroy();
  const buttons = [];
  const walk = (n) => { if (n.tag === "button") buttons.push(n.textContent); n.children.forEach(walk); };
  walk(host);
  return { buttons, text: host.textContent };
}

test("mount writes its fixed UI text in the lecture language", () => {
  const fr = mountedText("fr");
  assert.deepEqual(fr.buttons, ["Pas suivant", "Lecture", "Réinitialiser"]);
  assert.match(fr.text, /largeur = /);
  const en = mountedText("en");
  assert.deepEqual(en.buttons, ["Step", "Play", "Reset"]);
  assert.match(en.text, /width = /);
});

test("labels supplied through params still win over the language table", () => {
  const fr = mountedText("fr", { labels: { step: "Suite", reset: "Zéro" } });
  assert.deepEqual(fr.buttons, ["Suite", "Lecture", "Zéro"]);
});

test("validate rejects an unsupported lang", () => {
  assert.throws(() => w.validate({ ...w.defaults, lang: "xx" }), /lang/);
  assert.doesNotThrow(() => w.validate({ ...w.defaults, lang: "fr" }));
});

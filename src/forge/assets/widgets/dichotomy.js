(() => {
  const NAME = "dichotomy";

  // ---------- tiny expression compiler (no eval): + - * / ^ (or **), unary -, parentheses, constants, functions ----------
  const FUNCS = {
    sin: Math.sin, cos: Math.cos, tan: Math.tan, asin: Math.asin, acos: Math.acos, atan: Math.atan,
    sinh: Math.sinh, cosh: Math.cosh, tanh: Math.tanh, exp: Math.exp, log: Math.log, ln: Math.log,
    sqrt: Math.sqrt, abs: Math.abs,
  };
  const CONSTS = { pi: Math.PI, e: Math.E };

  function compileExpr(src, vars) {
    const fail = msg => { throw new Error(`${NAME}: ${msg} in "${src}"`); };
    if (typeof src !== "string" || !src.trim()) throw new Error(`${NAME}: expression must be a non-empty string`);
    const toks = [];
    const re = /\s*(?:(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|([A-Za-z_]\w*)|(\*\*|[-+*\/^(),]))/y;
    for (let pos = 0; !/^\s*$/.test(src.slice(pos));) {
      re.lastIndex = pos;
      const mt = re.exec(src);
      if (!mt) fail(`unexpected character at position ${pos}`);
      pos = re.lastIndex;
      if (mt[1] !== undefined) toks.push({ t: "num", v: parseFloat(mt[1]) });
      else if (mt[2] !== undefined) toks.push({ t: "id", v: mt[2] });
      else toks.push({ t: "op", v: mt[3] === "**" ? "^" : mt[3] });
    }
    let i = 0;
    const isOp = v => i < toks.length && toks[i].t === "op" && toks[i].v === v;
    const expect = v => { if (!isOp(v)) fail(`expected "${v}"`); i++; };
    function expr() {
      let l = term();
      while (isOp("+") || isOp("-")) {
        const plus = toks[i++].v === "+", a = l, b = term();
        l = plus ? e => a(e) + b(e) : e => a(e) - b(e);
      }
      return l;
    }
    function term() {
      let l = unary();
      while (isOp("*") || isOp("/")) {
        const times = toks[i++].v === "*", a = l, b = unary();
        l = times ? e => a(e) * b(e) : e => a(e) / b(e);
      }
      return l;
    }
    function unary() {
      if (isOp("-")) { i++; const a = unary(); return e => -a(e); }
      if (isOp("+")) { i++; return unary(); }
      return power();
    }
    function power() {
      const base = atom();
      if (isOp("^")) { i++; const ex = unary(); return e => Math.pow(base(e), ex(e)); }
      return base;
    }
    function atom() {
      const tk = toks[i++];
      if (!tk) return fail("unexpected end");
      if (tk.t === "num") return () => tk.v;
      if (tk.t === "op") {
        if (tk.v !== "(") return fail(`unexpected "${tk.v}"`);
        const inner = expr(); expect(")"); return inner;
      }
      if (isOp("(")) {
        const fn = Object.prototype.hasOwnProperty.call(FUNCS, tk.v) ? FUNCS[tk.v] : null;
        if (!fn) return fail(`unknown function "${tk.v}"`);
        i++; const arg = expr(); expect(")");
        return e => fn(arg(e));
      }
      const vi = vars.indexOf(tk.v);
      if (vi >= 0) return e => e[vi];
      if (Object.prototype.hasOwnProperty.call(CONSTS, tk.v)) { const c = CONSTS[tk.v]; return () => c; }
      return fail(`unknown name "${tk.v}"`);
    }
    const root = expr();
    if (i < toks.length) fail(`unexpected "${toks[i].v}"`);
    return (...args) => root(args);
  }

  // ---------- pure maths ----------
  // One halving: keep the half of [a, b] where f changes sign. m is the midpoint that was tested.
  function bisectStep(f, a, b) {
    // an endpoint that is already a root is the answer: collapse onto it (never walk away from it)
    if (f(a) === 0) return { a, b: a, m: a, fm: 0 };
    if (f(b) === 0) return { a: b, b, m: b, fm: 0 };
    const m = (a + b) / 2, fm = f(m);
    if (fm === 0) return { a: m, b: m, m, fm };
    return f(a) * fm < 0 ? { a, b: m, m, fm } : { a: m, b, m, fm };
  }

  // trace[i] = bracket after i halvings, with its own midpoint: trace[0] is the starting bracket.
  function bisectRun(f, a, b, n) {
    const trace = [{ a, b, m: (a + b) / 2 }];
    for (let i = 0; i < n; i++) {
      const prev = trace[i];
      const next = bisectStep(f, prev.a, prev.b);
      trace[i + 1] = { a: next.a, b: next.b, m: (next.a + next.b) / 2 };
    }
    return trace;
  }

  // ---------- DOM helpers (only called from mount) ----------
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    bg: "var(--fw-bg, #fff)", fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)",
    grid: "var(--fw-grid, #d8dee4)", accent: "var(--fw-accent, #0969da)",
    s: ["var(--fw-series-1, #0969da)", "var(--fw-series-2, #cf222e)", "var(--fw-series-3, #1a7f37)",
        "var(--fw-series-4, #9a6700)", "var(--fw-series-5, #8250df)"],
  };
  function svg(tag, attrs, parent, text) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) {
      if (k === "fill" || k === "stroke") n.style[k] = attrs[k];
      else n.setAttribute(k, attrs[k]);
    }
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  function html(tag, style, parent, text) {
    const n = document.createElement(tag);
    if (style) n.setAttribute("style", style);
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  function button(label, parent, onClick) {
    const b = html("button",
      `font:inherit;padding:.25em .8em;border:1px solid ${C.grid};border-radius:6px;background:${C.bg};color:${C.fg};cursor:pointer`,
      parent, label);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }
  function niceTicks(lo, hi, n) {
    const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), f = raw / mag;
    const step = (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * mag, out = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }
  const fmtNum = v => (Number.isFinite(v) ? String(+v.toPrecision(5)) : "-");

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label).
  const STRINGS = {
    en: {
      aria: "Bisection method", step: "Step", play: "Play", pause: "Pause", reset: "Reset", width: "width",
      a: "a", b: "b", m: "m", f: "f", n: "n",
      endpoint: "endpoint is a root", rootFound: "{f}({m}) = 0: root found",
      rootIn: "{f}({a})·{f}({m}) {cmp} 0: root in {range}", approx: "{m} ≈ root",
    },
    fr: {
      aria: "Méthode de dichotomie", step: "Pas suivant", play: "Lecture", pause: "Pause", reset: "Réinitialiser", width: "largeur",
      a: "a", b: "b", m: "m", f: "f", n: "n",
      endpoint: "une borne est une racine", rootFound: "{f}({m}) = 0 : racine trouvée",
      rootIn: "{f}({a})·{f}({m}) {cmp} 0 : racine dans {range}", approx: "{m} ≈ racine",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  // ---------- widget ----------
  function mount(el, params, ctl) {
    ctl = ctl || {};
    const L = Object.assign({}, strings(params.lang), params.labels || {});
    const say = (key, vars) => fill(L[key], Object.assign({}, L, vars || {}));
    const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const fmt = v => dec(fmtNum(v));
    const sep = params.decimal === "," ? " ; " : ", "; // [1,5 ; 2] with a decimal comma
    const span = (lo, hi) => `[${lo}${sep}${hi}]`;
    const f = compileExpr(params.f, ["x"]);
    const n = params.steps;
    const trace = bisectRun(f, params.a, params.b, n);

    const wrap = html("div", "font:inherit;color:" + C.fg, el);
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, wrap) : String(t).length * px * 0.62);
    const rows = n + 1, rowH = Math.min(14, 120 / rows);
    const W = 640, mt = 10, plotH = 240, stripTop = mt + plotH + 34, H = stripTop + rows * rowH + 10;
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": L.aria }, wrap);
    root.setAttribute("style", "width:100%;height:auto;max-height:60vh;display:block");

    const w0 = params.b - params.a, xa = params.a - 0.15 * w0, xb = params.b + 0.15 * w0;
    const ys = [0];
    for (let i = 0; i <= 200; i++) { const y = f(xa + (xb - xa) * i / 200); if (Number.isFinite(y)) ys.push(y); }
    let ya = Math.min(...ys), yb = Math.max(...ys);
    const yp = (yb - ya) * 0.08 || 1; ya -= yp; yb += yp;
    const xt = niceTicks(xa, xb, 6), yt = niceTicks(ya, yb, 5);
    const stripLabel = span(L.a, L.b);
    // margins from the labels: the y ticks and the strip's name on the left, half the outer x ticks
    const ml = Math.max(30, ...yt.map(t => tw(fmt(t), 11) + 10), tw(stripLabel, 11) + 10, tw(fmt(xt[0]), 11) / 2 + 4);
    const mr = Math.max(14, tw(fmt(xt[xt.length - 1]), 11) / 2 + 4);
    const sx = v => ml + (v - xa) / (xb - xa) * (W - ml - mr);
    const sy = v => mt + (yb - v) / (yb - ya) * plotH;

    for (const t of xt) {
      svg("line", { x1: sx(t), x2: sx(t), y1: mt, y2: mt + plotH, stroke: C.grid, "stroke-width": 1 }, root);
      svg("text", { x: sx(t), y: mt + plotH + 14, "text-anchor": "middle", fill: C.muted, "font-size": 11 }, root, fmt(t));
    }
    for (const t of yt) {
      svg("line", { x1: ml, x2: W - mr, y1: sy(t), y2: sy(t), stroke: C.grid, "stroke-width": 1 }, root);
      svg("text", { x: ml - 6, y: sy(t) + 4, "text-anchor": "end", fill: C.muted, "font-size": 11 }, root, fmt(t));
    }
    svg("line", { x1: ml, x2: W - mr, y1: sy(0), y2: sy(0), stroke: C.muted, "stroke-width": 1.5 }, root);

    let d = "";
    for (let i = 0; i <= 240; i++) {
      const x = xa + (xb - xa) * i / 240, y = f(x);
      if (Number.isFinite(y)) d += (d && d[d.length - 1] !== "M" ? "L" : "M") + sx(x).toFixed(1) + "," + sy(y).toFixed(1);
    }
    svg("path", { d, fill: "none", stroke: C.s[0], "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, root);

    // current bracket, midpoint, and the history strip
    const live = svg("g", {}, root);
    svg("text", { x: ml - 6, y: stripTop - 8, "text-anchor": "end", fill: C.muted, "font-size": 11 }, root, stripLabel);
    const strip = svg("g", {}, root);

    // state
    let k = 0, timer = null, playing = false;

    function render() {
      live.textContent = ""; strip.textContent = "";
      const cur = trace[k], fm = f(cur.m);
      const base = sy(0);
      // bracket on the axis + vertical guides
      svg("rect", { x: sx(cur.a), y: mt, width: Math.max(sx(cur.b) - sx(cur.a), 1.5), height: plotH, fill: C.s[1], "fill-opacity": 0.1 }, live);
      for (const v of [cur.a, cur.b]) svg("line", { x1: sx(v), x2: sx(v), y1: mt, y2: mt + plotH, stroke: C.s[1], "stroke-width": 1.5 }, live);
      svg("line", { x1: sx(cur.a), x2: sx(cur.b), y1: base, y2: base, stroke: C.s[1], "stroke-width": 4, "stroke-linecap": "round" }, live);
      // midpoint: ring in the surface colour so it stays legible over the curve
      svg("line", { x1: sx(cur.m), x2: sx(cur.m), y1: base, y2: sy(fm), stroke: C.fg, "stroke-width": 1, "stroke-dasharray": "3 3" }, live);
      const dot = svg("circle", { cx: sx(cur.m), cy: sy(fm), r: 5, fill: C.fg, stroke: C.bg, "stroke-width": 2 }, live);
      svg("title", {}, dot, `${L.m} = ${fmt(cur.m)}, ${L.f}(${L.m}) = ${fmt(fm)}`);
      svg("text", { x: sx(cur.m), y: sy(fm) + (fm >= 0 ? -10 : 18), "text-anchor": "middle", fill: C.fg, "font-size": 12 }, live, L.m);
      // strip: one bar per halving, the current one highlighted
      for (let i = 0; i <= k; i++) {
        const t = trace[i];
        svg("rect", {
          x: sx(t.a), y: stripTop + i * rowH + 1, width: Math.max(sx(t.b) - sx(t.a), 2), height: rowH - 2, rx: 2,
          fill: i === k ? C.s[1] : C.muted, "fill-opacity": i === k ? 0.9 : 0.4,
        }, strip);
      }
      let why = "";
      if (k < n) {
        const left = f(cur.a) * fm < 0;
        why = f(cur.a) === 0 || f(cur.b) === 0 ? L.endpoint : fm === 0 ? say("rootFound")
          : say("rootIn", { cmp: left ? "<" : ">", range: left ? span(L.a, L.m) : span(L.m, L.b) });
      } else why = say("approx");
      if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(root);
      readout.textContent = [`${L.n} = ${k}`, span(fmt(cur.a), fmt(cur.b)), `${L.width} = ${fmt(cur.b - cur.a)}`,
        `${L.m} = ${fmt(cur.m)}`, `${L.f}(${L.m}) = ${fmt(fm)}`, why].join("  |  ");
      playBtn.textContent = playing ? L.pause : L.play;
    }

    function stopTimer() { if (timer) { clearInterval(timer); timer = null; } }
    function step() { if (k >= n) return false; k++; render(); return k < n; }
    function setPlaying(on) {
      if (on === playing && !(on && ctl.reducedMotion)) return;
      stopTimer();
      if (on && ctl.reducedMotion) { k = n; playing = false; render(); return; }
      playing = on;
      if (on) {
        if (k >= n) k = 0;
        timer = setInterval(() => { if (!step()) setPlaying(false); }, 800);
      }
      render();
    }

    const readout = html("div", "font-size:.9em;margin:.4em 0 .2em .5em;font-variant-numeric:tabular-nums", wrap);
    readout.setAttribute("aria-live", "polite");
    const controls = html("div", "display:flex;gap:.5em;margin:.3em 0 0 .5em", wrap);
    button(L.step, controls, () => { setPlaying(false); step(); });
    const playBtn = button(L.play, controls, () => setPlaying(!playing));
    button(L.reset, controls, () => { setPlaying(false); k = 0; render(); });
    if (ctl.onStep) ctl.onStep(() => step());
    if (ctl.onPlay) ctl.onPlay(on => setPlaying(!!on));

    render();
    return { stepsCount: n, destroy() { stopTimer(); wrap.remove(); } };
  }

  function validate(params) {
    const bad = msg => { throw new Error(`${NAME}: ${msg}`); };
    if (!params) bad("params missing");
    if (params.lang !== undefined && params.lang !== "en" && params.lang !== "fr") bad('lang must be "en" or "fr"');
    if (params.decimal !== undefined && params.decimal !== "." && params.decimal !== ",") bad('decimal must be "." or ","');
    if (params.labels != null) {
      if (typeof params.labels !== "object" || Array.isArray(params.labels)) bad("labels must be an object");
      const unknown = Object.keys(params.labels).filter(k => !LABEL_KEYS.includes(k));
      if (unknown.length) bad(`unknown labels key(s) ${unknown.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
      for (const k in params.labels) if (typeof params.labels[k] !== "string") bad(`labels.${k} must be a string`);
    }
    const f = compileExpr(params.f, ["x"]);
    const { a, b } = params;
    if (!Number.isFinite(a) || !Number.isFinite(b) || !(a < b)) bad("a and b must be numbers with a < b");
    const fa = f(a), fb = f(b);
    if (!Number.isFinite(fa) || !Number.isFinite(fb)) bad("f must be finite at a and b");
    if (fa * fb > 0) bad("f(a) and f(b) must have opposite signs (no root guaranteed in [a, b])");
    if (!Number.isInteger(params.steps) || params.steps < 1 || params.steps > 30) bad("steps must be an integer between 1 and 30");
  }

  ForgeWidgets.register(NAME, {
    defaults: { lang: "en", decimal: ".", f: "x^3 - x - 2", a: 1, b: 2, steps: 6, labels: null },
    validate,
    mount,
    labelKeys: LABEL_KEYS,
    math: { compileExpr, bisectStep, bisectRun, strings },
  });
})();

(() => {
  const NAME = "newton-stepper";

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
  const deriv = (f, x) => { const h = 1e-5; return (f(x + h) - f(x - h)) / (2 * h); };
  const deriv2 = (f, x) => { const h = 1e-3; return (f(x + h) - 2 * f(x) + f(x - h)) / (h * h); };

  // Newton step for g(x) = 0: x - g(x)/g'(x). null when the tangent is flat or the result is not finite.
  function newtonStep(g, dg, x) {
    const d = dg(x);
    if (!Number.isFinite(d) || Math.abs(d) < 1e-14) return null;
    const nx = x - g(x) / d;
    return Number.isFinite(nx) ? nx : null;
  }

  // [x0, x1, ...]: stops early if a step is impossible.
  function newtonRun(g, dg, x0, n) {
    const xs = [x0];
    for (let i = 0; i < n; i++) {
      const nx = newtonStep(g, dg, xs[i]);
      if (nx === null) break;
      xs.push(nx);
    }
    return xs;
  }

  // The function Newton is applied to: f itself (root) or f' with derivative f'' (min).
  function derivFns(f, df, d2f, mode) {
    const d1 = df || (x => deriv(f, x));
    if (mode === "min") return { g: d1, dg: d2f || (df ? x => deriv(df, x) : x => deriv2(f, x)) };
    return { g: f, dg: d1 };
  }

  // Tangent to g at x: y = y0 + slope (t - x); it crosses zero at `zero`.
  function tangentAt(g, dg, x) {
    const y0 = g(x), slope = dg(x);
    return { x, y0, slope, zero: x - y0 / slope };
  }

  // Second-order model of f at x; its vertex is the Newton step applied to f'.
  function quadModel(f, x) {
    const f0 = f(x), d1 = deriv(f, x), d2 = deriv2(f, x);
    return { x, f0, d1, d2, vertex: x - d1 / d2 };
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

  let uid = 0;

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label). xk is the k-th iterate, xMark its name on the plot.
  const STRINGS = {
    en: {
      aria: "Newton's method", step: "Step", play: "Play", pause: "Pause", reset: "Reset",
      tangent: "tangent", quad: "quadratic model", flat: "flat tangent: stop", zero2: "{f}'' = 0: stop", done: "done",
      f: "f", x: "x", curve: "{f}({x})", xk: "{x}_{i}", xMark: "{x}{i}",
      xIs: "{xk} = {v}", fAt: "{f}({xk}) = {v}", d1At: "{f}'({xk}) = {v}", d2At: "{f}''({xk}) = {v}",
      rootNext: "{next} = {xk} - {f}/{f}' = {v}", minNext: "{next} = {xk} - {f}'/{f}'' = {v}",
    },
    fr: {
      aria: "Méthode de Newton", step: "Pas suivant", play: "Lecture", pause: "Pause", reset: "Réinitialiser",
      tangent: "tangente", quad: "modèle quadratique", flat: "tangente horizontale : arrêt", zero2: "{f}'' = 0 : arrêt", done: "terminé",
      f: "f", x: "x", curve: "{f}({x})", xk: "{x}_{i}", xMark: "{x}{i}",
      xIs: "{xk} = {v}", fAt: "{f}({xk}) = {v}", d1At: "{f}'({xk}) = {v}", d2At: "{f}''({xk}) = {v}",
      rootNext: "{next} = {xk} - {f}/{f}' = {v}", minNext: "{next} = {xk} - {f}'/{f}'' = {v}",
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
    const isMin = params.mode === "min";
    const f = compileExpr(params.f, ["x"]);
    const df = params.df ? compileExpr(params.df, ["x"]) : null;
    const d2f = params.d2f ? compileExpr(params.d2f, ["x"]) : null;
    const { g, dg } = derivFns(f, df, d2f, params.mode);
    const n = params.steps;
    const xs = newtonRun(g, dg, params.x0, n);
    const last = xs.length - 1; // number of steps that exist (fewer than n if the tangent went flat)

    // plotting domain
    let xa = params.xmin, xb = params.xmax;
    if (xa == null || xb == null) {
      const lo = Math.min(...xs), hi = Math.max(...xs), pad = (hi - lo) * 0.3 || 1;
      xa = lo - pad; xb = hi + pad;
    }
    const wrap = html("div", "font:inherit;color:" + C.fg, el);
    const W = 640, H = 340, mt = 10, mb = 28;
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": L.aria }, wrap);
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, wrap) : String(t).length * px * 0.62);
    root.setAttribute("style", "width:100%;height:auto;max-height:60vh;display:block");

    const ys = isMin ? [] : [0];
    for (let i = 0; i <= 300; i++) { const y = f(xa + (xb - xa) * i / 300); if (Number.isFinite(y)) ys.push(y); }
    let ya = Math.min(...ys), yb = Math.max(...ys);
    const yp = (yb - ya) * 0.08 || 1; ya -= yp; yb += yp;
    const xt = niceTicks(xa, xb, 6), yt = niceTicks(ya, yb, 5);
    // margins from the tick labels: the widest y tick on the left, half the outer x ticks
    const ml = Math.max(30, ...yt.map(t => tw(fmt(t), 11) + 10), tw(fmt(xt[0]), 11) / 2 + 4);
    const mr = Math.max(14, tw(fmt(xt[xt.length - 1]), 11) / 2 + 4);
    const sx = v => ml + (v - xa) / (xb - xa) * (W - ml - mr);
    const sy = v => mt + (yb - v) / (yb - ya) * (H - mt - mb);

    const clipId = `fw-newton-clip-${++uid}`;
    const defs = svg("defs", {}, root);
    svg("rect", { x: ml, y: mt, width: W - ml - mr, height: H - mt - mb }, svg("clipPath", { id: clipId }, defs));

    for (const t of xt) {
      svg("line", { x1: sx(t), x2: sx(t), y1: mt, y2: H - mb, stroke: C.grid, "stroke-width": 1 }, root);
      svg("text", { x: sx(t), y: H - mb + 16, "text-anchor": "middle", fill: C.muted, "font-size": 11 }, root, fmt(t));
    }
    for (const t of yt) {
      svg("line", { x1: ml, x2: W - mr, y1: sy(t), y2: sy(t), stroke: C.grid, "stroke-width": 1 }, root);
      svg("text", { x: ml - 6, y: sy(t) + 4, "text-anchor": "end", fill: C.muted, "font-size": 11 }, root, fmt(t));
    }
    if (!isMin) svg("line", { x1: ml, x2: W - mr, y1: sy(0), y2: sy(0), stroke: C.muted, "stroke-width": 1.5 }, root);

    const clipped = svg("g", { "clip-path": `url(#${clipId})` }, root);
    const curve = (fn, color, width, opacity) => {
      let d = "", pen = false;
      for (let i = 0; i <= 300; i++) {
        const x = xa + (xb - xa) * i / 300, y = fn(x);
        if (!Number.isFinite(y)) { pen = false; continue; }
        d += (pen ? "L" : "M") + sx(x).toFixed(1) + "," + sy(y).toFixed(1); pen = true;
      }
      return svg("path", { d, fill: "none", stroke: color, "stroke-width": width, "stroke-opacity": opacity, "stroke-linejoin": "round", "stroke-linecap": "round" }, clipped);
    };
    curve(f, C.s[0], 2, 1);

    const live = svg("g", {}, root);
    const liveClipped = svg("g", { "clip-path": `url(#${clipId})` }, root);
    const key = html("div", "display:flex;gap:1em;flex-wrap:wrap;font-size:.85em;margin:.4em 0 0 .5em", wrap);
    const keyItem = (color, text) => {
      const it = html("span", "display:inline-flex;align-items:center;gap:.35em", key);
      const s = svg("svg", { viewBox: "0 0 18 8", width: 18, height: 8 }, it);
      svg("line", { x1: 1, x2: 17, y1: 4, y2: 4, stroke: color, "stroke-width": 2, "stroke-linecap": "round" }, s);
      html("span", "", it, text);
    };
    keyItem(C.s[0], say("curve"));
    keyItem(C.s[1], isMin ? L.quad : L.tangent);

    let k = 0, timer = null, playing = false;

    function render() {
      live.textContent = ""; liveClipped.textContent = "";
      const x = xs[k], base = isMin ? sy(ya) : sy(0);
      const hasNext = k < last;
      let info;
      const xk = say("xk", { i: k }), next = say("xk", { i: k + 1 }), at = (key, v) => say(key, { xk, next, v: fmt(v) });
      if (!isMin) {
        const fx = f(x), t = tangentAt(g, dg, x);
        if (hasNext) {
          const x1 = xs[k + 1];
          svg("line", { x1: sx(xa), y1: sy(t.y0 + t.slope * (xa - x)), x2: sx(xb), y2: sy(t.y0 + t.slope * (xb - x)), stroke: C.s[1], "stroke-width": 2 }, liveClipped);
          svg("line", { x1: sx(x1), x2: sx(x1), y1: base, y2: sy(f(x1)), stroke: C.muted, "stroke-width": 1, "stroke-dasharray": "3 3" }, liveClipped);
        }
        svg("line", { x1: sx(x), x2: sx(x), y1: base, y2: sy(fx), stroke: C.muted, "stroke-width": 1, "stroke-dasharray": "3 3" }, liveClipped);
        svg("circle", { cx: sx(x), cy: sy(fx), r: 5, fill: C.s[1], stroke: C.bg, "stroke-width": 2 }, liveClipped);
        info = [at("xIs", x), at("fAt", fx), at("d1At", t.slope)];
        info.push(hasNext ? at("rootNext", xs[k + 1]) : (k < n ? say("flat") : L.done));
      } else {
        const mdl = quadModel(f, x), fx = mdl.f0;
        if (hasNext) {
          const q = t => mdl.f0 + mdl.d1 * (t - x) + mdl.d2 / 2 * (t - x) ** 2;
          let d = "";
          for (let i = 0; i <= 200; i++) { const t = xa + (xb - xa) * i / 200; d += (i ? "L" : "M") + sx(t).toFixed(1) + "," + sy(q(t)).toFixed(1); }
          svg("path", { d, fill: "none", stroke: C.s[1], "stroke-width": 2 }, liveClipped);
          const x1 = xs[k + 1];
          svg("line", { x1: sx(x1), x2: sx(x1), y1: base, y2: sy(f(x1)), stroke: C.muted, "stroke-width": 1, "stroke-dasharray": "3 3" }, liveClipped);
        }
        svg("line", { x1: sx(x), x2: sx(x), y1: base, y2: sy(fx), stroke: C.muted, "stroke-width": 1, "stroke-dasharray": "3 3" }, liveClipped);
        svg("circle", { cx: sx(x), cy: sy(fx), r: 5, fill: C.s[1], stroke: C.bg, "stroke-width": 2 }, liveClipped);
        info = [at("xIs", x), at("d1At", g(x)), at("d2At", dg(x))];
        info.push(hasNext ? at("minNext", xs[k + 1]) : (k < n ? say("zero2") : L.done));
      }
      // iterates on the horizontal axis; only the current one carries a label
      for (let i = 0; i <= k; i++) {
        const cur = i === k;
        svg("circle", { cx: sx(xs[i]), cy: base, r: cur ? 5 : 3.5, fill: cur ? C.fg : C.muted, stroke: C.bg, "stroke-width": 2 }, live);
      }
      svg("text", { x: sx(x), y: base - 10, "text-anchor": "middle", fill: C.fg, "font-size": 12 }, live, say("xMark", { i: k }));
      if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(root);
      readout.textContent = info.join("  |  ");
      playBtn.textContent = playing ? L.pause : L.play;
    }

    function stopTimer() { if (timer) { clearInterval(timer); timer = null; } }
    function step() { if (k >= last) return false; k++; render(); return k < last; }
    function setPlaying(on) {
      if (on === playing && !(on && ctl.reducedMotion)) return;
      stopTimer();
      if (on && ctl.reducedMotion) { k = last; playing = false; render(); return; }
      playing = on;
      if (on) {
        if (k >= last) k = 0;
        timer = setInterval(() => { if (!step()) setPlaying(false); }, 1000);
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
    return { stepsCount: last, destroy() { stopTimer(); wrap.remove(); } };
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
    compileExpr(params.f, ["x"]);
    if (params.df != null) compileExpr(params.df, ["x"]);
    if (params.d2f != null) compileExpr(params.d2f, ["x"]);
    if (!Number.isFinite(params.x0)) bad("x0 must be a number");
    if (params.mode !== "root" && params.mode !== "min") bad('mode must be "root" or "min"');
    if (!Number.isInteger(params.steps) || params.steps < 1 || params.steps > 20) bad("steps must be an integer between 1 and 20");
    if ((params.xmin == null) !== (params.xmax == null)) bad("give both xmin and xmax, or neither");
    if (params.xmin != null && !(Number.isFinite(params.xmin) && Number.isFinite(params.xmax) && params.xmin < params.xmax))
      bad("xmin and xmax must be numbers with xmin < xmax");
  }

  ForgeWidgets.register(NAME, {
    defaults: { lang: "en", decimal: ".", f: "x^2 - 2", x0: 3, mode: "root", df: null, d2f: null, steps: 5, xmin: null, xmax: null, labels: null },
    validate,
    mount,
    labelKeys: LABEL_KEYS,
    math: { compileExpr, deriv, deriv2, newtonStep, newtonRun, derivFns, tangentAt, quadModel, strings },
  });
})();

(() => {
  const NAME = "gradient-descent";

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
  // f takes the coordinates as separate arguments: f(x) in 1D, f(x, y) in 2D.
  function numGrad(f, p) {
    const h = 1e-5;
    return p.map((_, i) => {
      const a = p.slice(), b = p.slice();
      a[i] += h; b[i] -= h;
      return (f(...a) - f(...b)) / (2 * h);
    });
  }

  const gradStep = (grad, p, gamma) => { const g = grad(p); return p.map((v, i) => v - gamma * g[i]); };

  // path[0] = p0, path[i] = after i steps (n + 1 points).
  function gradRun(grad, p0, gamma, n) {
    const path = [p0.slice()];
    for (let i = 0; i < n; i++) path.push(gradStep(grad, path[i], gamma));
    return path;
  }

  const norm = p => Math.hypot(...p);
  function diverged(p, p0) {
    return !p.every(Number.isFinite) || norm(p) > 1e6 * Math.max(1, norm(p0));
  }

  // Largest |eigenvalue| of the numerical Hessian at p (1 or 2 variables): the "L" of a quadratic,
  // for which gradient descent with step gamma contracts iff gamma < 2 / L.
  function lipschitz(f, p) {
    const h = 1e-3, at = (d0, d1) => f(...p.map((v, i) => v + (i === 0 ? d0 : 0) + (i === 1 ? d1 : 0)));
    const f0 = f(...p);
    const hxx = (at(h, 0) - 2 * f0 + at(-h, 0)) / (h * h);
    if (p.length === 1) return Math.abs(hxx);
    const hyy = (at(0, h) - 2 * f0 + at(0, -h)) / (h * h);
    const hxy = (at(h, h) - at(h, -h) - at(-h, h) + at(-h, -h)) / (4 * h * h);
    const tr = (hxx + hyy) / 2, dd = Math.hypot((hxx - hyy) / 2, hxy);
    return Math.max(Math.abs(tr + dd), Math.abs(tr - dd));
  }

  // Marching squares: segments [x1, y1, x2, y2] of the level set f = level on an nx-by-ny grid of cells.
  function contourSegments(f, xa, xb, ya, yb, nx, ny, level) {
    const dx = (xb - xa) / nx, dy = (yb - ya) / ny, v = [];
    for (let i = 0; i <= nx; i++) { v.push([]); for (let j = 0; j <= ny; j++) v[i].push(f(xa + i * dx, ya + j * dy)); }
    // edges: 0 bottom, 1 right, 2 top, 3 left; corners: 0 bl, 1 br, 2 tr, 3 tl
    const TABLE = [[], [[3, 0]], [[0, 1]], [[3, 1]], [[1, 2]], null, [[0, 2]], [[3, 2]],
      [[3, 2]], [[0, 2]], null, [[1, 2]], [[3, 1]], [[0, 1]], [[3, 0]], []];
    const out = [];
    for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) {
      const c = [v[i][j], v[i + 1][j], v[i + 1][j + 1], v[i][j + 1]];
      if (!c.every(Number.isFinite)) continue;
      const idx = (c[0] > level ? 1 : 0) | (c[1] > level ? 2 : 0) | (c[2] > level ? 4 : 0) | (c[3] > level ? 8 : 0);
      const x0 = xa + i * dx, y0 = ya + j * dy;
      const t = (a, b) => (level - a) / (b - a);
      const edge = e => e === 0 ? [x0 + t(c[0], c[1]) * dx, y0]
        : e === 1 ? [x0 + dx, y0 + t(c[1], c[2]) * dy]
        : e === 2 ? [x0 + t(c[3], c[2]) * dx, y0 + dy]
        : [x0, y0 + t(c[0], c[3]) * dy];
      let segs = TABLE[idx];
      if (segs === null) {
        const centre = (c[0] + c[1] + c[2] + c[3]) / 4 > level;
        if (idx === 5) segs = centre ? [[0, 1], [3, 2]] : [[3, 0], [1, 2]];
        else segs = centre ? [[3, 0], [1, 2]] : [[0, 1], [3, 2]];
      }
      for (const [a, b] of segs) out.push([...edge(a), ...edge(b)]);
    }
    return out;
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
      aria: "Gradient descent", step: "Step", play: "Play", pause: "Pause", reset: "Reset", gamma: "γ",
      diverges: "diverges: γ too large", levels: "level curves of f", path: "iterates",
      f: "f", x: "x", k: "k", curve: "{f}({x})", iterate: "{x}_{i} = {v}",
    },
    fr: {
      aria: "Descente de gradient", step: "Pas suivant", play: "Lecture", pause: "Pause", reset: "Réinitialiser", gamma: "pas γ",
      diverges: "diverge : pas γ trop grand", levels: "lignes de niveau de f", path: "itérés",
      f: "f", x: "x", k: "k", curve: "{f}({x})", iterate: "{x}_{i} = {v}",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  let uid = 0;

  // ---------- widget ----------
  function mount(el, params, ctl) {
    ctl = ctl || {};
    const L = Object.assign({}, strings(params.lang), params.labels || {});
    const say = (key, vars) => fill(L[key], Object.assign({}, L, vars || {}));
    const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const fmt = v => dec(fmtNum(v));
    const sep = params.decimal === "," ? " ; " : ", ";
    const two = Array.isArray(params.x0);
    const vars = two ? ["x", "y"] : ["x"];
    const f = compileExpr(params.f, vars);
    const p0 = two ? params.x0.slice() : [params.x0];
    const gfn = !two && params.df ? compileExpr(params.df, ["x"]) : null;
    const grad = gfn ? p => [gfn(p[0])] : p => numGrad(f, p);
    const N = params.steps;

    // reference run with a safe step: locates the minimiser to frame the plot
    const Lc = lipschitz(f, p0);
    const safe = Lc > 1e-9 ? 1 / Lc : 0.1;
    const ref = gradRun(grad, p0, safe, 300);
    const xstar = ref[ref.length - 1].every(Number.isFinite) && !diverged(ref[ref.length - 1], p0) ? ref[ref.length - 1] : p0;
    const gammaMax = params.gammaMax || (Lc > 1e-9 ? 2.5 / Lc : 1);

    const wrap = html("div", "font:inherit;color:" + C.fg, el);
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, wrap) : String(t).length * px * 0.62);
    const W = 640, H = 360, mt = 10, mb = 28, ph = H - mt - mb;
    let ml = 44, mr = 14, pw = W - ml - mr;
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": L.aria }, wrap);
    root.setAttribute("style", "width:100%;height:auto;max-height:60vh;display:block");

    // domain
    // frame p0, the minimiser, and the run with the initial gamma (ignoring points that fly far away)
    const run0 = gradRun(grad, p0, params.gamma, N);
    const ext = i => {
      let lo = Math.min(p0[i], xstar[i]), hi = Math.max(p0[i], xstar[i]);
      const e = (hi - lo) || 1, keep = run0.filter(q => q.every((v, j) => {
        const l = Math.min(p0[j], xstar[j]), h = Math.max(p0[j], xstar[j]), ej = (h - l) || 1;
        return v >= l - 2 * ej && v <= h + 2 * ej;
      }));
      for (const q of keep) { lo = Math.min(lo, q[i]); hi = Math.max(hi, q[i]); }
      const pad = Math.max((hi - lo) * 0.2, e * 0.1);
      return [lo - pad, hi + pad];
    };
    let [xa, xb] = ext(0), ya, yb;
    if (params.xmin != null) { xa = params.xmin; xb = params.xmax; }
    let square = null;
    if (two) {
      [ya, yb] = ext(1);
      if (params.ymin != null) { ya = params.ymin; yb = params.ymax; }
      // equal scale on both axes so ellipses look like ellipses
      const raw = [xa, xb, ya, yb];
      square = () => {
        const [x0, x1, y0, y1] = raw;
        const s = Math.max((x1 - x0) / pw, (y1 - y0) / ph), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
        xa = cx - s * pw / 2; xb = cx + s * pw / 2; ya = cy - s * ph / 2; yb = cy + s * ph / 2;
      };
      square();
    } else {
      const ys = [];
      for (let i = 0; i <= 300; i++) { const y = f(xa + (xb - xa) * i / 300); if (Number.isFinite(y)) ys.push(y); }
      ya = Math.min(...ys); yb = Math.max(...ys);
      const yp = (yb - ya) * 0.08 || 1; ya -= yp; yb += yp;
    }
    // margins from the tick labels: the widest y tick on the left, half the outer x ticks
    let xt = niceTicks(xa, xb, 6), yt = niceTicks(ya, yb, 5);
    ml = Math.max(30, ...yt.map(t => tw(fmt(t), 11) + 10), tw(fmt(xt[0]), 11) / 2 + 4);
    mr = Math.max(14, tw(fmt(xt[xt.length - 1]), 11) / 2 + 4);
    pw = W - ml - mr;
    if (square) { square(); xt = niceTicks(xa, xb, 6); yt = niceTicks(ya, yb, 5); } // the frame for the new width
    const sx = v => ml + (v - xa) / (xb - xa) * pw;
    const sy = v => mt + (yb - v) / (yb - ya) * ph;

    const clipId = `fw-gd-clip-${++uid}`;
    svg("rect", { x: ml, y: mt, width: pw, height: ph }, svg("clipPath", { id: clipId }, svg("defs", {}, root)));
    for (const t of xt) {
      svg("line", { x1: sx(t), x2: sx(t), y1: mt, y2: H - mb, stroke: C.grid, "stroke-width": 1 }, root);
      svg("text", { x: sx(t), y: H - mb + 16, "text-anchor": "middle", fill: C.muted, "font-size": 11 }, root, fmt(t));
    }
    for (const t of yt) {
      svg("line", { x1: ml, x2: W - mr, y1: sy(t), y2: sy(t), stroke: C.grid, "stroke-width": 1 }, root);
      svg("text", { x: ml - 6, y: sy(t) + 4, "text-anchor": "end", fill: C.muted, "font-size": 11 }, root, fmt(t));
    }
    const clipped = svg("g", { "clip-path": `url(#${clipId})` }, root);

    const key = html("div", "display:flex;gap:1em;flex-wrap:wrap;font-size:.85em;margin:.4em 0 0 .5em", wrap);
    const keyItem = (color, text) => {
      const it = html("span", "display:inline-flex;align-items:center;gap:.35em", key);
      const s = svg("svg", { viewBox: "0 0 18 8", width: 18, height: 8 }, it);
      svg("line", { x1: 1, x2: 17, y1: 4, y2: 4, stroke: color, "stroke-width": 2, "stroke-linecap": "round" }, s);
      html("span", "", it, text);
    };

    if (!two) {
      let d = "", pen = false;
      for (let i = 0; i <= 300; i++) {
        const x = xa + (xb - xa) * i / 300, y = f(x);
        if (!Number.isFinite(y)) { pen = false; continue; }
        d += (pen ? "L" : "M") + sx(x).toFixed(1) + "," + sy(y).toFixed(1); pen = true;
      }
      svg("path", { d, fill: "none", stroke: C.s[0], "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, clipped);
      keyItem(C.s[0], say("curve"));
    } else {
      // level curves between the minimum and f(x0), light to dark in one hue
      const fmin = f(...xstar), fstart = f(...p0), levels = [0.02, 0.06, 0.14, 0.28, 0.5, 0.75, 1].map(r => fmin + (fstart - fmin) * r);
      levels.forEach((lv, i) => {
        const segs = contourSegments(f, xa, xb, ya, yb, 90, Math.round(90 * ph / pw), lv);
        const d = segs.map(s => `M${sx(s[0]).toFixed(1)},${sy(s[1]).toFixed(1)}L${sx(s[2]).toFixed(1)},${sy(s[3]).toFixed(1)}`).join("");
        svg("path", { d, fill: "none", stroke: C.s[0], "stroke-width": 1.5, "stroke-opacity": 0.25 + 0.55 * i / (levels.length - 1), "stroke-linecap": "round" }, clipped);
      });
      svg("path", { d: `M${sx(xstar[0]) - 5},${sy(xstar[1])}h10M${sx(xstar[0])},${sy(xstar[1]) - 5}v10`, fill: "none", stroke: C.muted, "stroke-width": 1.5 }, clipped);
      keyItem(C.s[0], L.levels);
    }
    keyItem(C.s[1], L.path);
    if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(root);

    const live = svg("g", { "clip-path": `url(#${clipId})` }, root);
    const readout = html("div", "font-size:.9em;margin:.4em 0 .2em .5em;font-variant-numeric:tabular-nums", wrap);
    readout.setAttribute("aria-live", "polite");
    const controls = html("div", "display:flex;gap:.5em;align-items:center;flex-wrap:wrap;margin:.3em 0 0 .5em", wrap);

    let gamma = params.gamma, path = [], k = 0, timer = null, playing = false;
    const point = p => [sx(p[0]), two ? sy(p[1]) : sy(f(p[0]))];

    function recompute() { path = gradRun(grad, p0, gamma, N); }

    function render() {
      live.textContent = "";
      const shown = path.slice(0, k + 1), pts = shown.map(point).filter(q => q.every(Number.isFinite));
      if (pts.length > 1) {
        svg("polyline", {
          points: shown.filter(p => p.every(Number.isFinite)).map(p => point(p).map(v => v.toFixed(1)).join(",")).join(" "),
          fill: "none", stroke: C.s[1], "stroke-width": 1.5, "stroke-linejoin": "round",
        }, live);
      }
      shown.forEach((p, i) => {
        if (!p.every(Number.isFinite)) return;
        const q = point(p), cur = i === k;
        const dot = svg("circle", { cx: q[0], cy: q[1], r: cur ? 5.5 : 3.5, fill: cur ? C.s[1] : C.bg, stroke: C.s[1], "stroke-width": cur ? 2 : 1.5 }, live);
        svg("title", {}, dot, say("iterate", { i, v: p.map(fmt).join(sep) }));
      });
      const cur = path[k], f0 = f(...p0), fk = f(...cur);
      const div = diverged(cur, p0) || (k > 0 && !(fk <= f0 + 1e-9 * (1 + Math.abs(f0)))); // f went up: the step is too large
      const bits = [`${L.k} = ${k}`, `${L.x} = ${cur.map(fmt).join(sep)}`, `${L.f} = ${fmt(fk)}`, `${L.gamma} = ${dec(gamma.toFixed(3))}`];
      if (div) bits.push(L.diverges);
      readout.textContent = bits.join("  |  ");
      gammaVal.textContent = dec(gamma.toFixed(3));
      playBtn.textContent = playing ? L.pause : L.play;
    }

    function stopTimer() { if (timer) { clearInterval(timer); timer = null; } }
    function step() { if (k >= N) return false; k++; render(); return k < N; }
    function setPlaying(on) {
      if (on === playing && !(on && ctl.reducedMotion)) return;
      stopTimer();
      if (on && ctl.reducedMotion) { k = N; playing = false; render(); return; }
      playing = on;
      if (on) {
        if (k >= N) k = 0;
        timer = setInterval(() => { if (!step()) setPlaying(false); }, 600);
      }
      render();
    }

    button(L.step, controls, () => { setPlaying(false); step(); });
    const playBtn = button(L.play, controls, () => setPlaying(!playing));
    button(L.reset, controls, () => { setPlaying(false); k = 0; render(); });
    const sl = html("label", "display:inline-flex;align-items:center;gap:.5em;margin-left:.5em", controls);
    html("span", "", sl, L.gamma);
    const slider = html("input", "width:min(260px,40vw)", sl);
    slider.type = "range"; slider.min = 0; slider.max = gammaMax; slider.step = gammaMax / 500; slider.value = gamma;
    slider.setAttribute("aria-label", L.gamma);
    const gammaVal = html("span", "min-width:3.5em;font-variant-numeric:tabular-nums", sl);
    slider.addEventListener("input", () => {
      gamma = parseFloat(slider.value); stopTimer(); playing = false;
      recompute(); k = N; render();   // show the whole run at once: that is what the slider is for
    });
    if (ctl.onStep) ctl.onStep(() => step());
    if (ctl.onPlay) ctl.onPlay(on => setPlaying(!!on));

    recompute();
    render();
    return { stepsCount: N, destroy() { stopTimer(); wrap.remove(); } };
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
    const two = Array.isArray(params.x0);
    if (two ? !(params.x0.length === 2 && params.x0.every(Number.isFinite)) : !Number.isFinite(params.x0))
      bad("x0 must be a number (1D) or an [x, y] pair (2D)");
    const f = compileExpr(params.f, two ? ["x", "y"] : ["x"]);
    if (!Number.isFinite(f(...(two ? params.x0 : [params.x0])))) bad("f must be finite at x0");
    if (params.df != null) { if (two) bad("df is only for 1D"); compileExpr(params.df, ["x"]); }
    if (!(Number.isFinite(params.gamma) && params.gamma >= 0)) bad("gamma must be a number >= 0");
    if (params.gammaMax != null && !(Number.isFinite(params.gammaMax) && params.gammaMax > 0)) bad("gammaMax must be a number > 0");
    if (!Number.isInteger(params.steps) || params.steps < 1 || params.steps > 100) bad("steps must be an integer between 1 and 100");
    const range = (lo, hi, nm) => {
      if ((lo == null) !== (hi == null)) bad(`give both ${nm}min and ${nm}max, or neither`);
      if (lo != null && !(Number.isFinite(lo) && Number.isFinite(hi) && lo < hi)) bad(`${nm}min and ${nm}max must be numbers with min < max`);
    };
    range(params.xmin, params.xmax, "x");
    range(params.ymin, params.ymax, "y");
  }

  ForgeWidgets.register(NAME, {
    defaults: { lang: "en", decimal: ".", f: "x^2", x0: 3, gamma: 0.2, steps: 12, gammaMax: null, df: null, xmin: null, xmax: null, ymin: null, ymax: null, labels: null },
    validate,
    mount,
    labelKeys: LABEL_KEYS,
    math: { compileExpr, numGrad, gradStep, gradRun, diverged, lipschitz, contourSegments, strings },
  });
})();

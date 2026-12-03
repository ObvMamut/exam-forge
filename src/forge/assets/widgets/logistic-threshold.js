(() => {
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    bg: "var(--fw-bg, #fff)", fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)",
    grid: "var(--fw-grid, #d8dee4)", accent: "var(--fw-accent, #0969da)",
    s1: "var(--fw-series-1, #0969da)", s2: "var(--fw-series-2, #cf222e)",
  };
  const fail = (msg) => { throw new Error("logistic-threshold: " + msg); };

  // ---------- pure maths ----------
  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function logistic(z) {
    if (z >= 0) return 1 / (1 + Math.exp(-z));
    const e = Math.exp(z);
    return e / (1 + e);
  }
  const prob = (a, b, x) => logistic(a + b * x);
  // x where pi(x) = t, i.e. a + b x = logit(t); for t = 1/2 this is -a/b. null when b = 0.
  function boundary(a, b, t = 0.5) {
    if (b === 0) return null;
    return (Math.log(t / (1 - t)) - a) / b;
  }
  const predict = (a, b, x, t = 0.5) => (prob(a, b, x) >= t ? 1 : 0);
  function errorRate(a, b, xs, ys, t = 0.5) {
    let e = 0;
    for (let i = 0; i < xs.length; i++) if (predict(a, b, xs[i], t) !== ys[i]) e++;
    return e / xs.length;
  }
  const softplus = (z) => Math.max(z, 0) + Math.log1p(Math.exp(-Math.abs(z)));
  function logLik(a, b, xs, ys) {
    let s = 0;
    for (let i = 0; i < xs.length; i++) {
      const z = a + b * xs[i];
      s -= ys[i] === 1 ? softplus(-z) : softplus(z);
    }
    return s;
  }
  // Newton-Raphson (IRLS) maximum likelihood; coefficients are capped so perfectly separable data stays finite
  function fit(xs, ys, iters = 60) {
    let a = 0, b = 0;
    for (let it = 0; it < iters; it++) {
      let g0 = 0, g1 = 0, h00 = 1e-8, h01 = 0, h11 = 1e-8;
      for (let i = 0; i < xs.length; i++) {
        const p = prob(a, b, xs[i]), w = p * (1 - p), r = ys[i] - p;
        g0 += r; g1 += r * xs[i];
        h00 += w; h01 += w * xs[i]; h11 += w * xs[i] * xs[i];
      }
      const det = h00 * h11 - h01 * h01;
      if (!(Math.abs(det) > 1e-14)) break;
      const da = (h11 * g0 - h01 * g1) / det, db = (-h01 * g0 + h00 * g1) / det;
      a = Math.max(-60, Math.min(60, a + da));
      b = Math.max(-60, Math.min(60, b + db));
      if (Math.abs(da) + Math.abs(db) < 1e-10) break;
    }
    return { a, b };
  }
  function makeData(n, trueA, trueB, xMin, xMax, seed) {
    const rng = mulberry32(seed), x = [], y = [];
    for (let i = 0; i < n; i++) {
      const xi = xMin + rng() * (xMax - xMin);
      x.push(xi);
      y.push(rng() < prob(trueA, trueB, xi) ? 1 : 0);
    }
    return { x, y };
  }

  // ---------- DOM helpers ----------
  const S = (tag, attrs, parent, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  };
  const H = (tag, attrs, parent, text) => {
    const e = document.createElement(tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  };
  const fmtNum = (x, d = 2) => String(Math.round(x * 10 ** d) / 10 ** d);

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label).
  const STRINGS = {
    en: {
      aria: "Logistic curve with decision threshold", threshold: "threshold", fit: "Fit (maximum likelihood)",
      a: "a", b: "b", x: "x", pi: "π", P: "P", Y: "Y", e: "e", xStar: "{x}*",
      xLabel: "{x}", yLabel: "{pi}({x}) = {P}({Y} = 1 | {x})", curve: "{pi}({x})",
      model: "{pi}({x}) = 1/(1+{e}^−({av} {sign} {bv}{x}))",
      constant: "{b} = 0: {pi} is constant, no boundary", outside: "boundary {xStar} = {v} is outside the data range",
      cls: "class", wrong: "misclassified", boundary: "decision boundary {xStar}", noBoundary: "no boundary", boundaryAt: "boundary {xStar}",
      boundaryMark: "{xStar} = {v}", boundaryHalf: "{xStar} = −{a}/{b} = {v}", thresholdMark: "{threshold} {v}",
      pointTip: "{x} = {xv}, {cls} {y}, {pi} = {pv}",
      errors: "errors {w}/{n} ({pc} %)", loglik: "log-likelihood",
    },
    fr: {
      aria: "Courbe logistique et seuil de décision", threshold: "seuil", fit: "Ajuster (maximum de vraisemblance)",
      a: "a", b: "b", x: "x", pi: "π", P: "P", Y: "Y", e: "e", xStar: "{x}*",
      xLabel: "{x}", yLabel: "{pi}({x}) = {P}({Y} = 1 | {x})", curve: "{pi}({x})",
      model: "{pi}({x}) = 1/(1+{e}^−({av} {sign} {bv}{x}))",
      constant: "{b} = 0 : {pi} est constante, pas de frontière", outside: "frontière {xStar} = {v} hors de la plage des données",
      cls: "classe", wrong: "mal classé", boundary: "frontière de décision {xStar}", noBoundary: "pas de frontière", boundaryAt: "frontière {xStar}",
      boundaryMark: "{xStar} = {v}", boundaryHalf: "{xStar} = −{a}/{b} = {v}", thresholdMark: "{threshold} {v}",
      pointTip: "{x} = {xv}, {cls} {y}, {pi} = {pv}",
      errors: "erreurs {w}/{n} ({pc} %)", loglik: "log-vraisemblance",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  ForgeWidgets.register("logistic-threshold", {
    defaults: { lang: "en", decimal: ".", a: -3, b: 0.6, threshold: 0.5, n: 60, seed: 5, trueA: -8, trueB: 1.6, xMin: 0, xMax: 10 },
    labelKeys: LABEL_KEYS,
    validate(p) {
      if (!p) fail("params missing");
      if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") fail('lang must be "en" or "fr"');
      if (p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") fail('decimal must be "." or ","');
      if (p.labels != null) {
        if (typeof p.labels !== "object" || Array.isArray(p.labels)) fail("labels must be an object");
        const bad = Object.keys(p.labels).filter((k) => !LABEL_KEYS.includes(k));
        if (bad.length) fail(`unknown labels key(s) ${bad.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
        for (const k in p.labels) if (typeof p.labels[k] !== "string") fail(`labels.${k} must be a string`);
      }
      for (const k of ["a", "b"]) if (typeof p[k] !== "number" || !isFinite(p[k])) fail(`${k} must be a finite number`);
      const t = p.threshold === undefined ? 0.5 : p.threshold;
      if (typeof t !== "number" || !(t > 0 && t < 1)) fail("threshold must be in (0, 1)");
      const n = p.n === undefined ? 60 : p.n;
      if (!Number.isInteger(n) || n < 2 || n > 2000) fail("n must be an integer in [2, 2000]");
      const lo = p.xMin === undefined ? 0 : p.xMin, hi = p.xMax === undefined ? 10 : p.xMax;
      if (typeof lo !== "number" || typeof hi !== "number" || !(lo < hi)) fail("xMin must be < xMax");
    },
    mount(el, params, ctl) {
      const W = 760, Ht = 430, M = { l: 56, r: 24, t: 34, b: 80 };
      const T = Object.assign({}, strings(params.lang), params.labels || {});
      const say = (key, vars) => fill(T[key], Object.assign({}, T, { xStar: fill(T.xStar, T) }, vars || {}));
      const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
      const fmt = (x, d) => dec(fmtNum(x, d));
      const { xMin, xMax } = params;
      const data = makeData(params.n, params.trueA, params.trueB, xMin, xMax, params.seed);
      const jr = mulberry32(params.seed + 101);
      const jitter = data.x.map(() => (jr() - 0.5) * 0.06);
      let a = params.a, b = params.b, t = params.threshold, timer = null;
      const MLE = fit(data.x, data.y);

      const root = H("div", { style: "width:100%" }, el);
      const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, el) : String(t).length * px * 0.62);
      // margins from the labels: the y ticks then the rotated axis name; half the outer x ticks
      M.l = Math.max(40, ...[0, 0.25, 0.5, 0.75, 1].map((p) => tw(fmt(p), 12) + 8 + 26), tw(fmt(xMin, 1), 12) / 2 + 4);
      M.r = Math.max(24, tw(fmt(xMax, 1), 12) / 2 + 4);
      const svg = S("svg", { viewBox: `0 0 ${W} ${Ht}`, role: "img", "aria-label": T.aria,
        style: "width:100%;max-height:60vh;display:block;font-family:inherit" }, root);
      const g = S("g", {}, svg);
      const ctrls = H("div", { style: "display:grid;grid-template-columns:auto 1fr auto;gap:.25rem .75rem;align-items:center;margin-top:.5rem;font-size:.9em;color:" + C.fg }, root);
      function slider(label, min, max, step, val) {
        H("span", {}, ctrls, label);
        const inp = H("input", { type: "range", min, max, step, value: val, "aria-label": label }, ctrls);
        const out = H("span", { style: "min-width:3.5em;font-variant-numeric:tabular-nums;text-align:right" }, ctrls);
        return { inp, out };
      }
      const sa = slider(T.a, -20, 20, 0.1, a), sb = slider(T.b, -4, 4, 0.05, b), st = slider(T.threshold, 0.05, 0.95, 0.05, t);
      const bar = H("div", { style: "display:flex;gap:.5rem;margin-top:.25rem" }, root);
      const bFit = H("button", { type: "button" }, bar, T.fit);
      const info = H("div", { style: "margin-top:.25rem;font-size:.9em;color:" + C.fg, "aria-live": "polite" }, root);

      const x = (v) => M.l + ((v - xMin) / (xMax - xMin)) * (W - M.l - M.r);
      const y = (p) => M.t + (1 - p) * (Ht - M.t - M.b);

      function draw() {
        g.textContent = "";
        const xb = boundary(a, b, t);
        // decision regions (washes) under everything
        const xbIn = xb === null ? null : Math.min(xMax, Math.max(xMin, xb));
        const low = b > 0 ? 0 : 1, high = 1 - low; // predicted class for x below / above the boundary
        const region = (x0, x1, cls) => x1 > x0 && S("rect", { x: x(x0), y: M.t, width: x(x1) - x(x0), height: Ht - M.t - M.b,
          fill: cls ? C.s2 : C.s1, opacity: 0.07 }, g);
        if (xb === null) region(xMin, xMax, predict(a, b, xMin, t));
        else { region(xMin, xbIn, low); region(xbIn, xMax, high); }
        for (let k = 0; k <= 4; k++) {
          const p = k / 4;
          S("line", { x1: M.l, x2: W - M.r, y1: y(p), y2: y(p), stroke: C.grid, "stroke-width": 1 }, g);
          S("text", { x: M.l - 8, y: y(p) + 4, "text-anchor": "end", fill: C.muted, "font-size": 12 }, g, fmt(p));
        }
        for (let k = 0; k <= 5; k++) {
          const v = xMin + ((xMax - xMin) * k) / 5;
          S("text", { x: x(v), y: Ht - M.b + 18, "text-anchor": "middle", fill: C.muted, "font-size": 12 }, g, fmt(v, 1));
        }
        S("text", { x: (M.l + W - M.r) / 2, y: Ht - 36, "text-anchor": "middle", fill: C.fg, "font-size": 13 }, g, say("xLabel"));
        S("text", { x: 14, y: (M.t + Ht - M.b) / 2, "text-anchor": "middle", fill: C.fg, "font-size": 13,
          transform: `rotate(-90 14 ${(M.t + Ht - M.b) / 2})` }, g, say("yLabel"));
        // threshold
        S("line", { x1: M.l, x2: W - M.r, y1: y(t), y2: y(t), stroke: C.muted, "stroke-width": 1.2, "stroke-dasharray": "5 4" }, g);
        S("text", { x: W - M.r - 4, y: y(t) - 6, "text-anchor": "end", fill: C.fg, "font-size": 12 }, g, say("thresholdMark", { v: fmt(t) }));
        // curve
        const pts = [];
        for (let i = 0; i <= 300; i++) { const v = xMin + ((xMax - xMin) * i) / 300; pts.push(`${x(v).toFixed(1)},${y(prob(a, b, v)).toFixed(1)}`); }
        S("path", { d: "M" + pts.join("L"), fill: "none", stroke: C.fg, "stroke-width": 2.5, "stroke-linejoin": "round", "stroke-linecap": "round" }, g);
        // boundary
        if (xb !== null && xb >= xMin && xb <= xMax) {
          S("line", { x1: x(xb), x2: x(xb), y1: M.t, y2: Ht - M.b, stroke: C.accent, "stroke-width": 2 }, g);
          S("circle", { cx: x(xb), cy: y(t), r: 5, fill: C.accent, stroke: C.bg, "stroke-width": 2 }, g);
          const mark = say(t === 0.5 ? "boundaryHalf" : "boundaryMark", { v: fmt(xb) }), half = tw(mark, 13) / 2 + 2;
          S("text", { x: Math.min(Math.max(x(xb), M.l + half), W - M.r - half), y: M.t - 14, "text-anchor": "middle", fill: C.fg, "font-size": 13, "font-weight": 600 },
            g, mark);
        } else {
          S("text", { x: (M.l + W - M.r) / 2, y: M.t - 14, "text-anchor": "middle", fill: C.fg, "font-size": 13 }, g,
            xb === null ? say("constant") : say("outside", { v: fmt(xb) }));
        }
        // points: class 0 circles at the bottom (blue), class 1 diamonds at the top (red); misclassified ones are ringed
        let wrong = 0;
        for (let i = 0; i < data.x.length; i++) {
          const yi = data.y[i], bad = predict(a, b, data.x[i], t) !== yi;
          if (bad) wrong++;
          const cx = x(data.x[i]), cy = y(yi ? 0.965 + jitter[i] : 0.035 + jitter[i]);
          const col = yi ? C.s2 : C.s1;
          const m = yi ? S("path", { d: `M${cx},${cy - 5.5}L${cx + 5.5},${cy}L${cx},${cy + 5.5}L${cx - 5.5},${cy}Z`, fill: col, stroke: C.bg, "stroke-width": 1.5 }, g)
            : S("circle", { cx, cy, r: 4.5, fill: col, stroke: C.bg, "stroke-width": 1.5 }, g);
          S("title", {}, m, say("pointTip", { xv: fmt(data.x[i]), y: yi, pv: fmt(prob(a, b, data.x[i])) }) + (bad ? ` (${T.wrong})` : ""));
          if (bad) S("circle", { cx, cy, r: 9, fill: "none", stroke: C.fg, "stroke-width": 1.5 }, g);
        }
        // legend (below the x axis, clear of the data): each entry placed after the previous one's text
        const ly = Ht - 12, items = [`${T.cls} 0`, `${T.cls} 1`, T.wrong, say("curve"), say("boundary")];
        const gap = 28, room = W - M.l - 8, pads = [10, 12, 20, 26, 8];
        const total = items.reduce((s, t, i) => s + pads[i] + tw(t, 12), 0) + gap * (items.length - 1);
        const size = Math.max(9, Math.min(12, 12 * room / total));
        const k = size / 12;
        let lx = M.l + Math.max(0, (room - total * k) / 2);
        const at = [];
        items.forEach((t, i) => { at.push(lx); lx += (pads[i] + tw(t, 12) + gap) * k; });
        S("circle", { cx: at[0], cy: ly - 4, r: 4.5, fill: C.s1 }, g);
        S("path", { d: `M${at[1]},${ly - 10}l5.5,5.5l-5.5,5.5l-5.5,-5.5Z`, fill: C.s2 }, g);
        S("circle", { cx: at[2] + 6, cy: ly - 4, r: 8, fill: "none", stroke: C.fg, "stroke-width": 1.5 }, g);
        S("line", { x1: at[3], x2: at[3] + 20, y1: ly - 4, y2: ly - 4, stroke: C.fg, "stroke-width": 2.5 }, g);
        S("line", { x1: at[4], x2: at[4], y1: ly - 12, y2: ly + 2, stroke: C.accent, "stroke-width": 2 }, g);
        items.forEach((t, i) => S("text", { x: at[i] + pads[i] * k, y: ly, fill: C.fg, "font-size": size.toFixed(1) }, g, t));
        if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(svg);
        sa.out.textContent = fmt(a, 1); sb.out.textContent = fmt(b, 2); st.out.textContent = fmt(t);
        info.textContent = `${say("model", { av: fmt(a), sign: b < 0 ? "−" : "+", bv: fmt(Math.abs(b)) })} · ` +
          (xb === null ? T.noBoundary : `${say("boundaryAt")} = ${fmt(xb)}`) +
          ` · ${say("errors", { w: wrong, n: data.x.length, pc: fmt((100 * wrong) / data.x.length, 1) })} · ${T.loglik} ${fmt(logLik(a, b, data.x, data.y), 1)}`;
      }
      const clampA = (v) => Math.max(-20, Math.min(20, v)), clampB = (v) => Math.max(-4, Math.min(4, v));
      function set(na, nb) { a = na; b = nb; sa.inp.value = a; sb.inp.value = b; draw(); }
      function stop() { if (timer) { clearInterval(timer); timer = null; } }
      function goFit(on) {
        stop();
        if (on === false) return;
        const ta = clampA(MLE.a), tb = clampB(MLE.b);
        if (ctl.reducedMotion) return set(ta, tb);
        const a0 = a, b0 = b; let k = 0;
        timer = setInterval(() => {
          k++;
          const f = 1 - Math.pow(1 - k / 40, 3);
          set(a0 + (ta - a0) * f, b0 + (tb - b0) * f);
          if (k >= 40) stop();
        }, 30);
      }
      sa.inp.addEventListener("input", () => { stop(); set(+sa.inp.value, b); });
      sb.inp.addEventListener("input", () => { stop(); set(a, +sb.inp.value); });
      st.inp.addEventListener("input", () => { stop(); t = +st.inp.value; draw(); });
      bFit.addEventListener("click", () => goFit(true));
      if (ctl.onPlay) ctl.onPlay((playing) => goFit(playing));
      draw();
      return { destroy() { stop(); el.textContent = ""; }, stepsCount: 0 };
    },
    math: { mulberry32, logistic, prob, boundary, predict, errorRate, logLik, fit, makeData, strings },
  });
})();

(() => {
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    bg: "var(--fw-bg, #fff)", fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)",
    grid: "var(--fw-grid, #d8dee4)", accent: "var(--fw-accent, #0969da)",
    s1: "var(--fw-series-1, #0969da)", s2: "var(--fw-series-2, #cf222e)",
  };
  const fail = (msg) => { throw new Error("monte-carlo: " + msg); };

  // ---------- pure maths ----------
  const FUNCTIONS = {
    "quarter-circle": { label: "√(1−u²)", g: (u) => Math.sqrt(Math.max(0, 1 - u * u)), exact: Math.PI / 4 },
    square: { label: "u²", g: (u) => u * u, exact: 1 / 3 },
    sine: { label: "sin(πu)", g: (u) => Math.sin(Math.PI * u), exact: 2 / Math.PI },
    exp: { label: "e^(−u)", g: (u) => Math.exp(-u), exact: 1 - Math.exp(-1) },
  };
  const g = (name, u) => FUNCTIONS[name].g(u);
  const exact = (name) => FUNCTIONS[name].exact;
  function simpson(f, a, b, n) {
    const h = (b - a) / n;
    let s = f(a) + f(b);
    for (let i = 1; i < n; i++) s += f(a + i * h) * (i % 2 ? 4 : 2);
    return (s * h) / 3;
  }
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
  // n darts uniform in [0,1]^2; hit = under the curve; gu = g(U) (the "mean" estimator's values)
  function throwDarts(name, n, rng) {
    const u = [], v = [], hit = [], gu = [];
    for (let i = 0; i < n; i++) {
      const a = rng(), b = rng(), gv = g(name, a);
      u.push(a); v.push(b); gu.push(gv); hit.push(b <= gv ? 1 : 0);
    }
    return { u, v, hit, gu };
  }
  // running mean, sample sd (n-1), and the half-width 1.96 * sd / sqrt(n) after each observation (Welford)
  function runningStats(values) {
    const mean = [], sd = [], half = [];
    let m = 0, m2 = 0;
    for (let i = 0; i < values.length; i++) {
      const k = i + 1, d = values[i] - m;
      m += d / k;
      m2 += d * (values[i] - m);
      const s = k > 1 ? Math.sqrt(m2 / (k - 1)) : NaN;
      mean.push(m);
      sd.push(s);
      half.push(k > 1 ? (1.96 * s) / Math.sqrt(k) : Infinity);
    }
    return { mean, sd, half };
  }

  // "nice" tick positions (1, 2 or 5 times a power of ten) inside [lo, hi]
  function niceTicks(lo, hi, target) {
    const raw = (hi - lo) / target, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw * 0.999);
    const out = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v / step) * step);
    return out;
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
  const fmtNum = (x, d = 4) => String(Math.round(x * 10 ** d) / 10 ** d);
  let uid = 0;
  const FN_KEY = { "quarter-circle": "fnQuarter", square: "fnSquare", sine: "fnSine", exp: "fnExp" };

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label).
  const STRINGS = {
    en: {
      aria: "Monte-Carlo darts and running estimate", fnAria: "Function g", estAria: "Estimator",
      hit: "darts: share under the curve", mean: "mean of {g}({U}ᵢ)", play: "Play", pause: "Pause", reset: "Reset",
      under: "under the curve", above: "above", nAxis: "{n} (log scale)", title: "estimate {thetaHat} and {band}",
      running: "{thetaHat} (running)", throwSome: "{n} = {v}: throw some darts.",
      interval: "interval", contains: "contains", misses: "misses",
      g: "g", u: "u", U: "U", n: "n", theta: "θ", thetaHat: "θ̂", sigmaHat: "σ̂",
      fnQuarter: "√(1−{u}²)", fnSquare: "{u}²", fnSine: "sin(π{u})", fnExp: "e^(−{u})",
      gDef: "{g}({u}) = {expr}", integral: "{theta} = ∫₀¹ {g}({u}) d{u}", band: "±{z}·{sigmaHat}/√{n}", thetaIs: "{theta} = {v}",
      readout: "{n} = {nv} · {thetaHat} = {m} · {sigmaHat} = {s} · {interval} {range} · {verdict} {theta} = {t}",
    },
    fr: {
      aria: "Fléchettes de Monte-Carlo et estimation en cours", fnAria: "Fonction g", estAria: "Estimateur",
      hit: "fléchettes : proportion sous la courbe", mean: "moyenne des {g}({U}ᵢ)", play: "Lecture", pause: "Pause", reset: "Réinitialiser",
      under: "sous la courbe", above: "au-dessus", nAxis: "{n} (échelle log)", title: "estimation {thetaHat} et {band}",
      running: "{thetaHat} (en cours)", throwSome: "{n} = {v} : lancez des fléchettes.",
      interval: "intervalle", contains: "contient", misses: "ne contient pas",
      g: "g", u: "u", U: "U", n: "n", theta: "θ", thetaHat: "θ̂", sigmaHat: "σ̂",
      fnQuarter: "√(1−{u}²)", fnSquare: "{u}²", fnSine: "sin(π{u})", fnExp: "e^(−{u})",
      gDef: "{g}({u}) = {expr}", integral: "{theta} = ∫₀¹ {g}({u}) d{u}", band: "±{z}·{sigmaHat}/√{n}", thetaIs: "{theta} = {v}",
      readout: "{n} = {nv} · {thetaHat} = {m} · {sigmaHat} = {s} · {interval} {range} · {verdict} {theta} = {t}",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  ForgeWidgets.register("monte-carlo", {
    defaults: { lang: "en", decimal: ".", fn: "quarter-circle", n: 30, nMax: 2000, seed: 3, estimator: "hit" },
    labelKeys: LABEL_KEYS,
    validate(p) {
      if (p && p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") fail('lang must be "en" or "fr"');
      if (p && p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") fail('decimal must be "." or ","');
      if (p && p.labels != null) {
        if (typeof p.labels !== "object" || Array.isArray(p.labels)) fail("labels must be an object");
        const bad = Object.keys(p.labels).filter((k) => !LABEL_KEYS.includes(k));
        if (bad.length) fail(`unknown labels key(s) ${bad.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
        for (const k in p.labels) if (typeof p.labels[k] !== "string") fail(`labels.${k} must be a string`);
      }
      if (!p || !FUNCTIONS[p.fn]) fail("fn must be one of " + Object.keys(FUNCTIONS).join(", "));
      const nMax = p.nMax === undefined ? 2000 : p.nMax;
      if (!Number.isInteger(nMax) || nMax < 10 || nMax > 20000) fail("nMax must be an integer in [10, 20000]");
      const n = p.n === undefined ? 30 : p.n;
      if (!Number.isInteger(n) || n < 0 || n > nMax) fail("n must be an integer in [0, nMax]");
      if (p.estimator !== undefined && p.estimator !== "hit" && p.estimator !== "mean") fail('estimator must be "hit" or "mean"');
    },
    mount(el, params, ctl) {
      const T = Object.assign({}, strings(params.lang), params.labels || {});
      const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
      const fmt = (x, d) => dec(fmtNum(x, d));
      const sep = params.decimal === "," ? " ; " : ", ";
      // labels filled twice: a label may name another ({band} holds {sigmaHat})
      const say = (key, vars) => {
        const all = Object.assign({}, T, { z: dec("1.96") }, vars || {});
        return fill(fill(T[key], all), all);
      };
      const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, el) : String(t).length * px * 0.62);
      const gOf = (name) => say("gDef", { expr: say(FN_KEY[name]) });
      const W = 820, Ht = 420, nMax = params.nMax;
      const SQ = { x: 44, y: 34, s: 330 };
      const R = { x: 470, y: 34, w: 330, h: 300 };
      const id = "fw-mc-" + ++uid;
      let fn = params.fn, estimator = params.estimator || "hit", n = params.n, timer = null;
      let darts, stats, theta, drawn;

      const root = H("div", { style: "width:100%" }, el);
      const svg = S("svg", { viewBox: `0 0 ${W} ${Ht}`, role: "img", "aria-label": T.aria,
        style: "width:100%;max-height:60vh;display:block;font-family:inherit" }, root);
      const defs = S("defs", {}, svg);
      S("rect", { x: R.x, y: R.y, width: R.w, height: R.h }, S("clipPath", { id }, defs));
      const sqG = S("g", {}, svg), dartG = S("g", {}, svg), rG = S("g", {}, svg);
      const ctrls = H("div", { style: "display:flex;flex-wrap:wrap;gap:.5rem 1rem;align-items:center;margin-top:.5rem;font-size:.9em;color:" + C.fg }, root);
      const selFn = H("select", { "aria-label": T.fnAria }, ctrls);
      for (const k in FUNCTIONS) H("option", { value: k }, selFn, gOf(k));
      selFn.value = fn;
      const selEst = H("select", { "aria-label": T.estAria }, ctrls);
      H("option", { value: "hit" }, selEst, T.hit);
      H("option", { value: "mean" }, selEst, say("mean"));
      selEst.value = estimator;
      const bPlay = H("button", { type: "button" }, ctrls, T.play);
      const bMore = H("button", { type: "button" }, ctrls, "+100");
      const bReset = H("button", { type: "button" }, ctrls, T.reset);
      const info = H("div", { style: "margin-top:.25rem;font-size:.9em;color:" + C.fg, "aria-live": "polite" }, root);

      function setup() {
        darts = throwDarts(fn, nMax, mulberry32(params.seed));
        theta = exact(fn);
        compute();
      }
      function compute() { stats = runningStats(estimator === "hit" ? darts.hit : darts.gu); }

      const sx = (u) => SQ.x + u * SQ.s, sy = (v) => SQ.y + (1 - v) * SQ.s;
      function drawSquare() {
        sqG.textContent = ""; dartG.textContent = ""; drawn = 0;
        S("rect", { x: SQ.x, y: SQ.y, width: SQ.s, height: SQ.s, fill: "none", stroke: C.grid, "stroke-width": 1 }, sqG);
        const pts = [];
        for (let i = 0; i <= 200; i++) pts.push(`${sx(i / 200).toFixed(1)},${sy(g(fn, i / 200)).toFixed(1)}`);
        S("path", { d: `M${sx(0)},${sy(0)}L${pts.join("L")}L${sx(1)},${sy(0)}Z`, fill: C.accent, opacity: 0.1 }, sqG);
        S("path", { d: "M" + pts.join("L"), fill: "none", stroke: C.fg, "stroke-width": 2, "stroke-linejoin": "round" }, sqG);
        for (const t of [0, 0.5, 1]) {
          S("text", { x: sx(t), y: SQ.y + SQ.s + 16, "text-anchor": "middle", fill: C.muted, "font-size": 12 }, sqG, dec(String(t)));
          S("text", { x: SQ.x - 6, y: sy(t) + 4, "text-anchor": "end", fill: C.muted, "font-size": 12 }, sqG, dec(String(t)));
        }
        S("text", { x: SQ.x + SQ.s / 2, y: SQ.y - 12, "text-anchor": "middle", fill: C.fg, "font-size": 13 }, sqG, gOf(fn) + "   " + say("integral"));
        const ax = SQ.x + 18 + tw(T.under, 12) + 32;
        S("circle", { cx: SQ.x + 8, cy: SQ.y + SQ.s + 40, r: 3.2, fill: C.s1 }, sqG);
        S("text", { x: SQ.x + 18, y: SQ.y + SQ.s + 44, fill: C.fg, "font-size": 12 }, sqG, T.under);
        S("circle", { cx: ax - 10, cy: SQ.y + SQ.s + 40, r: 3, fill: "none", stroke: C.s2, "stroke-width": 1.2 }, sqG);
        S("text", { x: ax, y: SQ.y + SQ.s + 44, fill: C.fg, "font-size": 12 }, sqG, T.above);
        if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(svg);
      }
      function addDarts() {
        for (; drawn < n; drawn++) {
          const h = darts.hit[drawn] === 1;
          S("circle", h ? { cx: sx(darts.u[drawn]).toFixed(1), cy: sy(darts.v[drawn]).toFixed(1), r: 2.4, fill: C.s1, opacity: 0.75 }
            : { cx: sx(darts.u[drawn]).toFixed(1), cy: sy(darts.v[drawn]).toFixed(1), r: 2.2, fill: "none", stroke: C.s2, "stroke-width": 1, opacity: 0.8 }, dartG);
        }
      }

      function drawRight() {
        rG.textContent = "";
        const lo = Math.max(0, theta - 0.3), hi = Math.min(1, theta + 0.3);
        const xl = (k) => R.x + (Math.log(Math.max(k, 1)) / Math.log(nMax)) * R.w;
        const yv = (v) => R.y + ((hi - v) / (hi - lo)) * R.h;
        const cl = (v) => Math.min(hi, Math.max(lo, v));
        S("rect", { x: R.x, y: R.y, width: R.w, height: R.h, fill: "none", stroke: C.grid, "stroke-width": 1 }, rG);
        for (const v of niceTicks(lo, hi, 5)) {
          S("line", { x1: R.x, x2: R.x + R.w, y1: yv(v), y2: yv(v), stroke: C.grid, "stroke-width": 1 }, rG);
          S("text", { x: R.x - 6, y: yv(v) + 4, "text-anchor": "end", fill: C.muted, "font-size": 12 }, rG, fmt(v, 2));
        }
        for (let k = 1; k <= nMax; k *= 10) S("text", { x: xl(k), y: R.y + R.h + 16, "text-anchor": "middle", fill: C.muted, "font-size": 12 }, rG, String(k));
        S("text", { x: R.x + R.w / 2, y: R.y + R.h + 34, "text-anchor": "middle", fill: C.fg, "font-size": 13 }, rG, say("nAxis"));
        S("text", { x: R.x + R.w / 2, y: R.y - 12, "text-anchor": "middle", fill: C.fg, "font-size": 13 }, rG, say("title"));
        const clip = S("g", { "clip-path": `url(#${id})` }, rG);
        if (n >= 2) {
          const up = [], dn = [], mid = [];
          for (let i = 1; i < n; i++) { // observation i+1
            const x = xl(i + 1).toFixed(1), m = stats.mean[i], h = stats.half[i];
            up.push(`${x},${yv(cl(m + h)).toFixed(1)}`);
            dn.push(`${x},${yv(cl(m - h)).toFixed(1)}`);
            mid.push(`${x},${yv(cl(m)).toFixed(1)}`);
          }
          S("path", { d: "M" + up.join("L") + "L" + dn.reverse().join("L") + "Z", fill: C.accent, opacity: 0.16 }, clip);
          S("path", { d: "M" + mid.join("L"), fill: "none", stroke: C.s1, "stroke-width": 2, "stroke-linejoin": "round" }, clip);
        }
        S("line", { x1: R.x, x2: R.x + R.w, y1: yv(theta), y2: yv(theta), stroke: C.s2, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, rG);
        S("text", { x: R.x + R.w - 4, y: yv(theta) - 6, "text-anchor": "end", fill: C.fg, "font-size": 12 }, rG, say("thetaIs", { v: fmt(theta) }));
        // legend: each entry after the previous one's text
        const running = say("running"), band = say("band");
        const l2 = R.x + 34 + tw(running, 12) + 22, l3 = l2 + 26 + tw(band, 12) + 22;
        S("line", { x1: R.x + 8, x2: R.x + 28, y1: R.y + R.h + 56, y2: R.y + R.h + 56, stroke: C.s1, "stroke-width": 2 }, rG);
        S("text", { x: R.x + 34, y: R.y + R.h + 60, fill: C.fg, "font-size": 12 }, rG, running);
        S("rect", { x: l2, y: R.y + R.h + 50, width: 20, height: 10, fill: C.accent, opacity: 0.25 }, rG);
        S("text", { x: l2 + 26, y: R.y + R.h + 60, fill: C.fg, "font-size": 12 }, rG, band);
        S("line", { x1: l3, x2: l3 + 20, y1: R.y + R.h + 56, y2: R.y + R.h + 56, stroke: C.s2, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, rG);
        S("text", { x: l3 + 26, y: R.y + R.h + 60, fill: C.fg, "font-size": 12 }, rG, T.theta);
        if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(svg);
      }

      function readout() {
        if (n < 2) { info.textContent = say("throwSome", { v: n }); return; }
        const m = stats.mean[n - 1], s = stats.sd[n - 1], h = stats.half[n - 1];
        const inside = Math.abs(m - theta) <= h;
        info.textContent = say("readout", { nv: n, m: fmt(m), s: fmt(s), range: `[${fmt(m - h)}${sep}${fmt(m + h)}]`,
          verdict: inside ? T.contains : T.misses, t: fmt(theta) });
      }
      function setN(v) {
        const prevN = n;
        n = Math.max(0, Math.min(nMax, v));
        if (n < prevN) drawSquare();
        addDarts(); drawRight(); readout();
      }
      function stop() { if (timer) { clearInterval(timer); timer = null; } bPlay.textContent = T.play; }
      function play(on) {
        if (!on) return stop();
        if (ctl.reducedMotion) return setN(nMax);
        if (n >= nMax) setN(0);
        bPlay.textContent = T.pause;
        timer = setInterval(() => {
          setN(n + Math.max(1, Math.ceil(n * 0.04)));
          if (n >= nMax) stop();
        }, 70);
      }
      bPlay.addEventListener("click", () => play(!timer));
      bMore.addEventListener("click", () => { stop(); setN(n + 100); });
      bReset.addEventListener("click", () => { stop(); setN(0); });
      selFn.addEventListener("change", () => { stop(); fn = selFn.value; setup(); drawSquare(); setN(Math.min(n, nMax)); });
      selEst.addEventListener("change", () => { estimator = selEst.value; compute(); drawRight(); readout(); });
      if (ctl.onPlay) ctl.onPlay((playing) => play(playing));
      if (ctl.onStep) ctl.onStep(() => { stop(); setN(Math.max(10, n * 2)); });
      setup();
      drawSquare();
      if (ctl.reducedMotion) n = Math.max(n, nMax);
      addDarts(); drawRight(); readout();
      return { destroy() { stop(); el.textContent = ""; }, stepsCount: 0 };
    },
    math: { FUNCTIONS, g, exact, simpson, mulberry32, throwDarts, runningStats, strings },
  });
})();

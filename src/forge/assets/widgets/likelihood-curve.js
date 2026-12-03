(() => {
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    bg: "var(--fw-bg, #fff)", fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)",
    grid: "var(--fw-grid, #d8dee4)", accent: "var(--fw-accent, #0969da)",
    s1: "var(--fw-series-1, #0969da)", s2: "var(--fw-series-2, #cf222e)",
  };
  const FAMILIES = ["bernoulli", "poisson", "normal"];
  const DEFAULT_THETA = { bernoulli: 0.35, poisson: 3, normal: 1 };
  const fail = (msg) => { throw new Error("likelihood-curve: " + msg); };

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
  function sample(family, theta, n, rng) {
    const out = [];
    for (let i = 0; i < n; i++) {
      if (family === "bernoulli") out.push(rng() < theta ? 1 : 0);
      else if (family === "poisson") {
        const L = Math.exp(-theta);
        let k = 0, p = 1;
        do { k++; p *= rng(); } while (p > L);
        out.push(k - 1);
      } else {
        const u = 1 - rng(), v = rng(); // sigma = 1 (known)
        out.push(theta + Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v));
      }
    }
    return out;
  }
  // x*ln(t) with the convention 0*ln(0) = 0
  const xlog = (x, t) => (x === 0 ? 0 : x * Math.log(t));
  function logLik(family, data, theta) {
    const n = data.length;
    let s = 0;
    for (const x of data) s += x;
    if (family === "bernoulli") {
      if (theta < 0 || theta > 1) return -Infinity;
      if ((theta === 0 && s > 0) || (theta === 1 && s < n)) return -Infinity;
      return xlog(s, theta) + xlog(n - s, 1 - theta);
    }
    if (family === "poisson") {
      if (theta < 0) return -Infinity;
      if (theta === 0) return s === 0 ? 0 : -Infinity; // boundary: all-zero sample has likelihood 1 at theta = 0
      let lf = 0; // sum of ln(x_i!)
      for (const x of data) for (let j = 2; j <= x; j++) lf += Math.log(j);
      return s * Math.log(theta) - n * theta - lf;
    }
    let q = 0; // normal, sigma = 1
    for (const x of data) q += (x - theta) * (x - theta);
    return -0.5 * n * Math.log(2 * Math.PI) - 0.5 * q;
  }
  function mle(family, data) { // the sample mean in all three models
    let s = 0;
    for (const x of data) s += x;
    return s / data.length;
  }
  // Plotted range of theta. `hats` (optional) are the estimates that will be drawn; the range is widened so
  // every one of them stays inside it (matters for the normal mean at small n, where x-bar can stray past theta +- 3).
  function thetaRange(family, theta, hats) {
    if (family === "bernoulli") return [0.001, 0.999];
    let lo = family === "poisson" ? 0 : theta - 3;
    let hi = family === "poisson" ? 2 * theta + 3 : theta + 3;
    if (hats && hats.length) {
      const span = hi - lo;
      const mn = Math.min(...hats), mx = Math.max(...hats);
      if (mn < lo) lo = family === "poisson" ? 0 : mn - 0.05 * span;
      if (mx > hi) hi = mx + 0.05 * span;
    }
    return [lo, hi];
  }
  // values of theta whose log-likelihood is within `drop` of the maximum (1.92 ~ 95% LR interval)
  function supportInterval(family, data, lo, hi, drop = 1.92, steps = 2000) {
    const best = logLik(family, data, mle(family, data));
    let a = null, b = null;
    for (let i = 0; i <= steps; i++) {
      const t = lo + ((hi - lo) * i) / steps;
      if (logLik(family, data, t) >= best - drop) { if (a === null) a = t; b = t; }
    }
    return [a, b];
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
  const fmtNum = (x, d = 3) => String(Math.round(x * 10 ** d) / 10 ** d);
  let uid = 0;
  const SYMKEY = { bernoulli: "p", poisson: "lambda", normal: "mu" };

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label). {sym} is the parameter's symbol (p, lambda or mu), {hat} its estimate.
  const STRINGS = {
    en: {
      aria: "Log-likelihood curve", model: "Model ", bernoulli: "bernoulli", poisson: "poisson", normal: "normal",
      nAria: "Sample size n", n: "n", x: "x", play: "Play", pause: "Pause", argmax: "argmax",
      p: "p", lambda: "λ", mu: "μ", ell: "ℓ", hat: "{sym}̂", xLabel: "{sym}", yLabel: "{ell}({sym}) − {ell}({hat})",
      loglik: "log-likelihood ({n} = {nv})", truth: "true {sym} = {v}", sameModel: "same model with {n}/4 = {r}",
      drop: "drop ≤ {c} : {range}", hatIs: "{hat} = {v}", nIs: "{n} = {v}",
      info: "Σ{x} = {sum} · {hat} = {hv} · width of the {c}-drop interval = {w}",
    },
    fr: {
      aria: "Courbe de log-vraisemblance", model: "Modèle ", bernoulli: "Bernoulli", poisson: "Poisson", normal: "Normale",
      nAria: "Taille de l'échantillon n", n: "n", x: "x", play: "Lecture", pause: "Pause", argmax: "estimation",
      p: "p", lambda: "λ", mu: "μ", ell: "ℓ", hat: "{sym}̂", xLabel: "{sym}", yLabel: "{ell}({sym}) − {ell}({hat})",
      loglik: "log-vraisemblance ({n} = {nv})", truth: "valeur réelle de {sym} = {v}", sameModel: "même modèle avec {n}/4 = {r}",
      drop: "chute ≤ {c} : {range}", hatIs: "{hat} = {v}", nIs: "{n} = {v}",
      info: "Σ{x} = {sum} · {hat} = {hv} · largeur de l'intervalle à chute {c} = {w}",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  ForgeWidgets.register("likelihood-curve", {
    defaults: { lang: "en", decimal: ".", family: "bernoulli", n: 10, nMax: 200, theta: null, seed: 7, yDrop: 10 },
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
      if (!p || !FAMILIES.includes(p.family)) fail("family must be one of " + FAMILIES.join(", "));
      const nMax = p.nMax === undefined ? 200 : p.nMax;
      if (!Number.isInteger(nMax) || nMax < 2 || nMax > 2000) fail("nMax must be an integer in [2, 2000]");
      const n = p.n === undefined ? 10 : p.n;
      if (!Number.isInteger(n) || n < 1 || n > nMax) fail("n must be an integer in [1, nMax]");
      if (p.theta !== null && p.theta !== undefined) {
        if (typeof p.theta !== "number" || !isFinite(p.theta)) fail("theta must be a number");
        if (p.family === "bernoulli" && !(p.theta > 0 && p.theta < 1)) fail("theta must be in (0, 1)");
        if (p.family === "poisson" && !(p.theta > 0)) fail("theta must be > 0");
      }
    },
    mount(el, params, ctl) {
      const W = 760, Ht = 380, M = { l: 64, r: 24, t: 34, b: 52 };
      const id = "fw-lc-" + ++uid;
      let family = params.family, n = params.n, timer = null;
      let theta, data, range;
      const T = Object.assign({}, strings(params.lang), params.labels || {});
      const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
      const fmt = (x, d) => dec(fmtNum(x, d));
      const sep = params.decimal === "," ? " ; " : ", ";
      const C192 = dec("1.92");
      // the labels with the current family's symbol and its estimate filled in
      const say = (key, vars) => {
        const sym = T[SYMKEY[family]];
        const base = Object.assign({}, T, { sym });
        base.hat = fill(T.hat, base);
        return fill(T[key], Object.assign(base, { c: C192 }, vars || {}));
      };
      const nMax = params.nMax, yDrop = params.yDrop;

      const root = H("div", { style: "width:100%" }, el);
      const svg = S("svg", { viewBox: `0 0 ${W} ${Ht}`, role: "img", style: "width:100%;max-height:60vh;display:block;font-family:inherit",
        "aria-label": T.aria }, root);
      const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, root) : String(t).length * px * 0.62);
      const defs = S("defs", {}, svg);
      S("rect", { x: M.l, y: M.t - 12, width: W - M.l - M.r, height: Ht - M.t - M.b + 12 }, S("clipPath", { id }, defs));
      const plot = S("g", {}, svg);
      const ctrls = H("div", { style: "display:flex;flex-wrap:wrap;gap:.5rem 1.25rem;align-items:center;margin-top:.5rem;font-size:.9em;color:" + C.fg }, root);
      const lblF = H("label", {}, ctrls, T.model);
      const sel = H("select", {}, lblF);
      for (const f of FAMILIES) H("option", { value: f }, sel, T[f]);
      sel.value = family;
      const lblN = H("label", { style: "display:flex;align-items:center;gap:.5rem;flex:1;min-width:220px" }, ctrls, T.n);
      const slider = H("input", { type: "range", min: 1, max: nMax, step: 1, value: n, style: "flex:1", "aria-label": T.nAria }, lblN);
      const nOut = H("span", { style: "min-width:3.5em;font-variant-numeric:tabular-nums" }, lblN);
      const btn = H("button", { type: "button" }, ctrls, T.play);
      const info = H("div", { style: "margin-top:.25rem;font-size:.9em;color:" + C.muted, "aria-live": "polite" }, root);

      function reset(keepTheta) {
        theta = keepTheta && typeof params.theta === "number" ? params.theta : DEFAULT_THETA[family];
        if (family !== params.family) theta = DEFAULT_THETA[family];
        data = sample(family, theta, nMax, mulberry32(params.seed));
        const hats = [];
        let run = 0;
        for (let i = 0; i < data.length; i++) { run += data[i]; hats.push(run / (i + 1)); }
        range = thetaRange(family, theta, hats);
      }

      function draw() {
        plot.textContent = "";
        // margins from the labels: the y ticks then the rotated axis name; half the outer x ticks
        const xt = niceTicks(range[0], range[1], 6);
        M.l = Math.max(40, ...[0, 1, 2, 3, 4, 5].map((k) => tw(fmt(-yDrop * k / 5, 1), 12) + 8 + 26), tw(fmt(xt[0], 2), 12) / 2 + 4);
        M.r = Math.max(24, tw(fmt(xt[xt.length - 1], 2), 12) / 2 + 4);
        plot.parentNode.querySelector("clipPath rect").setAttribute("x", M.l);
        plot.parentNode.querySelector("clipPath rect").setAttribute("width", W - M.l - M.r);
        const x = (t) => M.l + ((t - range[0]) / (range[1] - range[0])) * (W - M.l - M.r);
        const yMin = -yDrop;
        const y = (v) => M.t + ((0 - v) / (0 - yMin)) * (Ht - M.t - M.b);
        const sub = data.slice(0, n);
        const hat = mle(family, sub);
        const best = logLik(family, sub, hat);
        // grid + axes
        for (let k = 0; k <= 5; k++) {
          const v = yMin * (k / 5);
          S("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), stroke: C.grid, "stroke-width": 1 }, plot);
          S("text", { x: M.l - 8, y: y(v) + 4, "text-anchor": "end", fill: C.muted, "font-size": 12 }, plot, fmt(v, 1));
        }
        for (const t of xt) {
          S("text", { x: x(t), y: Ht - M.b + 18, "text-anchor": "middle", fill: C.muted, "font-size": 12 }, plot, fmt(t, 2));
        }
        S("text", { x: (M.l + W - M.r) / 2, y: Ht - 10, "text-anchor": "middle", fill: C.fg, "font-size": 13 }, plot, say("xLabel"));
        S("text", { x: 14, y: (M.t + Ht - M.b) / 2, "text-anchor": "middle", fill: C.fg, "font-size": 13,
          transform: `rotate(-90 14 ${(M.t + Ht - M.b) / 2})` }, plot, say("yLabel"));
        const g = S("g", { "clip-path": `url(#${id})` }, plot);
        // curves are normalised so the maximum sits at 0, which makes widths comparable across n
        const curve = (xs) => {
          const h = mle(family, xs), b = logLik(family, xs, h), pts = [];
          for (let i = 0; i <= 400; i++) {
            const t = range[0] + ((range[1] - range[0]) * i) / 400;
            const ll = logLik(family, xs, t) - b;
            if (isFinite(ll)) pts.push(`${x(t).toFixed(1)},${Math.max(y(Math.max(ll, yMin - 5)), M.t).toFixed(1)}`);
          }
          return "M" + pts.join("L");
        };
        const d = curve(sub);
        const nRef = Math.floor(n / 4);
        if (nRef >= 1) S("path", { d: curve(data.slice(0, nRef)), fill: "none", stroke: C.muted, "stroke-width": 2, opacity: 0.6, "stroke-linejoin": "round" }, g);
        // 95% support interval: where the curve is within 1.92 of its maximum
        const si = supportInterval(family, sub, range[0], range[1]);
        S("line", { x1: M.l, x2: W - M.r, y1: y(-1.92), y2: y(-1.92), stroke: C.muted, "stroke-width": 1, "stroke-dasharray": "4 4" }, g);
        // true parameter
        S("line", { x1: x(theta), x2: x(theta), y1: M.t, y2: Ht - M.b, stroke: C.s2, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, g);
        S("path", { d, fill: "none", stroke: C.s1, "stroke-width": 2.5, "stroke-linejoin": "round", "stroke-linecap": "round" }, g);
        S("line", { x1: x(si[0]), x2: x(si[1]), y1: y(-1.92), y2: y(-1.92), stroke: C.accent, "stroke-width": 5, "stroke-linecap": "round" }, g);
        // argmax
        S("line", { x1: x(hat), x2: x(hat), y1: y(0), y2: Ht - M.b, stroke: C.s1, "stroke-width": 1, opacity: 0.6 }, g);
        const dot = S("circle", { cx: x(hat), cy: y(0), r: 6, fill: C.s1, stroke: C.bg, "stroke-width": 2 }, plot);
        S("title", {}, dot, `${T.argmax} ${say("hatIs", { v: fmt(hat) })}`);
        const hatText = say("hatIs", { v: fmt(hat) }), half = tw(hatText, 13) / 2 + 2;
        S("text", { x: Math.min(Math.max(x(hat), M.l + half), W - M.r - half), y: M.t - 14, "text-anchor": "middle", fill: C.fg, "font-size": 13, "font-weight": 600 },
          plot, hatText);
        // legend (direct labels beside the lines), right-aligned on its widest entry
        const legendTexts = [say("loglik", { nv: n }), say("truth", { v: fmt(theta, 2) }), say("drop", { range: `[${fmt(si[0], 2)}${sep}${fmt(si[1], 2)}]` })];
        if (nRef >= 1) legendTexts.push(say("sameModel", { r: nRef }));
        const ly = M.t + 58, lx = W - M.r - 26 - Math.max(...legendTexts.map((t) => tw(t, 12)));
        S("line", { x1: lx, x2: lx + 20, y1: ly - 28, y2: ly - 28, stroke: C.s1, "stroke-width": 2.5 }, plot);
        S("text", { x: lx + 26, y: ly - 24, fill: C.fg, "font-size": 12 }, plot, legendTexts[0]);
        S("line", { x1: lx, x2: lx + 20, y1: ly - 12, y2: ly - 12, stroke: C.s2, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, plot);
        S("text", { x: lx + 26, y: ly - 8, fill: C.fg, "font-size": 12 }, plot, legendTexts[1]);
        if (nRef >= 1) {
          S("line", { x1: lx, x2: lx + 20, y1: ly - 44, y2: ly - 44, stroke: C.muted, "stroke-width": 2, opacity: 0.6 }, plot);
          S("text", { x: lx + 26, y: ly - 40, fill: C.fg, "font-size": 12 }, plot, legendTexts[3]);
        }
        S("line", { x1: lx, x2: lx + 20, y1: ly + 4, y2: ly + 4, stroke: C.accent, "stroke-width": 5, "stroke-linecap": "round" }, plot);
        S("text", { x: lx + 26, y: ly + 8, fill: C.fg, "font-size": 12 }, plot, legendTexts[2]);
        if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(svg);
        nOut.textContent = say("nIs", { v: n });
        const sum = sub.reduce((s, v) => s + v, 0);
        info.textContent = say("info", { sum: fmt(sum, 2), hv: fmt(hat), w: fmt(si[1] - si[0], 3) });
      }
      const setN = (v) => { n = v; slider.value = v; draw(); };

      function stop() { if (timer) { clearInterval(timer); timer = null; } btn.textContent = T.play; }
      function play(on) {
        if (!on) return stop();
        if (ctl.reducedMotion) return setN(nMax);
        if (n >= nMax) setN(2);
        btn.textContent = T.pause;
        timer = setInterval(() => {
          const next = Math.min(nMax, n + Math.max(1, Math.round(n * 0.06)));
          setN(next);
          if (next >= nMax) stop();
        }, 90);
      }
      slider.addEventListener("input", () => { stop(); setN(+slider.value); });
      sel.addEventListener("change", () => { stop(); family = sel.value; reset(false); draw(); });
      btn.addEventListener("click", () => play(!timer));
      if (ctl.onPlay) ctl.onPlay((playing) => play(playing));
      if (ctl.onStep) ctl.onStep(() => { stop(); setN(Math.min(nMax, n * 2)); });
      reset(true);
      draw();
      return { destroy() { stop(); el.textContent = ""; }, stepsCount: 0 };
    },
    math: { mulberry32, sample, logLik, mle, thetaRange, supportInterval, strings },
  });
})();

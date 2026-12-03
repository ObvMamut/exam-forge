(() => {
  const NAME = "pdf-cdf-quantile";
  const DISTS = ["normal", "exponential", "uniform"];

  // ---------- pure maths ----------
  // Abramowitz-Stegun 7.1.26, max absolute error 1.5e-7.
  function erf(x) {
    const s = x < 0 ? -1 : 1, ax = Math.abs(x);
    const t = 1 / (1 + 0.3275911 * ax);
    const poly = ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t;
    return s * (1 - poly * Math.exp(-ax * ax));
  }

  function pdf(dist, P, x) {
    if (dist === "normal") { const z = (x - P.mu) / P.sigma; return Math.exp(-z * z / 2) / (P.sigma * Math.sqrt(2 * Math.PI)); }
    if (dist === "exponential") return x < 0 ? 0 : P.lambda * Math.exp(-P.lambda * x);
    return x < P.a || x > P.b ? 0 : 1 / (P.b - P.a);
  }

  function cdf(dist, P, x) {
    if (dist === "normal") return 0.5 * (1 + erf((x - P.mu) / (P.sigma * Math.SQRT2)));
    if (dist === "exponential") return x <= 0 ? 0 : 1 - Math.exp(-P.lambda * x);
    return x <= P.a ? 0 : x >= P.b ? 1 : (x - P.a) / (P.b - P.a);
  }

  function quantile(dist, P, p) {
    if (dist === "exponential") return p <= 0 ? 0 : p >= 1 ? Infinity : -Math.log(1 - p) / P.lambda;
    if (dist === "uniform") return P.a + p * (P.b - P.a);
    if (p <= 0) return -Infinity;
    if (p >= 1) return Infinity;
    // invert the standard normal cdf by bisection: consistent with cdf() by construction
    let lo = -40, hi = 40;
    for (let i = 0; i < 200; i++) {
      const mid = (lo + hi) / 2;
      if (0.5 * (1 + erf(mid / Math.SQRT2)) < p) lo = mid; else hi = mid;
    }
    return P.mu + P.sigma * (lo + hi) / 2;
  }

  function plotRange(dist, P) {
    if (dist === "normal") return [P.mu - 4 * P.sigma, P.mu + 4 * P.sigma];
    if (dist === "exponential") return [0, 6 / P.lambda];
    const w = P.b - P.a;
    return [P.a - 0.2 * w, P.b + 0.2 * w];
  }

  // Polyline of the density over [lo, hi], with the jumps of the uniform density kept vertical.
  function pdfPoints(dist, P, lo, hi, n) {
    if (dist === "uniform") {
      const h = 1 / (P.b - P.a);
      return [[lo, 0], [P.a, 0], [P.a, h], [P.b, h], [P.b, 0], [hi, 0]];
    }
    const pts = [];
    for (let i = 0; i <= n; i++) { const x = lo + (hi - lo) * i / n; pts.push([x, pdf(dist, P, x)]); }
    return pts;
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

  // Every word and symbol the widget prints; `labels` renames any of them. {name} is a
  // value ({pv}, {qv}) or another label (a symbol inside a sentence).
  const STRINGS = {
    en: {
      aria: "Density, distribution function and quantile", play: "Play", pause: "Pause", dist: "Distribution",
      normal: "Normal", exponential: "Exponential", uniform: "Uniform",
      P: "P", X: "X", x: "x", f: "f", F: "F", p: "p", q: "q",
      pdfTitle: "density {f}({x})", cdfTitle: "distribution function {F}({x})",
      qMark: "{q} = {qv}", pMark: "{p} = {pv}", dot: "{q} = {qv}, {F}({q}) = {pv}",
      readout: "{P}({X} ≤ {q}) = {F}({q}) = {p} = {pv}  |  {q} = {F}⁻¹({p}) = {qv}  (area under {f} up to {q} = height of {F} at {q})",
    },
    fr: {
      aria: "Densité, fonction de répartition et quantile", play: "Lecture", pause: "Pause", dist: "Loi",
      normal: "Normale", exponential: "Exponentielle", uniform: "Uniforme",
      P: "P", X: "X", x: "x", f: "f", F: "F", p: "p", q: "q",
      pdfTitle: "densité {f}({x})", cdfTitle: "fonction de répartition {F}({x})",
      qMark: "{q} = {qv}", pMark: "{p} = {pv}", dot: "{q} = {qv}, {F}({q}) = {pv}",
      readout: "{P}({X} ≤ {q}) = {F}({q}) = {p} = {pv}  |  {q} = {F}⁻¹({p}) = {qv}  (aire sous {f} jusqu'à {q} = hauteur de {F} en {q})",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  // ---------- widget ----------
  function mount(el, params, ctl) {
    ctl = ctl || {};
    const L = Object.assign({}, strings(params.lang), params.labels || {});
    const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const fmt = v => dec(fmtNum(v));
    const say = (key, vars) => fill(L[key], Object.assign({}, L, vars || {}));
    const P = { mu: params.mu, sigma: params.sigma, lambda: params.lambda, a: params.a, b: params.b };
    let dist = params.dist, p = params.p, timer = null, playing = false;

    const wrap = html("div", "font:inherit;color:" + C.fg, el);
    const W = 640, H = 410;
    const top = { y0: 28, y1: 172 }, bot = { y0: 236, y1: 382 };
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": L.aria }, wrap);
    root.setAttribute("style", "width:100%;height:auto;max-height:60vh;display:block");
    const layer = svg("g", {}, root);
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, wrap) : String(t).length * px * 0.62);

    function render() {
      layer.textContent = "";
      const [lo, hi] = plotRange(dist, P);
      const q = quantile(dist, P, p);
      const pts = pdfPoints(dist, P, lo, hi, 240);
      const ymax = Math.max(...pts.map(t => t[1])) * 1.15;
      const xt = niceTicks(lo, hi, 7), yt = niceTicks(0, ymax, 3);
      // margins from the tick labels: the widest on the left, half the outer ones on each side
      const ml = Math.max(30, ...yt.concat([0, 0.5, 1]).map(t => tw(fmt(t), 11) + 10), tw(fmt(xt[0]), 11) / 2 + 4);
      const mr = Math.max(16, tw(fmt(xt[xt.length - 1]), 11) / 2 + 4);
      const pw = W - ml - mr;
      const sx = v => ml + (v - lo) / (hi - lo) * pw;
      const syTop = v => top.y1 - v / ymax * (top.y1 - top.y0);
      const syBot = v => bot.y1 - v * (bot.y1 - bot.y0);

      // grids and axes
      for (const panel of [top, bot]) for (const t of xt) {
        svg("line", { x1: sx(t), x2: sx(t), y1: panel.y0, y2: panel.y1, stroke: C.grid, "stroke-width": 1 }, layer);
        svg("text", { x: sx(t), y: panel.y1 + 15, "text-anchor": "middle", fill: C.muted, "font-size": 11 }, layer, fmt(t));
      }
      for (const t of yt) {
        svg("line", { x1: ml, x2: W - mr, y1: syTop(t), y2: syTop(t), stroke: C.grid, "stroke-width": 1 }, layer);
        svg("text", { x: ml - 6, y: syTop(t) + 4, "text-anchor": "end", fill: C.muted, "font-size": 11 }, layer, fmt(t));
      }
      for (const t of [0, 0.5, 1]) {
        svg("line", { x1: ml, x2: W - mr, y1: syBot(t), y2: syBot(t), stroke: C.grid, "stroke-width": 1 }, layer);
        svg("text", { x: ml - 6, y: syBot(t) + 4, "text-anchor": "end", fill: C.muted, "font-size": 11 }, layer, fmt(t));
      }
      svg("text", { x: ml, y: top.y0 - 8, fill: C.muted, "font-size": 12 }, layer, say("pdfTitle"));
      svg("text", { x: ml, y: bot.y0 - 8, fill: C.muted, "font-size": 12 }, layer, say("cdfTitle"));

      // pdf: shaded area up to q (= p), then the curve
      const under = pts.filter(t => t[0] < q);
      if (under.length) {
        const poly = under.concat([[Math.min(q, hi), pdf(dist, P, q)]]);
        const d = poly.map((t, i) => (i ? "L" : "M") + sx(t[0]).toFixed(1) + "," + syTop(t[1]).toFixed(1)).join("") +
          `L${sx(Math.min(q, hi)).toFixed(1)},${syTop(0)}L${sx(poly[0][0]).toFixed(1)},${syTop(0)}Z`;
        svg("path", { d, fill: C.s[0], "fill-opacity": 0.25 }, layer);
      }
      svg("path", {
        d: pts.map((t, i) => (i ? "L" : "M") + sx(t[0]).toFixed(1) + "," + syTop(t[1]).toFixed(1)).join(""),
        fill: "none", stroke: C.s[0], "stroke-width": 2, "stroke-linejoin": "round",
      }, layer);

      // cdf
      const cp = [];
      for (let i = 0; i <= 240; i++) { const x = lo + (hi - lo) * i / 240; cp.push([x, cdf(dist, P, x)]); }
      svg("path", {
        d: cp.map((t, i) => (i ? "L" : "M") + sx(t[0]).toFixed(1) + "," + syBot(t[1]).toFixed(1)).join(""),
        fill: "none", stroke: C.s[0], "stroke-width": 2, "stroke-linejoin": "round",
      }, layer);

      // the link: one vertical through both panels at q, and the height p on the cdf
      const vals = { qv: fmt(q), pv: fmt(p) };
      if (Number.isFinite(q) && q >= lo && q <= hi) {
        svg("line", { x1: sx(q), x2: sx(q), y1: top.y0, y2: bot.y1, stroke: C.fg, "stroke-width": 1, "stroke-dasharray": "4 3" }, layer);
        svg("line", { x1: ml, x2: sx(q), y1: syBot(p), y2: syBot(p), stroke: C.fg, "stroke-width": 1, "stroke-dasharray": "4 3" }, layer);
        const dot = svg("circle", { cx: sx(q), cy: syBot(p), r: 5, fill: C.s[0], stroke: C.bg, "stroke-width": 2 }, layer);
        svg("title", {}, dot, say("dot", vals));
        const qText = say("qMark", vals);
        const right = sx(q) + 8 + tw(qText, 12) <= W - 2;
        svg("text", { x: sx(q) + (right ? 8 : -8), y: top.y0 + 14, "text-anchor": right ? "start" : "end", fill: C.fg, "font-size": 12 }, layer, qText);
        svg("text", { x: ml + 6, y: syBot(p) + (p > 0.85 ? 16 : -6), fill: C.fg, "font-size": 12 }, layer, say("pMark", vals));
      }
      if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(root);
      readout.textContent = say("readout", vals);
      slider.value = p; pVal.textContent = dec(p.toFixed(3));
      playBtn.textContent = playing ? L.pause : L.play;
    }

    function stopTimer() { if (timer) { clearInterval(timer); timer = null; } }
    function setPlaying(on) {
      if (ctl.reducedMotion) { playing = false; stopTimer(); render(); return; } // nothing to animate: the slider is the control
      if (on === playing) return;
      stopTimer(); playing = on;
      if (on) {
        if (p >= 0.98) p = 0.02;
        timer = setInterval(() => {
          p = Math.min(0.98, +(p + 0.01).toFixed(3));
          if (p >= 0.98) setPlaying(false); else render();
        }, 60);
      }
      render();
    }

    const readout = html("div", "font-size:.9em;margin:.4em 0 .2em .5em;font-variant-numeric:tabular-nums", wrap);
    readout.setAttribute("aria-live", "polite");
    const controls = html("div", "display:flex;gap:.8em;align-items:center;flex-wrap:wrap;margin:.3em 0 0 .5em", wrap);
    const selLabel = html("label", "display:inline-flex;align-items:center;gap:.5em", controls);
    html("span", "", selLabel, L.dist);
    const sel = html("select", `font:inherit;padding:.15em .4em;border:1px solid ${C.grid};border-radius:6px;background:${C.bg};color:${C.fg}`, selLabel);
    for (const d of DISTS) { const o = html("option", "", sel, L[d]); o.value = d; }
    sel.value = dist;
    sel.addEventListener("change", () => { dist = sel.value; render(); });
    const pl = html("label", "display:inline-flex;align-items:center;gap:.5em", controls);
    html("span", "", pl, L.p);
    const slider = html("input", "width:min(300px,45vw)", pl);
    slider.type = "range"; slider.min = 0.001; slider.max = 0.999; slider.step = 0.001; slider.value = p;
    slider.setAttribute("aria-label", L.p);
    const pVal = html("span", "min-width:3.2em;font-variant-numeric:tabular-nums", pl);
    slider.addEventListener("input", () => { setPlaying(false); p = parseFloat(slider.value); render(); });
    const playBtn = button(L.play, controls, () => setPlaying(!playing));
    if (ctl.onPlay) ctl.onPlay(on => setPlaying(!!on));

    render();
    return { stepsCount: 0, destroy() { stopTimer(); wrap.remove(); } };
  }

  function validate(params) {
    const bad = msg => { throw new Error(`${NAME}: ${msg}`); };
    if (params && params.lang !== undefined && params.lang !== "en" && params.lang !== "fr") bad('lang must be "en" or "fr"');
    if (params && params.decimal !== undefined && params.decimal !== "." && params.decimal !== ",") bad('decimal must be "." or ","');
    if (params && params.labels != null) {
      if (typeof params.labels !== "object" || Array.isArray(params.labels)) bad("labels must be an object");
      const unknown = Object.keys(params.labels).filter(k => !LABEL_KEYS.includes(k));
      if (unknown.length) bad(`unknown labels key(s) ${unknown.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
      for (const k in params.labels) if (typeof params.labels[k] !== "string") bad(`labels.${k} must be a string`);
    }
    if (!params || !DISTS.includes(params.dist)) bad(`dist must be one of ${DISTS.join(", ")}`);
    if (!(Number.isFinite(params.mu))) bad("mu must be a number");
    if (!(Number.isFinite(params.sigma) && params.sigma > 0)) bad("sigma must be a number > 0");
    if (!(Number.isFinite(params.lambda) && params.lambda > 0)) bad("lambda must be a number > 0");
    if (!(Number.isFinite(params.a) && Number.isFinite(params.b) && params.a < params.b)) bad("a and b must be numbers with a < b");
    if (!(Number.isFinite(params.p) && params.p > 0 && params.p < 1)) bad("p must be strictly between 0 and 1");
  }

  ForgeWidgets.register(NAME, {
    defaults: { lang: "en", decimal: ".", dist: "normal", mu: 0, sigma: 1, lambda: 1, a: 0, b: 1, p: 0.975, labels: null },
    validate,
    mount,
    labelKeys: LABEL_KEYS,
    math: { erf, pdf, cdf, quantile, plotRange, pdfPoints, strings },
  });
})();

(() => {
  "use strict";

  // ---------- pure maths (no DOM) ----------
  const expectation = (v, p) => v.reduce((s, x, i) => s + x * p[i], 0);
  const secondMoment = (v, p) => v.reduce((s, x, i) => s + x * x * p[i], 0);
  // V(X) = sum p_i (x_i - E)^2 (numerically steadier than E[X^2] - E[X]^2; equal by Koenig-Huygens)
  function variance(v, p) {
    const m = expectation(v, p);
    return v.reduce((s, x, i) => s + (x - m) * (x - m) * p[i], 0);
  }
  const stdDev = (v, p) => Math.sqrt(variance(v, p));
  // Non-negative weights -> probabilities; all-zero weights give the uniform law.
  function normalize(w) {
    const t = w.reduce((s, x) => s + x, 0);
    return t > 0 ? w.map((x) => x / t) : w.map(() => 1 / w.length);
  }
  function cdf(p) {
    let acc = 0;
    return p.map((x) => (acc += x));
  }
  function niceTicks(lo, hi, count) {
    if (!(hi > lo)) return [lo];
    const raw = (hi - lo) / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const f = raw / mag;
    const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * mag;
    const out = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v < hi + step - 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }

  // ---------- DOM helpers (only used from mount) ----------
  const SVGNS = "http://www.w3.org/2000/svg";
  const C = {
    fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)", grid: "var(--fw-grid, #d8dee4)",
    bg: "var(--fw-bg, #fff)", s1: "var(--fw-series-1, #0969da)", s2: "var(--fw-series-2, #cf222e)",
  };
  function svg(tag, attrs, parent) {
    const n = document.createElementNS(SVGNS, tag);
    for (const k in attrs || {}) {
      if (k === "text") n.textContent = attrs[k]; else n.setAttribute(k, attrs[k]);
    }
    if (parent) parent.appendChild(n);
    return n;
  }
  function html(tag, attrs, parent) {
    const n = document.createElement(tag);
    for (const k in attrs || {}) {
      if (k === "text") n.textContent = attrs[k]; else n.setAttribute(k, attrs[k]);
    }
    if (parent) parent.appendChild(n);
    return n;
  }
  function barPath(x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h));
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }
  function tween(ms, fn, done) {
    let raf, start = null, dead = false;
    const frame = (t) => {
      if (dead) return;
      if (start === null) start = t;
      const k = Math.min(1, (t - start) / ms);
      fn(1 - Math.pow(1 - k, 3));
      if (k < 1) raf = requestAnimationFrame(frame); else if (done) done();
    };
    raf = requestAnimationFrame(frame);
    return () => { dead = true; cancelAnimationFrame(raf); };
  }
  const fmt = (v, d) => String(+Number(v).toFixed(d === undefined ? 3 : d)).replace(".", ",").replace("-", "−");

  const STEPS = 2;
  const STRINGS = {
    en: {
      eLegend: "E(X): balance point", aria: "Discrete law: probabilities, expectation and variance",
      next: "Next step", reset: "Start over", law: "Law", sep: "; ", balance: "(the balance point of the bars)",
      weight: "Weight of", colon: ": ",
    },
    fr: {
      eLegend: "E(X) : point d'équilibre", aria: "Loi discrète : probabilités, espérance et variance",
      next: "Étape suivante", reset: "Recommencer", law: "Loi", sep: " ; ", balance: "(le point d'équilibre des barres)",
      weight: "Poids de", colon: " : ",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);

  const defaults = {
    lang: "en",
    values: [0, 1, 2, 3, 4, 5],
    probs: [0.05, 0.15, 0.3, 0.25, 0.15, 0.1],
    xLabel: "x",
    editable: false,
  };

  function validate(p) {
    if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") throw new Error("discrete-law: lang must be \"en\" or \"fr\"");
    if (!Array.isArray(p.values) || p.values.length === 0) throw new Error("discrete-law: values must be a non-empty array");
    if (!p.values.every((x) => typeof x === "number" && Number.isFinite(x))) throw new Error("discrete-law: values must be finite numbers");
    if (new Set(p.values).size !== p.values.length) throw new Error("discrete-law: values must be distinct");
    if (!Array.isArray(p.probs) || p.probs.length !== p.values.length) throw new Error("discrete-law: probs must have the same length as values");
    if (!p.probs.every((x) => typeof x === "number" && x >= 0 && x <= 1)) throw new Error("discrete-law: each probability must be in [0, 1]");
    const total = p.probs.reduce((s, x) => s + x, 0);
    if (Math.abs(total - 1) > 1e-6) throw new Error(`discrete-law: probabilities must sum to 1 (got ${total})`);
  }

  function mount(el, params, ctl) {
    const p = { ...defaults, ...params };
    const T = strings(p.lang);
    // sort by value so bars are ordered left to right
    const order = p.values.map((_, i) => i).sort((i, j) => p.values[i] - p.values[j]);
    const vals = order.map((i) => p.values[i]);
    let probs = order.map((i) => p.probs[i]);
    const W = 640, H = 320, M = { l: 52, r: 16, t: 20, b: 44 };
    const pw = W - M.l - M.r, ph = H - M.t - M.b;
    const gaps = vals.slice(1).map((v, i) => v - vals[i]);
    const d = gaps.length ? Math.min(...gaps) : 1;
    const xlo = vals[0] - 0.6 * d, xhi = vals[vals.length - 1] + 0.6 * d;
    const X = (v) => M.l + ((v - xlo) / (xhi - xlo)) * pw;
    const barW = Math.min(24, 0.6 * d * (pw / (xhi - xlo)));
    // y scale fixed from the initial law (with room if edited) so that edits stay comparable
    const yMax = niceTicks(0, Math.min(1, Math.max(...probs) * (p.editable ? 1.0 : 1.15)), 5).slice(-1)[0] || 1;
    const yAxisMax = p.editable ? 1 : yMax;
    const Y = (v) => M.t + ph - (v / yAxisMax) * ph;
    const trans = ctl.reducedMotion ? "none" : "opacity .45s ease";
    let stage = ctl.reducedMotion ? STEPS : 0;
    let growth = ctl.reducedMotion ? 1 : 0;
    let cancel = null, timer = null;

    el.textContent = "";
    const root = html("div", { class: "fw-discrete-law" }, el);
    const legend = html("div", { style: `display:flex;flex-wrap:wrap;gap:1.2em;font-size:.9em;color:${C.fg};margin-bottom:.2em` }, root);
    [["P(X = x)", C.s1], [T.eLegend, C.s2], ["E(X) ± σ", C.s2]].forEach(([t, col], i) => {
      const it = html("span", {}, legend);
      html("span", { style: `display:inline-block;width:10px;height:10px;border-radius:2px;background:${col};opacity:${i === 2 ? 0.25 : 1};margin-right:.4em` }, it);
      html("span", { text: t }, it);
    });
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": T.aria,
      style: "width:100%;max-height:60vh;display:block;font:inherit" }, root);
    const readout = html("div", { style: `margin:.4em 0;color:${C.fg};font-size:.95em;line-height:1.5`, "aria-live": "polite" }, root);
    const controls = html("div", { style: "display:flex;gap:.6em;font-size:.9em" }, root);
    const nextBtn = html("button", { type: "button", text: T.next }, controls);
    const resetBtn = html("button", { type: "button", text: T.reset }, controls);
    const editHost = html("div", { style: "display:flex;flex-wrap:wrap;gap:.5em 1em;margin-top:.5em;font-size:.85em" }, root);

    const static_ = svg("g", {}, s);
    const bandG = svg("g", {}, s), barG = svg("g", {}, s), eG = svg("g", {}, s);
    bandG.style.transition = trans; eG.style.transition = trans;

    niceTicks(0, yAxisMax, 5).forEach((t) => {
      svg("line", { x1: M.l, x2: W - M.r, y1: Y(t), y2: Y(t), style: `stroke:${C.grid};stroke-width:1` }, static_);
      svg("text", { x: M.l - 8, y: Y(t) + 4, "text-anchor": "end", text: fmt(t, 2), style: `fill:${C.muted};font-size:11px` }, static_);
    });
    const stride = Math.ceil(vals.length / 16);
    vals.forEach((v, i) => {
      if (i % stride) return;
      svg("text", { x: X(v), y: M.t + ph + 16, "text-anchor": "middle", text: fmt(v), style: `fill:${C.muted};font-size:11px` }, static_);
    });
    svg("line", { x1: M.l, x2: W - M.r, y1: M.t + ph, y2: M.t + ph, style: `stroke:${C.muted};stroke-width:1` }, static_);
    svg("text", { x: M.l + pw / 2, y: H - 6, "text-anchor": "middle", text: p.xLabel, style: `fill:${C.fg};font-size:12px` }, static_);
    svg("text", { x: 12, y: M.t + ph / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${M.t + ph / 2})`, text: "P(X = x)", style: `fill:${C.fg};font-size:12px` }, static_);

    function drawBars() {
      barG.textContent = "";
      const peak = probs.indexOf(Math.max(...probs));
      probs.forEach((pr, i) => {
        const hh = (Y(0) - Y(pr)) * growth;
        if (hh <= 0.01) return;
        const g = svg("g", {}, barG);
        svg("title", { text: `P(X = ${fmt(vals[i])}) = ${fmt(pr)}` }, g);
        svg("path", { d: barPath(X(vals[i]) - barW / 2, Y(0) - hh, barW, hh, 4), style: `fill:${C.s1}` }, g);
        if (i === peak && growth >= 1) svg("text", { x: X(vals[i]), y: Y(pr) - 6, "text-anchor": "middle", text: fmt(pr), style: `fill:${C.fg};font-size:11px` }, g);
      });
    }

    function drawMoments() {
      const m = expectation(vals, probs), v = variance(vals, probs), sd = Math.sqrt(v);
      bandG.textContent = ""; eG.textContent = "";
      const x0 = Math.max(M.l, X(m - sd)), x1 = Math.min(W - M.r, X(m + sd));
      svg("rect", { x: x0, y: M.t, width: Math.max(0, x1 - x0), height: ph, style: `fill:${C.s2};fill-opacity:.1` }, bandG);
      svg("text", { x: x0 + 4, y: M.t + 30, "text-anchor": "start", text: "± σ", style: `fill:${C.muted};font-size:11px` }, bandG);
      svg("line", { x1: X(m), x2: X(m), y1: M.t + 16, y2: M.t + ph, style: `stroke:${C.s2};stroke-width:2;stroke-linecap:round` }, eG);
      const b = M.t + ph;
      svg("path", { d: `M${X(m) - 9},${b + 12}L${X(m)},${b}L${X(m) + 9},${b + 12}Z`, style: `fill:${C.s2};stroke:${C.bg};stroke-width:2` }, eG);
      svg("text", { x: X(m), y: M.t + 12, "text-anchor": "middle", text: "E(X) = " + fmt(m), style: `fill:${C.fg};font-size:11px;font-weight:600` }, eG);
      bandG.style.opacity = stage >= 2 ? "1" : "0";
      eG.style.opacity = stage >= 1 ? "1" : "0";
      const lines = [`${T.law}${T.colon}${vals.map((x, i) => `P(${fmt(x)}) = ${fmt(probs[i])}`).join(T.sep)}`];
      if (stage >= 1) lines.push(`E(X) = Σ xᵢ pᵢ = ${fmt(m)}  ${T.balance}`);
      if (stage >= 2) lines.push(`V(X) = Σ (xᵢ − E)² pᵢ = ${fmt(v)} = E(X²) − E(X)² = ${fmt(secondMoment(vals, probs))} − ${fmt(m * m)}${T.sep} σ = ${fmt(sd)}`);
      readout.textContent = "";
      lines.forEach((t, i) => html("div", { text: i === 0 ? `${stage}/${STEPS} - ${t}` : t, style: i === 0 ? `color:${C.muted};font-size:.9em` : "" }, readout));
      nextBtn.disabled = stage >= STEPS;
    }

    function redraw() { drawBars(); drawMoments(); }
    function grow() {
      if (cancel) cancel();
      if (ctl.reducedMotion) { growth = 1; redraw(); return; }
      growth = 0;
      drawMoments(); // the readout follows `stage` now, not after the bars have grown
      cancel = tween(800, (k) => { growth = k; drawBars(); }, () => { cancel = null; redraw(); });
    }

    if (p.editable) {
      const weights = probs.map((x) => Math.round(x * 100));
      vals.forEach((v, i) => {
        const lab = html("label", { style: "display:flex;flex-direction:column;align-items:center" }, editHost);
        html("span", { text: "x = " + fmt(v) }, lab);
        const r = html("input", { type: "range", min: "0", max: "100", step: "1", value: String(weights[i]), "aria-label": `${T.weight} x = ${fmt(v)}`, style: "width:5.5em" }, lab);
        r.addEventListener("input", () => { weights[i] = +r.value; probs = normalize(weights); growth = 1; if (cancel) { cancel(); cancel = null; } redraw(); });
      });
    }

    function step() { if (stage < STEPS) { stage++; redraw(); } }
    function stop() { if (timer) { clearInterval(timer); timer = null; } }
    function reset() { stop(); stage = ctl.reducedMotion ? STEPS : 0; grow(); }
    nextBtn.addEventListener("click", step);
    resetBtn.addEventListener("click", reset);
    ctl.onStep(step);
    ctl.onPlay((playing) => {
      stop();
      if (!playing) return;
      if (ctl.reducedMotion) { stage = STEPS; redraw(); return; }
      if (stage >= STEPS) reset();
      timer = setInterval(() => { step(); if (stage >= STEPS) stop(); }, 1500);
    });

    redraw();
    grow();
    return { stepsCount: ctl.reducedMotion ? 0 : STEPS, destroy() { stop(); if (cancel) cancel(); el.textContent = ""; } };
  }

  ForgeWidgets.register("discrete-law", {
    defaults, validate, mount,
    math: { expectation, secondMoment, variance, stdDev, normalize, cdf, niceTicks, strings },
  });
})();

(() => {
  "use strict";

  // ---------- pure maths (no DOM) ----------
  // Quantile of an ASCENDING array, linear interpolation between order statistics
  // (numpy.percentile / numpy.quantile default, "method 7"): position = p * (n - 1).
  function quantile(sorted, p) {
    const pos = p * (sorted.length - 1);
    const lo = Math.floor(pos), hi = Math.ceil(pos);
    return sorted[lo] + (pos - lo) * (sorted[hi] - sorted[lo]);
  }

  // Tukey boxplot: whiskers reach the most extreme data point inside [Q1-1.5*IQR, Q3+1.5*IQR].
  function fiveNumber(values) {
    const s = values.slice().sort((a, b) => a - b);
    const q1 = quantile(s, 0.25), median = quantile(s, 0.5), q3 = quantile(s, 0.75);
    const iqr = q3 - q1;
    const lowerFence = q1 - 1.5 * iqr, upperFence = q3 + 1.5 * iqr;
    const inside = s.filter((v) => v >= lowerFence && v <= upperFence);
    return {
      min: s[0], q1, median, q3, max: s[s.length - 1], iqr, lowerFence, upperFence,
      whiskerLow: inside[0], whiskerHigh: inside[inside.length - 1],
      outliers: s.filter((v) => v < lowerFence || v > upperFence),
    };
  }

  function niceTicks(lo, hi, count) {
    if (!(hi > lo)) return [lo];
    const raw = (hi - lo) / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const f = raw / mag;
    const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * mag;
    const out = [];
    const start = Math.floor(lo / step + 1e-9) * step;
    for (let v = start; v < hi + step - 1e-9; v += step) out.push(+v.toPrecision(12));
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
  const fmt = (v) => String(+Number(v).toPrecision(4)).replace(".", ",");

  const STEPS = 4;
  const STRINGS = {
    en: {
      group: "Group", xLabel: "Value", aria: "Box plots", next: "Next step", reset: "Start over", table: "Table",
      head: ["Group", "Min", "Q1", "Median", "Q3", "Max", "Outliers"], med: "med. ", outlier: "Outlier: ",
      captions: [
        "The data", "The median splits the data in two",
        "Quartiles Q1 and Q3: the box holds 50% of the data (IQR = Q3 − Q1)",
        "Whiskers reach the points within [Q1 − 1.5·IQR; Q3 + 1.5·IQR]", "Beyond the fences: outliers",
      ],
    },
    fr: {
      group: "Groupe", xLabel: "Valeur", aria: "Boîtes à moustaches", next: "Étape suivante", reset: "Recommencer", table: "Tableau",
      head: ["Groupe", "Min", "Q1", "Médiane", "Q3", "Max", "Atypiques"], med: "méd. ", outlier: "Valeur atypique : ",
      captions: [
        "Les données", "La médiane partage les données en deux", "Les quartiles Q1 et Q3 : la boîte contient 50 % des données (IQR = Q3 − Q1)",
        "Les moustaches vont jusqu'aux points dans [Q1 − 1,5·IQR ; Q3 + 1,5·IQR]", "Au-delà des barrières : valeurs atypiques",
      ],
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);

  const defaults = {
    lang: "en",
    groups: [
      { values: [12, 14, 15, 15, 16, 17, 18, 18, 19, 20, 21, 22, 24, 38] },
      { values: [8, 11, 13, 16, 18, 21, 23, 25, 27, 28, 30, 31] },
    ],
  };

  function validate(p) {
    if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") throw new Error("boxplot: lang must be \"en\" or \"fr\"");
    if (!Array.isArray(p.groups) || p.groups.length === 0) throw new Error("boxplot: groups must be a non-empty array");
    p.groups.forEach((g, i) => {
      if (!g || !Array.isArray(g.values) || g.values.length === 0) throw new Error(`boxplot: groups[${i}].values must be a non-empty array`);
      if (!g.values.every((v) => typeof v === "number" && Number.isFinite(v))) throw new Error(`boxplot: groups[${i}].values must be finite numbers`);
    });
    if (p.captions !== undefined && !(Array.isArray(p.captions) && p.captions.length === STEPS + 1)) {
      throw new Error(`boxplot: captions must be an array of ${STEPS + 1} strings`);
    }
  }

  function mount(el, params, ctl) {
    const p = { ...defaults, ...params };
    const S = strings(p.lang);
    const xLabel = p.xLabel !== undefined ? p.xLabel : S.xLabel;
    const captions = p.captions !== undefined ? p.captions : S.captions;
    // unlabeled groups get "Group A", "Group B", ...
    const labelOf = (g, i) => (g.label !== undefined ? g.label : `${S.group} ${String.fromCharCode(65 + (i % 26))}`);
    const stats = p.groups.map((g) => fiveNumber(g.values));
    const ROW = 78, W = 640, M = { l: 90, r: 20, t: 14, b: 44 };
    const H = M.t + M.b + ROW * p.groups.length;
    const all = p.groups.flatMap((g) => g.values);
    const ticks = niceTicks(Math.min(...all), Math.max(...all), 6);
    const lo = ticks[0], hi = ticks[ticks.length - 1];
    const X = (v) => M.l + ((v - lo) / (hi - lo)) * (W - M.l - M.r);
    const trans = ctl.reducedMotion ? "none" : "opacity .45s ease";
    let stage = ctl.reducedMotion ? STEPS : 0;
    let timer = null;

    el.textContent = "";
    const root = html("div", { class: "fw-boxplot" }, el);
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": S.aria,
      style: "width:100%;max-height:60vh;display:block;font:inherit" }, root);
    const caption = html("div", { style: `min-height:2.6em;margin:.3em 0;color:${C.fg};font-size:.95em`, "aria-live": "polite" }, root);
    const controls = html("div", { style: "display:flex;gap:.6em;font-size:.9em" }, root);
    const nextBtn = html("button", { type: "button", text: S.next }, controls);
    const resetBtn = html("button", { type: "button", text: S.reset }, controls);
    const details = html("details", { style: "margin-top:.4em;font-size:.9em" }, root);
    html("summary", { text: S.table }, details);
    const tbl = html("table", { style: "border-collapse:collapse" }, details);
    const hr = html("tr", {}, tbl);
    S.head.forEach((c) => html("th", { text: c, style: "padding:0 .6em;text-align:right" }, hr));
    stats.forEach((f, i) => {
      const r = html("tr", {}, tbl);
      [labelOf(p.groups[i], i), fmt(f.min), fmt(f.q1), fmt(f.median), fmt(f.q3), fmt(f.max), f.outliers.map(fmt).join(", ") || "-"]
        .forEach((c) => html("td", { text: c, style: "padding:0 .6em;text-align:right" }, r));
    });

    // axes
    ticks.forEach((t) => {
      svg("line", { x1: X(t), x2: X(t), y1: M.t, y2: H - M.b, style: `stroke:${C.grid};stroke-width:1` }, s);
      svg("text", { x: X(t), y: H - M.b + 16, "text-anchor": "middle", text: fmt(t), style: `fill:${C.muted};font-size:11px` }, s);
    });
    svg("text", { x: (M.l + W - M.r) / 2, y: H - 6, "text-anchor": "middle", text: xLabel, style: `fill:${C.fg};font-size:12px` }, s);

    // layers by the stage at which they appear
    const layers = []; // {node, from}
    const add = (node, from) => { node.style.transition = trans; layers.push({ node, from }); return node; };
    p.groups.forEach((g, gi) => {
      const label = labelOf(g, gi);
      const f = stats[gi];
      const cy = M.t + ROW * gi + ROW / 2;
      svg("text", { x: M.l - 10, y: cy + 4, "text-anchor": "end", text: label, style: `fill:${C.fg};font-size:12px` }, s);
      // whiskers (stage 3)
      const wg = svg("g", {}, s);
      svg("line", { x1: X(f.whiskerLow), x2: X(f.q1), y1: cy, y2: cy, style: `stroke:${C.s1};stroke-width:2;stroke-linecap:round` }, wg);
      svg("line", { x1: X(f.q3), x2: X(f.whiskerHigh), y1: cy, y2: cy, style: `stroke:${C.s1};stroke-width:2;stroke-linecap:round` }, wg);
      svg("line", { x1: X(f.whiskerLow), x2: X(f.whiskerLow), y1: cy - 8, y2: cy + 8, style: `stroke:${C.s1};stroke-width:2;stroke-linecap:round` }, wg);
      svg("line", { x1: X(f.whiskerHigh), x2: X(f.whiskerHigh), y1: cy - 8, y2: cy + 8, style: `stroke:${C.s1};stroke-width:2;stroke-linecap:round` }, wg);
      add(wg, 3);
      // box (stage 2)
      const bg = svg("g", {}, s);
      svg("rect", { x: X(f.q1), y: cy - 16, width: Math.max(1, X(f.q3) - X(f.q1)), height: 32, rx: 4,
        style: `fill:${C.s1};fill-opacity:.15;stroke:${C.s1};stroke-width:2` }, bg);
      svg("text", { x: X(f.q1) - 4, y: cy + 32, "text-anchor": "end", text: "Q1 " + fmt(f.q1), style: `fill:${C.muted};font-size:11px` }, bg);
      svg("text", { x: X(f.q3) + 4, y: cy + 32, "text-anchor": "start", text: "Q3 " + fmt(f.q3), style: `fill:${C.muted};font-size:11px` }, bg);
      add(bg, 2);
      // median (stage 1)
      const mg = svg("g", {}, s);
      svg("line", { x1: X(f.median), x2: X(f.median), y1: cy - 16, y2: cy + 16, style: `stroke:${C.fg};stroke-width:2;stroke-linecap:round` }, mg);
      svg("text", { x: X(f.median), y: cy - 22, "text-anchor": "middle", text: S.med + fmt(f.median), style: `fill:${C.muted};font-size:11px` }, mg);
      add(mg, 1);
      // data points stay put; at stage 4 the outliers get an overlay in the alert colour
      const out = new Set(f.outliers);
      const pg = svg("g", {}, s);
      const og = svg("g", {}, s);
      g.values.forEach((v, i) => {
        const dy = (((i * 37) % 11) - 5) / 5 * 9; // deterministic jitter
        const c = svg("circle", { cx: X(v), cy: cy + dy, r: 4, style: `fill:${C.s1};fill-opacity:.55;stroke:${C.bg};stroke-width:2` }, pg);
        svg("title", { text: String(v) }, c);
        if (out.has(v)) {
          const o = svg("circle", { cx: X(v), cy: cy + dy, r: 5, style: `fill:${C.s2};stroke:${C.bg};stroke-width:2` }, og);
          svg("title", { text: S.outlier + v }, o);
        }
      });
      add(og, 4);
    });
    function apply() {
      layers.forEach((l) => { l.node.style.opacity = stage >= l.from ? "1" : "0"; });
      caption.textContent = `${stage}/${STEPS} - ${captions[stage]}`;
      nextBtn.disabled = stage >= STEPS;
    }
    function step() { if (stage < STEPS) { stage++; apply(); } }
    function stop() { if (timer) { clearInterval(timer); timer = null; } }
    function reset() { stop(); stage = ctl.reducedMotion ? STEPS : 0; apply(); }

    nextBtn.addEventListener("click", step);
    resetBtn.addEventListener("click", reset);
    ctl.onStep(step);
    ctl.onPlay((playing) => {
      stop();
      if (!playing || ctl.reducedMotion) { if (playing) { stage = STEPS; apply(); } return; }
      if (stage >= STEPS) { stage = 0; apply(); }
      timer = setInterval(() => { step(); if (stage >= STEPS) stop(); }, 1300);
    });

    apply();
    return { stepsCount: ctl.reducedMotion ? 0 : STEPS, destroy() { stop(); el.textContent = ""; } };
  }

  ForgeWidgets.register("boxplot", {
    defaults, validate, mount,
    math: { quantile, fiveNumber, niceTicks, strings },
  });
})();

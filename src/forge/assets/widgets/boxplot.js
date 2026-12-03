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
  const fmtNum = (v) => String(+Number(v).toPrecision(4));

  const STEPS = 4;
  // Every word and symbol the widget prints; `labels` renames any of them. {name} is a
  // value, or another label (a symbol inside a sentence).
  const STRINGS = {
    en: {
      aria: "Box plots", group: "Group", xLabel: "Value", next: "Next step", reset: "Start over", table: "Table",
      min: "Min", q1: "Q1", median: "Median", q3: "Q3", max: "Max", outliers: "Outliers", none: "-",
      med: "med.", outlier: "Outlier: {v}", iqr: "IQR",
      caption0: "The data", caption1: "The median splits the data in two",
      caption2: "Quartiles {q1} and {q3}: the box holds 50% of the data ({iqr} = {q3} − {q1})",
      caption3: "Whiskers reach the points within [{q1} − {c}·{iqr}; {q3} + {c}·{iqr}]",
      caption4: "Beyond the fences: outliers",
    },
    fr: {
      aria: "Boîtes à moustaches", group: "Groupe", xLabel: "Valeur", next: "Étape suivante", reset: "Recommencer", table: "Tableau",
      min: "Min", q1: "Q1", median: "Médiane", q3: "Q3", max: "Max", outliers: "Atypiques", none: "-",
      med: "méd.", outlier: "Valeur atypique : {v}", iqr: "IQR",
      caption0: "Les données", caption1: "La médiane partage les données en deux",
      caption2: "Les quartiles {q1} et {q3} : la boîte contient 50 % des données ({iqr} = {q3} − {q1})",
      caption3: "Les moustaches vont jusqu'aux points dans [{q1} − {c}·{iqr} ; {q3} + {c}·{iqr}]",
      caption4: "Au-delà des barrières : valeurs atypiques",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));
  function checkCommon(p) {
    if (p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") throw new Error('boxplot: decimal must be "." or ","');
    if (p.labels == null) return;
    if (typeof p.labels !== "object" || Array.isArray(p.labels)) throw new Error("boxplot: labels must be an object");
    const bad = Object.keys(p.labels).filter((k) => !LABEL_KEYS.includes(k));
    if (bad.length) throw new Error(`boxplot: unknown labels key(s) ${bad.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
    for (const k in p.labels) if (typeof p.labels[k] !== "string") throw new Error(`boxplot: labels.${k} must be a string`);
  }

  const defaults = {
    lang: "en",
    decimal: ".",
    labels: null,
    groups: [
      { values: [12, 14, 15, 15, 16, 17, 18, 18, 19, 20, 21, 22, 24, 38] },
      { values: [8, 11, 13, 16, 18, 21, 23, 25, 27, 28, 30, 31] },
    ],
  };

  function validate(p) {
    if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") throw new Error("boxplot: lang must be \"en\" or \"fr\"");
    checkCommon(p);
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
    // xLabel and captions are the older names of labels.xLabel and labels.caption0-4
    const legacy = {};
    if (p.xLabel !== undefined) legacy.xLabel = p.xLabel;
    if (p.captions !== undefined) p.captions.forEach((c, i) => { legacy["caption" + i] = c; });
    const L = Object.assign({}, strings(p.lang), legacy, p.labels || {});
    const dec = p.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const fmt = (v) => dec(fmtNum(v));
    const caption = (i) => fill(L["caption" + i], Object.assign({}, L, { c: fmt(1.5) }));
    // unlabeled groups get "Group A", "Group B", ...
    const labelOf = (g, i) => (g.label !== undefined ? g.label : `${L.group} ${String.fromCharCode(65 + (i % 26))}`);
    const stats = p.groups.map((g) => fiveNumber(g.values));
    const all = p.groups.flatMap((g) => g.values);
    const ticks = niceTicks(Math.min(...all), Math.max(...all), 6);
    const lo = ticks[0], hi = ticks[ticks.length - 1];
    const trans = ctl.reducedMotion ? "none" : "opacity .45s ease";
    let stage = ctl.reducedMotion ? STEPS : 0;
    let timer = null;

    el.textContent = "";
    const root = html("div", { class: "fw-boxplot" }, el);
    const s = svg("svg", { role: "img", "aria-label": L.aria,
      style: "width:100%;max-height:60vh;display:block;font:inherit" }, root);
    const captionEl = html("div", { style: `min-height:2.6em;margin:.3em 0;color:${C.fg};font-size:.95em`, "aria-live": "polite" }, root);
    const controls = html("div", { style: "display:flex;gap:.6em;font-size:.9em" }, root);
    const nextBtn = html("button", { type: "button", text: L.next }, controls);
    const resetBtn = html("button", { type: "button", text: L.reset }, controls);
    const details = html("details", { style: "margin-top:.4em;font-size:.9em" }, root);
    html("summary", { text: L.table }, details);
    const tbl = html("table", { style: "border-collapse:collapse" }, details);
    const hr = html("tr", {}, tbl);
    [L.group, L.min, L.q1, L.median, L.q3, L.max, L.outliers].forEach((c) => html("th", { text: c, style: "padding:0 .6em;text-align:right" }, hr));
    stats.forEach((f, i) => {
      const r = html("tr", {}, tbl);
      [labelOf(p.groups[i], i), fmt(f.min), fmt(f.q1), fmt(f.median), fmt(f.q3), fmt(f.max), f.outliers.map(fmt).join(p.decimal === "," ? " ; " : ", ") || L.none]
        .forEach((c) => html("td", { text: c, style: "padding:0 .6em;text-align:right" }, r));
    });

    // margins from the labels: group names and Q1 on the left; Q3, the median and the
    // last tick on the right (solved for the scale they themselves depend on)
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, root) : String(t).length * px * 0.62);
    const ROW = 78, W = 640, M = { l: 40, r: 20, t: 14, b: 44 };
    const qLabel = (k, v) => `${L[k]} ${fmt(v)}`;
    M.l = Math.max(36, ...p.groups.map((g, i) => tw(labelOf(g, i), 12) + 16), ...stats.map((f) => tw(qLabel("q1", f.q1), 11) + 8));
    M.l = Math.min(M.l, W * 0.45);
    let X = (v) => M.l + ((v - lo) / (hi - lo)) * (W - M.l - M.r);
    for (let it = 0; it < 8; it++) {
      const over = Math.max(
        X(hi) + tw(fmt(hi), 11) / 2,
        ...stats.map((f) => X(f.q3) + 4 + tw(qLabel("q3", f.q3), 11)),
        ...stats.map((f) => X(f.median) + tw(`${L.med} ${fmt(f.median)}`, 11) / 2),
      ) - (W - 3);
      if (over <= 0.5) break;
      M.r += over;
      X = (v) => M.l + ((v - lo) / (hi - lo)) * (W - M.l - M.r);
    }
    const H = M.t + M.b + ROW * p.groups.length;
    s.setAttribute("viewBox", `0 0 ${W} ${H}`);

    // axes
    ticks.forEach((t) => {
      svg("line", { x1: X(t), x2: X(t), y1: M.t, y2: H - M.b, style: `stroke:${C.grid};stroke-width:1` }, s);
      svg("text", { x: X(t), y: H - M.b + 16, "text-anchor": "middle", text: fmt(t), style: `fill:${C.muted};font-size:11px` }, s);
    });
    svg("text", { x: (M.l + W - M.r) / 2, y: H - 6, "text-anchor": "middle", text: L.xLabel, style: `fill:${C.fg};font-size:12px` }, s);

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
      svg("text", { x: X(f.q1) - 4, y: cy + 32, "text-anchor": "end", text: qLabel("q1", f.q1), style: `fill:${C.muted};font-size:11px` }, bg);
      svg("text", { x: X(f.q3) + 4, y: cy + 32, "text-anchor": "start", text: qLabel("q3", f.q3), style: `fill:${C.muted};font-size:11px` }, bg);
      add(bg, 2);
      // median (stage 1)
      const mg = svg("g", {}, s);
      svg("line", { x1: X(f.median), x2: X(f.median), y1: cy - 16, y2: cy + 16, style: `stroke:${C.fg};stroke-width:2;stroke-linecap:round` }, mg);
      svg("text", { x: X(f.median), y: cy - 22, "text-anchor": "middle", text: `${L.med} ${fmt(f.median)}`, style: `fill:${C.muted};font-size:11px` }, mg);
      add(mg, 1);
      // data points stay put; at stage 4 the outliers get an overlay in the alert colour
      const out = new Set(f.outliers);
      const pg = svg("g", {}, s);
      const og = svg("g", {}, s);
      g.values.forEach((v, i) => {
        const dy = (((i * 37) % 11) - 5) / 5 * 9; // deterministic jitter
        const c = svg("circle", { cx: X(v), cy: cy + dy, r: 4, style: `fill:${C.s1};fill-opacity:.55;stroke:${C.bg};stroke-width:2` }, pg);
        svg("title", { text: fmt(v) }, c);
        if (out.has(v)) {
          const o = svg("circle", { cx: X(v), cy: cy + dy, r: 5, style: `fill:${C.s2};stroke:${C.bg};stroke-width:2` }, og);
          svg("title", { text: fill(L.outlier, { v: fmt(v) }) }, o);
        }
      });
      add(og, 4);
    });
    if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(s);
    function apply() {
      layers.forEach((l) => { l.node.style.opacity = stage >= l.from ? "1" : "0"; });
      captionEl.textContent = `${stage}/${STEPS} - ${caption(stage)}`;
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
    labelKeys: LABEL_KEYS,
    math: { quantile, fiveNumber, niceTicks, strings },
  });
})();

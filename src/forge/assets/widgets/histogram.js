(() => {
  "use strict";

  // ---------- pure maths (no DOM) ----------
  function sturges(n) {
    return Math.ceil(Math.log2(Math.max(1, n))) + 1;
  }

  // Equal-width bins over [min, max]; every bin is [lo, hi[ except the last, which is [lo, hi].
  function histogram(data, bins, range) {
    let min = range && range.min != null ? range.min : Math.min(...data);
    let max = range && range.max != null ? range.max : Math.max(...data);
    if (max === min) { min -= 0.5; max += 0.5; }
    const width = (max - min) / bins;
    const edges = [];
    for (let i = 0; i <= bins; i++) edges.push(i === bins ? max : min + i * width);
    const counts = new Array(bins).fill(0);
    let n = 0;
    for (const x of data) {
      if (x < min || x > max) continue;
      counts[Math.min(bins - 1, Math.floor((x - min) / width))]++;
      n++;
    }
    const density = counts.map((c) => (n ? c / (n * width) : 0));
    return { edges, counts, density, width, n, min, max };
  }

  // Round tick values covering [lo, hi] (1-2-5 steps).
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
    bg: "var(--fw-bg, #fff)", s1: "var(--fw-series-1, #0969da)",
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
  // Bar with 4px rounded data end (top), square at the baseline.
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
      fn(k);
      if (k < 1) raf = requestAnimationFrame(frame); else if (done) done();
    };
    raf = requestAnimationFrame(frame);
    return () => { dead = true; cancelAnimationFrame(raf); };
  }

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label).
  const STRINGS = {
    en: {
      xLabel: "x", yLabel: "Count", density: "Density", densityLower: "density", bins: "Bins: ", replay: "Replay", table: "Table",
      sturges: "Sturges", headBin: "Bin", headCount: "Count", headDensity: "Density", count: "count",
      aria: "Histogram of {n} values",
    },
    fr: {
      xLabel: "x", yLabel: "Effectif", density: "Densité", densityLower: "densité", bins: "Classes : ", replay: "Rejouer", table: "Tableau",
      sturges: "Sturges", headBin: "Classe", headCount: "Effectif", headDensity: "Densité", count: "effectif",
      aria: "Histogramme de {n} valeurs",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  const defaults = {
    lang: "en",
    decimal: ".",
    data: [2.1, 2.8, 3.0, 3.2, 3.4, 3.5, 3.7, 3.9, 4.0, 4.1, 4.2, 4.4, 4.5, 4.6, 4.8, 5.0, 5.1, 5.3,
      5.5, 5.8, 6.0, 6.3, 6.9, 7.4, 8.8, 4.3, 3.8, 5.2, 4.9, 4.0],
    bins: 6,
  };

  function validate(p) {
    const fail = (m) => { throw new Error(`histogram: ${m}`); };
    if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") fail("lang must be \"en\" or \"fr\"");
    if (p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") fail('decimal must be "." or ","');
    if (p.labels != null) {
      if (typeof p.labels !== "object" || Array.isArray(p.labels)) fail("labels must be an object");
      const bad = Object.keys(p.labels).filter((k) => !LABEL_KEYS.includes(k));
      if (bad.length) fail(`unknown labels key(s) ${bad.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
      for (const k in p.labels) if (typeof p.labels[k] !== "string") fail(`labels.${k} must be a string`);
    }
    if (!Array.isArray(p.data) || p.data.length === 0) fail("data must be a non-empty array");
    if (!p.data.every((x) => typeof x === "number" && Number.isFinite(x))) fail("data must contain only finite numbers");
    if (p.bins !== undefined && !(Number.isInteger(p.bins) && p.bins >= 1 && p.bins <= 100)) {
      fail("bins must be an integer between 1 and 100");
    }
  }

  function mount(el, params, ctl) {
    const p = { ...defaults, ...params };
    // xLabel and yLabel are the older names of labels.xLabel and labels.yLabel
    const legacy = {};
    for (const k of ["xLabel", "yLabel"]) if (p[k] !== undefined) legacy[k] = p[k];
    const S = Object.assign({}, strings(p.lang), legacy, p.labels || {});
    const say = (key, vars) => fill(S[key], Object.assign({}, S, vars || {}));
    const dec = p.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const fmt = (v) => dec(fmtNum(v));
    const sep = p.decimal === "," ? " ; " : ", ";
    const binText = (h, i) => `[${fmt(h.edges[i])}${sep}${fmt(h.edges[i + 1])}${i === h.counts.length - 1 ? "]" : "["}`;
    const xLabel = S.xLabel;
    const yLabel = S.yLabel;
    const data = p.data;
    const W = 640, H = 340, M = { l: 52, r: 16, t: 16, b: 46 };
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, el) : String(t).length * px * 0.62);
    const ph = H - M.t - M.b;
    const maxBins = Math.min(40, Math.max(2, data.length));
    let bins = Math.min(p.bins, maxBins);
    let useDensity = false;
    let progress = 1;
    let cancel = null;
    let hover = -1;

    el.textContent = "";
    const root = html("div", { class: "fw-histogram" }, el);
    const s = svg("svg", {
      viewBox: `0 0 ${W} ${H}`, role: "img",
      "aria-label": say("aria", { n: data.length }),
      style: "width:100%;max-height:60vh;display:block;font:inherit",
    }, root);
    const readout = html("div", { style: "min-height:1.4em;margin:.25em 0;color:" + C.muted + ";font-size:.9em" }, root);
    const controls = html("div", { style: "display:flex;flex-wrap:wrap;gap:.75em;align-items:center;font-size:.9em" }, root);
    const lab = html("label", {}, controls);
    const labTxt = html("span", { text: S.bins }, lab);
    const slider = html("input", { type: "range", min: "1", max: String(maxBins), step: "1", value: String(bins) }, lab);
    const binsOut = html("span", { text: String(bins), style: "display:inline-block;min-width:2ch;margin-left:.4em" }, lab);
    const sturgesBtn = html("button", { type: "button", text: S.sturges }, controls);
    const densLab = html("label", {}, controls);
    const densBox = html("input", { type: "checkbox" }, densLab);
    html("span", { text: " " + S.density }, densLab);
    const replay = html("button", { type: "button", text: S.replay }, controls);
    const details = html("details", { style: "margin-top:.4em;font-size:.9em" }, root);
    html("summary", { text: S.table }, details);
    const tableHost = html("div", {}, details);

    function renderTable(h) {
      tableHost.textContent = "";
      const t = html("table", { style: "border-collapse:collapse" }, tableHost);
      const head = html("tr", {}, t);
      for (const c of [S.headBin, S.headCount, S.headDensity]) html("th", { text: c, style: "padding:0 .6em;text-align:right" }, head);
      h.counts.forEach((c, i) => {
        const r = html("tr", {}, t);
        const last = i === h.counts.length - 1;
        const vals = [binText(h, i), c, fmt(h.density[i])];
        vals.forEach((v) => html("td", { text: String(v), style: "padding:0 .6em;text-align:right" }, r));
      });
    }

    function dimOthers() {
      s.querySelectorAll("g[data-bin] > path").forEach((bar) => {
        bar.style.opacity = hover === -1 || +bar.parentNode.getAttribute("data-bin") === hover ? "1" : "0.55";
      });
    }

    function render() {
      const h = histogram(data, bins);
      const vals = useDensity ? h.density : h.counts;
      const yTicks = niceTicks(0, Math.max(...vals), 5);
      const yMax = yTicks[yTicks.length - 1] || 1;
      const xTicks = niceTicks(h.min, h.max, 6).filter((v) => v >= h.min - 1e-9 && v <= h.max + 1e-9);
      // margins from the labels: the y ticks then the rotated axis name; half the outer x ticks
      M.l = Math.max(40, ...yTicks.map((t) => tw(fmt(t), 11) + 8 + 24), xTicks.length ? tw(fmt(xTicks[0]), 11) / 2 + 4 : 0);
      M.r = Math.max(16, xTicks.length ? tw(fmt(xTicks[xTicks.length - 1]), 11) / 2 + 4 : 0);
      const pw = W - M.l - M.r;
      const X = (v) => M.l + ((v - h.min) / (h.max - h.min)) * pw;
      const Y = (v) => M.t + ph - (v / yMax) * ph;
      s.textContent = "";

      for (const t of yTicks) {
        svg("line", { x1: M.l, x2: W - M.r, y1: Y(t), y2: Y(t), style: `stroke:${C.grid};stroke-width:1` }, s);
        svg("text", { x: M.l - 8, y: Y(t) + 4, "text-anchor": "end", text: fmt(t), style: `fill:${C.muted};font-size:11px` }, s);
      }
      for (const t of xTicks) {
        svg("line", { x1: X(t), x2: X(t), y1: M.t + ph, y2: M.t + ph + 4, style: `stroke:${C.muted};stroke-width:1` }, s);
        svg("text", { x: X(t), y: M.t + ph + 18, "text-anchor": "middle", text: fmt(t), style: `fill:${C.muted};font-size:11px` }, s);
      }
      svg("line", { x1: M.l, x2: W - M.r, y1: M.t + ph, y2: M.t + ph, style: `stroke:${C.muted};stroke-width:1` }, s);
      svg("text", { x: M.l + pw / 2, y: H - 6, "text-anchor": "middle", text: xLabel, style: `fill:${C.fg};font-size:12px` }, s);
      svg("text", { x: 12, y: M.t + ph / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${M.t + ph / 2})`,
        text: useDensity ? S.density : yLabel, style: `fill:${C.fg};font-size:12px` }, s);

      const n = vals.length;
      const peak = vals.indexOf(Math.max(...vals));
      vals.forEach((v, i) => {
        const local = Math.max(0, Math.min(1, (progress - (0.5 * i) / n) / 0.5));
        const eased = 1 - Math.pow(1 - local, 3);
        const x0 = X(h.edges[i]) + 1, x1 = X(h.edges[i + 1]) - 1; // 2px surface gap between bars
        const hh = (Y(0) - Y(v)) * eased;
        if (hh <= 0.01) return;
        const g = svg("g", { "data-bin": i }, s);
        svg("title", { text: `${binText(h, i)} : ${h.counts[i]}` }, g);
        svg("path", { d: barPath(x0, Y(0) - hh, x1 - x0, hh, 4),
          style: `fill:${C.s1};opacity:${hover === -1 || hover === i ? 1 : 0.55}` }, g);
        if (i === peak && progress >= 1) {
          svg("text", { x: (x0 + x1) / 2, y: Y(v) - 6, "text-anchor": "middle", text: fmt(v), style: `fill:${C.fg};font-size:11px` }, g);
        }
        // generous hit target, above the mark
        const hit = svg("rect", { x: x0 - 1, y: M.t, width: x1 - x0 + 2, height: ph, style: "fill:transparent" }, g);
        // Hover only restyles the existing bars. Re-rendering here would replace the hit
        // rect under a still pointer, which fires mouseenter again: an endless render loop.
        hit.addEventListener("mouseenter", () => { hover = i; readout.textContent = `${binText(h, i)} : ${S.count} ${h.counts[i]}, ${S.densityLower} ${fmt(h.density[i])}`; dimOthers(); });
        hit.addEventListener("mouseleave", () => { hover = -1; readout.textContent = ""; dimOthers(); });
      });
      if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(s);
      renderTable(h);
    }

    function grow() {
      if (cancel) cancel();
      if (ctl.reducedMotion) { progress = 1; render(); return; }
      progress = 0;
      cancel = tween(900, (k) => { progress = k; render(); }, () => { cancel = null; });
    }

    slider.addEventListener("input", () => {
      bins = +slider.value; binsOut.textContent = String(bins);
      hover = -1; readout.textContent = "";
      if (cancel) { cancel(); cancel = null; }
      progress = 1; render();
    });
    sturgesBtn.addEventListener("click", () => {
      slider.value = String(Math.min(maxBins, sturges(data.length)));
      slider.dispatchEvent(new Event("input"));
    });
    densBox.addEventListener("change", () => { useDensity = densBox.checked; if (cancel) { cancel(); cancel = null; } progress = 1; render(); });
    replay.addEventListener("click", grow);
    ctl.onPlay((playing) => { if (playing) grow(); });

    grow();
    return {
      stepsCount: 0,
      destroy() { if (cancel) cancel(); el.textContent = ""; },
    };
  }

  ForgeWidgets.register("histogram", {
    defaults, validate, mount,
    labelKeys: LABEL_KEYS,
    math: { histogram, sturges, niceTicks, strings },
  });
})();

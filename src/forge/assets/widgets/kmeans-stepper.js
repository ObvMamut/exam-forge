(() => {
  const NAME = "kmeans-stepper";
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    bg: "var(--fw-bg, #fff)", fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)",
    grid: "var(--fw-grid, #d8dee4)",
    s: ["var(--fw-series-1, #0969da)", "var(--fw-series-2, #cf222e)", "var(--fw-series-3, #1a7f37)",
        "var(--fw-series-4, #9a6700)", "var(--fw-series-5, #8250df)"],
  };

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

  function makeData(seed, n, k) {
    const rand = mulberry32(seed);
    const gauss = () => Math.sqrt(-2 * Math.log(1 - rand())) * Math.cos(2 * Math.PI * rand());
    const centres = [];
    for (let tries = 0; centres.length < k; tries++) {
      const c = [2 + 6 * rand(), 2 + 6 * rand()];
      if (tries > 200 || centres.every(o => Math.hypot(o[0] - c[0], o[1] - c[1]) >= 3)) centres.push(c);
    }
    const pts = [];
    for (let i = 0; i < n; i++) {
      const c = centres[i % k];
      pts.push([c[0] + 0.9 * gauss(), c[1] + 0.9 * gauss()]);
    }
    return pts;
  }

  function initCenters(points, k, rand) {
    const idx = points.map((_, i) => i);
    for (let i = 0; i < k; i++) {
      const j = i + Math.floor(rand() * (idx.length - i));
      [idx[i], idx[j]] = [idx[j], idx[i]];
    }
    return idx.slice(0, k).map(i => points[i].slice());
  }

  const d2 = (p, q) => (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2;

  function assign(points, centers) {
    return points.map(p => {
      let best = 0, bd = Infinity;
      for (let c = 0; c < centers.length; c++) {
        const d = d2(p, centers[c]);
        if (d < bd) { bd = d; best = c; }
      }
      return best;
    });
  }

  function update(points, labels, centers) {
    const sum = centers.map(() => [0, 0]), cnt = centers.map(() => 0);
    points.forEach((p, i) => { sum[labels[i]][0] += p[0]; sum[labels[i]][1] += p[1]; cnt[labels[i]]++; });
    return centers.map((c, j) => (cnt[j] ? [sum[j][0] / cnt[j], sum[j][1] / cnt[j]] : c.slice()));
  }

  function kmeansStep(points, centers) {
    const labels = assign(points, centers);
    return { labels, centers: update(points, labels, centers) };
  }

  // Sum of squared distances to the assigned centre (intra-class inertia when the centres are the centroids).
  function dintra(points, labels, centers) {
    return points.reduce((s, p, i) => s + d2(p, centers[labels[i]]), 0);
  }

  // Total inertia: sum of squared distances to the global mean.
  function dtotal(points) {
    const n = points.length;
    const g = [points.reduce((s, p) => s + p[0], 0) / n, points.reduce((s, p) => s + p[1], 0) / n];
    return points.reduce((s, p) => s + d2(p, g), 0);
  }

  // What the readout shows for a labelling: D_intra is measured against the centroids of the current
  // clusters (not the centres left over from the previous update), so it is the true D_intra at every phase.
  function stats(points, labels, centers) {
    const dIntra = dintra(points, labels, update(points, labels, centers)), dTotal = dtotal(points);
    return { dIntra, dTotal, ratio: dIntra / dTotal };
  }

  // ---------- helpers ----------
  function svg(tag, attrs, parent, text) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) {
      if (k === "fill" || k === "stroke" || k === "transition") n.style[k] = attrs[k];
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
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }
  // Marker outline per cluster: shape is a second channel besides colour.
  function marker(kind, r) {
    const poly = pts => pts.map(p => p.join(",")).join(" ");
    switch (kind % 5) {
      case 0: return { tag: "circle", attrs: { r } };
      case 1: return { tag: "rect", attrs: { x: -r, y: -r, width: 2 * r, height: 2 * r } };
      case 2: return { tag: "polygon", attrs: { points: poly([[0, -r * 1.25], [r * 1.1, r * 0.85], [-r * 1.1, r * 0.85]]) } };
      case 3: return { tag: "polygon", attrs: { points: poly([[0, -r * 1.3], [r * 1.3, 0], [0, r * 1.3], [-r * 1.3, 0]]) } };
      default: return { tag: "polygon", attrs: { points: poly([0, 1, 2, 3, 4, 5].map(i => [r * 1.15 * Math.cos(Math.PI / 3 * i), r * 1.15 * Math.sin(Math.PI / 3 * i)])) } };
    }
  }

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label).
  const STRINGS = {
    en: {
      aria: "k-means", step: "Step", play: "Play", pause: "Pause", reset: "Reset", iter: "Iteration", cluster: "Cluster",
      converged: "converged", phaseInit: "initial centres", phaseAssigned: "assign", phaseUpdated: "update",
      dIntra: "D_intra", dTotal: "D_total",
    },
    fr: {
      aria: "Algorithme des k-moyennes", step: "Pas suivant", play: "Lecture", pause: "Pause", reset: "Réinitialiser",
      iter: "Itération", cluster: "Groupe",
      converged: "convergence atteinte", phaseInit: "centres initiaux", phaseAssigned: "affectation", phaseUpdated: "mise à jour",
      dIntra: "D_intra", dTotal: "D_total",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const PHASE = { init: "phaseInit", assigned: "phaseAssigned", updated: "phaseUpdated" };

  function mount(el, params, ctl) {
    ctl = ctl || {};
    const L = Object.assign({}, strings(params.lang), params.labels || {});
    const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const fix = (v, d) => dec(v.toFixed(d));
    const num = (v) => dec(String(v));
    const sep = params.decimal === "," ? " ; " : ", ";
    const k = params.k;
    const points = params.points || makeData(params.seed, params.n, k);
    const initial = () => initCenters(points, k, mulberry32(params.seed + 1));

    const wrap = html("div", "font:inherit;color:" + C.fg, el);
    const W = 640, H = 380, mt = 10, mb = 26;
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": L.aria }, wrap);
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, wrap) : String(t).length * px * 0.62);
    root.setAttribute("style", "width:100%;height:auto;max-height:60vh;display:block");

    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const pad = 0.05;
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const dx = (x1 - x0 || 1) * pad, dy = (y1 - y0 || 1) * pad;
    const xt = niceTicks(x0 - dx, x1 + dx, 6), yt = niceTicks(y0 - dy, y1 + dy, 5);
    // margins from the tick labels: the widest y tick on the left, half the outer x ticks
    const ml = Math.max(26, ...yt.map(t => tw(num(t), 11) + 10), tw(num(xt[0]), 11) / 2 + 4);
    const mr = Math.max(12, tw(num(xt[xt.length - 1]), 11) / 2 + 4);
    const sx = v => ml + (v - (x0 - dx)) / (x1 - x0 + 2 * dx) * (W - ml - mr);
    const sy = v => H - mb - (v - (y0 - dy)) / (y1 - y0 + 2 * dy) * (H - mt - mb);

    const grid = svg("g", {}, root);
    for (const t of xt) {
      svg("line", { x1: sx(t), x2: sx(t), y1: mt, y2: H - mb, stroke: C.grid, "stroke-width": 1 }, grid);
      svg("text", { x: sx(t), y: H - mb + 16, "text-anchor": "middle", fill: C.muted, "font-size": 11 }, grid, num(t));
    }
    for (const t of yt) {
      svg("line", { x1: ml, x2: W - mr, y1: sy(t), y2: sy(t), stroke: C.grid, "stroke-width": 1 }, grid);
      svg("text", { x: ml - 6, y: sy(t) + 4, "text-anchor": "end", fill: C.muted, "font-size": 11 }, grid, num(t));
    }

    const trails = svg("g", {}, root);
    const pointNodes = points.map((p, i) => {
      const g = svg("g", { transform: `translate(${sx(p[0])},${sy(p[1])})` }, root);
      svg("title", {}, g, `(${fix(p[0], 2)}${sep}${fix(p[1], 2)})`);
      const m0 = marker(0, 4.5);
      const shape = svg(m0.tag, Object.assign({ fill: C.muted, stroke: C.bg, "stroke-width": 1.5, "fill-opacity": 0.55 }, m0.attrs), g);
      return { g, shape, kind: -1 };
    });
    const centerNodes = [];
    for (let c = 0; c < k; c++) {
      const g = svg("g", { transition: ctl.reducedMotion ? "none" : "transform 0.6s ease" }, root);
      // surface halo under the cross keeps it legible over points
      svg("path", { d: "M-8,-8L8,8M-8,8L8,-8", stroke: C.bg, "stroke-width": 6, "stroke-linecap": "round" }, g);
      svg("path", { d: "M-8,-8L8,8M-8,8L8,-8", stroke: C.s[c], "stroke-width": 3, "stroke-linecap": "round" }, g);
      svg("title", {}, g, `${L.cluster} ${c + 1}`);
      centerNodes.push(g);
    }

    // legend
    const legend = html("div", "display:flex;gap:1em;flex-wrap:wrap;font-size:.85em;margin:.4em 0 0 .5em", wrap);
    for (let c = 0; c < k; c++) {
      const item = html("span", "display:inline-flex;align-items:center;gap:.35em;white-space:nowrap", legend);
      const s = svg("svg", { viewBox: "-9 -9 18 18", width: 14, height: 14 }, item);
      const m = marker(c, 5);
      svg(m.tag, Object.assign({ fill: C.s[c] }, m.attrs), s);
      html("span", "", item, `${L.cluster} ${c + 1}`);
    }

    const readout = html("div", "font-size:.9em;margin:.4em 0 .2em .5em;font-variant-numeric:tabular-nums", wrap);
    readout.setAttribute("aria-live", "polite");
    const controls = html("div", "display:flex;gap:.5em;margin:.3em 0 0 .5em", wrap);

    // state
    let centers, labels, phase, iter, converged, trailPts, timer = null, playing = false;
    const dTot = dtotal(points);

    function reset() {
      stopPlay();
      centers = initial(); labels = null; phase = "init"; iter = 0; converged = false;
      trailPts = centers.map(c => [c.slice()]);
      render(true);
    }

    function step() {
      if (converged) return false;
      if (phase !== "assigned") {
        const nl = assign(points, centers);
        const same = labels && nl.every((l, i) => l === labels[i]);
        labels = nl; phase = "assigned";
        if (same) converged = true;
      } else {
        centers = update(points, labels, centers);
        centers.forEach((c, i) => trailPts[i].push(c.slice()));
        phase = "updated"; iter++;
      }
      render(false);
      return !converged;
    }

    function render(instant) {
      pointNodes.forEach((n, i) => {
        const kind = labels ? labels[i] : -1;
        if (kind !== n.kind) {
          const m = marker(Math.max(kind, 0), 4.5);
          const fresh = svg(m.tag, Object.assign({ stroke: C.bg, "stroke-width": 1.5 }, m.attrs));
          fresh.style.fill = kind < 0 ? C.muted : C.s[kind];
          fresh.setAttribute("fill-opacity", kind < 0 ? 0.55 : 0.9);
          n.g.replaceChild(fresh, n.shape);
          n.shape = fresh; n.kind = kind;
        }
      });
      centerNodes.forEach((g, c) => {
        if (instant) g.style.transition = "none";
        g.setAttribute("transform", `translate(${sx(centers[c][0])},${sy(centers[c][1])})`);
        if (instant) { void g.getBoundingClientRect(); g.style.transition = ctl.reducedMotion ? "none" : "transform 0.6s ease"; }
      });
      trails.textContent = "";
      trailPts.forEach((tp, c) => {
        if (tp.length < 2) return;
        svg("polyline", {
          points: tp.map(p => `${sx(p[0])},${sy(p[1])}`).join(" "), fill: "none", stroke: C.s[c],
          "stroke-width": 1.5, "stroke-opacity": 0.45, "stroke-linejoin": "round", "stroke-dasharray": "4 3",
        }, trails);
      });
      const st = labels ? stats(points, labels, centers) : null;
      const bits = [`${L.iter} ${iter}`, converged ? L.converged : L[PHASE[phase]],
        `${L.dIntra} = ${st ? fix(st.dIntra, 1) : "-"}`, `${L.dTotal} = ${fix(dTot, 1)}`];
      if (st) bits.push(`${L.dIntra} / ${L.dTotal} = ${fix(100 * st.ratio, 1)} %`);
      readout.textContent = bits.join("  |  ");
      playBtn.textContent = playing ? L.pause : L.play;
    }

    function stopPlay() {
      playing = false;
      if (timer) { clearInterval(timer); timer = null; }
    }
    function setPlaying(on) {
      if (on === playing) return;
      if (on && ctl.reducedMotion) {
        for (let i = 0; i < 200 && step(); i++);
        render(false);
        return;
      }
      playing = on;
      if (on) {
        if (converged) { reset(); playing = true; }
        timer = setInterval(() => { if (!step()) setPlaying(false); }, 900);
      } else if (timer) { clearInterval(timer); timer = null; }
      render(false);
    }

    button(L.step, controls, () => { stopPlay(); step(); });
    const playBtn = button(L.play, controls, () => setPlaying(!playing));
    button(L.reset, controls, reset);
    if (ctl.onStep) ctl.onStep(() => step());
    if (ctl.onPlay) ctl.onPlay(on => setPlaying(!!on));

    reset();
    return { stepsCount: params.steps, destroy() { stopPlay(); wrap.remove(); } };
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
    if (!params || !Number.isInteger(params.k) || params.k < 2 || params.k > 5) bad("k must be an integer between 2 and 5");
    if (params.points != null) {
      if (!Array.isArray(params.points) || params.points.length < params.k ||
          !params.points.every(p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite)))
        bad("points must be an array of at least k [x, y] pairs");
    } else if (!Number.isInteger(params.n) || params.n < params.k || params.n > 500) bad("n must be an integer between k and 500");
    if (!Number.isFinite(params.seed)) bad("seed must be a number");
    if (!Number.isInteger(params.steps) || params.steps < 0) bad("steps must be a non-negative integer");
  }

  ForgeWidgets.register(NAME, {
    defaults: { lang: "en", decimal: ".", k: 3, n: 45, seed: 7, steps: 6, points: null, labels: null },
    validate,
    mount,
    labelKeys: LABEL_KEYS,
    math: { mulberry32, makeData, initCenters, assign, update, kmeansStep, dintra, dtotal, stats, strings },
  });
})();

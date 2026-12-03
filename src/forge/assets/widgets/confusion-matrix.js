(() => {
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    bg: "var(--fw-bg, #fff)", fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)",
    grid: "var(--fw-grid, #d8dee4)", accent: "var(--fw-accent, #0969da)",
    s1: "var(--fw-series-1, #0969da)", s2: "var(--fw-series-2, #cf222e)",
  };
  const KEYS = ["tp", "fp", "fn", "tn"];
  const fail = (msg) => { throw new Error("confusion-matrix: " + msg); };

  // ---------- pure maths (convention: 1 = positive, rows = actual, columns = predicted) ----------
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
  function fromLabels(actual, predicted) {
    const c = { tp: 0, fp: 0, fn: 0, tn: 0 };
    for (let i = 0; i < actual.length; i++) {
      if (actual[i] === 1) c[predicted[i] === 1 ? "tp" : "fn"]++;
      else c[predicted[i] === 1 ? "fp" : "tn"]++;
    }
    return c;
  }
  const total = (c) => c.tp + c.fp + c.fn + c.tn;
  const errorRate = (c) => (c.fp + c.fn) / total(c);
  const accuracy = (c) => (c.tp + c.tn) / total(c);
  const sensitivity = (c) => c.tp / (c.tp + c.fn); // recall, true-positive rate
  const specificity = (c) => c.tn / (c.tn + c.fp); // true-negative rate
  const precision = (c) => c.tp / (c.tp + c.fp);
  // the individual cases, in a seeded random order, as cell keys
  function sequence(c, rng) {
    const seq = [];
    for (const k of KEYS) for (let i = 0; i < c[k]; i++) seq.push(k);
    for (let i = seq.length - 1; i > 0; i--) {
      const j = Math.floor(rng() * (i + 1));
      [seq[i], seq[j]] = [seq[j], seq[i]];
    }
    return seq;
  }
  function tallyAt(seq, i) {
    const c = { tp: 0, fp: 0, fn: 0, tn: 0 };
    for (let k = 0; k < i; k++) c[seq[k]]++;
    return c;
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
  const pctNum = (x) => (Math.round(x * 1000) / 10).toFixed(1) + " %";

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label). The rows are the true class, the columns the predicted one.
  const STRINGS = {
    en: {
      pos: "Positive", neg: "Negative", rowTitle: "True class", colTitle: "Predicted class", aria: "Confusion matrix",
      play: "Play", pause: "Pause", reset: "Reset", na: "n/a", mark: "1 mark = {u} cases",
      none: "0 / {N} cases tallied.", tallied: "tallied", errorRate: "error rate", accuracy: "accuracy",
      sensitivity: "sensitivity", specificity: "specificity", precision: "precision",
      TP: "TP", FP: "FP", FN: "FN", TN: "TN", n: "n", sum: "Σ",
      errorFormula: "({FP} + {FN}) / {n}",
    },
    fr: {
      pos: "Positif", neg: "Négatif", rowTitle: "Classe réelle", colTitle: "Classe prédite", aria: "Matrice de confusion",
      play: "Lecture", pause: "Pause", reset: "Réinitialiser", na: "n/d", mark: "1 marque = {u} cas",
      none: "0 / {N} cas comptés.", tallied: "comptés", errorRate: "taux d'erreur", accuracy: "exactitude",
      sensitivity: "sensibilité", specificity: "spécificité", precision: "précision",
      TP: "VP", FP: "FP", FN: "FN", TN: "VN", n: "n", sum: "Σ",
      errorFormula: "({FP} + {FN}) / {n}",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  ForgeWidgets.register("confusion-matrix", {
    defaults: { lang: "en", decimal: ".", tp: 40, fp: 10, fn: 20, tn: 130, seed: 1 },
    labelKeys: LABEL_KEYS,
    validate(p) {
      if (!p) fail("params missing");
      if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") fail('lang must be "en" or "fr"');
      if (p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") fail('decimal must be "." or ","');
      for (const k of KEYS) if (!Number.isInteger(p[k]) || p[k] < 0) fail(`${k} must be a non-negative integer`);
      const n = p.tp + p.fp + p.fn + p.tn;
      if (n < 1) fail("at least one case is needed");
      if (n > 100000) fail("too many cases (max 100000)");
      // labels: [positive, negative] (the class names), or an object of any label keys
      if (p.labels !== undefined && p.labels !== null) {
        if (Array.isArray(p.labels)) {
          if (!(p.labels.length === 2 && p.labels.every((x) => typeof x === "string"))) fail("labels must be [positive, negative] or an object");
        } else if (typeof p.labels === "object") {
          const bad = Object.keys(p.labels).filter((k) => !LABEL_KEYS.includes(k));
          if (bad.length) fail(`unknown labels key(s) ${bad.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
          for (const k in p.labels) if (typeof p.labels[k] !== "string") fail(`labels.${k} must be a string`);
        } else fail("labels must be [positive, negative] or an object");
      }
    },
    mount(el, params, ctl) {
      const W = 640, CH = 120;
      let counts = { tp: params.tp, fp: params.fp, fn: params.fn, tn: params.tn };
      const legacy = {};
      if (Array.isArray(params.labels)) { legacy.pos = params.labels[0]; legacy.neg = params.labels[1]; }
      if (params.rowTitle !== undefined) legacy.rowTitle = params.rowTitle;
      if (params.colTitle !== undefined) legacy.colTitle = params.colTitle;
      const L = Object.assign({}, strings(params.lang), legacy, Array.isArray(params.labels) ? {} : params.labels || {});
      const say = (key, vars) => fill(L[key], Object.assign({}, L, vars || {}));
      const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
      const pct = (x) => (isFinite(x) ? dec(pctNum(x)) : L.na);
      const labels = [L.pos, L.neg];
      let seq, shown, timer = null, N, unit;

      const root = H("div", { style: "width:100%" }, el);
      const tw = (t, px, weight) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, root, weight) : String(t).length * px * 0.62);
      // margins from the labels: the row title band, then the row names and totals
      const titleBand = 34;
      const sumMax = () => `${L.sum} ${params.tp + params.fp + params.fn + params.tn}`;
      const X0 = Math.min(W * 0.4, titleBand + Math.max(60, ...labels.map((l) => tw(l, 13)), tw(sumMax(), 12)) + 12);
      const CW = (W - X0 - 8) / 2, Y0 = 70, Ht = Y0 + 2 * CH + 30;
      const svg = S("svg", { viewBox: `0 0 ${W} ${Ht}`, role: "img", "aria-label": L.aria,
        style: "width:100%;max-height:60vh;display:block;font-family:inherit" }, root);
      const g = S("g", {}, svg);
      const ctrls = H("div", { style: "display:flex;flex-wrap:wrap;gap:.5rem 1rem;align-items:center;margin-top:.5rem;font-size:.9em;color:" + C.fg }, root);
      const bPlay = H("button", { type: "button" }, ctrls, L.play);
      const bReset = H("button", { type: "button" }, ctrls, L.reset);
      const inputs = {};
      for (const k of KEYS) {
        const name = L[k.toUpperCase()];
        const l = H("label", {}, ctrls, name + " ");
        inputs[k] = H("input", { type: "number", min: 0, step: 1, value: counts[k], style: "width:5em", "aria-label": name }, l);
      }
      const info = H("div", { style: "margin-top:.25rem;font-size:.9em;color:" + C.fg, "aria-live": "polite" }, root);

      // cell layout: [row = actual +, -] x [col = predicted +, -]
      const CELL = { tp: [0, 0], fn: [0, 1], fp: [1, 0], tn: [1, 1] };

      function draw() {
        g.textContent = "";
        const t = tallyAt(seq, shown);
        S("text", { x: X0 + CW, y: 24, "text-anchor": "middle", fill: C.fg, "font-size": 14, "font-weight": 600 }, g, L.colTitle);
        S("text", { x: 20, y: Y0 + CH, "text-anchor": "middle", fill: C.fg, "font-size": 14, "font-weight": 600, transform: `rotate(-90 20 ${Y0 + CH})` }, g, L.rowTitle);
        for (let j = 0; j < 2; j++) {
          S("text", { x: X0 + CW * j + CW / 2, y: Y0 - 12, "text-anchor": "middle", fill: C.muted, "font-size": 13 }, g, labels[j]);
          S("text", { x: X0 - 10, y: Y0 + CH * j + CH / 2 + 4, "text-anchor": "end", fill: C.muted, "font-size": 13 }, g, labels[j]);
        }
        for (const k of KEYS) {
          const [r, c] = CELL[k], x = X0 + c * CW, y = Y0 + r * CH, ok = r === c;
          const col = ok ? C.s1 : C.s2;
          // the wash grows with the tally so the heavy cells stand out
          S("rect", { x: x + 1, y: y + 1, width: CW - 2, height: CH - 2, rx: 4, fill: col, opacity: 0.06 + 0.28 * (t[k] / N) }, g);
          S("rect", { x: x + 1, y: y + 1, width: CW - 2, height: CH - 2, rx: 4, fill: "none", stroke: col, "stroke-width": 1.5 }, g);
          S("text", { x: x + 12, y: y + 24, fill: C.fg, "font-size": 13, "font-weight": 600 }, g, L[k.toUpperCase()] + (ok ? " ✓" : " ✗"));
          S("text", { x: x + CW - 12, y: y + 28, "text-anchor": "end", fill: C.fg, "font-size": 26, "font-weight": 600 }, g, String(t[k]));
          // one dot per case (or per `unit` cases when there are many)
          const dots = Math.round(t[k] / unit), per = Math.floor((CW - 24) / 10.4);
          for (let i = 0; i < dots; i++) {
            const dx = x + 12 + (i % per) * 10.4, dy = y + CH - 10 - Math.floor(i / per) * 9;
            if (dy < y + 40) break;
            if (ok) S("circle", { cx: dx, cy: dy, r: 3.2, fill: col }, g);
            else S("rect", { x: dx - 3, y: dy - 3, width: 6, height: 6, fill: col }, g);
          }
        }
        if (unit > 1) S("text", { x: X0 + 2 * CW, y: Y0 + 2 * CH + 18, "text-anchor": "end", fill: C.muted, "font-size": 12 }, g, say("mark", { u: unit }));
        // totals along the margins
        const rowT = [t.tp + t.fn, t.fp + t.tn], colT = [t.tp + t.fp, t.fn + t.tn];
        S("text", { x: X0 - 10, y: Y0 + CH / 2 + 20, "text-anchor": "end", fill: C.muted, "font-size": 12 }, g, `${L.sum} ${rowT[0]}`);
        S("text", { x: X0 - 10, y: Y0 + CH * 1.5 + 20, "text-anchor": "end", fill: C.muted, "font-size": 12 }, g, `${L.sum} ${rowT[1]}`);
        S("text", { x: X0 + CW / 2, y: Y0 + 2 * CH + 18, "text-anchor": "middle", fill: C.muted, "font-size": 12 }, g, `${L.sum} ${colT[0]}`);
        S("text", { x: X0 + CW * 1.5, y: Y0 + 2 * CH + 18, "text-anchor": "middle", fill: C.muted, "font-size": 12 }, g, `${L.sum} ${colT[1]}`);
        if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(svg);
        const n = total(t);
        info.textContent = n === 0 ? say("none", { N }) :
          `${n} / ${N} ${L.tallied} · ${L.errorRate} = ${say("errorFormula")} = ${t.fp + t.fn} / ${n} = ${pct(errorRate(t))} · ${L.accuracy} ${pct(accuracy(t))}` +
          ` · ${L.sensitivity} ${pct(sensitivity(t))} · ${L.specificity} ${pct(specificity(t))} · ${L.precision} ${pct(precision(t))}`;
      }
      function setup() {
        N = total(counts);
        unit = Math.max(1, Math.ceil(N / 220));
        seq = sequence(counts, mulberry32(params.seed));
        shown = N; // starts fully tallied; Play replays the tally from zero
      }
      function stop() { if (timer) { clearInterval(timer); timer = null; } bPlay.textContent = L.play; }
      function play(on) {
        if (!on) return stop();
        if (ctl.reducedMotion) { shown = N; return draw(); }
        if (shown >= N) { shown = 0; draw(); }
        bPlay.textContent = L.pause;
        timer = setInterval(() => {
          shown = Math.min(N, shown + Math.max(1, Math.ceil(N / 70)));
          draw();
          if (shown >= N) stop();
        }, 60);
      }
      bPlay.addEventListener("click", () => play(!timer));
      bReset.addEventListener("click", () => { stop(); shown = 0; draw(); });
      for (const k of KEYS) inputs[k].addEventListener("change", () => {
        const v = Math.max(0, Math.floor(+inputs[k].value || 0));
        const next = { ...counts, [k]: v };
        if (total(next) < 1) { inputs[k].value = counts[k]; return; }
        stop(); counts = next; inputs[k].value = v; setup(); shown = N; draw();
      });
      if (ctl.onPlay) ctl.onPlay((playing) => play(playing));
      if (ctl.onStep) ctl.onStep(() => { stop(); shown = shown >= N ? 0 : Math.min(N, shown + Math.max(1, Math.ceil(N / 10))); draw(); });
      setup();
      draw();
      return { destroy() { stop(); el.textContent = ""; }, stepsCount: 0 };
    },
    math: { mulberry32, fromLabels, total, errorRate, accuracy, sensitivity, specificity, precision, sequence, tallyAt, strings },
  });
})();

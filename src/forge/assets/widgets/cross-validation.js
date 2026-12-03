(() => {
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    bg: "var(--fw-bg, #fff)", fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)",
    grid: "var(--fw-grid, #d8dee4)", accent: "var(--fw-accent, #0969da)",
    s1: "var(--fw-series-1, #0969da)", s2: "var(--fw-series-2, #cf222e)",
  };
  const fail = (msg) => { throw new Error("cross-validation: " + msg); };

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
  function shuffled(n, rng) {
    const a = Array.from({ length: n }, (_, i) => i);
    for (let i = n - 1; i > 0; i--) {
      const j = Math.floor(rng() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  }
  // random split: round(n p) points for training, the rest for testing, never an empty side
  function holdoutSplit(n, p, rng) {
    const nTrain = Math.min(n - 1, Math.max(1, Math.round(n * p)));
    const idx = shuffled(n, rng);
    return { train: idx.slice(0, nTrain), test: idx.slice(nTrain) };
  }
  // k folds: each point is tested exactly once; fold sizes differ by at most 1
  function kfoldSplits(n, k, rng) {
    const idx = shuffled(n, rng), folds = [];
    for (let f = 0; f < k; f++) {
      const test = idx.filter((_, pos) => pos % k === f);
      const inTest = new Set(test);
      folds.push({ train: idx.filter((i) => !inTest.has(i)), test });
    }
    return folds;
  }
  // two overlapping Gaussian classes in the plane (balanced)
  function makeData(n, seed) {
    const rng = mulberry32(seed), X = [], y = [];
    const gauss = () => Math.sqrt(-2 * Math.log(1 - rng())) * Math.cos(2 * Math.PI * rng());
    for (let i = 0; i < n; i++) {
      const c = i % 2;
      X.push([(c ? 0.8 : -0.8) + gauss(), gauss()]);
      y.push(c);
    }
    return { X, y };
  }
  function knnPredict(trainX, trainY, x, k) {
    const d = trainX.map((t, i) => [(t[0] - x[0]) ** 2 + (t[1] - x[1]) ** 2, i]);
    d.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const kk = Math.min(k, d.length);
    let ones = 0;
    for (let j = 0; j < kk; j++) ones += trainY[d[j][1]];
    if (2 * ones === kk) return trainY[d[0][1]]; // tie: nearest neighbour decides
    return 2 * ones > kk ? 1 : 0;
  }
  function errorRate(pred, actual) {
    let e = 0;
    for (let i = 0; i < pred.length; i++) if (pred[i] !== actual[i]) e++;
    return e / pred.length;
  }
  function evaluate(data, split, k) {
    const tx = split.train.map((i) => data.X[i]), ty = split.train.map((i) => data.y[i]);
    const trainPred = tx.map((x) => knnPredict(tx, ty, x, k));
    const pred = split.test.map((i) => knnPredict(tx, ty, data.X[i], k));
    return {
      trainErr: errorRate(trainPred, ty),
      testErr: errorRate(pred, split.test.map((i) => data.y[i])),
      pred,
    };
  }
  const mean = (a) => a.reduce((s, v) => s + v, 0) / a.length;
  function sd(a) {
    if (a.length < 2) return 0;
    const m = mean(a);
    return Math.sqrt(a.reduce((s, v) => s + (v - m) * (v - m), 0) / (a.length - 1));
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
  const pct = (x) => Math.round(x * 100) + " %";

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label; {plural} is "s" past one neighbour).
  const STRINGS = {
    en: {
      aria: "Train/test split and error per repetition", method: "Method", holdout: "Train/test split, repeated", kfold: "k-fold",
      pAria: "Training proportion p", play: "Play", pause: "Pause", reset: "Reset", p: "p",
      fold: "fold {i}", rep: "rep {i}", foldAxis: "fold", repAxis: "repetition",
      runTitle: "{run} · {nTrain} train / {nTest} test", dataset: "Dataset: {n} labelled points",
      train: "train", test: "test", wrong: "misclassified ✗",
      note: "Number in each cell = true class (0 or 1); classifier: {k}-nearest neighbour fitted on the train cells only",
      plural: "s", errTitleFold: "Test error per fold", errTitleRep: "Test error per repetition",
      meanTest: "mean test error {v}", legTest: "test error", legTrain: "train error",
      tipBar: "{run}: test error {te}, train error {tr}", tipDot: "{run}: train error {tr}",
      info: "{done} / {total} · test error {te} (sd {sd} pts) · train error {tr}",
      infoP: " · {p} = {v}", infoFolds: " · {f} folds",
      idle: "Press Play: each run splits the data, fits on train, scores on test.",
    },
    fr: {
      aria: "Découpage apprentissage/test et taux d'erreur par répétition", method: "Méthode",
      holdout: "Découpage apprentissage/test répété", kfold: "Validation croisée à k blocs",
      pAria: "Proportion d'apprentissage p", play: "Lecture", pause: "Pause", reset: "Réinitialiser", p: "p",
      fold: "bloc {i}", rep: "rép. {i}", foldAxis: "bloc", repAxis: "répétition",
      runTitle: "{run} · {nTrain} apprentissage / {nTest} test", dataset: "Données : {n} points étiquetés",
      train: "apprentissage", test: "test", wrong: "mal classé ✗",
      note: "Chiffre = classe réelle (0 ou 1) ; classifieur : {k} plus proche{plural} voisin{plural}, ajusté sur l'apprentissage seulement",
      plural: "s", errTitleFold: "Taux d'erreur de test par bloc", errTitleRep: "Taux d'erreur de test par répétition",
      meanTest: "taux d'erreur moyen {v}", legTest: "taux d'erreur (test)", legTrain: "taux d'erreur (apprentissage)",
      tipBar: "{run} : taux d'erreur de test {te}, d'apprentissage {tr}",
      tipDot: "{run} : taux d'erreur d'apprentissage {tr}",
      info: "{done} / {total} · taux d'erreur de test {te} (écart-type {sd} pts) · taux d'erreur d'apprentissage {tr}",
      infoP: " · {p} = {v}", infoFolds: " · {f} blocs",
      idle: "Appuyez sur Lecture : chaque exécution découpe les données, ajuste sur l'apprentissage et évalue sur le test.",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  ForgeWidgets.register("cross-validation", {
    defaults: { lang: "en", decimal: ".", n: 40, p: 0.7, mode: "holdout", reps: 8, folds: 5, k: 1, seed: 2 },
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
      if (!Number.isInteger(p.n) || p.n < 6 || p.n > 200) fail("n must be an integer in [6, 200]");
      if (typeof p.p !== "number" || !(p.p > 0 && p.p < 1)) fail("p must be in (0, 1)");
      if (p.mode !== undefined && p.mode !== "holdout" && p.mode !== "kfold") fail('mode must be "holdout" or "kfold"');
      if (p.reps !== undefined && (!Number.isInteger(p.reps) || p.reps < 1 || p.reps > 30)) fail("reps must be an integer in [1, 30]");
      if (p.folds !== undefined && (!Number.isInteger(p.folds) || p.folds < 2 || p.folds > Math.min(30, p.n))) fail("folds must be an integer in [2, min(30, n)]");
      if (p.k !== undefined && (!Number.isInteger(p.k) || p.k < 1 || p.k > 15)) fail("k must be an integer in [1, 15]");
    },
    mount(el, params, ctl) {
      const W = 760, PER = 20, CW = 34, CH = 26, X0 = (W - PER * CW) / 2;
      const rows = Math.ceil(params.n / PER), stripY = 56, barsY = stripY + rows * CH + 70, BH = 150;
      const Ht = barsY + BH + 56;
      const T = Object.assign({}, strings(params.lang), params.labels || {});
      const say = (key, vars) => fill(T[key], Object.assign({}, T, vars || {}));
      const dec = params.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
      const data = makeData(params.n, params.seed);
      let mode = params.mode || "holdout", p = params.p, runs = [], done = 0, phase = "idle", timer = null;

      const root = H("div", { style: "width:100%" }, el);
      const tw = (t, px, weight) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, root, weight) : String(t).length * px * 0.62);
      // a line of text that would run past the drawing gets a smaller font, down to 9 px
      const fit = (t, px, room, weight) => Math.max(9, Math.min(px, px * room / Math.max(1, tw(t, px, weight)))).toFixed(1);
      const svg = S("svg", { viewBox: `0 0 ${W} ${Ht}`, role: "img", "aria-label": T.aria,
        style: "width:100%;max-height:60vh;display:block;font-family:inherit" }, root);
      const g = S("g", {}, svg);
      const ctrls = H("div", { style: "display:flex;flex-wrap:wrap;gap:.5rem 1rem;align-items:center;margin-top:.5rem;font-size:.9em;color:" + C.fg }, root);
      const sel = H("select", { "aria-label": T.method }, ctrls);
      H("option", { value: "holdout" }, sel, T.holdout);
      H("option", { value: "kfold" }, sel, T.kfold);
      sel.value = mode;
      const lp = H("label", { style: "display:flex;align-items:center;gap:.5rem" }, ctrls, T.p);
      const sp = H("input", { type: "range", min: 0.1, max: 0.9, step: 0.05, value: p, "aria-label": T.pAria }, lp);
      const op = H("span", { style: "min-width:2.5em;font-variant-numeric:tabular-nums" }, lp);
      const bPlay = H("button", { type: "button" }, ctrls, T.play);
      const bRe = H("button", { type: "button" }, ctrls, T.reset);
      const info = H("div", { style: "margin-top:.25rem;font-size:.9em;color:" + C.fg, "aria-live": "polite" }, root);

      function compute() {
        const rng = mulberry32(params.seed * 7919 + 13);
        const splits = mode === "kfold" ? kfoldSplits(params.n, params.folds, rng)
          : Array.from({ length: params.reps }, () => holdoutSplit(params.n, p, rng));
        runs = splits.map((s) => ({ split: s, ...evaluate(data, s, params.k) }));
      }
      const label = (i) => say(mode === "kfold" ? "fold" : "rep", { i: i + 1 });

      function draw() {
        g.textContent = "";
        const view = phase === "split" ? done : done - 1; // run shown in the strip (or none yet)
        const run = view >= 0 && view < runs.length ? runs[view] : null;
        const scored = phase === "split" ? false : run !== null;
        const role = new Array(params.n).fill(null), wrong = new Array(params.n).fill(false);
        if (run) {
          run.split.train.forEach((i) => { role[i] = "train"; });
          run.split.test.forEach((i, j) => { role[i] = "test"; wrong[i] = scored && run.pred[j] !== data.y[i]; });
        }
        // legend, right-aligned on the strip and spaced by the measured text widths
        const lx3 = W - X0 - tw(T.wrong, 12) - 22, lx2 = lx3 - tw(T.test, 12) - 44, lx1 = lx2 - tw(T.train, 12) - 44;
        const title = run ? say("runTitle", { run: label(view), nTrain: run.split.train.length, nTest: run.split.test.length }) : say("dataset", { n: params.n });
        S("text", { x: X0, y: 22, fill: C.fg, "font-size": fit(title, 14, lx1 - X0 - 12, 600), "font-weight": 600 }, g, title);
        S("rect", { x: lx1, y: 12, width: 14, height: 12, rx: 2, fill: C.s1 }, g);
        S("text", { x: lx1 + 20, y: 23, fill: C.fg, "font-size": 12 }, g, T.train);
        S("rect", { x: lx2, y: 12, width: 14, height: 12, rx: 2, fill: C.s2 }, g);
        S("text", { x: lx2 + 20, y: 23, fill: C.fg, "font-size": 12 }, g, T.test);
        S("rect", { x: lx3, y: 11, width: 16, height: 14, rx: 2, fill: "none", stroke: C.fg, "stroke-width": 2 }, g);
        S("text", { x: lx3 + 22, y: 23, fill: C.fg, "font-size": 12 }, g, T.wrong);
        for (let i = 0; i < params.n; i++) {
          const cx = X0 + (i % PER) * CW, cy = stripY + Math.floor(i / PER) * CH;
          const fill = role[i] === "train" ? C.s1 : role[i] === "test" ? C.s2 : "none";
          S("rect", { x: cx + 2, y: cy + 2, width: CW - 4, height: CH - 4, rx: 4, fill, stroke: role[i] ? "none" : C.grid, "stroke-width": 1.5, opacity: role[i] ? 0.9 : 1 }, g);
          S("text", { x: cx + CW / 2, y: cy + CH / 2 + 4, "text-anchor": "middle", fill: role[i] ? C.bg : C.muted, "font-size": 12 }, g, String(data.y[i]));
          if (wrong[i]) S("rect", { x: cx + 1, y: cy + 1, width: CW - 2, height: CH - 2, rx: 5, fill: "none", stroke: C.fg, "stroke-width": 2.5 }, g);
        }
        const note = say("note", { k: params.k, plural: params.k > 1 ? T.plural : "" });
        S("text", { x: X0, y: stripY + rows * CH + 18, fill: C.muted, "font-size": fit(note, 12, W - 2 * X0) }, g, note);
        // error per repetition / fold
        const shown = runs.slice(0, done), top = Math.max(0.4, Math.ceil(Math.max(0, ...shown.map((r) => r.testErr)) * 5 - 1e-9) / 5);
        const bx0 = X0 + 40, bw = W - 2 * X0 - 60, y = (v) => barsY + BH - (v / top) * BH;
        const errTitle = mode === "kfold" ? T.errTitleFold : T.errTitleRep;
        const meanTxt = shown.length ? say("meanTest", { v: pct(mean(shown.map((r) => r.testErr))) }) : "";
        S("text", { x: X0, y: barsY - 16, fill: C.fg, "font-size": fit(errTitle, 14, W - 2 * X0 - tw(meanTxt, 12) - 40, 600), "font-weight": 600 }, g, errTitle);
        for (let k = 0; k <= 4; k++) {
          const v = (top * k) / 4;
          S("line", { x1: bx0, x2: bx0 + bw, y1: y(v), y2: y(v), stroke: C.grid, "stroke-width": 1 }, g);
          S("text", { x: bx0 - 6, y: y(v) + 4, "text-anchor": "end", fill: C.muted, "font-size": 12 }, g, pct(v));
        }
        const slot = bw / runs.length, thick = Math.min(24, slot * 0.6);
        runs.forEach((r, i) => {
          const cx = bx0 + slot * (i + 0.5);
          S("text", { x: cx, y: barsY + BH + 16, "text-anchor": "middle", fill: C.muted, "font-size": 11 }, g, String(i + 1));
          if (i >= done) return;
          const h = (r.testErr / top) * BH;
          const bar = S("rect", { x: cx - thick / 2, y: y(r.testErr), width: thick, height: Math.max(h, 0), rx: 3, fill: C.s2 }, g);
          S("title", {}, bar, say("tipBar", { run: label(i), te: pct(r.testErr), tr: pct(r.trainErr) }));
          const dot = S("circle", { cx, cy: y(r.trainErr), r: 4.5, fill: C.bg, stroke: C.s1, "stroke-width": 2 }, g);
          S("title", {}, dot, say("tipDot", { run: label(i), tr: pct(r.trainErr) }));
        });
        S("text", { x: bx0 + bw / 2, y: barsY + BH + 34, "text-anchor": "middle", fill: C.fg, "font-size": 12 }, g, mode === "kfold" ? T.foldAxis : T.repAxis);
        if (shown.length) {
          const te = shown.map((r) => r.testErr), m = mean(te);
          S("line", { x1: bx0, x2: bx0 + bw, y1: y(m), y2: y(m), stroke: C.fg, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, g);
          const lx = bx0 + bw - tw(meanTxt, 12) - 26;
          S("line", { x1: lx, x2: lx + 20, y1: barsY - 20, y2: barsY - 20, stroke: C.fg, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, g);
          S("text", { x: bx0 + bw, y: barsY - 16, "text-anchor": "end", fill: C.fg, "font-size": 12 }, g, meanTxt);
        }
        // legend, right-aligned: [swatch] test error   (dot) train error
        const w1 = tw(T.legTest, 12), w2 = tw(T.legTrain, 12), lg = bx0 + bw - (w1 + w2 + 66);
        S("rect", { x: lg, y: barsY + BH + 42, width: 12, height: 10, rx: 2, fill: C.s2 }, g);
        S("text", { x: lg + 18, y: barsY + BH + 51, fill: C.fg, "font-size": 12 }, g, T.legTest);
        S("circle", { cx: lg + w1 + 40, cy: barsY + BH + 47, r: 4.5, fill: C.bg, stroke: C.s1, "stroke-width": 2 }, g);
        S("text", { x: lg + w1 + 50, y: barsY + BH + 51, fill: C.fg, "font-size": 12 }, g, T.legTrain);
        op.textContent = mode === "kfold" ? "" : dec(p.toFixed(2));
        if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(svg);
        lp.style.display = mode === "kfold" ? "none" : "flex";
        if (shown.length) {
          const te = shown.map((r) => r.testErr), tr = shown.map((r) => r.trainErr);
          info.textContent = say("info", { done: shown.length, total: runs.length, te: pct(mean(te)), sd: Math.round(sd(te) * 100), tr: pct(mean(tr)) }) +
            (mode === "holdout" ? say("infoP", { v: dec(p.toFixed(2)) }) : say("infoFolds", { f: params.folds }));
        } else info.textContent = T.idle;
      }
      function stop() { if (timer) { clearInterval(timer); timer = null; } bPlay.textContent = T.play; }
      function tick() { // split -> score -> next run's split ...
        if (phase === "split") { done++; phase = "idle"; } else { phase = "split"; }
        if (phase === "idle" && done >= runs.length) stop();
        draw();
      }
      function play(on) {
        if (!on) return stop();
        if (ctl.reducedMotion) { done = runs.length; phase = "idle"; return draw(); }
        if (done >= runs.length) { done = 0; phase = "idle"; }
        bPlay.textContent = T.pause;
        tick();
        timer = setInterval(tick, 750);
      }
      function recompute() { stop(); compute(); done = runs.length; phase = "idle"; draw(); }
      sel.addEventListener("change", () => { mode = sel.value; recompute(); });
      sp.addEventListener("input", () => { p = +sp.value; recompute(); });
      bPlay.addEventListener("click", () => play(!timer));
      bRe.addEventListener("click", () => { stop(); done = 0; phase = "idle"; draw(); });
      if (ctl.onPlay) ctl.onPlay((playing) => play(playing));
      if (ctl.onStep) ctl.onStep(() => { stop(); done = done >= runs.length ? 1 : done + 1; phase = "idle"; draw(); });
      compute();
      done = runs.length;
      draw();
      return { destroy() { stop(); el.textContent = ""; }, stepsCount: 0 };
    },
    math: { mulberry32, holdoutSplit, kfoldSplits, makeData, knnPredict, errorRate, evaluate, mean, sd, strings },
  });
})();

(() => {
  "use strict";

  // ---------- pure maths (no DOM) ----------
  // cell = { success, total }
  const rate = (cell) => (cell.total > 0 ? cell.success / cell.total : NaN);

  function pool(strata) {
    const sum = (k) => strata.reduce((acc, s) => ({ success: acc.success + s[k].success, total: acc.total + s[k].total }),
      { success: 0, total: 0 });
    return { a: sum("a"), b: sum("b") };
  }

  const winnerOf = (ra, rb) => (ra > rb ? "a" : rb > ra ? "b" : null);

  // Per-stratum rates and winners, pooled rates, size weights, and whether Simpson's paradox occurs:
  // the same strict winner in every stratum, the opposite strict winner once pooled.
  function analyse(strata) {
    const per = strata.map((s) => {
      const rateA = rate(s.a), rateB = rate(s.b);
      return { label: s.label, rateA, rateB, winner: winnerOf(rateA, rateB) };
    });
    const pooledCells = pool(strata);
    const rateA = rate(pooledCells.a), rateB = rate(pooledCells.b);
    const pooledWinner = winnerOf(rateA, rateB);
    // pooled rate = sum_i w_i * rate_i with w_i = n_i / N (the group's own size shares)
    const weights = {
      a: strata.map((s) => s.a.total / pooledCells.a.total),
      b: strata.map((s) => s.b.total / pooledCells.b.total),
    };
    const first = per[0].winner;
    const uniform = first !== null && per.every((s) => s.winner === first);
    const reversal = uniform && pooledWinner !== null && pooledWinner !== first;
    return {
      strata: per, pooled: { a: pooledCells.a, b: pooledCells.b, rateA, rateB },
      pooledWinner, uniformWinner: uniform ? first : null, reversal, weights,
    };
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
  const pctNum = (r, d) => (r * 100).toFixed(d === undefined ? 0 : d) + " %";

  const STEPS = 2;
  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label). a and b name the two groups.
  const STRINGS = {
    en: {
      a: "Treatment A", b: "Treatment B", yLabel: "Success rate", defaultStratum1: "Small stones", defaultStratum2: "Large stones",
      colon: ": ", semi: "; ", stratum: "Stratum {i}", stratumLower: "stratum {i}", pooled: "Pooled", tie: "tie",
      aria: "Success rate by subgroup, then pooled", next: "Next step", reset: "Start over",
      table: "Counts table", ratio: "(successes/total)",
      cap0: "Success rate in each subgroup.",
      cap1: "Within every subgroup, {winner} does better than {loser}.",
      cap1none: "No single winner within the subgroups.",
      cap2win: "Pooled: {winner} does better ({winnerRate} vs {loserRate}).",
      cap2tie: "Pooled: tie.",
      simpson: "Simpson's paradox!",
      cap2tail: "The pooled rate is a weighted average, weighted by subgroup size.",
    },
    fr: {
      a: "Traitement A", b: "Traitement B", yLabel: "Taux de succès", defaultStratum1: "Petits calculs", defaultStratum2: "Gros calculs",
      colon: " : ", semi: " ; ", stratum: "Strate {i}", stratumLower: "strate {i}", pooled: "Regroupés", tie: "égalité",
      aria: "Taux de succès par sous-groupe puis regroupés", next: "Étape suivante", reset: "Recommencer",
      table: "Tableau des effectifs", ratio: "(succès/total)",
      cap0: "Taux de succès dans chaque sous-groupe.",
      cap1: "Dans chaque sous-groupe, {winner} fait mieux que {loser}.",
      cap1none: "Pas de gagnant unique dans les sous-groupes.",
      cap2win: "Une fois regroupés : {winner} fait mieux ({winnerRate} contre {loserRate}).",
      cap2tie: "Une fois regroupés : égalité.",
      simpson: "Renversement de Simpson !",
      cap2tail: "Le taux regroupé est une moyenne pondérée par la taille des sous-groupes.",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  // The pooled sentence: the winner's rate first, whichever group wins. L: the labels
  // (strings(lang) and overrides), fmt: a rate in [0, 1] as printed.
  function pooledHead(L, rateA, rateB, fmt) {
    const w = winnerOf(rateA, rateB);
    if (!w) return L.cap2tie;
    const [win, lose] = w === "a" ? [rateA, rateB] : [rateB, rateA];
    return fill(L.cap2win, Object.assign({}, L, { winner: L[w], winnerRate: fmt(win), loserRate: fmt(lose) }));
  }

  const defaults = {
    lang: "en",
    decimal: ".",
    // Kidney-stone treatment study (Charig et al., 1986): success = stone removed.
    strata: [
      { a: { success: 81, total: 87 }, b: { success: 234, total: 270 } },
      { a: { success: 192, total: 263 }, b: { success: 55, total: 80 } },
    ],
  };

  function validate(p) {
    const fail = (m) => { throw new Error(`contingency-simpson: ${m}`); };
    if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") fail("lang must be \"en\" or \"fr\"");
    if (p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") fail('decimal must be "." or ","');
    if (!Array.isArray(p.strata) || p.strata.length < 2) fail("strata must be an array of at least 2 strata");
    p.strata.forEach((s, i) => {
      for (const k of ["a", "b"]) {
        const c = s && s[k];
        const ok = c && Number.isFinite(c.success) && Number.isFinite(c.total) && c.total > 0 && c.success >= 0 && c.success <= c.total;
        if (!ok) fail(`strata[${i}].${k} needs 0 <= success <= total and total > 0`);
      }
    });
    if (p.labels !== undefined && p.labels !== null) {
      if (typeof p.labels !== "object" || Array.isArray(p.labels)) fail("labels must be an object ({ a, b } names the groups)");
      const bad = Object.keys(p.labels).filter((k) => !LABEL_KEYS.includes(k));
      if (bad.length) fail(`unknown labels key(s) ${bad.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
      for (const k in p.labels) if (typeof p.labels[k] !== "string") fail(`labels.${k} must be a string`);
    }
  }

  function mount(el, params, ctl) {
    const p = { ...defaults, ...params };
    // yLabel is the older name of labels.yLabel
    const L = Object.assign({}, strings(p.lang), p.yLabel !== undefined ? { yLabel: p.yLabel } : {}, p.labels || {});
    const say = (key, vars) => fill(L[key], Object.assign({}, L, vars || {}));
    const dec = p.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const pct = (r, d) => dec(pctNum(r, d));
    const names = { a: L.a, b: L.b };
    const yLabel = L.yLabel;
    // the built-in kidney-stone strata carry translated names; lecture strata use their own label
    const stratumName = (st, i, lower) => (st.label !== undefined ? st.label
      : p.strata === defaults.strata ? L["defaultStratum" + (i + 1)] : say(lower ? "stratumLower" : "stratum", { i: i + 1 }));
    const res = analyse(p.strata);
    const N = p.strata.length;
    const W = 640, H = 340, M = { l: 52, r: 12, t: 60, b: 40 };
    const tw = (t, px, weight) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, el, weight) : String(t).length * px * 0.62);
    // left margin from the y labels: the widest tick, then the rotated axis name
    M.l = Math.max(40, tw(pct(1), 11) + 28);
    const ph = H - M.t - M.b;
    const slot = (W - M.l - M.r) / (N + 1);
    const Y = (r) => M.t + ph - r * ph;
    const trans = ctl.reducedMotion ? "none" : "opacity .45s ease";
    let stage = ctl.reducedMotion ? STEPS : 0;
    const cancels = [];
    let timer = null;

    el.textContent = "";
    const root = html("div", { class: "fw-contingency-simpson" }, el);
    const legend = html("div", { style: `display:flex;gap:1.2em;font-size:.9em;color:${C.fg};margin-bottom:.2em` }, root);
    [["a", C.s1], ["b", C.s2]].forEach(([k, col]) => {
      const it = html("span", {}, legend);
      html("span", { style: `display:inline-block;width:10px;height:10px;border-radius:2px;background:${col};margin-right:.4em` }, it);
      html("span", { text: names[k] }, it);
    });
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": L.aria,
      style: "width:100%;max-height:60vh;display:block;font:inherit" }, root);
    const caption = html("div", { style: `min-height:3em;margin:.3em 0;color:${C.fg};font-size:.95em`, "aria-live": "polite" }, root);
    const controls = html("div", { style: "display:flex;gap:.6em;font-size:.9em" }, root);
    const nextBtn = html("button", { type: "button", text: L.next }, controls);
    const resetBtn = html("button", { type: "button", text: L.reset }, controls);

    // y axis
    [0, 0.25, 0.5, 0.75, 1].forEach((t) => {
      svg("line", { x1: M.l, x2: W - M.r, y1: Y(t), y2: Y(t), style: `stroke:${C.grid};stroke-width:1` }, s);
      svg("text", { x: M.l - 8, y: Y(t) + 4, "text-anchor": "end", text: pct(t), style: `fill:${C.muted};font-size:11px` }, s);
    });
    svg("text", { x: 12, y: M.t + ph / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${M.t + ph / 2})`, text: yLabel, style: `fill:${C.fg};font-size:12px` }, s);

    const bars = []; // {group, path, x, w, rate, label}
    const fades = []; // {node, from}
    function panel(i, title, cells, rates, winner, group, from) {
      const x0 = M.l + slot * i, bw = 24, gap = 40; // wide gap keeps the count labels apart
      const cx = x0 + slot / 2;
      const g = svg("g", {}, s);
      // a title wider than its slot gets a smaller font, down to 9 px
      const size = Math.max(9, Math.min(12, 12 * (slot - 6) / Math.max(1, tw(title, 12, 600))));
      svg("text", { x: cx, y: M.t - 34, "text-anchor": "middle", text: title, style: `fill:${C.fg};font-size:${size.toFixed(1)}px;font-weight:600` }, g);
      [["a", C.s1, cx - bw - gap / 2, rates[0]], ["b", C.s2, cx + gap / 2, rates[1]]].forEach(([k, col, bx, r], j) => {
        const path = svg("path", { d: "", style: `fill:${col}` }, g);
        svg("title", { text: `${names[k]} : ${cells[k].success}/${cells[k].total} = ${pct(r, 1)}` }, path);
        const val = svg("text", { x: bx + bw / 2, y: Y(0) - 6, "text-anchor": "middle", text: pct(r), style: `fill:${C.fg};font-size:11px` }, g);
        svg("text", { x: bx + bw / 2, y: Y(0) + 14, "text-anchor": "middle", text: `${cells[k].success}/${cells[k].total}`, style: `fill:${C.muted};font-size:10px` }, g);
        bars.push({ group, path, val, x: bx, w: bw, rate: r });
      });
      const badge = svg("text", { x: cx, y: M.t - 16, "text-anchor": "middle",
        text: winner ? `\u2713 ${names[winner]}` : L.tie,
        style: `fill:${C.fg};font-size:11px;font-weight:600` }, g); // text ink; the bars carry identity
      badge.style.transition = trans;
      fades.push({ node: badge, from });
      return g;
    }
    p.strata.forEach((st, i) => panel(i, stratumName(st, i), st, [res.strata[i].rateA, res.strata[i].rateB], res.strata[i].winner, "strata", 1));
    const sep = svg("line", { x1: M.l + slot * N, x2: M.l + slot * N, y1: M.t - 40, y2: Y(0) + 24, style: `stroke:${C.grid};stroke-width:1` }, s);
    const pooledG = panel(N, L.pooled, res.pooled, [res.pooled.rateA, res.pooled.rateB], res.pooledWinner, "pooled", 2);
    pooledG.style.transition = trans;
    fades.push({ node: pooledG, from: 2 });
    sep.style.transition = trans;
    fades.push({ node: sep, from: 2 });

    function setGrow(group, k) {
      bars.filter((b) => b.group === group).forEach((b) => {
        const h = (Y(0) - Y(b.rate)) * k;
        b.path.setAttribute("d", h > 0.01 ? barPath(b.x, Y(0) - h, b.w, h, 4) : "");
        b.val.setAttribute("y", Y(0) - h - 6);
        b.val.style.opacity = k > 0.6 ? "1" : "0";
      });
    }
    function grow(group) {
      if (ctl.reducedMotion) { setGrow(group, 1); return; }
      setGrow(group, 0);
      cancels.push(tween(800, (k) => setGrow(group, k)));
    }

    // counts table (the table view)
    const details = html("details", { style: "margin-top:.4em;font-size:.9em" }, root);
    html("summary", { text: L.table }, details);
    const tbl = html("table", { style: "border-collapse:collapse" }, details);
    const hr = html("tr", {}, tbl);
    ["", `${names.a} ${L.ratio}`, `${names.b} ${L.ratio}`].forEach((c) => html("th", { text: c, style: "padding:0 .6em;text-align:right" }, hr));
    const cellText = (c) => `${c.success}/${c.total} (${pct(rate(c), 1)})`;
    p.strata.forEach((st, i) => {
      const r = html("tr", {}, tbl);
      [stratumName(st, i), cellText(st.a), cellText(st.b)].forEach((c) => html("td", { text: c, style: "padding:0 .6em;text-align:right" }, r));
    });
    const poolRow = html("tr", { style: "font-weight:600" }, tbl);
    [L.pooled, cellText(res.pooled.a), cellText(res.pooled.b)].forEach((c) => html("td", { text: c, style: "padding:0 .6em;text-align:right" }, poolRow));

    function captionFor() {
      if (stage === 0) return L.cap0;
      if (stage === 1) {
        return res.uniformWinner
          ? say("cap1", { winner: names[res.uniformWinner], loser: names[res.uniformWinner === "a" ? "b" : "a"] })
          : L.cap1none;
      }
      const share = (k) => res.weights[k].map((w, i) => `${pct(w)} ${stratumName(p.strata[i], i, true)}`).join(p.decimal === "," ? " ; " : ", ");
      const head = pooledHead(L, res.pooled.rateA, res.pooled.rateB, (r) => pct(r, 1));
      const colon = L.colon, semi = L.semi;
      return `${head}${res.reversal ? ` ${L.simpson} ` : " "}${L.cap2tail} ${names.a}${colon}${share("a")}${semi}${names.b}${colon}${share("b")}.`;
    }

    function apply(animate) {
      fades.forEach((f) => { f.node.style.opacity = stage >= f.from ? "1" : "0"; });
      poolRow.style.visibility = stage >= 2 ? "visible" : "hidden";
      caption.textContent = `${stage}/${STEPS} - ${captionFor()}`;
      nextBtn.disabled = stage >= STEPS;
      if (animate && stage === 2) grow("pooled");
      if (stage < 2) setGrow("pooled", 0);
      else if (!animate) setGrow("pooled", 1);
    }
    function step() { if (stage < STEPS) { stage++; apply(true); } }
    function stop() { if (timer) { clearInterval(timer); timer = null; } }
    function clearTweens() { while (cancels.length) cancels.pop()(); }
    function reset() { stop(); clearTweens(); stage = ctl.reducedMotion ? STEPS : 0; setGrow("strata", 0); apply(false); grow("strata"); }

    nextBtn.addEventListener("click", step);
    resetBtn.addEventListener("click", reset);
    ctl.onStep(step);
    ctl.onPlay((playing) => {
      stop();
      if (!playing) return;
      if (ctl.reducedMotion) { stage = STEPS; apply(false); return; }
      if (stage >= STEPS) reset();
      timer = setInterval(() => { step(); if (stage >= STEPS) stop(); }, 1800);
    });

    apply(false);
    setGrow("strata", 0);
    grow("strata");
    if (ForgeWidgets.keepInside) ForgeWidgets.keepInside(s);
    return { stepsCount: ctl.reducedMotion ? 0 : STEPS, destroy() { stop(); clearTweens(); el.textContent = ""; } };
  }

  ForgeWidgets.register("contingency-simpson", {
    defaults, validate, mount,
    labelKeys: LABEL_KEYS,
    math: { rate, pool, analyse, pooledHead, strings },
  });
})();

(() => {
  "use strict";

  // ---------- pure maths (no DOM) ----------
  // Ordinary least squares y = a*x + b.  points = [[x, y], ...]
  // R2 = 1 - SSE/SST (= SSR/SST = r^2).  SST = 0 (constant y) gives R2 = 1 when SSE = 0.
  // All x equal => the slope is undefined: a, b, r, r2 are NaN (no throw).
  function linearFit(points) {
    const n = points.length;
    let mx = 0, my = 0;
    for (const [x, y] of points) { mx += x; my += y; }
    mx /= n; my /= n;
    let sxx = 0, sxy = 0, syy = 0;
    for (const [x, y] of points) { sxx += (x - mx) * (x - mx); sxy += (x - mx) * (y - my); syy += (y - my) * (y - my); }
    if (sxx === 0) {
      return { n, a: NaN, b: NaN, r: NaN, r2: NaN, sse: NaN, sst: syy, ssr: NaN, residuals: points.map(() => NaN), meanX: mx, meanY: my };
    }
    const a = sxy / sxx, b = my - a * mx;
    const residuals = points.map(([x, y]) => y - (a * x + b));
    const sse = residuals.reduce((s, e) => s + e * e, 0);
    const r2 = syy === 0 ? (sse < 1e-12 ? 1 : 0) : 1 - sse / syy;
    const r = syy === 0 ? 0 : sxy / Math.sqrt(sxx * syy);
    return { n, a, b, r, r2, sse, sst: syy, ssr: syy - sse, residuals, meanX: mx, meanY: my };
  }

  // Sum of squared vertical errors of an arbitrary line y = a*x + b.
  function sse(points, a, b) {
    return points.reduce((s, [x, y]) => s + (y - (a * x + b)) * (y - (a * x + b)), 0);
  }

  function niceStep(raw) {
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const f = raw / mag;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * mag;
  }
  function niceTicks(lo, hi, count) {
    const step = niceStep((hi - lo) / Math.max(1, count));
    const out = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }
  // Domain covering the values with ~8% padding, rounded to tick steps.
  function niceDomain(values) {
    const lo = Math.min(...values), hi = Math.max(...values);
    const span = hi - lo || Math.abs(hi) || 1;
    const step = niceStep((span * 1.16) / 5);
    return [Math.floor((lo - 0.08 * span) / step) * step, Math.ceil((hi + 0.08 * span) / step) * step];
  }

  // ---------- DOM helpers (only used from mount) ----------
  const SVGNS = "http://www.w3.org/2000/svg";
  const C = {
    fg: "var(--fw-fg, #1f2328)", muted: "var(--fw-muted, #6e7781)", grid: "var(--fw-grid, #d8dee4)",
    bg: "var(--fw-bg, #fff)", s1: "var(--fw-series-1, #0969da)", s2: "var(--fw-series-2, #cf222e)",
    s4: "var(--fw-series-4, #9a6700)",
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
  function tween(ms, fn, done) {
    let raf, start = null, dead = false;
    const frame = (t) => {
      if (dead) return;
      if (start === null) start = t;
      const k = Math.min(1, (t - start) / ms);
      fn(k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2);
      if (k < 1) raf = requestAnimationFrame(frame); else if (done) done();
    };
    raf = requestAnimationFrame(frame);
    return () => { dead = true; cancelAnimationFrame(raf); };
  }
  const fmtNum = (v, d, na) => (Number.isFinite(v) ? v.toFixed(d === undefined ? 2 : d).replace("-", "−") : na);
  const tickFmt = (v) => String(+Number(v).toPrecision(4));

  // Every word and symbol the widget prints; `labels` renames any of them ({name}: a value,
  // or another label). In eq, {a} and {b} are the slope and intercept values.
  const STRINGS = {
    en: {
      points: "Points (draggable)", line: "Least-squares line", squares: "Squared residuals", aria: "Scatter plot and regression line",
      na: "n/a", undef: "{x} constant: slope undefined", replay: "Replay the fit", resetPts: "Reset the points",
      point: "Point {i}: {x} = {xv}, {y} = {yv}", x: "x", y: "y", xLabel: "{x}", yLabel: "{y}",
      yhat: "ŷ", slope: "a", intercept: "b", eq: "{yhat} = {a} {x} {sign} {b}", lineTip: "{slope} = {a}, {intercept} = {b}",
      R2: "R²", SSE: "SSE", SST: "SST", r2: "{R2} = 1 − {SSE}/{SST} = {v}", sse: "{SSE} = {v}", sst: "{SST} = {v}",
    },
    fr: {
      points: "Points (déplaçables)", line: "Droite des moindres carrés", squares: "Carrés des résidus", aria: "Nuage de points et droite de régression",
      na: "n/d", undef: "{x} constant : pente indéfinie", replay: "Rejouer l'ajustement", resetPts: "Réinitialiser les points",
      point: "Point {i} : {x} = {xv}, {y} = {yv}", x: "x", y: "y", xLabel: "{x}", yLabel: "{y}",
      yhat: "ŷ", slope: "a", intercept: "b", eq: "{yhat} = {a} {x} {sign} {b}", lineTip: "{slope} = {a}, {intercept} = {b}",
      R2: "R²", SSE: "SSE", SST: "SST", r2: "{R2} = 1 − {SSE}/{SST} = {v}", sse: "{SSE} = {v}", sst: "{SST} = {v}",
    },
  };
  const strings = (lang) => (Object.prototype.hasOwnProperty.call(STRINGS, lang) ? STRINGS[lang] : STRINGS.en);
  const LABEL_KEYS = Object.keys(STRINGS.en);
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));

  const defaults = {
    lang: "en",
    decimal: ".",
    points: [[1, 2.1], [2, 3.4], [3, 3.1], [4, 5.2], [5, 4.8], [6, 6.9], [7, 6.4], [8, 8.3]],
    showResiduals: true,
  };

  function validate(p) {
    const fail = (m) => { throw new Error(`scatter-regression: ${m}`); };
    if (p.lang !== undefined && p.lang !== "en" && p.lang !== "fr") fail("lang must be \"en\" or \"fr\"");
    if (p.decimal !== undefined && p.decimal !== "." && p.decimal !== ",") fail('decimal must be "." or ","');
    if (p.labels != null) {
      if (typeof p.labels !== "object" || Array.isArray(p.labels)) fail("labels must be an object");
      const bad = Object.keys(p.labels).filter((k) => !LABEL_KEYS.includes(k));
      if (bad.length) fail(`unknown labels key(s) ${bad.join(", ")}; valid keys: ${LABEL_KEYS.join(", ")}`);
      for (const k in p.labels) if (typeof p.labels[k] !== "string") fail(`labels.${k} must be a string`);
    }
    for (const k of ["xLabel", "yLabel"]) if (p[k] !== undefined && typeof p[k] !== "string") fail(`${k} must be a string`);
    if (!Array.isArray(p.points) || p.points.length < 2) fail("points must be an array of at least 2 [x, y] pairs");
    for (const q of p.points) {
      if (!Array.isArray(q) || q.length !== 2 || !q.every((v) => typeof v === "number" && Number.isFinite(v))) {
        fail("every point must be a [x, y] pair of finite numbers");
      }
    }
    if (new Set(p.points.map((q) => q[0])).size < 2) fail("the x values must not all be equal");
  }

  function mount(el, params, ctl) {
    const p = { ...defaults, ...params };
    // xLabel and yLabel are the older names of labels.xLabel and labels.yLabel
    const legacy = {};
    for (const k of ["xLabel", "yLabel"]) if (p[k] !== undefined) legacy[k] = p[k];
    const T = Object.assign({}, strings(p.lang), legacy, p.labels || {});
    const say = (key, vars) => fill(T[key], Object.assign({}, T, vars || {}));
    const dec = p.decimal === "," ? (t) => t.replace(/\./g, ",") : (t) => t;
    const fmt = (v, d) => (Number.isFinite(v) ? dec(fmtNum(v, d, T.na)) : T.na);
    const tick = (v) => dec(tickFmt(v));
    const tw = (t, px) => (ForgeWidgets.textWidth ? ForgeWidgets.textWidth(t, px, el) : String(t).length * px * 0.62);
    const initial = p.points.map((q) => [q[0], q[1]]);
    const pts = initial.map((q) => q.slice());
    const [xlo, xhi] = niceDomain(initial.map((q) => q[0]));
    const [ylo, yhi] = niceDomain(initial.map((q) => q[1]));
    const W = 640, H = 380, M = { l: 52, r: 16, t: 14, b: 44 };
    const xTicks = niceTicks(xlo, xhi, 6), yTicks = niceTicks(ylo, yhi, 5);
    // margins from the labels: the y ticks then the rotated axis name; half the outer x ticks
    M.l = Math.max(40, ...yTicks.map((t) => tw(tick(t), 11) + 8 + 24), tw(tick(xTicks[0]), 11) / 2 + 4);
    M.r = Math.max(16, tw(tick(xTicks[xTicks.length - 1]), 11) / 2 + 4);
    const pw = W - M.l - M.r, ph = H - M.t - M.b;
    const X = (v) => M.l + ((v - xlo) / (xhi - xlo)) * pw;
    const Y = (v) => M.t + ph - ((v - ylo) / (yhi - ylo)) * ph;
    const sy = ph / (yhi - ylo);
    let cancel = null;
    let showSquares = !!p.showResiduals;
    let dragging = -1;

    el.textContent = "";
    const root = html("div", { class: "fw-scatter-regression" }, el);
    const legend = html("div", { style: `display:flex;flex-wrap:wrap;gap:1.2em;font-size:.9em;color:${C.fg};margin-bottom:.2em` }, root);
    [[T.points, C.s1], [T.line, C.s2], [T.squares, C.s4]].forEach(([t, col]) => {
      const it = html("span", {}, legend);
      html("span", { style: `display:inline-block;width:10px;height:10px;border-radius:2px;background:${col};margin-right:.4em` }, it);
      html("span", { text: t }, it);
    });
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": T.aria,
      style: "width:100%;max-height:60vh;display:block;font:inherit;touch-action:none" }, root);
    const readout = html("div", { style: `display:flex;flex-wrap:wrap;gap:.4em 1.6em;margin:.4em 0;color:${C.fg};font-size:.95em` }, root);
    const eqOut = html("span", {}, readout), r2Out = html("strong", {}, readout), sseOut = html("span", {}, readout), sstOut = html("span", {}, readout);
    const controls = html("div", { style: "display:flex;flex-wrap:wrap;gap:.75em;align-items:center;font-size:.9em" }, root);
    const sqLab = html("label", {}, controls);
    const sqBox = html("input", { type: "checkbox" }, sqLab);
    html("span", { text: " " + T.squares }, sqLab);
    sqBox.checked = showSquares;
    const replay = html("button", { type: "button", text: T.replay }, controls);
    const resetBtn = html("button", { type: "button", text: T.resetPts }, controls);

    // axes
    yTicks.forEach((t) => {
      svg("line", { x1: M.l, x2: W - M.r, y1: Y(t), y2: Y(t), style: `stroke:${C.grid};stroke-width:1` }, s);
      svg("text", { x: M.l - 8, y: Y(t) + 4, "text-anchor": "end", text: tick(t), style: `fill:${C.muted};font-size:11px` }, s);
    });
    xTicks.forEach((t) => {
      svg("line", { x1: X(t), x2: X(t), y1: M.t, y2: M.t + ph, style: `stroke:${C.grid};stroke-width:1` }, s);
      svg("text", { x: X(t), y: M.t + ph + 16, "text-anchor": "middle", text: tick(t), style: `fill:${C.muted};font-size:11px` }, s);
    });
    svg("text", { x: M.l + pw / 2, y: H - 6, "text-anchor": "middle", text: say("xLabel"), style: `fill:${C.fg};font-size:12px` }, s);
    svg("text", { x: 12, y: M.t + ph / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${M.t + ph / 2})`, text: say("yLabel"), style: `fill:${C.fg};font-size:12px` }, s);

    // dynamic layers (persistent elements, attributes updated in place)
    const sqG = svg("g", {}, s), segG = svg("g", {}, s);
    const line = svg("line", { style: `stroke:${C.s2};stroke-width:2;stroke-linecap:round` }, s);
    const lineTip = svg("title", {}, line);
    const ptG = svg("g", {}, s);
    const squares = pts.map(() => svg("rect", { style: `fill:${C.s4};fill-opacity:.18;stroke:${C.s4};stroke-width:1` }, sqG));
    const segs = pts.map(() => svg("line", { style: `stroke:${C.s4};stroke-width:1.5` }, segG));
    const dots = pts.map((q, i) => {
      const c = svg("circle", { r: 6, tabindex: "0", role: "slider", style: `fill:${C.s1};stroke:${C.bg};stroke-width:2;cursor:grab;outline-offset:3px` }, ptG);
      return c;
    });

    function update(a, b) {
      const fit = linearFit(pts);
      if (!Number.isFinite(a)) {
        line.style.display = "none";
        squares.forEach((r) => { r.style.display = "none"; });
        segs.forEach((r) => { r.style.display = "none"; });
        eqOut.textContent = say("undef");
        r2Out.textContent = ""; sseOut.textContent = ""; sstOut.textContent = "";
      } else {
        line.style.display = "";
        line.setAttribute("x1", X(xlo)); line.setAttribute("x2", X(xhi));
        line.setAttribute("y1", Y(a * xlo + b)); line.setAttribute("y2", Y(a * xhi + b));
        const err = sse(pts, a, b);
        pts.forEach(([x, y], i) => {
          const yl = a * x + b;
          const side = Math.abs(y - yl) * sy;
          const px = X(x);
          const left = px + side > W - M.r;
          const sq = squares[i];
          sq.style.display = showSquares ? "" : "none";
          sq.setAttribute("x", left ? px - side : px); sq.setAttribute("y", Math.min(Y(y), Y(yl)));
          sq.setAttribute("width", side); sq.setAttribute("height", side);
          const sg = segs[i];
          sg.style.display = "";
          sg.setAttribute("x1", px); sg.setAttribute("x2", px); sg.setAttribute("y1", Y(y)); sg.setAttribute("y2", Y(yl));
        });
        eqOut.textContent = say("eq", { a: fmt(a), sign: b < 0 ? "−" : "+", b: fmt(Math.abs(b)) });
        lineTip.textContent = say("lineTip", { a: fmt(a), b: fmt(b) });
        // R² of the line shown, 1 − SSE/SST: the coefficient of determination once the fit has landed
        const r2 = fit.sst === 0 ? (err < 1e-12 ? 1 : 0) : 1 - err / fit.sst;
        r2Out.textContent = say("r2", { v: fmt(r2, 3) });
        sseOut.textContent = say("sse", { v: fmt(err) });
        sstOut.textContent = say("sst", { v: fmt(fit.sst) });
      }
      dots.forEach((c, i) => {
        c.setAttribute("cx", X(pts[i][0])); c.setAttribute("cy", Y(pts[i][1]));
        c.setAttribute("aria-label", say("point", { i: i + 1, xv: tick(pts[i][0]), yv: tick(pts[i][1]) }));
        c.setAttribute("aria-valuemin", String(ylo)); c.setAttribute("aria-valuemax", String(yhi));
        c.setAttribute("aria-valuenow", String(+pts[i][1].toFixed(4)));
        c.setAttribute("aria-valuetext", `${T.x} ${tick(pts[i][0])}, ${T.y} ${tick(pts[i][1])}`);
      });
    }

    // Immediate refit (used while dragging).
    function refit() {
      if (cancel) { cancel(); cancel = null; }
      const fit = linearFit(pts);
      update(fit.a, fit.b);
    }
    // Animated refit: start from the flat line y = mean(y) (SSE = SST, R2 = 0) and slide to the
    // least-squares line, keeping it through (meanX, meanY): a_k = k*a, b_k = meanY - a_k*meanX.
    // The squares shrink as SSE falls to its minimum.
    function refitAnimated() {
      if (cancel) { cancel(); cancel = null; }
      const fit = linearFit(pts);
      if (ctl.reducedMotion || !Number.isFinite(fit.a)) { update(fit.a, fit.b); return; }
      cancel = tween(1500, (k) => { const a = fit.a * k; update(a, fit.meanY - a * fit.meanX); }, () => { cancel = null; });
    }

    function toSvg(ev) {
      const pt = s.createSVGPoint();
      pt.x = ev.clientX; pt.y = ev.clientY;
      return pt.matrixTransform(s.getScreenCTM().inverse());
    }
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    dots.forEach((c, i) => {
      c.addEventListener("pointerdown", (ev) => {
        dragging = i; c.setPointerCapture(ev.pointerId); c.style.cursor = "grabbing"; ev.preventDefault();
        if (cancel) { cancel(); cancel = null; }
      });
      c.addEventListener("pointermove", (ev) => {
        if (dragging !== i) return;
        const q = toSvg(ev);
        pts[i][0] = clamp(xlo + ((q.x - M.l) / pw) * (xhi - xlo), xlo, xhi);
        pts[i][1] = clamp(ylo + ((M.t + ph - q.y) / ph) * (yhi - ylo), ylo, yhi);
        refit();
      });
      const end = () => { if (dragging === i) { dragging = -1; c.style.cursor = "grab"; } };
      c.addEventListener("pointerup", end);
      c.addEventListener("pointercancel", end);
      c.addEventListener("keydown", (ev) => {
        const k = ev.shiftKey ? 5 : 1;
        const dx = ((xhi - xlo) / 50) * k, dy = ((yhi - ylo) / 50) * k;
        const m = { ArrowLeft: [-dx, 0], ArrowRight: [dx, 0], ArrowUp: [0, dy], ArrowDown: [0, -dy] }[ev.key];
        if (!m) return;
        ev.preventDefault();
        pts[i][0] = clamp(pts[i][0] + m[0], xlo, xhi);
        pts[i][1] = clamp(pts[i][1] + m[1], ylo, yhi);
        refit();
      });
    });
    sqBox.addEventListener("change", () => { showSquares = sqBox.checked; refit(); });
    replay.addEventListener("click", refitAnimated);
    resetBtn.addEventListener("click", () => { initial.forEach((q, i) => { pts[i][0] = q[0]; pts[i][1] = q[1]; }); refitAnimated(); });
    ctl.onPlay((playing) => { if (playing) refitAnimated(); });

    refitAnimated();
    return { stepsCount: 0, destroy() { if (cancel) cancel(); el.textContent = ""; } };
  }

  ForgeWidgets.register("scatter-regression", {
    defaults, validate, mount,
    labelKeys: LABEL_KEYS,
    math: { linearFit, sse, niceDomain, niceTicks, strings },
  });
})();

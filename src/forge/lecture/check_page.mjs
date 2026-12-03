// Step through a built lecture in headless Chromium and measure every state.
// usage: node check_page.mjs <index.html> [--shots <dir>] [--size 1280x900] [--no-play] [--text]
// (Node >= 22; the browser is $CHROME, else `chromium`.)
//
// Presses → until the last step, as a student would: → reveals a step's fragments, then
// scrolls a step taller than the stage, then moves on. Presses Space once on each viz step
// that plays. With --shots, saves a screenshot of every state (s12-2.png = step 12,
// fragment 2; -down1 after the first scroll; -space after Space).
// Prints one JSON object {"problems", "widgetErrors", "warnings", "scrolling"}: problems are
// failures (too-wide blocks, KaTeX errors, console errors, → that does nothing, a step with
// content below the stage's edge and no ↓ cue); widgetErrors are [step, message] pairs for
// the widgets that failed to mount (the caller words and reports them); warnings are measured defects, per step: a
// step more than two screens tall, a widget label crossing its drawing's edge, widget text
// under 10 px on screen; "scrolling" lists the steps between one and two screens tall,
// which the player scrolls with the ↓ cue. With --text, "texts" maps each viz state to
// every word its widget prints (shown or not yet shown; not tooltips).
import { mkdirSync } from "node:fs";
import path from "node:path";
import { openPage, sleep } from "./browser.mjs";

const args = process.argv.slice(2);
const file = args[0];
const opt = (name) => { const i = args.indexOf(name); return i > 0 ? args[i + 1] : undefined; };
const shots = opt("--shots");
const [width, height] = (opt("--size") || "1280x900").split("x").map(Number);
const play = !args.includes("--no-play");
const withText = args.includes("--text");
const MIN_TEXT = 10; // px on screen, as the player's floor
if (shots) mkdirSync(shots, { recursive: true });

let page;
try {
  page = await openPage(file, width, height);
} catch (err) {
  process.stderr.write(err.message + "\n");
  process.exit(2);
}
const out = await run(page);
page.close();
process.stdout.write(JSON.stringify(out) + "\n");
setTimeout(() => process.exit(0), 250);

async function run(page) {
  const problems = [];
  const shot = async (name) => { if (shots) await page.shot(path.join(shots, name + ".png")); };
  // measured once the stage has stopped scrolling (a smooth scroll, a line scrolled into view)
  const state = async () => {
    let last = null;
    for (let i = 0; i < 30; i++) {
      const top = await page.eval("document.getElementById('stage').scrollTop");
      if (top === last) break;
      last = top;
      await sleep(100);
    }
    let st = await page.eval(`(${measure})(${withText}, ${MIN_TEXT})`);
    // with --text, a widget still animating (a line easing to its fit) is waited for
    for (let i = 0; withText && st.text != null && i < 20; i++) {
      await sleep(150);
      const again = await page.eval(`(${measure})(${withText}, ${MIN_TEXT})`);
      if (again.text === st.text) break;
      st = again;
    }
    return st;
  };

  const tall = new Map(), scrolls = new Map(), clipped = new Map(), small = new Map(); // step -> findings
  const widgetErrors = new Map(); // message -> step
  const at = `${width}×${height}`;
  const texts = {};
  const stepOf = (hash) => hash.slice(1).split(".")[0];
  const note = (st, tag = "") => {
    if (st.text != null) texts[st.hash + tag] = st.text;
    for (const b of st.bad) problems.push(`step ${stepOf(st.hash)}: ${b}`); // once a step
    for (const e of st.widgetErrors) if (!widgetErrors.has(e)) widgetErrors.set(e, Number(stepOf(st.hash)));
    if (st.cueWrong) problems.push(`step ${stepOf(st.hash)}: ${st.cueWrong} at ${at}`);
    const n = stepOf(st.hash);
    if (st.below) {
      const into = st.below.px > st.fold ? tall : scrolls; // more than two screens: split it
      if (!into.has(n) || into.get(n).px < st.below.px) into.set(n, st.below);
    }
    const mine = clipped.get(n) || new Map();
    for (const c of st.clipped) {
      const k = c.text + "|" + c.edge;
      if (!mine.has(k) || mine.get(k).px < c.px) mine.set(k, c);
    }
    clipped.set(n, mine);
    if (st.small && (!small.has(n) || small.get(n).px > st.small.px)) small.set(n, st.small);
  };
  const name = (h) => "s" + h.slice(1).replace(".", "-");
  const played = new Set();
  let st = await state();
  let downs = 0;
  for (let n = 0; n < 5000; n++) {
    note(st);
    await shot(name(st.hash) + (downs ? "-down" + downs : ""));
    const step = stepOf(st.hash);
    if (play && st.playable && !played.has(step)) {
      played.add(step);
      await page.key(" ", "Space", 32); await sleep(2500);
      const after = await state();
      note(after, " space");
      await shot(name(st.hash) + "-space");
      await page.key(" ", "Space", 32); await sleep(300);
    }
    if (st.last) break;
    const before = st;
    await page.key("ArrowRight", "ArrowRight", 39); await sleep(st.viz ? 900 : 300);
    st = await state();
    if (st.hash !== before.hash) { downs = 0; continue; }
    if (st.scrollTop > before.scrollTop + 1) { downs++; continue; }
    problems.push(`step ${before.hash.slice(1)}: → does nothing at ${at}`);
    break;
  }
  // a console error that repeats a widget error already reported says nothing new; keep
  // the first line of the others, without the page's absolute path
  const events = page.events
    .map((e) => e.split("\n")[0].replace(/file:\/\/\/\S*\/([^/\s]+)/g, "$1"))
    .filter((e) => ![...widgetErrors.keys()].some((w) => e.endsWith(w)));
  const warnings = [];
  const steps = [...new Set([...tall.keys(), ...clipped.keys(), ...small.keys()])].sort((a, b) => a - b);
  for (const n of steps) {
    const b = tall.get(n);
    if (b) warnings.push(`step ${n}: content ${b.px} px below the fold at ${at} (${b.what}), more than two screens: split it`);
    for (const c of (clipped.get(n) || new Map()).values()) {
      warnings.push(`step ${n}: label "${c.text}" crosses the drawing's ${c.edge} edge by ${c.px} px at ${at}`);
    }
    const s = small.get(n);
    if (s) warnings.push(`step ${n}: widget text "${s.text}" is ${s.px} px on screen at ${at} (under ${MIN_TEXT} px)`);
  }
  const scrolling = [...scrolls.keys()].filter((n) => !tall.has(n)).map(Number).sort((a, b) => a - b);
  const result = {
    problems: [...new Set(problems)].concat([...new Set(events)]),
    widgetErrors: [...widgetErrors].map(([message, step]) => [step, message]),
    warnings, scrolling,
  };
  if (withText) result.texts = texts;
  return result;
}

// Runs in the page: the state of the stage, with the layout measured without the
// entrance transforms (a hidden derivation line sits 8 px low until it is shown).
function measure(withText, minText) {
  const freeze = document.createElement("style");
  freeze.textContent = "#stage .step, #stage .line { transform: none !important; transition: none !important; }";
  document.head.appendChild(freeze);
  const stage = document.getElementById("stage");
  const hint = stage.querySelector(".step-viz .hint");
  const out = {
    hash: location.hash, viz: !!stage.querySelector(".step-viz"), playable: !!(hint && !hint.hidden),
    last: document.getElementById("next").disabled, scrollTop: stage.scrollTop,
    bad: [...stage.querySelectorAll(".plate, .katex-display, pre, table")]
      .filter((e) => e.scrollWidth > e.clientWidth + 2 && !e.closest(".vizbox")).map((e) => "too wide: " + (e.className || e.tagName) + " at " + innerWidth + "×" + innerHeight)
      .concat([...stage.querySelectorAll(".katex-error")].map((e) => "KaTeX error: " + e.textContent)),
    widgetErrors: [...stage.querySelectorAll(".viz-error")].map((e) => e.textContent),
    below: null, clipped: [], small: null, text: null, cueWrong: null, fold: stage.clientHeight,
  };
  const box = stage.querySelector(".vizbox");
  if (withText && box) {
    const copy = box.cloneNode(true);
    copy.querySelectorAll("title, style, script, .caption").forEach((e) => e.remove());
    copy.querySelectorAll("*").forEach((e) => { if (e.childNodes.length && e.nextSibling) e.after(" "); });
    out.text = copy.textContent.replace(/\s+/g, " ").trim();
  }
  // content below the fold: how far the lowest element reaches past the stage's visible height
  const sr = stage.getBoundingClientRect();
  const fold = stage.clientHeight;
  const bottom = (e) => e.getBoundingClientRect().bottom - sr.top + stage.scrollTop;
  const visible = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const kids = (e) => [...e.children].filter(visible);
  const NAMES = { P: "paragraph", TABLE: "table", PRE: "code block", UL: "list", OL: "list", BLOCKQUOTE: "quote", H2: "title", H1: "title" };
  function describe(e) {
    const c = e.classList;
    if (c.contains("caption")) return "caption";
    if (c.contains("vizbox")) return "widget";
    if (c.contains("plate")) return "formula";
    if (c.contains("hint")) return "hint";
    if (c.contains("lines") || c.contains("solution")) {
      const items = [...e.querySelectorAll("li.line")];
      const k = items.findIndex((li) => visible(li) && bottom(li) > fold + 0.5);
      return (c.contains("solution") ? "solution step " : "line ") + (k + 1) + " of " + items.length;
    }
    if (c.contains("prose")) {
      const items = kids(e);
      const k = items.findIndex((x) => bottom(x) > fold + 0.5);
      if (k < 0) return "text";
      const tag = items[k].tagName;
      const same = items.filter((x) => x.tagName === tag);
      const what = NAMES[tag] || tag.toLowerCase();
      return same.length > 1 ? `${what} ${same.indexOf(items[k]) + 1} of ${same.length}` : what;
    }
    return NAMES[e.tagName] || e.className || e.tagName.toLowerCase();
  }
  const step = stage.querySelector(".step");
  if (step) {
    const body = step.querySelector(".body") || step;
    const parts = kids(body);
    const low = Math.max(0, ...parts.map(bottom));
    if (low > fold + 0.5) {
      const first = parts.find((e) => bottom(e) > fold + 0.5);
      out.below = { px: Math.ceil(low - fold), what: describe(first) };
    }
    // the ↓ cue: on exactly while shown content is below the stage's visible part
    let shownLow = -Infinity;
    const reach = (e) => { const r = e.getBoundingClientRect(); if (r.height > 0) shownLow = Math.max(shownLow, r.bottom); };
    [...body.children].forEach((c) => {
      if (c.classList.contains("lines") || c.classList.contains("solution")) c.querySelectorAll(".line.shown, .solution.shown > .solution-label").forEach(reach);
      else reach(c);
    });
    const rest = shownLow - sr.top - fold;
    const cue = document.getElementById("more").classList.contains("on");
    const counter = document.getElementById("position").textContent.endsWith("↓");
    if (rest > 12 && !(cue && counter)) out.cueWrong = `content ${Math.ceil(rest)} px below the stage's edge with no ↓ cue`;
    if (rest < 4 && (cue || counter)) out.cueWrong = "a ↓ cue with nothing below";
  }
  // widget text: crossing its own drawing's edge (the viewBox, on screen: an SVG scaled down
  // to a shorter box shows a little beyond it, at another size it clips there), and its size
  for (const svg of stage.querySelectorAll(".vizbox svg")) {
    const box = svg.getBoundingClientRect();
    if (box.width < 60 || box.height < 60 || svg.parentNode.closest("svg")) continue; // legend icons
    let r = box;
    const vb = svg.viewBox && svg.viewBox.baseVal, m = svg.getScreenCTM();
    if (vb && vb.width > 0 && m) {
      const a = new DOMPoint(vb.x, vb.y).matrixTransform(m), b = new DOMPoint(vb.x + vb.width, vb.y + vb.height).matrixTransform(m);
      r = { left: Math.min(a.x, b.x), right: Math.max(a.x, b.x), top: Math.min(a.y, b.y), bottom: Math.max(a.y, b.y) };
    }
    for (const t of svg.querySelectorAll("text")) {
      const b = t.getBoundingClientRect();
      if (!(b.width > 0 && b.height > 0)) continue;
      const over = { left: r.left - b.left, right: b.right - r.right, top: r.top - b.top, bottom: b.bottom - r.bottom };
      for (const edge in over) {
        if (over[edge] > 0.5) out.clipped.push({ text: t.textContent.trim().slice(0, 40), edge, px: Math.ceil(over[edge]) });
      }
      const tm = t.getScreenCTM();
      const px = parseFloat(getComputedStyle(t).fontSize) * (tm ? Math.hypot(tm.a, tm.b) : 1);
      if (px < minText - 0.05 && (!out.small || px < out.small.px)) out.small = { px: Math.round(px * 10) / 10, text: t.textContent.trim().slice(0, 30) };
    }
  }
  freeze.remove();
  return out;
}

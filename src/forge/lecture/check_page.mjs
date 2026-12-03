// Step through a built lecture in headless Chromium and measure every state.
// usage: node check_page.mjs <index.html> [--shots <dir>] [--size 1280x900] [--no-play] [--text]
// (Node >= 22; the browser is $CHROME, else `chromium`.)
//
// Presses → until the last step, and Space once on each viz step. With --shots, saves a
// screenshot of every state (s12-2.png = step 12, fragment 2; -space after Space).
// Prints one JSON object: {"problems": [...], "warnings": [...]}. Problems are failures
// (too-wide blocks, KaTeX or widget errors, console errors, → that does not advance);
// warnings are measured layout defects, per step: content below the fold of the stage,
// and widget text whose box crosses its own drawing's edge. With --text, "texts" maps each
// viz state to every word its widget prints (shown or not yet shown; not tooltips).
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";

const args = process.argv.slice(2);
const file = args[0];
const opt = (name) => { const i = args.indexOf(name); return i > 0 ? args[i + 1] : undefined; };
const shots = opt("--shots");
const [width, height] = (opt("--size") || "1280x900").split("x").map(Number);
const play = !args.includes("--no-play");
const withText = args.includes("--text");
if (shots) mkdirSync(shots, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = mkdtempSync(path.join(os.tmpdir(), "forge-check-page-"));
// port 0: the browser picks a free port and writes it to DevToolsActivePort in its profile,
// so several checks can run at once
const chrome = spawn(process.env.CHROME || "chromium", ["--headless=new", "--remote-debugging-port=0",
  `--user-data-dir=${profile}`, "--hide-scrollbars", "--no-first-run", "about:blank"], { stdio: "ignore" });
let launchError = null;
chrome.on("error", (err) => { launchError = err; });
function finish(code, out) {
  if (out) process.stdout.write(JSON.stringify(out) + "\n");
  try { chrome.kill(); } catch {}
  setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch {} process.exit(code); }, 200);
}

let tabs;
for (let i = 0; i < 75 && !tabs && !launchError; i++) {
  try {
    const port = readFileSync(path.join(profile, "DevToolsActivePort"), "utf8").split("\n")[0].trim();
    tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  } catch { await sleep(200); }
}
if (!tabs) {
  process.stderr.write(`cannot start ${process.env.CHROME || "chromium"}${launchError ? ": " + launchError.message : ""}\n`);
  finish(2);
} else {
  await run(tabs.find((t) => t.type === "page").webSocketDebuggerUrl);
}

async function run(url) {
  const ws = new WebSocket(url);
  await new Promise((r) => ws.addEventListener("open", r));
  let id = 0;
  const wait = new Map(), events = [], problems = [];
  ws.addEventListener("message", ({ data }) => {
    const m = JSON.parse(data);
    if (m.id) return wait.get(m.id)?.(m.result);
    if (m.method === "Runtime.exceptionThrown") events.push("exception: " + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
    if (m.method === "Runtime.consoleAPICalled" && /error|warn/.test(m.params.type)) events.push(`console.${m.params.type}: ` + m.params.args.map((a) => a.value ?? a.description).join(" "));
    if (m.method === "Log.entryAdded" && m.params.entry.level !== "verbose") events.push(`log: ${m.params.entry.text}`);
  });
  const send = (method, params = {}) => new Promise((r) => { wait.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
  const key = async (k, code, vk) => { for (const type of ["keyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key: k, code, windowsVirtualKeyCode: vk }); };
  const shot = async (name) => { if (shots) writeFileSync(path.join(shots, name + ".png"), Buffer.from((await send("Page.captureScreenshot")).data, "base64")); };
  const state = async () => (await send("Runtime.evaluate", { returnByValue: true, expression: `(${measure})(${withText})` })).result.value;

  await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: "file://" + path.resolve(file) });
  await sleep(1500);

  const below = new Map(), clipped = new Map(); // step -> worst finding
  const texts = {};
  const note = (st, tag = "") => {
    if (st.text != null) texts[st.hash + tag] = st.text;
    for (const b of st.bad) problems.push(`${st.hash} ${b}`);
    const n = st.hash.slice(1).split(".")[0];
    if (st.below && (!below.has(n) || below.get(n).px < st.below.px)) below.set(n, st.below);
    const mine = clipped.get(n) || new Map();
    for (const c of st.clipped) {
      const k = c.text + "|" + c.edge;
      if (!mine.has(k) || mine.get(k).px < c.px) mine.set(k, c);
    }
    clipped.set(n, mine);
  };
  const name = (h) => "s" + h.slice(1).replace(".", "-");
  const played = new Set();
  let st = await state();
  for (let n = 0; n < 3000; n++) {
    note(st);
    await shot(name(st.hash));
    const step = st.hash.split(".")[0];
    if (play && st.viz && !played.has(step)) {
      played.add(step);
      await key(" ", "Space", 32); await sleep(2500);
      const after = await state();
      if (after.hash === st.hash) {
        note(after, " space");
        await shot(name(st.hash) + "-space");
        await key(" ", "Space", 32); await sleep(300);
      } else { st = after; continue; } // Space moved on: this widget has nothing to play
    }
    if (st.last) break;
    const before = st.hash;
    await key("ArrowRight", "ArrowRight", 39); await sleep(st.viz ? 900 : 300);
    st = await state();
    if (st.hash === before) { problems.push(`${before} → does not advance`); break; }
  }
  const at = `${width}×${height}`;
  const warnings = [];
  const steps = [...new Set([...below.keys(), ...clipped.keys()])].sort((a, b) => a - b);
  for (const n of steps) {
    const b = below.get(n);
    if (b) warnings.push(`step ${n}: content ${b.px} px below the fold at ${at} (${b.what})`);
    for (const c of (clipped.get(n) || new Map()).values()) {
      warnings.push(`step ${n}: label "${c.text}" crosses the drawing's ${c.edge} edge by ${c.px} px`);
    }
  }
  ws.close();
  finish(0, withText ? { problems: [...new Set(problems)].concat(events), warnings, texts } : { problems: [...new Set(problems)].concat(events), warnings });
}

// Runs in the page: the state of the stage, with the layout measured without the
// entrance transforms (a hidden derivation line sits 8 px low until it is shown).
function measure(withText) {
  const freeze = document.createElement("style");
  freeze.textContent = "#stage .step, #stage .line { transform: none !important; transition: none !important; }";
  document.head.appendChild(freeze);
  const stage = document.getElementById("stage");
  const out = {
    hash: location.hash, viz: !!stage.querySelector(".step-viz"), last: document.getElementById("next").disabled,
    bad: [...stage.querySelectorAll(".plate, .katex-display, pre, table")]
      .filter((e) => e.scrollWidth > e.clientWidth + 2).map((e) => "too wide: " + (e.className || e.tagName))
      .concat([...stage.querySelectorAll(".katex-error, .viz-error")].map((e) => "error: " + e.textContent.slice(0, 80))),
    below: null, clipped: [], text: null,
  };
  const box = stage.querySelector(".vizbox");
  if (withText && box) {
    const copy = box.cloneNode(true);
    copy.querySelectorAll("title, style, script").forEach((e) => e.remove());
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
  }
  // widget text crossing its own drawing's edge: the viewBox, on screen (an SVG scaled
  // down to a shorter box shows a little beyond it, at another size it clips there)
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
    }
  }
  freeze.remove();
  return out;
}

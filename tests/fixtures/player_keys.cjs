// Drives player.js in a node vm with a minimal fake DOM and reports where keys land.
// usage: node player_keys.cjs <path to player.js>
const vm = require("vm");
const fs = require("fs");

class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.listeners = {};
    this.attrs = {};
    this.style = {};
    this.dataset = {};
    this.classList = { toggle() {}, add() {}, remove() {}, contains: () => false };
    this.className = "";
    this.innerHTML = "";
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.scrollTop = 0;
    this.offsetWidth = 0;
  }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  querySelectorAll() { return []; }
  closest() { return null; }
  blur() {}
  scrollIntoView() {}
}

function run(steps, setup, lang = "fr") {
  const ids = {};
  const mk = (id, tag) => (ids[id] = new El(tag || "div"));
  const bar = mk("progress-bar");
  bar.parentNode = new El("div");
  ["stage", "position", "prev", "next"].forEach((id) => mk(id, id === "prev" || id === "next" ? "button" : "div"));
  const data = mk("lecture-data");
  data.textContent = JSON.stringify({ lang, steps });
  const docListeners = {};
  const document = {
    readyState: "loading",
    getElementById: (id) => ids[id] || null,
    createElement: (tag) => new El(tag),
    addEventListener: (t, f) => (docListeners[t] = docListeners[t] || []).push(f),
  };
  const location = { hash: "" };
  const errors = [];
  const ctx = vm.createContext({
    window: { addEventListener() {}, matchMedia: () => ({ matches: true }) },
    document,
    location,
    history: { replaceState: (_s, _t, h) => { location.hash = h; } },
    console: { error: (e) => errors.push(e) },
    Math, JSON, Object, String, Boolean, Array, Number,
  });
  ctx.ForgeWidgets = undefined;
  vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
  if (setup) setup(ctx.window.ForgeWidgets); // widgets register before the player starts
  docListeners.DOMContentLoaded.forEach((f) => f());
  const key = (k, tagName, type, role) => {
    let prevented = false;
    const getAttribute = (name) => (name === "role" ? role || null : null);
    docListeners.keydown.forEach((f) =>
      f({ key: k, target: { tagName, type, isContentEditable: false, getAttribute }, preventDefault() { prevented = true; } }));
    return prevented;
  };
  return { key, location, ids, errors };
}

const formula = { type: "formula", title: "F", html: 0, parts: 4, caption_html: null };

const out = {};
{
  const t = run([formula]);
  t.key("ArrowRight", "BUTTON");
  out.after_button = t.location.hash;
  t.key("PageDown", "BUTTON");
  out.after_page_button = t.location.hash;
  t.key("ArrowRight", "INPUT", "text");
  out.after_text_input = t.location.hash;
  t.key("ArrowRight", "INPUT", "range");
  out.after_range_arrow = t.location.hash;
  t.key("PageUp", "INPUT", "range");
  out.after_range_page = t.location.hash;
  t.key(" ", "BUTTON");
  out.after_space_on_button = t.location.hash;
  // an SVG element with role="slider" (draggable point) keeps the arrows too
  t.key("ArrowRight", "circle", undefined, "slider");
  out.after_aria_slider_arrow = t.location.hash;
  t.key("PageUp", "circle", undefined, "slider");
  out.after_aria_slider_page = t.location.hash;
}
{
  // widget whose onStep callback throws: the player reports it and keeps working
  const viz = { type: "viz", title: "V", widget: "demo", params: {}, caption_html: null };
  const t = run([viz, formula], (W) =>
    W.register("demo", {
      mount(el, params, ctl) {
        ctl.onStep(() => { throw new Error("demo: boom"); });
        return { stepsCount: 2 };
      },
    }));
  try {
    t.key("ArrowRight", "DIV");
    t.key("ArrowRight", "DIV");
    out.broken_widget_survives = true;
  } catch (err) {
    out.broken_widget_survives = false;
  }
  out.broken_widget_message = t.errors.length ? t.errors[0].message : null;
}
{
  // the widget's params.lang follows the lecture language unless the step sets its own
  const mounted = [];
  const spy = (W) =>
    W.register("demo", { defaults: { lang: "en" }, mount(el, params) { mounted.push(params.lang); return {}; } });
  const viz = (params) => ({ type: "viz", title: "V", widget: "demo", params, caption_html: null });
  run([viz({})], spy, "fr");
  run([viz({ lang: "en" })], spy, "fr");
  run([viz({})], spy, "en");
  out.lang_inherited = mounted[0];
  out.lang_explicit_wins = mounted[1];
  out.lang_inherited_en = mounted[2];
  // the lecture language is normalised: region tags are cut, unsupported or missing languages fall back to en
  for (const l of ["fr-FR", "FR", "de", null]) run([viz({})], spy, l);
  out.lang_fr_FR = mounted[3];
  out.lang_FR_upper = mounted[4];
  out.lang_de = mounted[5];
  out.lang_missing = mounted[6];
}
{
  // the player's own words: English for a language it has no words for
  out.chrome_de = run([formula], null, "de").ids.prev.attrs["aria-label"];
  out.chrome_fr_FR = run([formula], null, "fr-FR").ids.prev.attrs["aria-label"];
  out.chrome_missing = run([formula], null, null).ids.prev.attrs["aria-label"];
}
process.stdout.write(JSON.stringify(out));

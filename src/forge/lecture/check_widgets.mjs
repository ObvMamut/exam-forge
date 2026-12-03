// Validate every viz step of a lecture with its widget's own validate(), as the player would.
// usage: node check_widgets.mjs <lecture.json> <widgets dir>
// Prints one line per invalid step ("step N (widget): message", N 1-based as in the page
// address) and exits 1, or prints nothing and exits 0.
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";

const [lecturePath, dir] = process.argv.slice(2);
const lecture = JSON.parse(readFileSync(lecturePath, "utf8"));
const cache = new Map();

function load(name) {
  if (cache.has(name)) return cache.get(name);
  let def = null;
  const file = path.join(dir, `${name}.js`);
  if (/^[a-z0-9][a-z0-9-]*$/.test(name) && existsSync(file)) {
    const registry = {};
    const context = vm.createContext({ ForgeWidgets: { register: (n, d) => { registry[n] = d; } }, Math, console });
    vm.runInContext(readFileSync(file, "utf8"), context, { filename: `${name}.js` });
    def = registry[name] || null;
  }
  cache.set(name, def);
  return def;
}

// the player's rule: the step's own lang/decimal win, else the lecture's (lang cut to en/fr)
const lang = String(lecture.lang || "").slice(0, 2).toLowerCase() === "fr" ? "fr" : "en";
const decimal = lecture.decimal || ".";
const bad = [];
(lecture.steps || []).forEach((step, i) => {
  if (step.type !== "viz") return;
  const where = `step ${i + 1} (${step.widget})`;
  const def = load(step.widget);
  if (!def) return bad.push(`${where}: unknown widget`);
  const params = { ...(def.defaults || {}), ...(step.params || {}) };
  if (!(step.params && step.params.lang)) params.lang = lang;
  if (!(step.params && step.params.decimal)) params.decimal = decimal;
  try {
    if (def.validate) def.validate(params);
  } catch (err) {
    bad.push(`${where}: ${(err && err.message) || err}`);
  }
});
if (bad.length) console.log(bad.join("\n"));
process.exit(bad.length ? 1 : 0);

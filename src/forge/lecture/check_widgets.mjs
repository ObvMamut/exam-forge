// Validate every viz step of a lecture with its widget's own validate(), as the player would.
// usage: node check_widgets.mjs <lecture.json> <widgets dir>
// Prints one line per invalid step ("step N (widget): message", N 1-based as in the page
// address) and exits 1, or prints nothing and exits 0. A param the widget does not take
// (a typo the widget would ignore) is invalid too: the valid ones are its defaults, its
// sidecar's required keys, lang, decimal, labels and its older word params.
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { loadWidget } from "../assets/widget_host.mjs";

const [lecturePath, dir] = process.argv.slice(2);
const lecture = JSON.parse(readFileSync(lecturePath, "utf8"));
const cache = new Map();

function load(name) {
  if (!cache.has(name)) cache.set(name, loadWidget(dir, name));
  return cache.get(name);
}

function validParams(name, def) {
  const sidecar = path.join(dir, `${name}.json`);
  const required = existsSync(sidecar) ? JSON.parse(readFileSync(sidecar, "utf8")).required || [] : [];
  const keys = new Set([...Object.keys(def.defaults || {}), ...required, ...(def.wordParams || []), "lang", "decimal", "labels"]);
  return [...keys].sort();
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
  const valid = validParams(step.widget, def);
  const unknown = Object.keys(step.params || {}).filter((k) => !valid.includes(k));
  if (unknown.length) bad.push(`${where}: unknown param(s) ${unknown.join(", ")}; valid params: ${valid.join(", ")}`);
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

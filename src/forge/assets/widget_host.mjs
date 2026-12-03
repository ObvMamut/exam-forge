// Load widgets in Node as the page does: player.js first (it defines ForgeWidgets and the
// helpers every widget shares), then the widget's own file. No DOM: only what validate(),
// the defaults and the pure maths need.
// usage: import { loadWidget } from ".../widget_host.mjs"; loadWidget(widgetsDir, name)
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

export const PLAYER = path.join(path.dirname(fileURLToPath(import.meta.url)), "player.js");

/* A fresh context holding ForgeWidgets (the player waits for a DOMContentLoaded that never
 * comes), then `globals` (e.g. a fake document for mount()). */
export function host(globals = {}) {
  const context = vm.createContext({
    document: { readyState: "loading", addEventListener() {} },
    Math, console,
  });
  context.window = context;
  vm.runInContext(readFileSync(PLAYER, "utf8"), context, { filename: "player.js" });
  return Object.assign(context, globals);
}

/* The definition `name` registers (its defaults, validate, mount, labelKeys, math), or null
 * when `dir` has no such widget. */
export function loadWidget(dir, name, context = host()) {
  const file = path.join(dir, `${name}.js`);
  if (!/^[a-z0-9][a-z0-9-]*$/.test(name) || !existsSync(file)) return null;
  vm.runInContext(readFileSync(file, "utf8"), context, { filename: `${name}.js` });
  return context.ForgeWidgets.registry[name] || null;
}

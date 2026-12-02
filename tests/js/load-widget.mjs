import { readFileSync } from "node:fs";
import vm from "node:vm";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const WIDGETS_DIR = path.join(
  path.dirname(fileURLToPath(import.meta.url)), "..", "..", "src", "forge", "assets", "widgets",
);

export function loadWidget(name) {
  const registry = {};
  const context = vm.createContext({
    ForgeWidgets: { register(n, def) { registry[n] = def; } },
    Math, console,
  });
  const code = readFileSync(path.join(WIDGETS_DIR, `${name}.js`), "utf8");
  vm.runInContext(code, context, { filename: `${name}.js` });
  if (!registry[name]) throw new Error(`${name}.js did not register "${name}"`);
  return registry[name];
}

export function loadMeta(name) {
  return JSON.parse(readFileSync(path.join(WIDGETS_DIR, `${name}.json`), "utf8"));
}

// Print the defaults of every widget in a directory as JSON: {name: defaults}.
// usage: node widget_defaults.mjs <widgets dir>   (each <name>.json sidecar names a <name>.js)
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";

const dir = process.argv[2];
const out = {};
for (const sidecar of readdirSync(dir).filter((f) => f.endsWith(".json")).sort()) {
  const name = sidecar.slice(0, -".json".length);
  const registry = {};
  const context = vm.createContext({ ForgeWidgets: { register(n, def) { registry[n] = def; } }, Math, console });
  vm.runInContext(readFileSync(path.join(dir, `${name}.js`), "utf8"), context, { filename: `${name}.js` });
  if (!registry[name]) throw new Error(`${name}.js did not register "${name}"`);
  out[name] = registry[name].defaults || {};
}
process.stdout.write(JSON.stringify(out));

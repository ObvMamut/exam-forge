// Print the defaults of every widget in a directory as JSON: {name: defaults}.
// usage: node widget_defaults.mjs <widgets dir>   (each <name>.json sidecar names a <name>.js)
import { readdirSync } from "node:fs";
import { loadWidget } from "./widget_host.mjs";

const dir = process.argv[2];
const out = {};
for (const sidecar of readdirSync(dir).filter((f) => f.endsWith(".json")).sort()) {
  const name = sidecar.slice(0, -".json".length);
  const def = loadWidget(dir, name);
  if (!def) throw new Error(`${name}.js did not register "${name}"`);
  out[name] = def.defaults || {};
}
process.stdout.write(JSON.stringify(out));

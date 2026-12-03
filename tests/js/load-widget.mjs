import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadWidget as loadFrom } from "../../src/forge/assets/widget_host.mjs";

export const WIDGETS_DIR = path.join(
  path.dirname(fileURLToPath(import.meta.url)), "..", "..", "src", "forge", "assets", "widgets",
);

export function loadWidget(name) {
  const def = loadFrom(WIDGETS_DIR, name);
  if (!def) throw new Error(`${name}.js did not register "${name}"`);
  return def;
}

export function loadMeta(name) {
  return JSON.parse(readFileSync(path.join(WIDGETS_DIR, `${name}.json`), "utf8"));
}

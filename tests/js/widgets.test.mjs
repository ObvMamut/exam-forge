import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { WIDGETS_DIR, loadWidget, loadMeta } from "./load-widget.mjs";

const names = readdirSync(WIDGETS_DIR)
  .filter((f) => f.endsWith(".json"))
  .map((f) => f.slice(0, -".json".length))
  .sort();

test("at least one widget sidecar exists", () => {
  assert.ok(names.length > 0, `no *.json sidecars in ${WIDGETS_DIR}`);
});

for (const name of names) {
  test(`widget ${name}`, async (t) => {
    const meta = loadMeta(name);
    const w = loadWidget(name); // throws unless the .js registers `name`

    await t.test("sidecar shape", () => {
      assert.ok(Array.isArray(meta.required), "required must be an array");
      assert.equal(typeof meta.description, "string");
      assert.ok(meta.description.length > 0);
    });
    await t.test("validate(defaults) does not throw", () => {
      assert.doesNotThrow(() => w.validate({ ...w.defaults }));
    });
    await t.test("validate({}) throws when required is non-empty", () => {
      if (meta.required.length > 0) assert.throws(() => w.validate({}));
    });
    await t.test("every required key is in defaults", () => {
      for (const key of meta.required) {
        assert.ok(key in w.defaults, `required key "${key}" missing from defaults`);
      }
    });
    await t.test("mount is a function", () => {
      assert.equal(typeof w.mount, "function");
    });
    await t.test("math is an object of functions", () => {
      assert.equal(typeof w.math, "object");
      assert.ok(Object.values(w.math).some((f) => typeof f === "function"));
    });
  });
}

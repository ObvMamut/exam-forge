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
    await t.test('validate accepts lang "en" and "fr" and rejects anything else', () => {
      assert.ok("lang" in w.defaults, "defaults must carry lang");
      assert.equal(w.defaults.lang, "en");
      assert.ok(!meta.required.includes("lang"), "lang must not be required");
      assert.doesNotThrow(() => w.validate({ ...w.defaults, lang: "en" }));
      assert.doesNotThrow(() => w.validate({ ...w.defaults, lang: "fr" }));
      for (const bad of ["xx", "FR", "", null, 3, "constructor"]) {
        assert.throws(() => w.validate({ ...w.defaults, lang: bad }), /lang/, `lang ${JSON.stringify(bad)}`);
      }
    });
    await t.test("UI strings: fr table mirrors en, unknown lang falls back to en", () => {
      assert.equal(typeof w.math.strings, "function");
      const en = w.math.strings("en"), fr = w.math.strings("fr");
      const shape = (o) => JSON.stringify(o, (k, v) => (typeof v === "function" ? "fn" : typeof v === "string" ? "s" : v));
      assert.equal(shape(fr), shape(en), "fr and en tables must have the same keys");
      assert.notDeepEqual(JSON.stringify(fr), JSON.stringify(en));
      assert.equal(w.math.strings("xx"), en);
      assert.equal(w.math.strings(undefined), en);
      assert.equal(w.math.strings("constructor"), en);
    });
    await t.test("French strings: a narrow no-break space before ; : ! ? and », after «", () => {
      const NNBSP = "\u202f";
      for (const [k, v] of Object.entries(w.math.strings("fr"))) {
        if (typeof v !== "string") continue;
        for (let i = 0; i < v.length; i++) {
          const ch = v[i], prev = v[i - 1], next = v[i + 1];
          if (";:!?»".includes(ch)) {
            const infix = prev !== undefined && !/\s/.test(prev) && next !== undefined && !/\s/.test(next) && ch !== "»";
            if (infix || "({[".includes(prev)) continue; // a:b, 12:30, (?)
            assert.equal(prev, NNBSP, `fr.${k}: ${JSON.stringify(v)} needs a narrow no-break space before "${ch}"`);
          }
          if (ch === "«") assert.equal(next, NNBSP, `fr.${k}: ${JSON.stringify(v)} needs a narrow no-break space after "«"`);
        }
      }
    });
    await t.test('decimal: defaults to ".", validate accepts "." and "," and rejects anything else', () => {
      assert.equal(w.defaults.decimal, ".");
      assert.ok(!meta.required.includes("decimal"), "decimal must not be required");
      assert.doesNotThrow(() => w.validate({ ...w.defaults, decimal: "," }));
      for (const bad of [";", "", "comma", 0]) {
        assert.throws(() => w.validate({ ...w.defaults, decimal: bad }), /decimal/, `decimal ${JSON.stringify(bad)}`);
      }
    });
    await t.test("labels: every key is a string of the en table; an unknown key names the valid ones", () => {
      const keys = [...w.labelKeys];
      assert.ok(keys.length > 0, "labelKeys must list the label keys");
      const en = w.math.strings("en"), fr = w.math.strings("fr");
      for (const k of keys) {
        assert.equal(typeof en[k], "string", `labels.${k} has no en default`);
        assert.equal(typeof fr[k], "string", `labels.${k} has no fr default`);
      }
      const all = Object.fromEntries(keys.map((k) => [k, `<${k}>`]));
      assert.doesNotThrow(() => w.validate({ ...w.defaults, labels: all }));
      assert.throws(() => w.validate({ ...w.defaults, labels: { noSuchKey: "x" } }),
        (err) => /noSuchKey/.test(err.message) && err.message.includes("valid keys: " + keys.join(", ")));
      assert.throws(() => w.validate({ ...w.defaults, labels: { [keys[0]]: 3 } }), /must be a string/);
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

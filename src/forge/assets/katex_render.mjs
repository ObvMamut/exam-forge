// Batch KaTeX renderer. stdin: JSON [{"tex": str, "display": bool}, ...].
// stdout: {"results": [html, ...]} or {"error": {"index": i, "message": str}}.
import { createRequire } from "node:module";

const katex = createRequire(import.meta.url)("./katex/katex.min.js");

// \htmlClass is the only trusted command: formulas use it to tag their
// cumulative reveal parts. \href, \url, \includegraphics stay blocked.
const trust = (ctx) => ctx.command === "\\htmlClass";

async function readStdin() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf8");
}

const items = JSON.parse(await readStdin());
const results = [];
let output;
for (let index = 0; index < items.length; index++) {
  try {
    results.push(
      katex.renderToString(items[index].tex, {
        displayMode: Boolean(items[index].display),
        throwOnError: true,
        strict: "ignore",
        trust,
      }),
    );
  } catch (err) {
    output = { error: { index, message: String(err && err.message ? err.message : err) } };
    break;
  }
}
process.stdout.write(JSON.stringify(output ?? { results }));

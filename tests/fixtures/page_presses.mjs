// Open a built lecture in headless Chromium, press keys, and print the stage after each.
// usage: node page_presses.mjs <index.html> <WxH> <key> [<key> ...]   (key: right, left, space, next-button)
// Prints a JSON list: per state {hash, top, cue, counter}.
import { openPage, sleep } from "../../src/forge/lecture/browser.mjs";

const [file, size, ...presses] = process.argv.slice(2);
const [w, h] = size.split("x").map(Number);
const page = await openPage(file, w, h);
const KEYS = { right: ["ArrowRight", "ArrowRight", 39], left: ["ArrowLeft", "ArrowLeft", 37], space: [" ", "Space", 32] };
const state = () => page.eval(`({ hash: location.hash, top: document.getElementById("stage").scrollTop,
  cue: document.getElementById("more").classList.contains("on"), counter: document.getElementById("position").textContent })`);
const out = [await state()];
for (const p of presses) {
  if (p === "next-button") await page.eval(`document.getElementById("next").click()`);
  else await page.key(...KEYS[p]);
  await sleep(900); // a smooth scroll ends
  out.push(await state());
}
page.close();
console.log(JSON.stringify(out));
setTimeout(() => process.exit(0), 250);

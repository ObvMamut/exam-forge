// A headless Chromium page driven over the DevTools protocol (Node >= 22: fetch, WebSocket).
// The browser is $CHROME, else `chromium`. Port 0: the browser picks a free port and writes
// it to DevToolsActivePort in its own profile, so several pages can run at once.
//   const page = await openPage("index.html", 1280, 900);
//   await page.eval("1 + 1"); await page.key(" ", "Space", 32); await page.shot("a.png"); page.close();
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function openPage(file, width, height) {
  const profile = mkdtempSync(path.join(os.tmpdir(), "forge-page-"));
  const browser = process.env.CHROME || "chromium";
  const chrome = spawn(browser, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
    "--hide-scrollbars", "--no-first-run", "about:blank"], { stdio: "ignore" });
  let launchError = null;
  chrome.on("error", (err) => { launchError = err; });
  const cleanup = () => {
    try { chrome.kill(); } catch {}
    setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch {} }, 200);
  };
  let tabs;
  for (let i = 0; i < 75 && !tabs && !launchError; i++) {
    try {
      const port = readFileSync(path.join(profile, "DevToolsActivePort"), "utf8").split("\n")[0].trim();
      tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    } catch { await sleep(200); }
  }
  if (!tabs) {
    cleanup();
    throw new Error(`cannot start ${browser}${launchError ? ": " + launchError.message : ""}`);
  }
  const ws = new WebSocket(tabs.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r));
  let id = 0;
  const wait = new Map();
  const events = []; // exceptions, console errors and warnings, browser log entries
  ws.addEventListener("message", ({ data }) => {
    const m = JSON.parse(data);
    if (m.id) return wait.get(m.id)?.(m.result);
    if (m.method === "Runtime.exceptionThrown") events.push("exception: " + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
    if (m.method === "Runtime.consoleAPICalled" && /error|warn/.test(m.params.type)) events.push(`console.${m.params.type}: ` + m.params.args.map((a) => a.value ?? a.description).join(" "));
    if (m.method === "Log.entryAdded" && m.params.entry.level !== "verbose") events.push(`log: ${m.params.entry.text}`);
  });
  const send = (method, params = {}) => new Promise((r) => { wait.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
  await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: "file://" + path.resolve(file) });
  await sleep(1500);
  return {
    events,
    send,
    /* The value of `expression` (a promise is awaited). */
    eval: async (expression) => {
      const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    },
    key: async (key, code, vk, modifiers = 0) => {
      for (const type of ["keyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key, code, windowsVirtualKeyCode: vk, modifiers });
    },
    shot: async (file) => writeFileSync(file, Buffer.from((await send("Page.captureScreenshot")).data, "base64")),
    close: () => { ws.close(); cleanup(); },
  };
}

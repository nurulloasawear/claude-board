// English UI + pywebview bridge smoke test. Needs: CB_TEST_LANG=en python3 tests/serve.py  (port 7499)
// Run: node tests/ui_en_test.mjs <tests dir>
import { spawn } from "node:child_process";
const E = process.argv[2];
const chrome = spawn(process.env.CHROME || "google-chrome", ["--headless=new", "--remote-debugging-port=9334", `--user-data-dir=${E}/chrome-en`,
  "--window-size=600,1000", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let ws, id = 0; const pend = {};
for (let i = 0; i < 60; i++) {
  try { const l = await (await fetch("http://127.0.0.1:9334/json")).json(); const p = l.find((x) => x.type === "page");
    if (p) { ws = new WebSocket(p.webSocketDebuggerUrl); break; } } catch (e) {}
  await sleep(250);
}
await new Promise((r) => ws.addEventListener("open", r));
ws.addEventListener("message", (m) => { const j = JSON.parse(m.data); if (j.id && pend[j.id]) { pend[j.id](j); delete pend[j.id]; } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; pend[i] = r; ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expr) => { const r = await cmd("Runtime.evaluate", { expression: `(async()=>{${expr}})()`, awaitPromise: true, returnByValue: true });
  if (r.result.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 400)); return r.result.result.value; };
// pywebview host: NO window.webkit.messageHandlers.cb; the api appears later and fires "pywebviewready"
await cmd("Page.enable");
await cmd("Page.addScriptToEvaluateOnNewDocument", { source: `window.__host=[]; window.__errs=[];
  setTimeout(() => { window.pywebview = { api: { post: (m) => window.__host.push(JSON.parse(m)) } }; window.dispatchEvent(new Event("pywebviewready")); }, 300);` });
await cmd("Page.navigate", { url: "http://127.0.0.1:7499/ui" });
await sleep(2000);
const res = [];
const check = (name, ok, got) => { res.push(ok); console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  ->  " + JSON.stringify(got))); };
let r = await ev(`return [document.documentElement.lang, document.querySelector("#inp").placeholder, document.querySelector("#pill").textContent,
  [...document.querySelectorAll("#mmodel option")].map(o=>o.textContent), document.querySelector("#h1").textContent]`);
check("English static texts + manager list from CB_CONFIG", r[0] === "en" && r[1] === "New task: what needs to be done?" && r[2].includes("task(s)")
  && JSON.stringify(r[3]) === '["Fable","Opus"]' && r[4] === "Enter - create task", r);
r = await ev(`return window.__host.filter(m=>m.type==="size").length`);
check("Messages sent before pywebview was ready are queued and delivered", r >= 1, r);
await ev(`setOpen(true)`); await sleep(300);
r = await ev(`return document.querySelector("#panel").innerText`);
check("Panel in English (states, buttons, git badges)", r.includes("Talk to") && r.includes("Resume") && r.includes("Not needed")
  && r.includes("3 uncommitted") && r.includes("CI failed") && r.toLowerCase().includes("other claude sessions") && !/ishlayapti|Kirish|Davom/.test(r), r.slice(0, 600));
r = await ev(`window.__host.length=0; document.querySelector('.ses[data-sid="m1"] button[data-act=open]').click(); await new Promise(r=>setTimeout(r,50)); return window.__host.map(m=>m.type)`);
check("Open button posts to pywebview api", JSON.stringify(r) === '["open"]', r);
r = await ev(`return parseQ("Deploy now? | OPTIONS: yes; no").options.concat(parseQ("Ha? | VARIANTLAR: a; b").options)`);
check("Question options parsed in both languages", JSON.stringify(r) === '["yes","no","a","b"]', r);
r = await ev(`const el=document.querySelector("#inp"); el.focus(); const dt=new DataTransfer();
  dt.items.add(new File([new Uint8Array([137,80,78,71])], "s.png", {type:"image/png"}));
  window.__host.length=0; el.dispatchEvent(new ClipboardEvent("paste",{clipboardData:dt,bubbles:true,cancelable:true}));
  await new Promise(r=>setTimeout(r,200)); return window.__host.map(m=>m.type+":"+m.key+":"+String(m.data||"").slice(0,22))`);
check("Pasted image data goes to the host as base64 (macOS path)", JSON.stringify(r) === '["paste_data:task:data:image/png;base64,"]', r);
r = await ev(`return window.__host.filter(m=>m.type==="log").map(m=>m.msg)`);
check("No JS errors", r.length === 0, r);
console.log(`\n${res.filter(Boolean).length}/${res.length} passed`);
ws.close(); chrome.kill();
process.exit(res.every(Boolean) ? 0 : 1);

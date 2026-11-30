// Haqiqiy Chrome (headless) + CDP: ui.html'ni soxta daemon (7499) bilan sinash.
import { spawn, execSync } from "node:child_process";
const E = process.argv[2];
const chrome = spawn(process.env.CHROME || "google-chrome", ["--headless=new", "--remote-debugging-port=9333", `--user-data-dir=${E}/chrome`,
  "--window-size=600,1000", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let ws, id = 0; const pend = {};
for (let i = 0; i < 40; i++) {
  try { const l = await (await fetch("http://127.0.0.1:9333/json")).json(); const p = l.find((x) => x.type === "page");
    if (p) { ws = new WebSocket(p.webSocketDebuggerUrl); break; } } catch (e) {}
  await sleep(250);
}
await new Promise((r) => ws.addEventListener("open", r));
ws.addEventListener("message", (m) => { const j = JSON.parse(m.data); if (j.id && pend[j.id]) { pend[j.id](j); delete pend[j.id]; } });
const cmd = (method, params = {}) => new Promise((r) => { const i = ++id; pend[i] = r; ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expr) => { const r = await cmd("Runtime.evaluate", { expression: `(async()=>{${expr}})()`, awaitPromise: true, returnByValue: true });
  if (r.result.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 400)); return r.result.result.value; };
const calls = () => { try { return execSync(`cat ${E}/uidata/calls.log`).toString().trim().split("\n").filter(Boolean); } catch (e) { return []; } };
const pane = () => execSync("tmux capture-pane -p -t =cbt-ui:").toString();

await cmd("Page.enable");
await cmd("Page.addScriptToEvaluateOnNewDocument", { source: `window.__host=[];window.webkit={messageHandlers:{cb:{postMessage:(m)=>window.__host.push(JSON.parse(m))}}};
  const of=window.fetch;window.__posts=[];window.fetch=(u,o)=>{if(o&&o.method==="POST")window.__posts.push([u,o.body]);return of(u,o);};` });
await cmd("Page.navigate", { url: "http://127.0.0.1:7499/ui" });
await sleep(2000);

const res = [];
const check = (name, ok, got) => { res.push(ok); console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  ->  " + JSON.stringify(got))); };
const H = `const q=(s)=>document.querySelector(s); const row=(sid)=>q('.ses[data-sid="'+sid+'"]'); const say=(sid)=>q('[data-say="'+sid+'"]');
  const enter=(el)=>el.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true})); const msg=()=>q("#msg").textContent; const err=()=>q("#msg").classList.contains("err");`;

await ev(`setOpen(true)`); await sleep(300);
let r;
r = await ev(`${H} return [!!row("m1"), !!row("w1"), !!q(".say")]`);
check("Sessiyalar ko'rinadi, boshida yozish qatori yo'q", r[0] && r[1] && !r[2], r);

r = await ev(`${H} row("m1").click(); await new Promise(r=>setTimeout(r,50)); const el=say("m1"); return [!!el, document.activeElement===el, row("m1").nextElementSibling.classList.contains("jr") && row("m1").nextElementSibling.nextElementSibling===el.closest(".say"), document.querySelectorAll(".say").length]`);
check("Fable qatoriga bosish -> input aynan uning tagida, fokusda", r[0] && r[1] && r[2] && r[3] === 1, r);

r = await ev(`${H} row("w1").click(); await new Promise(r=>setTimeout(r,50)); return [!!say("w1"), !!say("m1"), document.querySelectorAll(".say").length]`);
check("Boshqa qatorga bosish -> input o'sha yerga ko'chadi (faqat bitta)", r[0] && !r[1] && r[2] === 1, r);

r = await ev(`${H} row("w1").click(); await new Promise(r=>setTimeout(r,50)); return [!!say("w1"), document.querySelectorAll(".say").length]`);
check("Shu qatorga yana bosish -> yopiladi", !r[0] && r[1] === 0, r);

r = await ev(`${H} row("tn").click(); await new Promise(r=>setTimeout(r,50)); const a=[!!say("tn"), !!q(".jr")]; row("tn").click(); await new Promise(r=>setTimeout(r,50)); return [...a, !!q(".jr")]`);
check("tmux'siz terminalga bosish -> jurnal ochiladi, yozish qatori yo'q; yana bosish yopadi", !r[0] && r[1] && !r[2], r);

r = await ev(`${H} window.__host.length=0; row("m1").querySelector("button[data-act=open]").click(); await new Promise(r=>setTimeout(r,50)); return [!!say("m1"), window.__host.map(m=>m.type)]`);
check("'Kirish' tugmasi qatorni ochmaydi, faqat oynani ochadi", !r[0] && r[1].includes("open"), r);

// yuborish
r = await ev(`${H} row("m1").click(); await new Promise(r=>setTimeout(r,50)); const el=say("m1"); el.value="  salom Fable  "; enter(el); await new Promise(r=>setTimeout(r,400)); return [el.value, msg(), err()]`);
await sleep(200);
check("Fable'ga Enter -> yuborildi, input tozalandi", r[0] === "" && r[1].includes("Yuborildi") && !r[2] && calls().join("\n").includes("Ali: salom Fable") && calls()[0].startsWith("m1\t"), [r, calls()]);
await sleep(1600);

r = await ev(`${H} const el=say("m1"); el.value="   "; window.__posts.length=0; enter(el); await new Promise(r=>setTimeout(r,200)); return window.__posts.length`);
check("Faqat bo'shliq -> hech narsa yuborilmaydi", r === 0, r);

// rasmlar
r = await ev(`${H} window.attached("m1", ["/home/u/.claude/claude-board/uploads/a.png","/home/u/Rasmlar/My photo (2).jpg"]); window.attached("m1", ["/home/u/Rasmlar/My photo (2).jpg"]);
  await new Promise(r=>setTimeout(r,50)); return [...document.querySelectorAll('.say .att span')].map(s=>s.textContent)`);
check("Rasm belgilari: 'Rasm 1' + fayl nomi, takror qo'shilmaydi", JSON.stringify(r) === JSON.stringify(["Rasm 1", "My photo (2).jpg"]), r);

r = await ev(`${H} S.picking=true; window.attached("m1", []); return [S.picking, (S.att.m1||[]).length]`);
check("Tanlash bekor qilindi -> hech narsa o'zgarmaydi, picking tushadi", r[0] === false && r[1] === 2, r);

r = await ev(`${H} q('.say .att button[data-i="1"]').click(); await new Promise(r=>setTimeout(r,50)); return [...document.querySelectorAll('.say .att span')].map(s=>s.textContent)`);
check("x -> rasm olib tashlanadi", JSON.stringify(r) === JSON.stringify(["Rasm 1"]), r);

// faqat rasm + ikki marta Enter tez
r = await ev(`${H} const el=say("m1"); window.__posts.length=0; enter(el); enter(say("m1")||el); await new Promise(r=>setTimeout(r,500)); return [window.__posts.length, window.__posts[0]&&window.__posts[0][1], (S.att.m1||[]).length, document.querySelectorAll('.say .att').length]`);
check("Faqat rasm: 'Rasmga qara (rasm: ...)', ikki Enter = bitta yuborish, keyin rasmlar tozalanadi",
  r[0] === 1 && r[1].includes("Rasmga qara (rasm: /home/u/.claude/claude-board/uploads/a.png)") && r[2] === 0 && r[3] === 0, r);
await sleep(1700);

// xato yo'li: ishlayotgan worker
r = await ev(`${H} row("w2").click(); await new Promise(r=>setTimeout(r,50)); window.attached("w2", ["/tmp/x.png"]); await new Promise(r=>setTimeout(r,50));
  const el=say("w2"); el.value="band workerga"; enter(el); await new Promise(r=>setTimeout(r,500)); return [say("w2").value, msg(), err(), (S.att.w2||[]).length]`);
check("Ishlayotgan worker -> qizil xato, matn va rasm qaytib turadi", r[0] === "band workerga" && r[1].includes("ishlayapti") && r[2] && r[3] === 1, r);

// tmux terminalga
r = await ev(`${H} row("tm").click(); await new Promise(r=>setTimeout(r,50)); const el=say("tm"); el.value="terminalga salom"; enter(el); await new Promise(r=>setTimeout(r,500)); return [msg(), err()]`);
await sleep(300);
check("cb terminalga -> tmux oynasiga yetadi", !r[1] && pane().includes("terminalga salom"), [r, pane().slice(-200)]);

// loose
r = await ev(`${H} row("lo").click(); await new Promise(r=>setTimeout(r,50)); const el=say("lo"); if(!el) return "yoq"; el.value="loose salom"; enter(el); await new Promise(r=>setTimeout(r,500)); return [msg(), err()]`);
await sleep(300);
check("Taskga ulanmagan cb sessiyaga -> yetadi", Array.isArray(r) && !r[1] && pane().includes("loose salom"), r);

// qayta chizish yozilayotgan matnni o'chirmasin
r = await ev(`${H} row("w1").click(); await new Promise(r=>setTimeout(r,50)); const el=say("w1"); el.focus(); el.value="yozilyapti..."; return 1`);
execSync(`sqlite3 ${E}/uidata/board.db "update sessions set progress=42, activity='Read a.go', state='working' where id='w2'"`);
await sleep(2000);
r = await ev(`${H} return [say("w1")&&say("w1").value, document.activeElement===say("w1"), q('.ses[data-sid="w2"] .act')&&q('.ses[data-sid="w2"] .act').textContent]`);
check("Holat yangilanganda (poll) yozilayotgan matn va fokus saqlanadi", r[0] === "yozilyapti..." && r[1] && r[2] === "Read a.go", r);

// Esc: avval input, keyin panel
r = await ev(`${H} window.hostEsc(); await new Promise(r=>setTimeout(r,50)); const a=[!!q(".say"), document.body.classList.contains("open")]; window.hostEsc(); await new Promise(r=>setTimeout(r,50)); return [...a, document.body.classList.contains("open")]`);
check("Esc: 1-marta faqat input yopiladi, 2-marta panel", !r[0] && r[1] && !r[2], r);
await ev(`setOpen(true)`);

// sessiya yo'qolsa input va rasmlar tozalanadi
r = await ev(`${H} row("w1").click(); await new Promise(r=>setTimeout(r,50)); window.attached("w1", ["/tmp/y.png"]); return S.say`);
execSync(`sqlite3 ${E}/uidata/board.db "update sessions set state='ended' where id='w1'"`);
await sleep(2000);
r = await ev(`${H} return [S.say, !!S.att.w1, !!q('.ses[data-sid="w1"]')]`);
check("Sessiya yopilsa: input va rasmlari tozalanadi", r[0] === null && !r[1], r);

// yangi task: rasm bor, matn yo'q
r = await ev(`${H} window.attached("task", ["/tmp/t.png"]); await new Promise(r=>setTimeout(r,50)); window.__posts.length=0; q("#inp").value=""; await submit(); return [window.__posts.length, msg(), err(), q("#tatt").textContent.trim()]`);
check("Yangi task: faqat rasm -> 'Task nima ekanini ham yozing', yuborilmaydi", r[0] === 0 && r[1].includes("Task nima") && r[2] && r[3].startsWith("t.png"), r);
r = await ev(`${H} q("#inp").value="Yangi ish"; window.__posts.length=0; await submit(); await new Promise(r=>setTimeout(r,300)); return [window.__posts.map(p=>p[0]), window.__posts[0]&&window.__posts[0][1], q("#tatt").textContent.trim()]`);
check("Yangi task: matn + rasm -> sarlavhada rasm yo'li, belgilar tozalanadi", r[0][0] === "/task" && r[1].includes("Yangi ish (rasm: /tmp/t.png)") && r[2] === "", r);

// paste
r = await ev(`${H} row("m1").click(); await new Promise(r=>setTimeout(r,50)); window.__host.length=0; const el=say("m1");
  const dt=new DataTransfer(); dt.setData("text/plain","oddiy matn"); const e1=new ClipboardEvent("paste",{clipboardData:dt,bubbles:true,cancelable:true}); el.dispatchEvent(e1);
  const e2=new ClipboardEvent("paste",{clipboardData:new DataTransfer(),bubbles:true,cancelable:true}); el.dispatchEvent(e2);
  const e3=new ClipboardEvent("paste",{clipboardData:new DataTransfer(),bubbles:true,cancelable:true}); q("#inp").dispatchEvent(e3);
  return [e1.defaultPrevented, e2.defaultPrevented, window.__host.map(m=>m.type+":"+m.key)]`);
check("Ctrl+V: matn oddiy qo'yiladi; matnsiz -> rasm so'raladi (sessiya va task uchun)", !r[0] && r[1] && JSON.stringify(r[2]) === JSON.stringify(["paste:m1", "paste:task"]), r);

// panel o'zi yopilmasin: rasm tanlanayotganda
r = await ev(`${H} S.picking=true; scheduleClose(); await new Promise(r=>setTimeout(r,1500)); const a=document.body.classList.contains("open"); S.picking=false; return a`);
check("Rasm tanlash oynasi ochiq -> panel o'zi yig'ilmaydi", r === true, r);

// XSS
r = await ev(`${H} row("w3").click(); await new Promise(r=>setTimeout(r,100)); return [window.__xss||0, !!q(".ses img"), say("w3").placeholder.slice(0,10)]`);
check("Sessiya nomidagi HTML bajarilmaydi (esc)", r[0] === 0 && !r[1], r);

// git / PR belgilari
r = await ev(`${H} return [...document.querySelectorAll('.gitl')].map(g=>g.textContent.replace(/\\s+/g," ").trim())`);
check("Git qatori: branch, saqlanmagan, push qilinmagan, remote, PR + CI", r.some((x) => x.includes("app-wt-a : feat/a") && x.includes("3 saqlanmagan") && x.includes("2 push qilinmagan") && x.includes("remote'da 1 yangi") && x.includes("PR #2766 ochiq") && x.includes("CI yiqildi"))
  && r.some((x) => x.includes("branch push qilinmagan") && x.includes("PR #7 merge qilingan") && x.includes("CI o'tdi") && x.includes("tasdiqlangan"))
  && r.some((x) => x.trim() === "m : main"), r);
r = await ev(`${H} window.__host.length=0; q('.pr[data-url="https://github.com/o/r/pull/2766"]').click(); q('.pr[data-url^="javascript"]').click(); await new Promise(r=>setTimeout(r,50)); return [window.__host.filter(m=>m.type==="url").map(m=>m.url), msg(), err()]`);
check("PR bosilsa brauzerga havola ketadi; javascript: havola rad etiladi", JSON.stringify(r[0]) === JSON.stringify(["https://github.com/o/r/pull/2766"]) && r[2], r);
r = await ev(`${H} return [!!q(".pr b"), q('.pr[data-url$="2766"]').title.includes("<b>x</b>")]`);
check("PR sarlavhasidagi HTML bajarilmaydi", !r[0] && r[1], r);

// yig'ish
r = await ev(`${H} q('.fold[data-task="t1"]').click(); await new Promise(r=>setTimeout(r,50)); const c=q(".task"); return [c.classList.contains("folded"), !!q('.ses[data-sid="w3"]'), q(".t-mini")&&q(".t-mini").textContent.replace(/\\s+/g," "), localStorage.getItem("cb.folded")]`);
check("Yig'ish: faqat sarlavha + holat + PR belgilari qoladi, eslab qolinadi", r[0] && !r[1] && r[2].includes("PR #2766") && r[2].includes("PR #7") && r[3].includes("t1"), r);
await cmd("Page.reload"); await sleep(2000); await ev(`setOpen(true)`); await sleep(200);
r = await ev(`${H} return [q(".task").classList.contains("folded"), q("#foldall").classList.contains("hidden")]`);
check("Qayta yuklangandan keyin ham yig'iq qoladi; 2 task -> 'Hammasini yig'ish' ko'rinadi", r[0] && !r[1], r);
r = await ev(`${H} q("#foldall").click(); await new Promise(r=>setTimeout(r,50)); const a=[...document.querySelectorAll("#scroll > .task:has(.fold)")].map(c=>c.classList.contains("folded")); const l=q("#foldall").textContent;
  q("#foldall").click(); await new Promise(r=>setTimeout(r,50)); return [a, l, [...document.querySelectorAll("#scroll > .task:has(.fold)")].map(c=>c.classList.contains("folded"))]`);
check("'Hammasini yig'ish' / 'Hammasini ochish'", r[0].every(Boolean) && r[1] === "Hammasini ochish" && r[2].every((x) => !x), r);
await ev(`S.folded=new Set(["t1"]); saveFolded(); S.sig=""; render();`);
r = await ev(`${H} q('.task .t[data-act=fold]').click(); await new Promise(r=>setTimeout(r,50)); return [q(".task").classList.contains("folded"), !!q('.ses[data-sid="w3"]')]`);
check("Sarlavhaga bosish ham ochadi", !r[0] && r[1], r);

// tok o'chishi: uzilgan sessiyalar
await ev(`S.folded=new Set(); saveFolded(); S.sig=""; render();`); await sleep(100);
r = await ev(`${H} const w=row("w5"); return [w.textContent.replace(/\\s+/g," "), q(".task .intr")&&q(".task .intr").textContent.replace(/\\s+/g," "), q(".t-st").textContent]`);
check("Uzilgan worker: 'uzilib qolgan', to'xtagan joyi, Davom ettirish / Kerak emas; kartada ogohlantirish", r[0].includes("uzilib qolgan") && r[0].includes("to'xtagan joyi: Bash go test") && r[0].includes("Davom ettirish") && r[0].includes("Kerak emas") && r[1].includes("1 ta sessiya to'xtab qoldi") && r[2].includes("To'xtab qolgan (1)"), r);
r = await ev(`${H} row("w5").click(); await new Promise(r=>setTimeout(r,50)); const j=q(".jr"); return [j&&j.textContent.replace(/\\s+/g," "), !!say("w5"), window.__xss2||0, !!q(".jr script")]`);
check("Jurnal: oxirgi holat, Claude o'zgartirgan fayllar, commit qilinmagan, oxirgi amallar; HTML bajarilmaydi", r[0] && r[0].includes("Hali yozishma yo'q") && r[0].includes("oxirgi 1 / 9") && r[0].includes("a.go") && r[0].includes("Commit qilinmagan (2)") && r[0].includes("<i>x.tsx") && r[0].includes("Bash go test") && !r[1] && r[2] === 0 && !r[3], r);
r = await ev(`${H} window.__posts.length=0; row("w5").querySelector("[data-act=resume]").click(); await new Promise(r=>setTimeout(r,400)); return [window.__posts.map(p=>p[0]), msg(), err()]`);
await sleep(300);
check("Davom ettirish (worker) -> /resume, fonda qayta boshlanadi", r[0].includes("/session/w5/resume") && r[1].includes("davom ettirilyapti") && !r[2] && calls().join("\n").includes("uzilib qoldi"), [r, calls().slice(-1)]);
r = await ev(`${H} window.__host.length=0; const b=[...document.querySelectorAll(".intr [data-act=resumeall]")].pop(); b.click(); await new Promise(r=>setTimeout(r,300)); return [window.__host.filter(m=>m.type==="resume").map(m=>m.session.id), msg()]`);
check("Alohida terminal: 'Hammasini davom ettirish' -> oynada davom (board.py)", JSON.stringify(r[0]) === '["li"]', r);
r = await ev(`${H} window.__posts.length=0; row("li").querySelector("[data-act=dismiss]").click(); await new Promise(r=>setTimeout(r,1500)); return [window.__posts.map(p=>p[0]), !!row("li")]`);
check("'Kerak emas' -> belgi olinadi, terminal ro'yxatdan chiqadi", r[0].includes("/session/li/dismiss") && !r[1], r);

// JS xatolari yo'q
r = await ev(`return window.__host.filter(m=>m.type==="log").map(m=>m.msg)`);
check("UI'da JS xatosi yo'q", r.length === 0, r);

console.log(`\n${res.filter(Boolean).length}/${res.length} o'tdi`);
ws.close(); chrome.kill();
process.exit(0);

"""claude-board yozish yo'li edge case'lari: vaqtinchalik DB, port 7499, soxta tmux oynalari, soxta claude."""
import json, os, subprocess, sys, threading, time, urllib.request, urllib.error
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.dirname(os.path.abspath(__file__)) + "/data"
subprocess.run(["rm", "-rf", T]); os.makedirs(T)
# isolated from the real install: own config dir and data dir; assertions below are in Uzbek
os.environ.update(CB_CONFIG_DIR=T + "/cfg", CB_DATA=T, CB_LANG="uz", CB_USER_NAME="Ali")
import boardd as B  # noqa: E402
B.DATA, B.DB, B.LOGS = T, T + "/board.db", T + "/logs"
B.notify = lambda *a, **k: None
calls = []
def fake_run(sid, prompt, model, cwd, first, task_id, extra=""):
    calls.append((sid, prompt)); time.sleep(0.3)
    return "ok", 0.0, False, True
B.run_claude = fake_run
B.init_db()
srv = B.ThreadingHTTPServer(("127.0.0.1", 7499), B.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

M, W1, W2 = "aaaa1111-m", "bbbb2222-w", "cccc3333-w"
TERM, TERM2, LOOSE = "dddd4444-t", "eeee5555-t", "ffff6666-t"
with B.db() as con:
    con.execute("INSERT INTO tasks(id,title,fast,col,cwd,manager_sid,created,updated) VALUES('t1','x',0,'doing','/tmp',?,0,0)", (M,))
    con.execute("INSERT INTO tasks(id,title,fast,col,cwd,manager_sid,created,updated) VALUES('t2','eski',0,'doing','/tmp',NULL,0,0)")
    for sid, role, st, pane in [(M, "manager", "idle", None), (W1, "worker", "idle", None), (W2, "worker", "working", None),
                                (TERM, "terminal", "idle", "=cbt-term:"), (TERM2, "terminal", "idle", None)]:
        con.execute("INSERT INTO sessions(id,task_id,role,title,cwd,state,tmux_pane,created,updated) VALUES(?,?,?,?,?,?,?,0,0)",
                    (sid, "t1", role, sid, "/tmp", st, pane))
    con.execute("INSERT INTO sessions(id,task_id,role,title,cwd,state,tmux_pane,created,updated) VALUES(?,NULL,'terminal','l','/tmp','idle','=cbt-loose:',0,0)", (LOOSE,))

def fake_claude_cmd(*args):
    """A process whose argv looks like `.../claude <args>` on Linux AND macOS (`exec -a` does not survive the
    macOS Python framework re-exec, and uutils `sleep` rejects a changed argv[0])."""
    d = os.path.join(T, "fakebin"); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "claude")
    if not os.path.exists(p):
        with open(p, "w") as f: f.write("#!/bin/sh\nwhile :; do sleep 1; done\n")
        os.chmod(p, 0o755)
    return ["/bin/sh", p, *args]
def post(path, body):
    req = urllib.request.Request("http://127.0.0.1:7499" + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
def tmux_new(name): subprocess.run(["tmux", "new-session", "-d", "-s", name, "cat"], check=True)
def tmux_kill(name): subprocess.run(["tmux", "kill-session", "-t", "=" + name], capture_output=True)
def pane(name): time.sleep(0.3); return subprocess.run(["tmux", "capture-pane", "-p", "-t", "=" + name + ":"], capture_output=True, text=True).stdout
def setsess(sid, **kw):
    with B.db() as con: con.execute(f"UPDATE sessions SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), sid))
def wait_idle(sid):
    for _ in range(40):
        with B.db() as con:
            if con.execute("SELECT state FROM sessions WHERE id=?", (sid,)).fetchone()[0] != "working": return
        time.sleep(0.1)

res = []
def check(name, got, ok):
    res.append((name, ok, got)); print(("PASS " if ok else "FAIL ") + name + "  ->  " + str(got)[:160])

# 1 Fable oynasi yopiq -> fonda tur, worker holati prefiksi bilan
c = post("/task/t1/prompt", {"text": "salom", "target": "manager"})
time.sleep(0.1)
check("Fable yopiq -> fonda yuboriladi", (c, calls[-1][1][:13] if calls else None), c[0] == 200 and calls and calls[-1][0] == M and "Worker holati" in calls[-1][1])
wait_idle(M)
# 2 Fable ishlayapti (fonda), oyna yo'q -> 409
setsess(M, state="working")
c = post("/task/t1/prompt", {"text": "x", "target": "manager"}); check("Fable fonda band -> 409", c, c[0] == 409 and "error" in c[1])
setsess(M, state="idle")
# 3 Fable oynasi tmux'da ochiq, ishlayapti -> oynaga, prefiksiz
tmux_new("cbf-aaaa1111"); setsess(M, state="working"); n = len(calls)
c = post("/task/t1/prompt", {"text": "oynaga xabar", "target": "manager"})
check("Fable oynasi ochiq + ishlayapti -> oynaga yetadi", (c, pane("cbf-aaaa1111").count("oynaga xabar")), c[0] == 200 and "oynaga xabar" in pane("cbf-aaaa1111") and len(calls) == n)
# 4 /session/<manager>/prompt ham Fable'ga
c = post(f"/session/{M}/prompt", {"text": "session yoli"}); check("/session/<fable>/prompt -> Fable oynasi", c, c[0] == 200 and "session yoli" in pane("cbf-aaaa1111"))
# 5 ruxsat so'ralyapti -> 409, oynaga hech narsa ketmaydi
setsess(M, perm=1); before = pane("cbf-aaaa1111")
c = post("/task/t1/prompt", {"text": "ENTER BOSMA", "target": "manager"}); check("Ruxsat ochiq -> yuborilmaydi", c, c[0] == 409 and "ENTER BOSMA" not in pane("cbf-aaaa1111"))
setsess(M, perm=0, state="idle")
# 6 maxsus belgilar va ko'p qator
txt = "a'b \"c\" $(rm -rf /) ; `x` -- -flag \\ o'zbek ăş 😀 C-c"
c = post("/task/t1/prompt", {"text": txt, "target": "manager"}); p = pane("cbf-aaaa1111")
check("Maxsus belgilar o'zgarmay yetadi (shell bajarilmaydi)", c, c[0] == 200 and "$(rm -rf /)" in p and "C-c" in p)
c = post("/task/t1/prompt", {"text": "qator1\nqator2", "target": "manager"}); p = pane("cbf-aaaa1111")
check("Ko'p qatorli matn bitta xabar bo'ladi", c, "qator1 qator2" in p)
# 7 bo'sh / faqat bo'shliq
for path, body in [("/task/t1/prompt", {"text": "   ", "target": "manager"}), (f"/session/{M}/prompt", {"text": ""}), (f"/session/{W1}/prompt", {})]:
    c = post(path, body); check(f"Bo'sh matn -> 400 ({path})", c, c[0] == 400)
tmux_kill("cbf-aaaa1111")
# 8 Fable oynasi yopildi -> yana fonda
n = len(calls); c = post("/task/t1/prompt", {"text": "yopilgandan keyin", "target": "manager"}); time.sleep(0.1)
check("Oyna yopilgach -> yana fonda", c, c[0] == 200 and len(calls) == n + 1); wait_idle(M)
# 9 Fable tmux'siz eski oynada ochiq -> 409 tushunarli xato
fake = subprocess.Popen(fake_claude_cmd("--resume", M), env={k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")})
time.sleep(0.5); n = len(calls)
c = post("/task/t1/prompt", {"text": "eski oyna", "target": "manager"}); check("Eski (tmux'siz) oyna ochiq -> 409, fonda ishlamaydi", c, c[0] == 409 and len(calls) == n and "eski usulda" in c[1]["error"])
fake.kill(); fake.wait()
# 10 worker bo'sh -> fonda; worker ishlayapti -> 409; worker oynasi ochiq -> oynaga
n = len(calls); c = post("/task/t1/prompt", {"text": "w1 ga", "target": W1}); time.sleep(0.1)
check("Worker bo'sh -> fonda", c, c[0] == 200 and calls[-1] == (W1, "w1 ga")); wait_idle(W1)
c = post("/task/t1/prompt", {"text": "w2 ga", "target": W2}); check("Worker ishlayapti -> 409", c, c[0] == 409)
tmux_new("cbf-cccc3333")
c = post(f"/session/{W2}/prompt", {"text": "worker oynasiga"}); check("Worker oynasi ochiq -> oynaga (ishlayotgan bo'lsa ham)", c, c[0] == 200 and "worker oynasiga" in pane("cbf-cccc3333"))
tmux_kill("cbf-cccc3333")
# 11 terminal sessiyalar
tmux_new("cbt-term"); c = post(f"/session/{TERM}/prompt", {"text": "terminalga"}); check("cb terminal (tmux) -> yetadi", c, c[0] == 200 and "terminalga" in pane("cbt-term"))
setsess(TERM, state="working"); c = post(f"/session/{TERM}/prompt", {"text": "band"}); check("cb terminal ishlayapti -> 409", c, c[0] == 409)
setsess(TERM, state="idle", perm=1); c = post(f"/session/{TERM}/prompt", {"text": "perm"}); check("cb terminal ruxsat -> 409", c, c[0] == 409); setsess(TERM, perm=0)
tmux_kill("cbt-term"); c = post(f"/session/{TERM}/prompt", {"text": "yopiq"}); check("cb terminal tmux'i yopilgan -> 502 xato", c, c[0] >= 400 and "error" in c[1])
c = post(f"/session/{TERM2}/prompt", {"text": "x"}); check("tmux'siz terminal -> 409", c, c[0] == 409)
tmux_new("cbt-loose"); c = post(f"/session/{LOOSE}/prompt", {"text": "loose"}); check("Taskga ulanmagan cb sessiya -> yetadi", c, c[0] == 200 and "loose" in pane("cbt-loose")); tmux_kill("cbt-loose")
# 12 yo'q narsalar
c = post("/session/yoq/prompt", {"text": "x"}); check("Yo'q sessiya -> 404", c, c[0] == 404)
c = post("/task/yoq/prompt", {"text": "x", "target": "manager"}); check("Yo'q task -> 404", c, c[0] == 404)
c = post("/task/t2/prompt", {"text": "x", "target": "manager"}); check("Fable'siz eski task -> 409", c, c[0] == 409)
c = post("/task/t1/prompt", {"text": "x", "target": "begona-sid"}); check("Boshqa taskdagi/yo'q target -> 409", c, c[0] == 409)
# 13 rasm yo'li bilan xabar (UI shakli)
tmux_new("cbf-aaaa1111")
c = post("/task/t1/prompt", {"text": "Rasmga qara (rasm: /home/u/My Photos/a (2).png, /tmp/b.jpg)", "target": "manager"})
check("Rasm yo'llari (bo'shliq, qavs) bilan xabar yetadi", c, "a (2).png, /tmp/b.jpg)" in pane("cbf-aaaa1111"))
tmux_kill("cbf-aaaa1111")
# 14 tmux server umuman yo'q holat (noto'g'ri socket)
old = os.environ.get("TMUX_TMPDIR"); os.environ["TMUX_TMPDIR"] = T + "/nosock"; os.makedirs(T + "/nosock", exist_ok=True)
n = len(calls); c = post("/task/t1/prompt", {"text": "tmux yoq", "target": "manager"}); time.sleep(0.1)
check("tmux server yo'q -> fonda (yiqilmaydi)", c, c[0] == 200 and len(calls) == n + 1); wait_idle(M)
if old is None: del os.environ["TMUX_TMPDIR"]
else: os.environ["TMUX_TMPDIR"] = old
# ---------------- 15 tok o'chishi: recover() + davom ettirish
import urllib.request as UR
wait_idle(M); wait_idle(W1)
live = subprocess.Popen(fake_claude_cmd())
other = subprocess.Popen(["sleep", "30"])  # reboot'dan keyin eski PID boshqa dasturga berilgan holat
time.sleep(0.3)
P1, P2, P3, P4, P5, P6 = "p1-worker", "p2-term-dead", "p3-term-live", "p4-term-reused", "p5-term-ended", "p6-term-old"
with B.db() as con:
    con.execute("INSERT INTO sessions(id,task_id,role,title,cwd,state,started,last_prompt,run_pid,created,updated) VALUES(?,?,?,?,?,?,1,?,?,?,?)",
                (P1, "t1", "worker", "w", "/tmp", "working", "asl topshiriq: X qil", 999999, B.now(), B.now()))
    for sid, st, pid, upd in [(P2, "working", 999998, B.now()), (P3, "idle", live.pid, B.now()), (P4, "idle", other.pid, B.now()),
                              (P5, "ended", None, B.now()), (P6, "idle", 999997, B.now() - 5 * 86400)]:
        con.execute("INSERT INTO sessions(id,task_id,role,title,cwd,state,pid,last_prompt,created,updated) VALUES(?,NULL,'terminal','t','/tmp',?,?,'terminal ishi',?,?)",
                    (sid, st, pid, upd, upd))
B.recover()
def g(sid):
    with B.db() as con: return dict(con.execute("SELECT state, interrupted, run_pid FROM sessions WHERE id=?", (sid,)).fetchone())
check("Worker tur o'rtasida -> uzilgan (savol emas), run_pid tozalandi", g(P1), g(P1) == {"state": "idle", "interrupted": 1, "run_pid": None})
check("Terminal: claude o'lgan -> uzilgan", g(P2), g(P2)["interrupted"] == 1 and g(P2)["state"] == "idle")
check("Terminal: claude tirik -> tegilmaydi", g(P3), g(P3)["interrupted"] == 0)
check("Terminal: PID boshqa dasturga berilgan -> uzilgan", g(P4), g(P4)["interrupted"] == 1)
check("Yopilgan / 3 kundan eski terminal -> taklif qilinmaydi", (g(P5), g(P6)), g(P5)["interrupted"] == 0 and g(P6)["interrupted"] == 0)
ids = {x["id"]: x for x in B.state()["sessions"]}
check("/state: uzilganlar ro'yxatda qoladi, 'ended' bo'lib ketmaydi", [k for k in (P1, P2, P4) if k in ids], all(k in ids and ids[k]["interrupted"] == 1 for k in (P1, P2, P4)))
# davom ettirish
n = len(calls); c = post(f"/session/{P1}/resume", {}); time.sleep(0.15)
pr = calls[-1][1] if len(calls) > n else ""
check("Davom ettirish (worker) -> fonda --resume, prompt'da sabab + asl topshiriq", (c, pr[:70]), c[0] == 200 and "uzilib qoldi" in pr and "asl topshiriq: X qil" in pr and g(P1)["interrupted"] == 0)
wait_idle(P1)
with B.db() as con: con.execute("UPDATE sessions SET interrupted=1, started=0 WHERE id=?", (P1,))
n = len(calls); c = post(f"/session/{P1}/resume", {}); time.sleep(0.15)
check("Sessiya fayli umuman yaratilmagan -> asl topshiriq bilan boshidan", calls[-1][1] if len(calls) > n else None, c[0] == 200 and calls[-1][1] == "asl topshiriq: X qil")
wait_idle(P1)
with B.db() as con: con.execute("UPDATE sessions SET interrupted=1, started=1 WHERE id=?", (P1,))
tmux_new("cbf-p1-worke")
c = post(f"/session/{P1}/resume", {}); check("Oynasi ochiq bo'lsa -> davom ettirish oynaga yoziladi", c, c[0] == 200 and "uzilib qoldi" in pane("cbf-p1-worke"))
tmux_kill("cbf-p1-worke")
with B.db() as con: lp = con.execute("SELECT last_prompt FROM sessions WHERE id=?", (P1,)).fetchone()[0]
check("Ketma-ket davom ettirish: asl topshiriq ichma-ich qo'shilmaydi", B.original_prompt(lp), B.original_prompt(lp) == "asl topshiriq: X qil" and lp.count("uzilib qoldi") <= 1)
c = post(f"/session/{P2}/resume", {}); check("Terminal sessiyasi -> daemon emas, oyna (409 + tushuntirish)", c, c[0] == 409)
with UR.urlopen(f"http://127.0.0.1:7499/session/{P2}/resume-prompt") as r: rp = json.loads(r.read())["prompt"]
check("resume-prompt: bitta qator, sabab + topshiriq", rp[:60], "\n" not in rp and "terminal ishi" in rp and "uzilib qoldi" in rp)
c = post(f"/session/{P4}/dismiss", {}); check("'Kerak emas' (terminal) -> ro'yxatdan chiqadi", g(P4), g(P4)["state"] == "ended" and g(P4)["interrupted"] == 0)
with B.db() as con: con.execute("UPDATE sessions SET interrupted=1 WHERE id=?", (W1,))
c = post(f"/session/{W1}/dismiss", {}); check("'Kerak emas' (worker) -> belgi olinadi, sessiya qoladi", g(W1), g(W1)["interrupted"] == 0 and g(W1)["state"] != "ended")
B.on_event({"session_id": P2, "hook_event_name": "SessionStart", "cwd": "/tmp"})
check("Terminal qayta ochildi (SessionStart) -> uzilgan belgisi o'zi tushadi", g(P2), g(P2)["interrupted"] == 0)
c = post("/session/yoq/resume", {}); check("Yo'q sessiyani davom ettirish -> 404", c, c[0] == 404)
live.kill(); other.kill()

print(f"\n{sum(r[1] for r in res)}/{len(res)} o'tdi")
srv.shutdown()

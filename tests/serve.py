"""UI testi uchun soxta daemon: port 7499, vaqtinchalik DB, soxta claude (1.5s)."""
import os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.dirname(os.path.abspath(__file__)) + "/uidata"
subprocess.run(["rm", "-rf", T]); os.makedirs(T)
# isolated from the real install: own config dir and data dir; assertions below are in Uzbek
os.environ.update(CB_CONFIG_DIR=T + "/cfg", CB_DATA=T, CB_LANG=os.environ.get("CB_TEST_LANG", "uz"), CB_USER_NAME="Ali")
import boardd as B  # noqa: E402
B.DATA, B.DB, B.LOGS = T, T + "/board.db", T + "/logs"
B.notify = lambda *a, **k: None
def fake_run(sid, prompt, model, cwd, first, task_id, extra=""):
    with open(T + "/calls.log", "a") as f: f.write(f"{sid}\t{prompt}\n")
    time.sleep(1.5); return "ok", 0.0, False, True
B.run_claude = fake_run
B.handle_plan = lambda *a: None
B.init_db()
B.gitinfo.snapshot = lambda: {
    "w3": {"git": {"dir": "/x/app-wt-a", "name": "app-wt-a", "branch": "feat/a", "dirty": 3, "ahead": 2,
                   "behind": 1, "upstream": True},
           "prs": [{"number": 2766, "title": "feat: <b>x</b>", "url": "https://github.com/o/r/pull/2766", "state": "open",
                    "ci": "fail", "review": "review_required", "branch": "feat/a"}]},
    "w2": {"git": {"dir": "/x/adm", "name": "adm", "branch": "feat/b", "dirty": 0, "ahead": None, "behind": None,
                   "upstream": False},
           "prs": [{"number": 7, "title": "t", "url": "https://github.com/o/r/pull/7", "state": "merged", "ci": "pass",
                    "review": "approved", "branch": "feat/b"},
                   {"number": 8, "title": "evil", "url": "javascript:alert(1)", "state": "open", "ci": "none", "review": "", "branch": ""}]},
    "w5": {"git": {"dir": "/x/b", "name": "b", "branch": "feat/c", "dirty": 2, "changed": ["internal/a.go", "web/<i>x.tsx"],
                   "ahead": 0, "behind": 0, "upstream": True}, "prs": [],
           "log": {"files": [{"path": "/x/b/internal/a.go", "t": "2026-11-24T10:00:00Z"}], "nfiles": 9,
                   "actions": [{"t": "", "a": "Bash go test ./internal/..."}, {"t": "", "a": "Edit a.go"}],
                   "last_text": "Testlarni ishga tushiryapman <script>window.__xss2=1</script>", "last_ts": "2026-11-24T10:01:00Z"}},
    "tm": {"git": {"dir": "/x/m", "name": "m", "branch": "main", "dirty": 0, "ahead": 0, "behind": 0, "upstream": True}, "prs": []},
}
now = time.time()
with B.db() as con:
    con.execute("INSERT INTO tasks(id,title,fast,col,cwd,manager_sid,created,updated) VALUES('t1','Test task',0,'doing','/tmp','m1',?,?)", (now, now))
    rows = [("m1", "t1", "manager", "Fable", "idle", None), ("w1", "t1", "worker", "Bo'sh worker", "idle", None),
            ("w2", "t1", "worker", "Ishlayotgan worker", "working", None), ("w3", "t1", "worker", '<img src=x onerror="window.__xss=1">', "idle", None),
            ("w4", "t1", "worker", "Yopilgan worker", "ended", None),
            ("tm", "t1", "terminal", "cb terminal", "idle", "=cbt-ui:"), ("tn", "t1", "terminal", "oddiy terminal", "idle", None),
            ("lo", None, "terminal", "loose cb", "idle", "=cbt-ui:"),
            ("w5", "t1", "worker", "Uzilgan worker", "idle", None), ("li", None, "terminal", "uzilgan terminal", "idle", None)]
    for sid, tid, role, title, st, pane in rows:
        con.execute("INSERT INTO sessions(id,task_id,role,title,cwd,state,tmux_pane,last_prompt,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (sid, tid, role, title, "/tmp", st, pane, title if role == "terminal" else None, now, now))
    con.execute("UPDATE sessions SET interrupted=1, started=1, last_prompt='asl ish' WHERE id IN ('w5','li')")
srv = B.ThreadingHTTPServer(("127.0.0.1", 7499), B.H)
print("ready", flush=True)
srv.serve_forever()

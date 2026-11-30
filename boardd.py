#!/usr/bin/env python3
"""claude-board daemon: Claude sessiyalari + Kanban tasklar holati.

HTTP 127.0.0.1:7477 (local only). State in SQLite: <data dir>/board.db (cbconfig.data_dir()).
Endpoints:
  GET  /state                      -> {tasks, sessions, focus}
  POST /event                      <- hook.py (Claude Code hook JSON + env qo'shimchalari)
  POST /task        {title, fast}  -> yangi task, manager (Fable) ishga tushadi
  POST /task/<id>/prompt {text, target}  target: "manager" | "all" | <session_id>
  POST /task/<id>/approve          -> taklif qilingan bo'linishni ishga tushirish
  POST /task/<id>/move {column}    -> todo|doing|question|done
  POST /task/<id>/delete
  POST /session/<sid>/prompt {text}  -> task'ga ulanmagan (cb/tmux) sessiyaga
  POST /focus/clear
"""
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import uuid
import socketserver
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer as _ThreadingHTTPServer

import cbconfig
import gitinfo
import osutil
from i18n import t as tr, variants

HOST, PORT = "127.0.0.1", cbconfig.PORT
HOME = os.path.expanduser("~")
DATA = cbconfig.data_dir()
DB = os.path.join(DATA, "board.db")
LOGS = os.path.join(DATA, "logs")
MANAGER_MODEL = cbconfig.MANAGER_MODEL
WORKER_MODEL = cbconfig.WORKER_MODEL
SMALL_MODEL = cbconfig.SMALL_MODEL
# Manager models the user can pick when creating a task (the UI select shows the same list)
MANAGER_MODELS = cbconfig.MANAGER_MODELS
# Spending limit per task (USD, sum of total_cost_usd from claude -p results).
TASK_BUDGET_USD = cbconfig.TASK_BUDGET_USD
STALE_SEC = 6 * 3600
WORKING_STALE_SEC = 15 * 60  # shuncha vaqt hech qanday event yo'q 'working' terminal -> idle (Esc'dan keyin Stop yo'q)  # shuncha vaqt event kelmagan terminal sessiyasi ro'yxatdan tushadi

def system_append(extra=""):
    """Appended to the system prompt of every board-started session: marker rule + the user's extra rules
    (~/.config/claude-board/extra_prompt.md) + role specific text."""
    parts = [tr("marker_rule"), cbconfig.extra_prompt(), extra]
    return "\n".join(p for p in parts if p)


COLUMNS = ("todo", "doing", "question", "done")
_lock = threading.RLock()
_focus = {"task_id": None, "session_id": None, "ts": 0, "open": False}
_ui = {"toggle": 0}  # Ctrl+Alt+B (claude-board toggle) -> widget ochiladi/yopiladi
UI_HTML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.html")


def db():
    con = sqlite3.connect(DB, timeout=5)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    os.makedirs(LOGS, exist_ok=True)
    with db() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks(
              id TEXT PRIMARY KEY, title TEXT NOT NULL, fast INTEGER NOT NULL DEFAULT 0,
              col TEXT NOT NULL DEFAULT 'todo', cwd TEXT, plan_json TEXT,
              manager_sid TEXT, cost_usd REAL NOT NULL DEFAULT 0,
              last_reply TEXT, created REAL NOT NULL, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
              id TEXT PRIMARY KEY, task_id TEXT, role TEXT NOT NULL DEFAULT 'terminal',
              title TEXT, cwd TEXT, state TEXT NOT NULL DEFAULT 'idle', model TEXT,
              progress INTEGER, question TEXT, last_prompt TEXT, last_msg TEXT,
              window_id TEXT, tmux_pane TEXT, pid INTEGER,
              created REAL NOT NULL, updated REAL NOT NULL);
            """
        )
        # yangi ustunlar (eski DB uchun)
        for ddl in ("ALTER TABLE sessions ADD COLUMN started INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE sessions ADD COLUMN run_pid INTEGER",
                    "ALTER TABLE sessions ADD COLUMN perm INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE tasks ADD COLUMN spawned INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE tasks ADD COLUMN budget_usd REAL",
                    "ALTER TABLE tasks ADD COLUMN manual_done INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE sessions ADD COLUMN activity TEXT",
                    "ALTER TABLE sessions ADD COLUMN interrupted INTEGER NOT NULL DEFAULT 0"):
            try:
                con.execute(ddl)
            except sqlite3.OperationalError:
                pass  # ustun bor
        # sessiya suhbati: user xabarlari, Claude/Fable javoblari, savollar (chat oynasi shundan o'qiydi)
        con.execute("CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "session_id TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL, ts REAL NOT NULL)")
        con.execute("CREATE INDEX IF NOT EXISTS messages_sid ON messages(session_id, id)")


MSG_KEEP = 200  # sessiyaga saqlanadigan oxirgi xabarlar soni
MSG_SHOW = 40   # /state'da qaytariladigan oxirgi xabarlar soni


def add_msg(con, sid, role, text):
    text = (text or "").strip()
    if not text:
        return
    con.execute("INSERT INTO messages(session_id, role, text, ts) VALUES(?,?,?,?)", (sid, role, text[:4000], now()))
    con.execute("DELETE FROM messages WHERE session_id=? AND id NOT IN "
                "(SELECT id FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?)", (sid, sid, MSG_KEEP))


def user_text(prompt):
    """The part the user typed, without the context prefix the board adds for the manager."""
    p = prompt or ""
    if any(p.startswith(rp[:30]) for rp in variants("resume_prompt")):
        return tr("resume_label")
    sep = f"\n{cbconfig.USER_NAME}: "
    if sep in p:
        return p.rsplit(sep, 1)[1]
    return p


def now():
    return time.time()


def row(r):
    return dict(r) if r else None


# ---------------------------------------------------------------- notifications
def notify(title, body, task_id=None, session_id=None, window_id=None, focus=True):
    """Desktop notification. Linux: clicking 'Open' opens the card or raises the terminal window."""

    # Budgie'ning bildirishnoma serveri action'larni qo'llamaydi: shuning uchun board kartani oldindan tanlab
    # qo'yadi (hover qilinganda shu karta ochiq turadi). Action qo'llansa va 'Ochish' bosilsa - darhol ochiladi.
    if focus:
        with _lock:
            _focus.update(task_id=task_id, session_id=session_id, ts=now(), open=False)

    def run():
        try:
            clicked = osutil.notify(title, body, tr("n_open"))
        except Exception:
            return
        if not clicked:
            return
        osutil.activate_window(window_id)
        with _lock:
            _focus.update(task_id=task_id, session_id=session_id, ts=now(), open=True)

    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- parsing helpers
_Q_RE = re.compile(r"^\s*(?:SAVOL|QUESTION):\s*(.+)$", re.M)
_P_RE = re.compile(r"^\s*PROGRESS:\s*(\d{1,3})", re.M)


def parse_markers(text):
    text = text or ""
    q = _Q_RE.findall(text)
    p = _P_RE.findall(text)
    prog = min(100, int(p[-1])) if p else None
    return (q[-1].strip() if q else None), prog


def tool_activity(name, inp):
    """Hozirgi amalni bir qatorda: 'Read issues.go', 'Bash: go test ./...'."""
    inp = inp if isinstance(inp, dict) else {}
    arg = inp.get("file_path") or inp.get("command") or inp.get("pattern") or inp.get("description") \
        or inp.get("url") or inp.get("query") or ""
    if inp.get("file_path"):
        arg = os.path.basename(str(arg))
    arg = " ".join(str(arg).split())
    return f"{name} {arg}"[:90].strip() if name else None


def last_assistant_text(transcript_path):
    """Terminal sessiyasining oxirgi assistant matnini transcript JSONL'dan oladi."""
    if not transcript_path or not os.path.exists(transcript_path):
        return None
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 200_000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return None
    for ln in reversed(lines):
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if o.get("type") != "assistant":
            continue
        parts = (o.get("message") or {}).get("content") or []
        txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("type") == "text")
        if txt.strip():
            return txt.strip()
    return None


# ---------------------------------------------------------------- task/session state
def task_progress(con, task_id):
    rows = con.execute(
        "SELECT state, progress FROM sessions WHERE task_id=? AND role='worker'", (task_id,)
    ).fetchall()
    if not rows:
        t = con.execute("SELECT col FROM tasks WHERE id=?", (task_id,)).fetchone()
        if t and t["col"] == "done":
            return 100
        # worker'lar hali yo'q: Fable o'zi yozgan PROGRESS (oynada ishlayotgan bo'lsa)
        m = con.execute("SELECT progress FROM sessions WHERE task_id=? AND role='manager'", (task_id,)).fetchone()
        return min(m["progress"] or 0, 99) if m else 0
    total = 0
    for r in rows:
        if r["state"] == "done":
            total += 100
        elif r["progress"] is not None:
            total += min(r["progress"], 99)
    return total // len(rows)


def recompute_task(con, task_id):
    """Kanban ustunini sessiyalar holatidan chiqaradi (qo'lda 'done' qilingan task o'zgarmaydi)."""
    t = con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not t or t["manual_done"]:
        return
    ss = con.execute("SELECT role, state FROM sessions WHERE task_id=?", (task_id,)).fetchall()
    states = [s["state"] for s in ss]
    workers = [s for s in ss if s["role"] == "worker"]
    doers = [s for s in ss if s["role"] != "manager"]
    if "question" in states:
        col = "question"
    elif any(s["state"] == "working" for s in doers):
        col = "doing"
    elif workers and all(s["state"] == "done" for s in workers):
        col = "done"
    elif workers:
        col = "doing"
    else:
        col = "todo"  # manager reja tuzyapti yoki tasdiq kutilyapti
    if col != t["col"]:
        con.execute("UPDATE tasks SET col=?, updated=? WHERE id=?", (col, now(), task_id))
        if col == "done":
            notify(tr("n_task_done"), t["title"], task_id=task_id, focus=False)


def claude_alive(pid):
    """Process alive AND is claude (after a reboot the PID may belong to another program)."""
    return osutil.claude_alive(pid)


def pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def state():
    with db() as con:
        # SessionEnd kelmay yopilgan terminal sessiyalari (oyna yopildi, kill): jarayon tirikmi?
        for r in con.execute("SELECT id, pid FROM sessions WHERE role='terminal' AND state!='ended' "
                             "AND interrupted=0 AND pid IS NOT NULL").fetchall():
            if not claude_alive(r["pid"]):
                con.execute("UPDATE sessions SET state='ended' WHERE id=?", (r["id"],))
        con.execute("UPDATE sessions SET state='idle' WHERE role='terminal' AND state='working' AND updated<?",
                    (now() - WORKING_STALE_SEC,))
        # rad etilgan ruxsat dialogidan keyin hech qanday event kelmaydi: perm bayrog'i qotib qolmasin
        con.execute("UPDATE sessions SET perm=0, state='idle', question=NULL WHERE role='terminal' AND perm=1 "
                    "AND updated<?", (now() - WORKING_STALE_SEC,))
        cutoff = now() - STALE_SEC
        tasks = [row(r) for r in con.execute("SELECT * FROM tasks ORDER BY created")]
        for t in tasks:
            t["progress"] = task_progress(con, t["id"])
            t["plan"] = json.loads(t.pop("plan_json") or "null")
        sessions = [
            row(r)
            for r in con.execute(
                "SELECT * FROM sessions WHERE state!='ended' AND (task_id IS NOT NULL OR updated>? OR interrupted=1) "
                "ORDER BY created",
                (cutoff,),
            )
        ]
        for s in sessions:
            s["msgs"] = [row(r) for r in con.execute(
                "SELECT role, text, ts FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
                (s["id"], MSG_SHOW))][::-1]
    with _lock:
        focus = dict(_focus)
    return {"tasks": tasks, "sessions": sessions, "focus": focus, "toggle": _ui["toggle"], "ts": now(),
            "git": gitinfo.snapshot()}


def git_sessions():
    """Git/PR belgisi va jurnal kerak sessiyalar: tugamagan tasklarniki + yaqindagi/uzilgan alohida terminal."""
    with db() as con:
        return [row(r) for r in con.execute(
            "SELECT s.id, s.cwd, s.role FROM sessions s LEFT JOIN tasks t ON t.id=s.task_id "
            "WHERE s.state!='ended' AND (t.col!='done' OR (s.task_id IS NULL AND (s.updated>? OR s.interrupted=1)))",
            (now() - STALE_SEC,))]


# ---------------------------------------------------------------- claude runners
def _log(sid, text):
    with open(os.path.join(LOGS, f"{sid}.log"), "a", encoding="utf-8") as f:
        f.write(f"\n===== {time.strftime('%F %T')} =====\n{text}\n")


def run_claude(sid, prompt, model, cwd, first, task_id, extra_system=""):
    """Bitta headless tur: claude -p (stream-json). PROGRESS qatorlari oqim davomida darhol DB'ga yoziladi.
    Natija: (text, cost, err)."""
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--model", model,
           "--permission-mode", "auto",
           "--append-system-prompt", system_append(extra_system)]
    cmd += ["--session-id", sid] if first else ["--resume", sid]
    cmd.append(prompt)
    env = dict(os.environ, CB_TASK_ID=task_id or "", CB_SESSION_ROLE="board")
    _log(sid, f"PROMPT ({model}):\n{prompt}")
    text, cost, err, last_text, got_result, started_marked = None, 0.0, False, "", False, False
    try:
        # stderr faylga: PIPE bo'lsa va 64KB dan oshsa stdout o'qilayotganda deadlock bo'ladi
        errf = open(os.path.join(LOGS, f"{sid}.stderr"), "w+", encoding="utf-8")
        p = subprocess.Popen(cmd, cwd=cwd or HOME, env=env, stdout=subprocess.PIPE, stderr=errf,
                             stdin=subprocess.DEVNULL, text=True, start_new_session=True)
        with db() as con:
            con.execute("UPDATE sessions SET run_pid=? WHERE id=?", (p.pid, sid))
        killer = threading.Timer(3 * 3600, p.kill)
        killer.start()
        try:
            for line in p.stdout:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not started_marked:
                    # birinchi event = sessiya fayli yaratildi; tur uzilsa ham keyingisi --resume bo'lsin
                    started_marked = True
                    with db() as con:
                        con.execute("UPDATE sessions SET started=1 WHERE id=?", (sid,))
                if o.get("type") == "assistant":
                    parts = (o.get("message") or {}).get("content") or []
                    tools = [x for x in parts if isinstance(x, dict) and x.get("type") == "tool_use"]
                    if tools:  # jonli: worker hozir nima qilyapti
                        with db() as con:
                            con.execute("UPDATE sessions SET activity=?, updated=? WHERE id=?",
                                        (tool_activity(tools[-1].get("name"), tools[-1].get("input")), now(), sid))
                    chunk = "".join(x.get("text", "") for x in parts if isinstance(x, dict) and x.get("type") == "text")
                    if chunk.strip():
                        last_text = chunk
                        _q, prog = parse_markers(chunk)
                        if prog is not None:
                            with db() as con:
                                con.execute("UPDATE sessions SET progress=?, updated=? WHERE id=?", (prog, now(), sid))
                elif o.get("type") == "result":
                    got_result = True
                    text = o.get("result")
                    cost = float(o.get("total_cost_usd") or 0)
                    err = bool(o.get("is_error"))
            rc = p.wait()
            errf.seek(0)
            stderr = errf.read()[-4000:]
        finally:
            killer.cancel()
            errf.close()
        if text is None:
            text = last_text or stderr.strip() or tr("empty_answer")
            err = err or rc != 0
        err = err or rc != 0
    except OSError as e:
        text, cost, err = tr("error", e=e), 0.0, True
    _log(sid, f"JAVOB{' (XATO)' if err else ''}:\n{text}")
    return text, cost, err, got_result


def add_cost(con, task_id, cost, budget):
    con.execute("UPDATE tasks SET cost_usd=cost_usd+? WHERE id=?", (cost, task_id))
    c = con.execute("SELECT cost_usd FROM tasks WHERE id=?", (task_id,)).fetchone()
    return bool(c) and c["cost_usd"] >= budget


def task_budget(t):
    return (t or {}).get("budget_usd") or TASK_BUDGET_USD


def claim(con, sid):
    """Sessiyani atomik egallash: bir sessiyada bir vaqtda faqat bitta claude jarayoni."""
    cur = con.execute("UPDATE sessions SET state='working', question=NULL, perm=0, updated=? "
                      "WHERE id=? AND state!='working'", (now(), sid))
    return cur.rowcount == 1


def start_turn(sid, prompt):
    """Egallansa fon thread'ida tur boshlaydi. Egallanmasa (allaqachon ishlayapti) False."""
    with db() as con:
        if not claim(con, sid):
            return False
        s = con.execute("SELECT task_id FROM sessions WHERE id=?", (sid,)).fetchone()
        if s and s["task_id"]:
            # avtomatik 'done' bo'lgan task qayta ochiladi (qo'lda 'done' qilingan bo'lsa ham - yangi ish keldi)
            con.execute("UPDATE tasks SET manual_done=0 WHERE id=?", (s["task_id"],))
            recompute_task(con, s["task_id"])
    with db() as con:
        con.execute("UPDATE sessions SET interrupted=0 WHERE id=?", (sid,))
    threading.Thread(target=session_turn, args=(sid, prompt), daemon=True).start()
    return True


def session_turn(sid, prompt):
    """Board ochgan sessiyaga (manager yoki worker) bitta tur. Sessiya oldindan claim() qilingan bo'ladi."""
    try:
        _session_turn(sid, prompt)
    except Exception as e:  # sessiya hech qachon 'working'da qotib qolmasin
        try:
            with db() as con:
                con.execute("UPDATE sessions SET state='question', question=?, run_pid=NULL, updated=? WHERE id=?",
                            (tr("internal_error", e=e)[:300], now(), sid))
        except sqlite3.Error:
            pass


def _session_turn(sid, prompt):
    with db() as con:
        s = row(con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())
        if not s:
            return
        t = row(con.execute("SELECT * FROM tasks WHERE id=?", (s["task_id"],)).fetchone())
        if t and t["cost_usd"] >= task_budget(t):
            con.execute("UPDATE sessions SET state='question', question=?, updated=? WHERE id=?",
                        (tr("budget_q", budget=task_budget(t), step=TASK_BUDGET_USD), now(), sid))
            recompute_task(con, s["task_id"])
            return
        first = not s["started"]
        con.execute("UPDATE sessions SET last_prompt=?, updated=? WHERE id=?", (prompt, now(), sid))
        add_msg(con, sid, "user", user_text(prompt))
    extra = tr("manager_system") if s["role"] == "manager" else ""
    text, cost, err, got_result = run_claude(sid, prompt, s["model"], s["cwd"], first, s["task_id"], extra)
    q, prog = parse_markers(text)
    with db() as con:
        t = row(con.execute("SELECT * FROM tasks WHERE id=?", (s["task_id"],)).fetchone())
        if not t:
            return  # task orada o'chirilgan
        over = add_cost(con, s["task_id"], cost, task_budget(t))
        if q:
            st = "question"
        elif err:
            st = "question"
            q = tr("session_failed") + text[:200]
        elif s["role"] == "worker":
            st = "done"
        else:
            st = "idle"
        con.execute("UPDATE sessions SET activity=NULL, state=?, question=?, last_msg=?, progress=COALESCE(?, progress), "
                    "started=MAX(started, ?), run_pid=NULL, updated=? WHERE id=?",
                    (st, q, text, 100 if st == "done" else prog, int(got_result), now(), sid))
        add_msg(con, sid, "assistant", text)
        if s["role"] == "manager":
            con.execute("UPDATE tasks SET last_reply=?, updated=? WHERE id=?", (text, now(), s["task_id"]))
        recompute_task(con, s["task_id"])
        need_plan = s["role"] == "manager" and not t["plan_json"] and not err and not q
    if q:
        notify(tr("n_question", title=t["title"])[:80], q, task_id=s["task_id"], session_id=sid)
    if over:
        notify(tr("n_budget"), t["title"], task_id=s["task_id"])
    if need_plan:  # birinchi tur yoki reja chiqmagan bo'lsa keyingi har tur
        handle_plan(s["task_id"], text)


_JSON_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)


def handle_plan(task_id, text):
    m = _JSON_RE.search(text or "")
    plan = None
    if m:
        try:
            plan = json.loads(m.group(1))
        except ValueError:
            plan = None
    if not plan or not plan.get("subtasks"):
        with db() as con:
            con.execute("UPDATE sessions SET state='question', question=? WHERE task_id=? AND role='manager'",
                        (tr("no_plan"), task_id))
            recompute_task(con, task_id)
        return
    with db() as con:
        con.execute("UPDATE tasks SET plan_json=?, cwd=COALESCE(cwd, ?), updated=? WHERE id=?",
                    (json.dumps(plan, ensure_ascii=False), plan.get("cwd"), now(), task_id))
        ft = con.execute("SELECT fast FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not ft:
            return
        fast = ft["fast"]
        recompute_task(con, task_id)
    if fast:
        spawn_workers(task_id)


def spawn_workers(task_id):
    with db() as con:
        t = row(con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())
        if not t or not t["plan_json"]:
            return False
        # atomik: ikki marta bosish yoki fast+tasdiq bir vaqtda kelsa ham faqat bir marta
        if con.execute("UPDATE tasks SET spawned=1 WHERE id=? AND spawned=0", (task_id,)).rowcount != 1:
            return False
        plan = json.loads(t["plan_json"])
        made = []
        for st in plan.get("subtasks", [])[:6]:
            sid = str(uuid.uuid4())
            model = SMALL_MODEL if st.get("size") == "small" else WORKER_MODEL
            cwd = st.get("cwd") or plan.get("cwd") or t["cwd"] or HOME
            if not os.path.isdir(cwd):
                cwd = HOME
            con.execute(
                "INSERT INTO sessions(id, task_id, role, title, cwd, state, model, created, updated) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (sid, task_id, "worker", st.get("title", tr("part")), cwd, "idle", model, now(), now()),
            )
            made.append((sid, tr("worker_prompt", task=t["title"], part=st.get("title"), prompt=st.get("prompt", ""))))
        recompute_task(con, task_id)
    for sid, prompt in made:
        start_turn(sid, prompt)
    return True


def create_task(title, fast, cwd=None, manager_model=None):
    tid = uuid.uuid4().hex[:8]
    msid = str(uuid.uuid4())
    model = manager_model if manager_model in MANAGER_MODELS else MANAGER_MODEL
    with db() as con:
        con.execute("INSERT INTO tasks(id, title, fast, col, cwd, manager_sid, created, updated) "
                    "VALUES(?,?,?,?,?,?,?,?)", (tid, title, int(bool(fast)), "todo", cwd, msid, now(), now()))
        con.execute("INSERT INTO sessions(id, task_id, role, title, cwd, state, model, created, updated) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (msid, tid, "manager", tr("manager_title"), cwd or cbconfig.DEFAULT_CWD, "idle",
                     model, now(), now()))
    prompt = tr("new_task_prompt", title=title, fast=tr("yes") if fast else tr("no"))
    start_turn(msid, prompt)
    return tid


def manager_context(con, task_id):
    rows = con.execute("SELECT * FROM sessions WHERE task_id=? AND role='worker' ORDER BY created",
                       (task_id,)).fetchall()
    parts = []
    for r in rows:
        parts.append(tr("worker_ctx", id=r["id"][:8], title=r["title"], state=r["state"], q=r["question"] or "-",
                        last=(r["last_msg"] or "-")[-3000:]))
    # terminal sessions the user attached to the task: the manager should know them too
    for r in con.execute("SELECT * FROM sessions WHERE task_id=? AND role='terminal' AND state!='ended' "
                         "ORDER BY created", (task_id,)).fetchall():
        parts.append(tr("terminal_ctx", id=r["id"][:8], state=r["state"], cwd=r["cwd"],
                        lp=(r["last_prompt"] or "-")[-1000:], last=(r["last_msg"] or "-")[-3000:]))
    return "\n".join(parts) or tr("no_workers")


def manager_window_context(con, task_id):
    t = con.execute("SELECT title FROM tasks WHERE id=?", (task_id,)).fetchone()
    return tr("window_ctx", title=t["title"] if t else task_id, ctx=manager_context(con, task_id))


def send_to_tmux(pane, text):
    # interaktiv Claude'da yangi qator = Enter: ko'p qatorli matn bo'laklarga bo'linib ketmasin
    text = " ".join(text.split("\n"))
    try:
        # input qatorida qolib ketgan matnni tozalash (C-u), keyin matn va Enter
        subprocess.run(["tmux", "send-keys", "-t", pane, "C-u"], check=True, capture_output=True, timeout=5)
        subprocess.run(["tmux", "send-keys", "-t", pane, "-l", "--", text], check=True, capture_output=True, timeout=5)
        subprocess.run(["tmux", "send-keys", "-t", pane, "Enter"], check=True, capture_output=True, timeout=5)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def tmux_send_checked(r, text):
    """Terminal sessiyasiga yuborish: ruxsat dialogi ochiq bo'lsa yubormaymiz (Enter 'Ha'ni bosib yuboradi)."""
    if not r["tmux_pane"]:
        return 409, tr("not_tmux")
    if r["perm"]:
        return 409, tr("perm_terminal")
    if r["state"] == "working":
        return 409, tr("busy")
    return (200, tr("sent")) if send_to_tmux(r["tmux_pane"], text) else (502, tr("tmux_failed"))


def window_name(sid):
    """Board ochgan Fable/worker oynasi shu nomli tmux sessiyasida ishlaydi (board.py open_session)."""
    return f"cbf-{sid[:8]}"


def window_alive(sid):
    try:
        return subprocess.run(["tmux", "has-session", "-t", "=" + window_name(sid)],
                              capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def resumed_outside_tmux(sid):
    """The session is open with `claude --resume` in a terminal WITHOUT tmux: the board can not type into it."""
    for pid in osutil.resumed_pids(sid):
        env = osutil.proc_env(pid)
        if env:
            return b"TMUX" not in env
    return False


def send_board_session(sid, prompt, perm=False):
    """Fable/worker'ga yozish: oynasi tmux'da ochiq bo'lsa o'sha oynaga, yopiq bo'lsa fonda (headless) tur.
    Natija: (yuborildimi, xato matni)."""
    if window_alive(sid):
        if perm:
            return False, tr("perm_window")
        if send_to_tmux("=" + window_name(sid) + ":", prompt):
            return True, ""
        return False, tr("window_failed")
    if resumed_outside_tmux(sid):
        return False, tr("old_window")
    if start_turn(sid, prompt):
        return True, ""
    return False, tr("busy")


def prompt_task(task_id, text, target):
    with db() as con:
        t = row(con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())
        if not t:
            return 404, tr("no_task")
        if t["cost_usd"] >= task_budget(t):
            # the user saw the budget run out and wrote again = consent to continue
            con.execute("UPDATE tasks SET budget_usd=? WHERE id=?", (t["cost_usd"] + TASK_BUDGET_USD, task_id))
        if target in ("manager", t["manager_sid"]) and not t["manager_sid"]:
            return 409, tr("no_manager")
        if target in ("manager", t["manager_sid"]):
            target = "manager"
            m = con.execute("SELECT perm FROM sessions WHERE id=?", (t["manager_sid"],)).fetchone()
            if window_alive(t["manager_sid"]):
                p = text  # oynadagi Fable worker holatini hook kontekstidan oladi
            else:
                p = tr("worker_state_prefix", ctx=manager_context(con, task_id), text=text)
            sids = [(t["manager_sid"], p, bool(m and m["perm"]))]
        else:
            rs = con.execute("SELECT id, perm FROM sessions WHERE task_id=? AND role='worker'", (task_id,)).fetchall()
            sids = [(r["id"], text, bool(r["perm"])) for r in rs if target in ("all", r["id"])]
            terms = [row(r) for r in con.execute("SELECT * FROM sessions WHERE task_id=? AND role='terminal'",
                                                  (task_id,)) if target in ("all", r["id"])]
    sent, last = 0, (409, tr("busy_or_missing"))
    for r in terms if target != "manager" else []:
        last = tmux_send_checked(r, text)
        sent += last[0] == 200
    for sid, p, perm in sids:
        ok, err = send_board_session(sid, p, perm)
        if ok:
            sent += 1
        else:
            last = (409, err)
    return (200, tr("sent_n", n=sent)) if sent else last


# ---------------------------------------------------------------- hook events
def read_stop_text(sid, path, given=None):
    txt = given or ""
    for delay in (() if txt else (0.3, 1.0, 2.0)):
        time.sleep(delay)
        txt = last_assistant_text(path) or ""
        if txt:
            break
    q, prog = parse_markers(txt)
    with db() as con:
        s = row(con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())
        if not s or s["state"] in ("working", "ended"):
            return  # orada yangi prompt kelgan yoki sessiya yopilgan
        con.execute("UPDATE sessions SET state=?, question=?, last_msg=?, progress=COALESCE(?, progress), "
                    "updated=? WHERE id=?", ("question" if q else "idle", q, txt[-4000:], prog, now(), sid))
        last = con.execute("SELECT text FROM messages WHERE session_id=? AND role='assistant' ORDER BY id DESC LIMIT 1",
                           (sid,)).fetchone()
        if not last or last["text"] != txt.strip()[:4000]:  # bir xil javob ikki marta yozilmasin
            add_msg(con, sid, "assistant", txt)
        if s["task_id"]:
            recompute_task(con, s["task_id"])
    if q:
        notify(tr("n_claude_q", title=s["title"])[:80], q, task_id=s["task_id"], session_id=sid,
               window_id=s["window_id"])


def on_event(ev):
    sid = ev.get("session_id")
    name = ev.get("hook_event_name")
    if not sid or not name:
        return {}
    with db() as con:
        s = con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        # Fable oynasi = terminalda resume qilingan manager (headless tur ishlamayotganda: run_pid yo'q).
        # Uning hodisalari ham board holatini yangilaydi: ishlayapti / tugadi / savol / PROGRESS.
        fable_window = bool(s and s["role"] == "manager" and not s["run_pid"])
        # Worker oynasi (tmux'da ochilgan): board unga javobni tmux orqali yuboradi, shuning uchun uning
        # hodisalari ham holatni yangilashi kerak (aks holda savol belgisi tushmaydi va chat yozilmaydi).
        window_worker = bool(s and s["role"] == "worker" and not s["run_pid"] and ev.get("cb_tmux_pane"))
        if not (fable_window or window_worker) and (ev.get("cb_role") == "board" or (s and s["role"] != "terminal")):
            return {}  # headless board sessiyasi - holati session_turn'da
        if not s:
            con.execute(
                "INSERT INTO sessions(id, task_id, role, title, cwd, state, window_id, tmux_pane, pid, "
                "created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (sid, ev.get("cb_task_id") or None, "terminal", os.path.basename(ev.get("cwd") or "") or "claude",
                 ev.get("cwd"), "idle", ev.get("cb_window_id"), ev.get("cb_tmux_pane"), ev.get("cb_pid"),
                 now(), now()),
            )
        upd = {"updated": now(), "interrupted": 0}  # hodisa keldi = sessiya yana tirik
        if ev.get("cb_window_id"):
            upd["window_id"] = ev["cb_window_id"]
        if ev.get("cb_tmux_pane"):
            upd["tmux_pane"] = ev["cb_tmux_pane"]
        if ev.get("cb_pid"):
            upd["pid"] = ev["cb_pid"]
        notify_q = None
        if name == "UserPromptSubmit":
            upd.update(state="working", question=None, perm=0, last_prompt=(ev.get("prompt") or "")[:2000])
            add_msg(con, sid, "user", user_text(ev.get("prompt")))
        elif name in ("PostToolUse", "PreToolUse"):
            # ruxsat terminalda berildi yoki ish davom etyapti; jonli: hozirgi amal va oxirgi PROGRESS
            upd.update(state="working", question=None, perm=0,
                       activity=tool_activity(ev.get("tool_name"), ev.get("tool_input")))
            if name == "PreToolUse":
                _q, prog = parse_markers(last_assistant_text(ev.get("transcript_path")) or "")
                if prog is not None:
                    upd["progress"] = prog
        elif name == "SessionStart":
            upd.update(state="idle")
        elif name == "Stop":
            upd.update(state="idle", perm=0, activity=None)
            # Stop paytida transcript hali diskka yozilmagan bo'lishi mumkin - fon thread'ida o'qiymiz.
            threading.Thread(target=read_stop_text, args=(sid, ev.get("transcript_path"),
                                                          ev.get("last_assistant_message")), daemon=True).start()
        elif name == "Notification":
            msg = ev.get("message") or tr("claude_waiting")
            ntype = ev.get("notification_type") or ""
            is_perm = "permission" in ntype or "permission" in msg.lower()
            if "idle" in ntype or "waiting for your input" in msg.lower():
                pass  # "60s jim turdi" eslatmasi - savol emas, holat o'zgarmaydi
            else:
                upd.update(state="question", question=msg, perm=int(is_perm))
                add_msg(con, sid, "question", msg)
            notify_q = upd.get("question")
        elif name == "SessionEnd":
            # Fable oynasi yopildi - manager tirik qoladi (board va "Fable bilan gaplashish" uni yana ochadi)
            upd["state"] = "idle" if (fable_window or window_worker) else "ended"
        sets = ", ".join(f"{k}=?" for k in upd)
        con.execute(f"UPDATE sessions SET {sets} WHERE id=?", (*upd.values(), sid))
        s = row(con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())
        if s["task_id"]:
            recompute_task(con, s["task_id"])
        # Sessiya board maqsadini "o'qib" ergashsin: aktiv maqsadlar kontekstga qo'shiladi.
        ctx = None
        if fable_window and name in ("SessionStart", "UserPromptSubmit"):
            ctx = manager_window_context(con, s["task_id"])
        elif name in ("SessionStart", "UserPromptSubmit"):
            if s["task_id"]:
                t = con.execute("SELECT title FROM tasks WHERE id=?", (s["task_id"],)).fetchone()
                if t:
                    ctx = tr("ctx_attached", title=t["title"])
            elif name == "SessionStart":
                act = [r["title"] for r in con.execute("SELECT title FROM tasks WHERE col!='done' ORDER BY created")]
                if act:
                    ctx = tr("ctx_active") + "; ".join(act[:5])
    if notify_q:
        notify(tr("n_claude_q", title=s["title"])[:80], notify_q, task_id=s["task_id"], session_id=sid,
               window_id=s["window_id"])
    return {"context": ctx} if ctx else {}


# ---------------------------------------------------------------- HTTP
class ThreadingHTTPServer(_ThreadingHTTPServer):
    """http.server.HTTPServer.server_bind() calls socket.getfqdn() - a reverse DNS lookup that hangs for 10+ s on
    macOS. The daemon did not accept connections meanwhile and early hook events were lost."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _allowed(self):
        """Only local tools may talk to the daemon. A web page in the browser could otherwise POST /task here
        (CSRF) and make the board run `claude -p --permission-mode auto`. Browsers always send Origin on
        cross-site requests; a DNS-rebinding page arrives with a foreign Host. hook.py / cbctl / curl send no
        Origin, the board UI sends its own."""
        port = self.server.server_address[1]
        ok_hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
        if (self.headers.get("Host") or "").lower() not in ok_hosts:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin.lower() in tuple("http://" + h for h in ok_hosts)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            return None
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return None

    def do_GET(self):
        if not self._allowed():
            return self._send(403, {"error": "forbidden"})
        if self.path == "/state":
            return self._send(200, state())
        m = re.fullmatch(r"/session/([A-Za-z0-9-]+)/resume-prompt", self.path)
        if m:  # terminal sessiyasini oynada davom ettirish uchun (board.py)
            with db() as con:
                r = con.execute("SELECT last_prompt FROM sessions WHERE id=?", (m.group(1),)).fetchone()
            if not r:
                return self._send(404, {"error": tr("no_session")})
            p = resume_prompt(original_prompt(r["last_prompt"]))
            return self._send(200, {"prompt": " ".join((p + journal_text(m.group(1))).split("\n"))})
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path == "/ui":
            try:
                with open(UI_HTML, "rb") as f:
                    b = f.read().replace(b"/*__CB_CONFIG__*/", ui_config().encode(), 1)
            except OSError:
                return self._send(500, {"error": tr("no_ui")})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        self._send(404, {"error": tr("not_found")})

    def do_POST(self):
        if not self._allowed():
            return self._send(403, {"error": "forbidden"})
        b = self._body()
        if b is None:
            return self._send(400, {"error": tr("bad_json")})
        parts = self.path.strip("/").split("/")
        try:
            if parts == ["event"]:
                return self._send(200, on_event(b))
            if parts == ["task"]:
                title = (b.get("title") or "").strip()
                if not title:
                    return self._send(400, {"error": tr("empty_title")})
                return self._send(200, {"id": create_task(title, b.get("fast"), b.get("cwd"),
                                                          b.get("manager_model"))})
            if parts == ["ui", "toggle"]:
                _ui["toggle"] = now()
                return self._send(200, {"ok": True})
            if parts == ["focus", "clear"]:
                with _lock:
                    _focus.update(task_id=None, session_id=None, ts=0, open=False)
                return self._send(200, {"ok": True})
            if len(parts) == 3 and parts[0] == "task":
                tid, act = parts[1], parts[2]
                if act == "prompt":
                    text = (b.get("text") or "").strip()
                    if not text:
                        return self._send(400, {"error": tr("empty_text")})
                    code, msg = prompt_task(tid, text, b.get("target") or "manager")
                    return self._send(code, {"msg": msg} if code == 200 else {"error": msg})
                if act == "approve":
                    return self._send(200, {"ok": spawn_workers(tid)})
                if act == "move":
                    col = b.get("column")
                    if col not in COLUMNS:
                        return self._send(400, {"error": tr("bad_column")})
                    with db() as con:
                        con.execute("UPDATE tasks SET col=?, manual_done=?, updated=? WHERE id=?",
                                    (col, int(col == "done"), now(), tid))
                    return self._send(200, {"ok": True})
                if act == "delete":
                    with db() as con:
                        for r in con.execute("SELECT id, run_pid FROM sessions WHERE task_id=? AND run_pid IS NOT NULL",
                                             (tid,)).fetchall():
                            kill_group(r["run_pid"], r["id"])
                        con.execute("DELETE FROM tasks WHERE id=?", (tid,))
                        con.execute("UPDATE sessions SET task_id=NULL WHERE task_id=? AND role='terminal'", (tid,))
                        con.execute("DELETE FROM sessions WHERE task_id=?", (tid,))
                    return self._send(200, {"ok": True})
            if len(parts) == 3 and parts[0] == "session" and parts[2] == "prompt":
                with db() as con:
                    s = row(con.execute("SELECT * FROM sessions WHERE id=?", (parts[1],)).fetchone())
                if not s:
                    return self._send(404, {"error": tr("no_session")})
                if s["role"] != "terminal":
                    text = (b.get("text") or "").strip()
                    if not text:
                        return self._send(400, {"error": tr("empty_text")})
                    code, msg = prompt_task(s["task_id"], text, s["id"])
                    return self._send(code, {"msg": msg} if code == 200 else {"error": msg})
                text = (b.get("text") or "").strip()
                if not text:
                    return self._send(400, {"error": tr("empty_text")})
                code, msg = tmux_send_checked(s, text)
                return self._send(code, {"msg": msg} if code == 200 else {"error": msg})
            if len(parts) == 3 and parts[0] == "session" and parts[2] in ("resume", "dismiss"):
                if parts[2] == "dismiss":
                    dismiss_session(parts[1])
                    return self._send(200, {"ok": True})
                code, msg = resume_session(parts[1])
                return self._send(code, {"msg": msg} if code == 200 else {"error": msg})
            if len(parts) == 3 and parts[0] == "session" and parts[2] == "attach":
                with db() as con:
                    con.execute("UPDATE sessions SET task_id=? WHERE id=? AND role='terminal'",
                                (b.get("task_id") or None, parts[1]))
                return self._send(200, {"ok": True})
        except sqlite3.Error as e:
            return self._send(500, {"error": str(e)})
        self._send(404, {"error": tr("not_found")})


def kill_group(pid, sid=None):
    """Only if it is our claude process (after a reboot the PID may belong to another program)."""
    cmdline = " ".join(osutil.proc_argv(pid))
    if not cmdline:
        return
    if "claude" not in cmdline or (sid and sid not in cmdline):
        return
    try:
        os.killpg(pid, 15)
    except (ProcessLookupError, PermissionError):
        pass


INTERRUPT_KEEP_SEC = 3 * 24 * 3600  # shundan eski uzilgan terminal sessiyalari "davom ettirish"ga taklif qilinmaydi


def recover():
    """Daemon ishga tushganda (odatda kompyuter qayta yonganda): uzilgan ishlar 'uzilib qolgan' deb belgilanadi,
    hech narsa o'chirilmaydi. Board'da 'Davom ettirish' tugmasi chiqadi."""
    with db() as con:
        for r in con.execute("SELECT id, run_pid FROM sessions WHERE run_pid IS NOT NULL").fetchall():
            kill_group(r["run_pid"], r["id"])
        con.execute("UPDATE sessions SET run_pid=NULL WHERE run_pid IS NOT NULL")
        # board sessiyalari (Fable, worker): tur o'rtasida to'xtagan
        con.execute("UPDATE sessions SET state='idle', interrupted=1, activity=NULL, question=NULL, perm=0 "
                    "WHERE role!='terminal' AND state='working'")
        # terminal sessiyalari: claude jarayoni yo'q, lekin yopilmagan (SessionEnd kelmagan) - tok o'chgan
        for r in con.execute("SELECT id, pid FROM sessions WHERE role='terminal' AND state!='ended' AND updated>?",
                             (now() - INTERRUPT_KEEP_SEC,)).fetchall():
            if not (r["pid"] and claude_alive(r["pid"])):
                con.execute("UPDATE sessions SET interrupted=1, state='idle', activity=NULL, question=NULL, perm=0 "
                            "WHERE id=?", (r["id"],))
        for t in con.execute("SELECT DISTINCT task_id FROM sessions WHERE interrupted=1 AND task_id IS NOT NULL"):
            recompute_task(con, t["task_id"])


def resume_prompt(orig):
    """'You were interrupted' text + the original task (if known)."""
    return tr("resume_prompt") + (("\n\n" + tr("resume_task") + "\n" + orig[:1500]) if orig else "")


def original_prompt(lp):
    """If last_prompt is an earlier 'resume' text, return the original task inside it (so resumes never nest).
    Recognises both languages: CB_LANG may have changed since the prompt was written."""
    lp = lp or ""
    while any(lp.startswith(rp) for rp in variants("resume_prompt")):
        for marker in variants("resume_task"):
            _, sep, rest = lp.partition(marker + "\n")
            if sep:
                break
        else:
            return ""
        for j in variants("journal"):
            rest = rest.split("\n\n" + j, 1)[0]
        lp = rest
    return lp


def ui_config():
    """Injected into ui.html: language, user name and the manager model list."""
    return "window.CB_CONFIG = " + json.dumps({
        "lang": cbconfig.LANG, "user": cbconfig.USER_NAME, "budget": TASK_BUDGET_USD,
        "managers": [{"id": m, "label": cbconfig.model_label(m)} for m in MANAGER_MODELS],
        "smallLabel": cbconfig.model_label(SMALL_MODEL), "workerLabel": cbconfig.model_label(WORKER_MODEL),
    }, ensure_ascii=False).replace("</", "<\\/") + ";"


def journal_text(sid):
    """Board jurnali (transcript'dan): davom ettirishda Claude qayerda to'xtaganini tez tushunsin."""
    log = (gitinfo.get(sid) or {}).get("log")
    if not log:
        return ""
    out = []
    if log["files"]:
        out.append(tr("journal_files") + ", ".join(f["path"] for f in log["files"]))
    if log["actions"]:
        out.append(tr("journal_actions") + "; ".join(a["a"] for a in log["actions"][:6]))
    if log["last_text"]:
        out.append(tr("journal_text") + log["last_text"][:400])
    return ("\n\n" + tr("journal") + "\n" + "\n".join(out)) if out else ""


def resume_session(sid):
    """Uzilgan Fable/worker'ni qolgan joyidan davom ettiradi (terminal sessiyalarni board.py oynada ochadi)."""
    with db() as con:
        s = row(con.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())
    if not s:
        return 404, tr("no_session")
    if s["role"] == "terminal":
        return 409, tr("terminal_resume_in_window")
    orig = original_prompt(s["last_prompt"])
    if not s["started"] and orig:
        prompt = orig  # sessiya fayli umuman yaratilmagan - asl topshiriq bilan boshidan
    else:
        prompt = resume_prompt(orig) + journal_text(sid)
    ok, err = send_board_session(sid, prompt, bool(s["perm"]))
    if not ok:
        return 409, err
    with db() as con:
        con.execute("UPDATE sessions SET interrupted=0 WHERE id=?", (sid,))
    return 200, tr("resuming")


def dismiss_session(sid):
    """'Kerak emas': uzilgan sessiya belgisi olinadi (terminal bo'lsa ro'yxatdan chiqadi)."""
    with db() as con:
        con.execute("UPDATE sessions SET interrupted=0, state=CASE WHEN role='terminal' THEN 'ended' ELSE state END "
                    "WHERE id=?", (sid,))
        r = con.execute("SELECT task_id FROM sessions WHERE id=?", (sid,)).fetchone()
        if r and r["task_id"]:
            recompute_task(con, r["task_id"])


if __name__ == "__main__":
    import faulthandler
    import signal
    faulthandler.register(signal.SIGUSR1, all_threads=True)  # `kill -USR1 <pid>`: stacks -> daemon.log
    init_db()
    recover()
    gitinfo.start(git_sessions)
    srv = ThreadingHTTPServer((HOST, PORT), H)
    print(f"claude-board daemon http://{HOST}:{PORT}", flush=True)
    srv.serve_forever()

"""Sessiyalarning git holati va GitHub PR'lari (board'dagi belgilar uchun).

Worker sessiyasining `cwd`'i ko'pincha asosiy repo (my-app), ish esa worktree'da (my-app-wt-x) bo'ladi.
Shuning uchun ish papkasi transcript'dagi `cd <yo'l>` lardan topiladi (eng ko'p ishlatilgani), PR'lar esa
transcript'dagi github.com/.../pull/N havolalari + ish papkasi branch'idagi PR (gh pr view).
Fon thread'i har REFRESH_SEC da yangilaydi; /state faqat keshni o'qiydi (sekin gh chaqiruvi so'rovni to'smaydi).
"""
import collections
import glob
import json
import os
import re
import subprocess
import threading
import time

REFRESH_SEC = 30
HOME = os.path.expanduser("~")
_PR_RE = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/(\d+)")
_CD_RE = re.compile(r"(?:\bcd|git -C)\s+((?:~|/home/[^/\s\"']+|/Users/[^/\s\"']+)/[^\s\"'&;|)\\]+)")
_lock = threading.Lock()
_cache = {}  # sid -> belgilar (UI uchun)
_scan = {}   # sid -> {"path", "off", "cds": Counter, "prs": {url: repo}, jurnal maydonlari}
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def _new_scan():
    return {"path": None, "off": 0, "cds": collections.Counter(), "prs": {},
            "files": collections.OrderedDict(),       # o'zgartirilgan fayl -> oxirgi vaqt (eng yangisi oxirida)
            "actions": collections.deque(maxlen=12),  # oxirgi amallar (tool + qisqa argument)
            "last_text": "", "last_ts": ""}


def _act(name, inp):
    inp = inp if isinstance(inp, dict) else {}
    arg = inp.get("file_path") or inp.get("command") or inp.get("pattern") or inp.get("description") or inp.get("url") or ""
    if inp.get("file_path"):
        arg = os.path.basename(str(arg))
    return f"{name} {' '.join(str(arg).split())}".strip()[:100]


def _journal(st, text):
    """Transcript qatorlaridan jurnal: qaysi fayllarni o'zgartirdi, nima qildi, oxirgi gapi."""
    for line in text.splitlines():
        if '"tool_use"' not in line and '"assistant"' not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") != "assistant":
            continue
        ts = ev.get("timestamp") or ""
        for c in (ev.get("message") or {}).get("content") or []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                inp = c.get("input") if isinstance(c.get("input"), dict) else {}
                st["actions"].append({"t": ts, "a": _act(c.get("name") or "", inp)})
                fp = inp.get("file_path") or inp.get("notebook_path")
                if c.get("name") in EDIT_TOOLS and fp:
                    st["files"].pop(fp, None)
                    st["files"][fp] = ts
                    while len(st["files"]) > 40:
                        st["files"].popitem(last=False)
            elif c.get("type") == "text" and (c.get("text") or "").strip():
                st["last_text"], st["last_ts"] = c["text"].strip()[:4000], ts


def _run(args, cwd=None, timeout=10):
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _transcript(sid):
    hits = glob.glob(os.path.join(HOME, ".claude/projects/*", f"{sid}.jsonl"))
    return hits[0] if hits else None


def scan_transcript(sid):
    """Transcript'ni faqat yangi qo'shilgan qismidan o'qiydi (fayllar katta bo'lishi mumkin)."""
    st = _scan.setdefault(sid, _new_scan())
    if not st["path"]:
        st["path"] = _transcript(sid)
        if not st["path"]:
            return st
    try:
        size = os.path.getsize(st["path"])
        if size < st["off"]:  # fayl qayta yozilgan
            st.update(_new_scan(), path=st["path"])
        with open(st["path"], "rb") as f:
            f.seek(st["off"])
            chunk = f.read()
    except OSError:
        return st
    end = chunk.rfind(b"\n") + 1  # yarim yozilgan oxirgi qatorni keyingi safarga qoldiramiz
    text = chunk[:end].decode("utf-8", "replace")
    st["off"] += end
    for m in _CD_RE.finditer(text):
        p = m.group(1).rstrip("/.,")
        st["cds"][os.path.expanduser(p)] += 1
    for m in _PR_RE.finditer(text):
        st["prs"][f"https://github.com/{m.group(1)}/pull/{m.group(2)}"] = m.group(1).lower()
    _journal(st, text)
    return st


def journal(st):
    files = list(st["files"].items())[-8:][::-1]
    return {"files": [{"path": f, "t": t} for f, t in files], "nfiles": len(st["files"]),
            "actions": list(st["actions"])[-8:][::-1], "last_text": st["last_text"], "last_ts": st["last_ts"]}


def _repo_slug(d):
    url = _run(["git", "-C", d, "remote", "get-url", "origin"]) or ""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    return m.group(1).lower() if m else None


def workdir(st, cwd):
    """Eng ko'p `cd` qilingan git papka; bo'lmasa sessiya cwd'si (git bo'lsa)."""
    for p, _n in st["cds"].most_common(8):
        top = _run(["git", "-C", p, "rev-parse", "--show-toplevel"]) if os.path.isdir(p) else None
        if top:
            return top
    if cwd and os.path.isdir(cwd):
        return _run(["git", "-C", cwd, "rev-parse", "--show-toplevel"])
    return None


def git_state(d):
    branch = _run(["git", "-C", d, "rev-parse", "--abbrev-ref", "HEAD"])
    if not branch:
        return None
    dirty = _run(["git", "-C", d, "status", "--porcelain"])
    lr = _run(["git", "-C", d, "rev-list", "--left-right", "--count", "@{u}...HEAD"])
    behind = ahead = None
    if lr and len(lr.split()) == 2:
        behind, ahead = (int(x) for x in lr.split())
    names = [ln[3:].split(" -> ")[-1] for ln in (dirty or "").splitlines()]
    return {"dir": d, "name": os.path.basename(d), "branch": branch,
            "dirty": len(names), "changed": names[:12],
            "ahead": ahead, "behind": behind, "upstream": lr is not None}


def ci_state(rollup):
    if not rollup:
        return "none"
    vals = [(c.get("conclusion") or c.get("state") or c.get("status") or "").upper() for c in rollup]
    if any(v in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE") for v in vals):
        return "fail"
    if all(v in ("SUCCESS", "NEUTRAL", "SKIPPED") for v in vals):
        return "pass"
    return "pending"


def pr_info(ref, cwd=None):
    out = _run(["gh", "pr", "view", ref, "--json",
                "number,title,state,isDraft,url,reviewDecision,statusCheckRollup,headRefName"], cwd=cwd, timeout=25)
    if not out:
        return None
    try:
        j = json.loads(out)
    except ValueError:
        return None
    st = j.get("state", "").lower()  # open / closed / merged
    return {"number": j.get("number"), "title": j.get("title") or "", "url": j.get("url"),
            "state": "draft" if st == "open" and j.get("isDraft") else st,
            "ci": ci_state(j.get("statusCheckRollup")), "review": (j.get("reviewDecision") or "").lower(),
            "branch": j.get("headRefName")}


def refresh_session(s):
    sid = s["id"]
    st = scan_transcript(sid)
    if s.get("role") == "manager":  # Fable: git emas (u ~/code da), faqat jurnal
        with _lock:
            _cache[sid] = {"git": None, "prs": [], "log": journal(st), "ts": time.time()}
        return
    d = workdir(st, s.get("cwd"))
    g = git_state(d) if d else None
    slug = _repo_slug(d) if d else None
    # Faqat shu sessiya ishlayotgan branch'ning PR'lari: suhbatda tilga olingan boshqa (eski, boshqa repo)
    # PR havolalari belgi bo'lib chiqmasin. Repo noma'lum (remote yo'q) bo'lsa transcript havolalari ishlatilmaydi.
    prs = {}
    if g and g["branch"] not in ("main", "master", "HEAD"):
        urls = [u for u, repo in st["prs"].items() if slug and repo == slug]
        with _lock:
            old = {p["url"]: p for p in (_cache.get(sid) or {}).get("prs", [])}
        for u in urls[-5:]:
            p = pr_info(u) or old.get(u)
            if p and p.get("branch") == g["branch"]:
                prs[u] = p
        p = pr_info(g["branch"], cwd=d)
        if p and p.get("branch") == g["branch"]:
            prs[p["url"]] = p
        elif not p:  # gh vaqtincha ishlamadi - oldingi ma'lumot qolsin
            for u, q in old.items():
                if q.get("branch") == g["branch"]:
                    prs.setdefault(u, q)
    with _lock:
        _cache[sid] = {"git": g, "prs": sorted(prs.values(), key=lambda p: p.get("number") or 0),
                       "log": journal(st), "ts": time.time()}


def snapshot():
    with _lock:
        return {k: {"git": v["git"], "prs": v["prs"], "log": v.get("log")} for k, v in _cache.items()}


def get(sid):
    with _lock:
        return _cache.get(sid)


def loop(get_sessions):
    """get_sessions() -> board'dagi aktiv sessiyalar ro'yxati (dict)."""
    while True:
        try:
            alive = set()
            for s in get_sessions():
                alive.add(s["id"])
                try:
                    refresh_session(s)
                except Exception:  # bitta sessiya xatosi qolganlarini to'xtatmasin
                    pass
            with _lock:
                for k in list(_cache):
                    if k not in alive:
                        _cache.pop(k, None)
                        _scan.pop(k, None)
        except Exception:
            pass
        time.sleep(REFRESH_SEC)


def start(get_sessions):
    threading.Thread(target=loop, args=(get_sessions,), daemon=True).start()

"""Opening Claude sessions in terminal windows (shared by the GTK and the pywebview widget)."""
import json
import mimetypes
import os
import re
import shlex
import subprocess
import time
import urllib.request

import cbconfig
import osutil
from i18n import t

IMG_MIME = ("image/png", "image/jpeg", "image/gif", "image/webp")
HERE = os.path.dirname(os.path.realpath(__file__))


def uploads_dir():
    return os.path.join(cbconfig.data_dir(), "uploads")


def new_upload_path():
    d = uploads_dir()
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(3).hex()}.png")


def is_image(path):
    return os.path.isfile(path) and (mimetypes.guess_type(path)[0] or "") in IMG_MIME


def window_name(sid):
    """Same as boardd.window_name: board-opened manager/worker windows run in this tmux session."""
    return f"cbf-{sid[:8]}"


def _run(*cmd):
    try:
        return subprocess.run(list(cmd), capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _tmux_has(name):
    try:
        return subprocess.run(["tmux", "has-session", "-t", "=" + name], capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _texts():
    return {k: t(k) for k in ("terminal_not_found", "terminal_no_windowid", "terminal_opened", "terminal_opened_tab")}


def _focus(pid):
    return osutil.focus_pid(int(pid), _texts())


def resume_terminal(s):
    """A terminal session cut off by a power loss: in its own folder, inside tmux,
    `claude --resume <sid> "<prompt>"`. Being in tmux the board can write to it later; the SessionStart hook
    clears the 'interrupted' mark."""
    sid = s.get("id") or ""
    if not re.fullmatch(r"[A-Za-z0-9-]+", sid):
        return t("bad_session_id")
    win = window_name(sid)
    if _tmux_has(win):
        return open_session({**s, "role": "manager"})  # already open - jump to that window
    with urllib.request.urlopen(f"http://127.0.0.1:{cbconfig.PORT}/session/{sid}/resume-prompt", timeout=3) as r:
        prompt = json.loads(r.read())["prompt"]
    cwd = s.get("cwd") if s.get("cwd") and os.path.isdir(s["cwd"]) else os.path.expanduser("~")
    cmd = f"cd {shlex.quote(cwd)} && claude --resume {shlex.quote(sid)} {shlex.quote(prompt)}"
    osutil.open_terminal(t("title_resume", t=s.get("title") or sid[:8]),
                         f"tmux new-session -s {shlex.quote(win)} bash -lc {shlex.quote(cmd)}")
    return t("resuming_in_terminal")


def open_session(s):
    """Opens (or brings to front) the Claude window of a session; returns a message for the UI."""
    if s.get("role") == "terminal":
        pane = s.get("tmux_pane")
        if pane:
            sess = _run("tmux", "display-message", "-p", "-t", pane, "#{session_name}")
            if not sess:
                return t("tmux_missing_session")
            clients = _run("tmux", "list-clients", "-t", sess, "-F", "#{client_pid}").split()
            if not clients:
                # no terminal attached: attach in a new window
                osutil.open_terminal(s.get("title") or "claude", f"tmux attach -t {shlex.quote(sess)}")
                return t("opened_new_window")
            return _focus(clients[0])
        if s.get("pid"):
            return _focus(s["pid"])
        return t("window_unknown")
    sid = s.get("id")
    if not sid:
        return t("no_session_id")
    if not re.fullmatch(r"[A-Za-z0-9-]+", sid):
        return t("bad_session_id")
    win = window_name(sid)
    title = s.get("title") or "Claude"
    if _tmux_has(win):
        clients = _run("tmux", "list-clients", "-t", "=" + win, "-F", "#{client_pid}").split()
        if clients:
            return _focus(clients[0])
        osutil.open_terminal(title, f"tmux attach -t {shlex.quote('=' + win)}")
        return t("reopened")
    open_pids = osutil.resumed_pids(sid)
    if open_pids:
        # already open in a terminal (e.g. the manager window): go there
        return _focus(open_pids[0])
    if s.get("state") == "working":
        # never resume a running headless session (two processes writing one session) - live view instead
        watch = os.path.join(HERE, "cb-watch")
        osutil.open_terminal(t("title_watch", t=s.get("title") or sid[:8]), f"{shlex.quote(watch)} {shlex.quote(sid)}")
        return t("watching")
    cwd = s.get("cwd") or os.path.expanduser("~")
    # CB_SESSION_ROLE=board: the hook must not treat this as a plain terminal session.
    # Inside tmux: text typed in the board panel reaches this window via send-keys.
    cmd = f"cd {shlex.quote(cwd)} && CB_SESSION_ROLE=board claude --resume {shlex.quote(sid)}"
    osutil.open_terminal(title, f"tmux new-session -s {shlex.quote(win)} bash -lc {shlex.quote(cmd)}")
    return t("opened_new_window")

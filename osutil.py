"""OS-specific helpers (Linux and macOS). Everything that touched /proc, xdotool, notify-send,
x-terminal-emulator or xdg-open goes through here, so the daemon and the widget run on both systems.

Linux: /proc, xdotool, notify-send, x-terminal-emulator (override: CB_TERMINAL).
macOS: ps, osascript (Terminal.app or iTerm2 via CB_TERMINAL=iterm), open.
"""
import os
import shlex
import subprocess
import sys

IS_MAC = sys.platform == "darwin"
HAS_PROC = os.path.isdir("/proc/self")


def _run(args, timeout=5, **kw):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, **kw)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------------------------------------------------------------- processes
def proc_argv(pid):
    """argv list of a process, [] if it is gone. macOS: ps can not split argv reliably, so it returns
    the whole command line split on whitespace (enough for our checks: argv[0], --resume <sid>)."""
    if HAS_PROC:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except OSError:
            return []
    out = _run(["ps", "-ww", "-o", "command=", "-p", str(int(pid))], timeout=3).strip()
    return out.split() if out else []


def proc_ppid(pid):
    """Parent pid, or -1."""
    if HAS_PROC:
        try:
            with open(f"/proc/{pid}/stat") as f:
                return int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            return -1
    out = _run(["ps", "-o", "ppid=", "-p", str(int(pid))], timeout=3).strip()
    return int(out) if out.isdigit() else -1


def proc_comm(pid):
    """Executable name (basename), '' if gone."""
    if HAS_PROC:
        try:
            with open(f"/proc/{pid}/comm") as f:
                return f.read().strip()
        except OSError:
            return ""
    return os.path.basename(_run(["ps", "-o", "comm=", "-p", str(int(pid))], timeout=3).strip())


def proc_env(pid):
    """Environment of one of OUR processes as {bytes: bytes}; {} if unknown.
    macOS: `ps eww` appends KEY=VALUE pairs after the command (own user's processes only)."""
    if HAS_PROC:
        try:
            with open(f"/proc/{pid}/environ", "rb") as f:
                return dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
        except OSError:
            return {}
    out = _run(["ps", "eww", "-o", "command=", "-p", str(int(pid))], timeout=3)
    env = {}
    for tok in out.split():
        if "=" in tok and tok.split("=", 1)[0].replace("_", "").isalnum() and tok.split("=", 1)[0].isupper():
            k, v = tok.split("=", 1)
            env[k.encode()] = v.encode()
    return env


def all_procs():
    """[(pid, argv)] of all visible processes."""
    if HAS_PROC:
        out = []
        for p in os.listdir("/proc"):
            if p.isdigit():
                a = proc_argv(int(p))
                if a:
                    out.append((int(p), a))
        return out
    out = []
    for line in _run(["ps", "-axww", "-o", "pid=,command="], timeout=5).splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            out.append((int(parts[0]), parts[1].split()))
    return out


def is_claude(argv):
    """argv belongs to the Claude Code CLI (native binary or node wrapper)."""
    return bool(argv) and (os.path.basename(argv[0]) == "claude" or argv[0].endswith("claude")
                           or any(os.path.basename(a) == "claude" for a in argv[1:2]))


def claude_alive(pid):
    """Process is alive AND is claude (after a reboot the same PID may belong to another program)."""
    return bool(pid) and any("claude" in a for a in proc_argv(pid))


def resumed_pids(sid):
    """Live `claude --resume <sid>` processes."""
    return [p for p, a in all_procs() if "--resume" in a and sid in a and is_claude(a)]


def find_claude_ancestor(start_pid, hops=6):
    """The 'claude' process that ran a hook (the /bin/sh in between exits quickly)."""
    pid = start_pid
    for _ in range(hops):
        if pid <= 1:
            return None
        if proc_comm(pid) == "claude":
            return pid
        pid = proc_ppid(pid)
    return None


# ---------------------------------------------------------------- notifications
def notify(title, body, action_label):
    """Shows a desktop notification. Returns True if the user clicked the action (Linux only;
    macOS notifications from osascript have no actions)."""
    if IS_MAC:
        script = f"display notification {_as(body[:300])} with title {_as(title)} sound name \"Glass\""
        _run(["osascript", "-e", script], timeout=10)
        return False
    out = _run(["notify-send", "-a", "claude-board", "-u", "critical", "-A", f"open={action_label}", title, body[:300]],
               timeout=600).strip()
    return out == "open"


def _as(s):
    """AppleScript string literal."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------------------------------------------------------- windows / terminals
def open_url(url):
    subprocess.Popen(["open" if IS_MAC else "xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_terminal(title, shell_cmd):
    """Runs shell_cmd (a bash command line) in a NEW terminal window."""
    term = os.environ.get("CB_TERMINAL", "")
    if IS_MAC:
        full = f"printf '\\033]0;%s\\007' {shlex.quote(title)}; {shell_cmd}"
        if term.lower() in ("iterm", "iterm2"):
            script = ('tell application "iTerm" to create window with default profile command '
                      + _as("bash -lc " + shlex.quote(full)))
        else:
            script = f'tell application "Terminal"\n do script {_as(full)}\n activate\nend tell'
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    if term:
        # custom template, e.g. CB_TERMINAL='kitty --title {title} bash -lc {cmd}'
        args = [a.replace("{title}", title).replace("{cmd}", shell_cmd) for a in shlex.split(term)]
        subprocess.Popen(args)
        return
    subprocess.Popen(["x-terminal-emulator", "-T", title, "-e", f"bash -lc {shlex.quote(shell_cmd)}"])


def focus_pid(pid, texts):
    """Brings the terminal window/tab that runs `pid` (claude or a tmux client) to the front.
    texts: dict with terminal_not_found / terminal_no_windowid / terminal_opened / terminal_opened_tab."""
    return _focus_mac(pid, texts) if IS_MAC else _focus_linux(pid, texts)


def _tty_of(pid):
    tty = _run(["ps", "-o", "tty=", "-p", str(int(pid))], timeout=3).strip()
    return "" if not tty or tty in ("?", "??") else (tty if tty.startswith("/dev/") else "/dev/" + tty)


def _focus_mac(pid, texts):
    tty = _tty_of(pid)
    if not tty:
        return texts["terminal_not_found"]
    term = os.environ.get("CB_TERMINAL", "").lower()
    if term in ("iterm", "iterm2"):
        script = ('tell application "iTerm"\n repeat with w in windows\n repeat with t in tabs of w\n'
                  ' repeat with s in sessions of t\n if tty of s is ' + _as(tty) + ' then\n'
                  ' select w\n select t\n activate\n return "ok"\n end if\n end repeat\n end repeat\n end repeat\n'
                  'end tell\nreturn "none"')
    else:
        script = ('tell application "Terminal"\n repeat with w in windows\n repeat with t in tabs of w\n'
                  ' if tty of t is ' + _as(tty) + ' then\n set selected of t to true\n set index of w to 1\n'
                  ' activate\n return "ok"\n end if\n end repeat\n end repeat\nend tell\nreturn "none"')
    out = _run(["osascript", "-e", script], timeout=5).strip()
    return texts["terminal_opened"] if out == "ok" else texts["terminal_not_found"]


def _windowid(pid):
    return proc_env(pid).get(b"WINDOWID", b"").decode() or None


def _focus_linux(pid, texts):
    """xfce4-terminal and friends: all tabs are children of one process; shells in pid order = tab order
    (if you dragged tabs around by hand the order may be off)."""
    shell, term = pid, proc_ppid(pid)
    while term > 1 and "terminal" not in proc_comm(term):
        shell, term = term, proc_ppid(term)
    if term <= 1:
        return texts["terminal_not_found"]
    win = _windowid(shell)
    if not win:
        return texts["terminal_no_windowid"]
    sibs = sorted(int(p) for p in os.listdir("/proc") if p.isdigit() and proc_ppid(int(p)) == term
                  and _windowid(int(p)) == win)
    _run(["xdotool", "windowactivate", "--sync", win], timeout=3)
    idx = sibs.index(shell) if shell in sibs else -1
    if len(sibs) > 1 and 0 <= idx < 9:
        _run(["xdotool", "key", "--clearmodifiers", f"alt+{idx + 1}"], timeout=3)
        return texts["terminal_opened_tab"].format(n=idx + 1)
    return texts["terminal_opened"]


def activate_window(window_id):
    """Linux: raise an X window by id (from a notification click)."""
    if window_id and not IS_MAC:
        _run(["xdotool", "windowactivate", str(window_id)], timeout=3)


def frontmost():
    """Opaque handle of the currently focused window/app (to give focus back later)."""
    if IS_MAC:
        return _run(["osascript", "-e", 'tell application "System Events" to get name of first application '
                     'process whose frontmost is true'], timeout=2).strip() or None
    return _run(["xdotool", "getactivewindow"], timeout=1).strip() or None


def restore_front(handle):
    if not handle:
        return
    if IS_MAC:
        subprocess.Popen(["osascript", "-e", f"tell application {_as(handle)} to activate"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdotool", "windowactivate", handle], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def clipboard_png(path):
    """macOS: writes the clipboard image to `path` as PNG. True on success."""
    if not IS_MAC:
        return False
    script = (f'set f to open for access (POSIX file {_as(path)}) with write permission\n'
              'try\n write (the clipboard as «class PNGf») to f\n close access f\n return "ok"\n'
              'on error\n close access f\n return "none"\nend try')
    ok = _run(["osascript", "-e", script], timeout=5).strip() == "ok"
    if not ok or not os.path.exists(path) or not os.path.getsize(path):
        try:
            os.remove(path)
        except OSError:
            pass
        return False
    return True

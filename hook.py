#!/usr/bin/env python3
"""Claude Code hook -> claude-board daemon.

If the daemon is down or slow it stays silent (exit 0) and never blocks the session.
On SessionStart / UserPromptSubmit the goal text returned by the daemon is printed (it lands in Claude's context).
"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

try:
    import cbconfig
    import osutil
    PORT = cbconfig.PORT
except Exception:  # never break a Claude session because of the board
    osutil = cbconfig = None
    PORT = os.environ.get("CB_PORT", "7477")

URL = f"http://127.0.0.1:{PORT}/event"


def claude_pid():
    """PID of the 'claude' process that ran this hook (the /bin/sh in between exits quickly)."""
    if osutil is None:
        return None
    try:
        return osutil.find_claude_ancestor(os.getppid())
    except Exception:
        return None


def main():
    try:
        ev = json.load(sys.stdin)
    except ValueError:
        return
    ev["cb_window_id"] = os.environ.get("WINDOWID")
    ev["cb_tmux_pane"] = os.environ.get("TMUX_PANE") if os.environ.get("TMUX") else None
    ev["cb_task_id"] = os.environ.get("CB_TASK_ID") or None
    ev["cb_role"] = os.environ.get("CB_SESSION_ROLE")
    ev["cb_pid"] = claude_pid()
    req = urllib.request.Request(URL, data=json.dumps(ev).encode(), headers={"Content-Type": "application/json"})
    try:
        opener = cbconfig.LOCAL if cbconfig else urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=2) as r:  # settings.json gives the hook 3 s
            out = json.loads(r.read() or b"{}")
    except Exception as e:
        if os.environ.get("CB_HOOK_DEBUG"):
            print(f"claude-board hook: {e!r}", file=sys.stderr)
        return
    ctx = out.get("context")
    if ctx and ev.get("hook_event_name") in ("SessionStart", "UserPromptSubmit"):
        print(ctx)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

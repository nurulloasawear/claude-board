"""claude-board settings: one place for paths, language, user name and model choices.

Order (later wins): built-in defaults -> ~/.config/claude-board/config.env -> environment variables.
config.env is plain KEY=VALUE lines (# comments allowed), e.g.

    CB_LANG=uz
    CB_USER_NAME=Alex
    CB_TASK_BUDGET_USD=20

Extra instructions appended to every board-started Claude session (manager and workers) live in
~/.config/claude-board/extra_prompt.md (optional). Put team/repo specific rules there, not in the code.
"""
import os
import shutil
import sys
import urllib.request

HOME = os.path.expanduser("~")
CONFIG_DIR = os.environ.get("CB_CONFIG_DIR") or os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "claude-board")
CONFIG_ENV = os.path.join(CONFIG_DIR, "config.env")
EXTRA_PROMPT = os.path.join(CONFIG_DIR, "extra_prompt.md")
DEFAULT_DATA = os.path.join(HOME, ".claude", "claude-board")
LEGACY_DATA = os.path.join(HOME, ".claude", "ozb", "claude-board")  # before the open source release
LANGS = ("en", "uz")


def _read_env_file(path):
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                out[k.strip()] = v
    except OSError:
        pass
    return out


_FILE = _read_env_file(CONFIG_ENV)


def get(key, default=None):
    v = os.environ.get(key)
    if v is None or v == "":
        v = _FILE.get(key)
    return default if v is None or v == "" else v


PORT = int(get("CB_PORT", "7477"))
LANG = get("CB_LANG", "en") if get("CB_LANG", "en") in LANGS else "en"
USER_NAME = get("CB_USER_NAME", "User")
MANAGER_MODEL = get("CB_MANAGER_MODEL", "claude-fable-5-2")
WORKER_MODEL = get("CB_WORKER_MODEL", "claude-opus-5-5")
SMALL_MODEL = get("CB_SMALL_MODEL", "claude-sonnet-5-5")
# Models offered as "manager" when a task is created (UI select shows the same list, in this order)
MANAGER_MODELS = tuple(m.strip() for m in get("CB_MANAGER_MODELS", "claude-fable-5-2,claude-opus-5-5").split(",")
                       if m.strip())
TASK_BUDGET_USD = float(get("CB_TASK_BUDGET_USD", "15"))
DEFAULT_CWD = os.path.expanduser(get("CB_DEFAULT_CWD", "~"))


def extra_prompt():
    """Optional user rules for board sessions (read on every turn, so edits apply without a restart)."""
    try:
        with open(EXTRA_PROMPT, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


# Requests to our own daemon must never go through a system proxy: macOS Python reads the system proxy
# settings (curl does not), and a proxy for 127.0.0.1 made hook calls time out.
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _daemon_up(port):
    try:
        with LOCAL.open(f"http://127.0.0.1:{port}/health", timeout=0.7):
            return True
    except Exception:
        return False


def data_dir():
    """Where board.db, logs and pid files live. CB_DATA overrides.

    One-time migration: an older install kept data in ~/.claude/ozb/claude-board. If only that exists it is
    moved to ~/.claude/claude-board - but never while a daemon is running from it (pid files and the open
    SQLite file would be pulled out from under it). In that case the old path keeps being used until restart.
    """
    explicit = get("CB_DATA")
    if explicit:
        return os.path.expanduser(explicit)
    if os.path.isdir(DEFAULT_DATA) or not os.path.isdir(LEGACY_DATA):
        return DEFAULT_DATA
    if _daemon_up(PORT):
        return LEGACY_DATA
    try:
        os.makedirs(os.path.dirname(DEFAULT_DATA), exist_ok=True)
        shutil.move(LEGACY_DATA, DEFAULT_DATA)
        return DEFAULT_DATA
    except OSError:
        return LEGACY_DATA


def model_label(model):
    """'claude-fable-5-2' -> 'Fable' (UI label)."""
    parts = (model or "").split("-")
    return parts[1].capitalize() if len(parts) > 1 and parts[0] == "claude" else (model or "?")


if __name__ == "__main__":
    # used by the shell launcher: `python3 cbconfig.py data-dir`
    if sys.argv[1:] == ["data-dir"]:
        print(data_dir())
    elif sys.argv[1:] == ["port"]:
        print(PORT)
    else:
        sys.exit("usage: cbconfig.py data-dir|port")

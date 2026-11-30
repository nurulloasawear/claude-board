#!/usr/bin/env bash
# claude-board installer (macOS and Linux). Safe to run again: it only adds what is missing.
#
#   ./install.sh                      install (asks for language and name if run in a terminal)
#   ./install.sh --lang uz --name Ali --autostart --yes
#   ./install.sh --uninstall          remove links, hooks and autostart (your data and config stay)
#
# What it does:
#   1. checks python3 (3.9+), claude, tmux, curl, git (gh is optional: PR badges)
#   2. widget runtime: macOS -> venv with pywebview; Linux -> uses system GTK/WebKit2 if present, else pywebview
#   3. links claude-board, cb, cbctl, cb-watch into ~/.local/bin
#   4. writes ~/.config/claude-board/config.env (language, your name) if it does not exist
#   5. adds the claude-board hook to ~/.claude/settings.json (a backup is written first)
#   6. --autostart: start the board at login (LaunchAgent on macOS, ~/.config/autostart on Linux)
# Works with the stock macOS bash 3.2.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd -P)"
BIN="$HOME/.local/bin"
CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/claude-board"
VENV="${CB_VENV:-$HOME/.local/share/claude-board/venv}"
SETTINGS="$HOME/.claude/settings.json"
PYWEBVIEW="pywebview==6.2.1"
TOOLS="claude-board cb cbctl cb-watch"
OS="$(uname)"
LANG_ARG="" NAME_ARG="" YES=0 AUTOSTART=0 UNINSTALL=0 HOOKS=1 WEBVIEW=0

say()  { printf '\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  ok    %s\n' "$*"; }
warn() { printf '  WARN  %s\n' "$*" >&2; }
die()  { printf '  ERROR %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --lang) LANG_ARG="${2:-}"; shift 2 ;;
    --name) NAME_ARG="${2:-}"; shift 2 ;;
    --yes|-y) YES=1; shift ;;
    --autostart) AUTOSTART=1; shift ;;
    --no-hooks) HOOKS=0; shift ;;
    --webview) WEBVIEW=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

# ---------------------------------------------------------------- hooks (JSON edit in python, with backup)
hooks() {  # hooks add|remove
  python3 - "$1" "$SETTINGS" "$DIR/hook.py" <<'PY'
import json, os, shutil, sys, time
action, path, hook = sys.argv[1:4]
EVENTS = ["SessionStart", "UserPromptSubmit", "Stop", "Notification", "SessionEnd", "PreToolUse", "PostToolUse"]
cmd = 'python3 "%s"' % hook
try:
    with open(path) as f:
        data = json.load(f)
except FileNotFoundError:
    data = {}
except ValueError as e:
    sys.exit("  ERROR %s is not valid JSON (%s) - fix it first, nothing was changed" % (path, e))
def ours(h):
    c = (h or {}).get("command", "")
    return "hook.py" in c and ("claude-board" in c or hook in c)
groups = data.setdefault("hooks", {})
changed = 0
for ev in EVENTS:
    lst = groups.setdefault(ev, [])
    has = any(ours(h) for g in lst for h in g.get("hooks", []))
    if action == "add" and not has:
        lst.append({"hooks": [{"type": "command", "command": cmd, "timeout": 3}]})
        changed += 1
    elif action == "remove" and has:
        for g in lst:
            g["hooks"] = [h for h in g.get("hooks", []) if not ours(h)]
        groups[ev] = [g for g in lst if g.get("hooks")]
        changed += 1
    if not groups.get(ev):
        groups.pop(ev, None)
if not changed:
    print("  ok    hooks already %s" % ("present" if action == "add" else "absent"))
    sys.exit(0)
os.makedirs(os.path.dirname(path), exist_ok=True)
if os.path.exists(path):
    bak = "%s.bak-claude-board-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(path, bak)
    print("  ok    backup: " + bak)
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(data, f, indent=2, ensure_ascii=False)
    f.write("\n")
os.replace(tmp, path)
print("  ok    hooks %s for %d events in %s" % ("added" if action == "add" else "removed", changed, path))
PY
}

autostart_paths() {
  PLIST="$HOME/Library/LaunchAgents/io.github.claude-board.plist"
  DESKTOP="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/claude-board.desktop"
}

# ---------------------------------------------------------------- uninstall
if [ $UNINSTALL = 1 ]; then
  say "Uninstalling claude-board (data in ~/.claude/claude-board and config in $CFG_DIR are kept)"
  [ -x "$DIR/claude-board" ] && "$DIR/claude-board" stop >/dev/null 2>&1 || true
  for t in $TOOLS; do
    if [ -L "$BIN/$t" ] && [ "$(readlink "$BIN/$t")" = "$DIR/$t" ]; then rm -f "$BIN/$t"; ok "removed $BIN/$t"; fi
  done
  [ -f "$SETTINGS" ] && hooks remove
  autostart_paths
  if [ -f "$PLIST" ]; then launchctl unload "$PLIST" 2>/dev/null || true; rm -f "$PLIST"; ok "removed $PLIST"; fi
  if [ -f "$DESKTOP" ] && grep -q -e "$DIR" -e claude-board "$DESKTOP"; then rm -f "$DESKTOP"; ok "removed $DESKTOP"; fi
  say "Done."
  exit 0
fi

# ---------------------------------------------------------------- 1. requirements
say "1/6 Checking requirements ($OS)"
command -v python3 >/dev/null || die "python3 not found (macOS: xcode-select --install, or brew install python)"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "python3 >= 3.9 needed, found $(python3 -V 2>&1)"
ok "$(python3 -V 2>&1)"
missing=""
for c in claude tmux curl git; do
  if command -v "$c" >/dev/null; then ok "$c"; else missing="$missing $c"; fi
done
command -v gh >/dev/null && ok "gh (PR badges)" || warn "gh not found - PR / CI badges stay empty (optional)"
if [ -n "$missing" ]; then
  if [ "$OS" = Darwin ]; then
    hint="brew install$(echo "$missing" | sed 's/ claude//')"
  else
    hint="sudo apt-get install -y$(echo "$missing" | sed 's/ claude//')"
  fi
  case "$missing" in *claude*) warn "claude CLI not found: https://docs.claude.com/en/docs/claude-code" ;; esac
  if [ "$OS" = Darwin ] && [ $YES = 1 ] && command -v brew >/dev/null && [ "$hint" != "brew install" ]; then
    say "   running: $hint"; $hint
  else
    [ "$hint" != "brew install" ] && [ "$hint" != "sudo apt-get install -y" ] && warn "missing:$missing -> $hint"
  fi
fi

# ---------------------------------------------------------------- 2. widget runtime
say "2/6 Widget runtime"
need_venv=0
if [ "$OS" = Darwin ] || [ $WEBVIEW = 1 ]; then
  need_venv=1
elif python3 -c 'import gi; gi.require_version("Gtk","3.0"); gi.require_version("WebKit2","4.1"); gi.require_version("GdkX11","3.0"); from gi.repository import Gtk, WebKit2, GdkX11' 2>/dev/null; then
  ok "GTK + WebKit2GTK found (X11 widget)"
  for c in xdotool notify-send x-terminal-emulator; do
    command -v $c >/dev/null && ok "$c" || warn "$c not found (sudo apt-get install -y xdotool libnotify-bin) - focusing windows / notifications are limited"
  done
else
  warn "GTK/WebKit2GTK not found - using pywebview (for the X11 widget: sudo apt-get install -y python3-gi gir1.2-webkit2-4.1)"
  need_venv=1
fi
if [ $need_venv = 1 ]; then
  if [ ! -x "$VENV/bin/python3" ]; then
    flags=""; [ "$OS" != Darwin ] && flags="--system-site-packages"
    python3 -m venv $flags "$VENV" || die "could not create $VENV"
  fi
  "$VENV/bin/python3" -m pip install -q -U pip setuptools wheel  # proxy_tools (pywebview dep) builds from sdist
  "$VENV/bin/python3" -m pip install -q "$PYWEBVIEW" || die "pip install $PYWEBVIEW failed"
  "$VENV/bin/python3" -c 'import webview' && ok "pywebview in $VENV"
fi

# ---------------------------------------------------------------- 3. commands
say "3/6 Commands -> $BIN"
mkdir -p "$BIN"
chmod +x "$DIR/claude-board" "$DIR/cb" "$DIR/cbctl" "$DIR/cb-watch" "$DIR/boardd.py" "$DIR/board.py" "$DIR/hook.py"
for t in $TOOLS; do
  if [ -e "$BIN/$t" ] && [ ! -L "$BIN/$t" ]; then warn "$BIN/$t exists and is not a link - left alone"; continue; fi
  ln -sfn "$DIR/$t" "$BIN/$t"; ok "$t"
done
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) rc="$HOME/.bashrc"; [ "${SHELL##*/}" = zsh ] && rc="$HOME/.zprofile"
     warn "$BIN is not on PATH. Add it:  echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> $rc" ;;
esac

# ---------------------------------------------------------------- 4. config
say "4/6 Config -> $CFG_DIR"
mkdir -p "$CFG_DIR"
if [ -f "$CFG_DIR/config.env" ]; then
  ok "config.env exists - not touched"
else
  lang="$LANG_ARG"; name="$NAME_ARG"
  if [ -t 0 ] && [ $YES = 0 ]; then
    [ -z "$lang" ] && { printf '  UI and prompt language [en/uz] (en): '; read -r lang || true; }
    [ -z "$name" ] && { printf '  Your name (used in prompts, e.g. "Alex: ...") (%s): ' "${USER:-User}"; read -r name || true; }
  fi
  case "$lang" in uz) ;; *) lang=en ;; esac
  name="${name:-${USER:-User}}"
  name="$(printf '%s' "$name" | tr -d '\n\r"')"
  cat >"$CFG_DIR/config.env" <<EOF
# claude-board settings. Environment variables with the same name override these.
CB_LANG=$lang
CB_USER_NAME=$name
# CB_MANAGER_MODEL=claude-fable-5-2
# CB_WORKER_MODEL=claude-opus-5-5
# CB_SMALL_MODEL=claude-sonnet-5-5
# CB_MANAGER_MODELS=claude-fable-5-2,claude-opus-5-5
# CB_TASK_BUDGET_USD=15
# CB_DEFAULT_CWD=~
# CB_PORT=7477
# CB_TERMINAL=iterm            (macOS: Terminal.app is the default)
EOF
  ok "config.env (CB_LANG=$lang, CB_USER_NAME=$name)"
fi
[ -f "$CFG_DIR/extra_prompt.md" ] && ok "extra_prompt.md found (added to every board session)" \
  || ok "optional: put team rules for board sessions in $CFG_DIR/extra_prompt.md"

# ---------------------------------------------------------------- 5. hooks
say "5/6 Claude Code hooks"
if [ $HOOKS = 1 ]; then hooks add; else ok "skipped (--no-hooks)"; fi

# ---------------------------------------------------------------- 6. autostart
say "6/6 Autostart"
autostart_paths
if [ $AUTOSTART = 1 ]; then
  if [ "$OS" = Darwin ]; then
    mkdir -p "$(dirname "$PLIST")"
    # launchd starts with a minimal PATH: keep the current one so `claude`, `tmux` and `gh` are found
    cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>io.github.claude-board</string>
  <key>ProgramArguments</key><array><string>$DIR/claude-board</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$BIN:$PATH</string></dict>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>/tmp/claude-board-launchd.log</string>
  <key>StandardErrorPath</key><string>/tmp/claude-board-launchd.log</string>
</dict></plist>
EOF
    launchctl unload "$PLIST" 2>/dev/null || true
    launchctl load "$PLIST" && ok "LaunchAgent $PLIST"
  else
    mkdir -p "$(dirname "$DESKTOP")"
    printf '[Desktop Entry]\nType=Application\nName=claude-board\nComment=Board for Claude Code sessions\nExec=%s\nX-GNOME-Autostart-enabled=true\n' \
      "$BIN/claude-board" >"$DESKTOP"
    ok "$DESKTOP"
  fi
else
  ok "skipped (add --autostart to start the board at login)"
fi

say "Done. Start it now:  claude-board        (status: claude-board status)"
if [ "$OS" = Darwin ]; then
  echo "  Global hotkey: Shortcuts app -> New Shortcut -> 'Run Shell Script': $BIN/claude-board toggle"
  echo "                 -> Shortcut details -> Add Keyboard Shortcut (e.g. Ctrl+Option+B)."
  echo "  First use: macOS asks to allow controlling Terminal (opening sessions) - press OK."
else
  echo "  Global hotkey: Settings -> Keyboard -> Custom shortcut, command: $BIN/claude-board toggle"
fi
echo "  Start Claude through the board: cb   (claude inside tmux, so the board can type into it)"

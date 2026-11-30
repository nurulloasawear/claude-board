# claude-board

A small always-on-top board for [Claude Code](https://docs.claude.com/en/docs/claude-code) on macOS and Linux.

- **Capsule in the screen corner**: every running Claude session, its progress ring and a badge when Claude waits for you.
- **Manager + workers**: type a goal, a manager model (Fable or Opus) splits it into parts and starts worker
  sessions (Opus for big parts, Sonnet for small ones). You approve the plan or start right away.
- **Answer from the board**: questions from any session show up as cards with option buttons; your answer is
  typed into that session (via tmux).
- **Git / PR badges** per session: branch, uncommitted files, unpushed commits, PR state, CI, review.
- **Power loss safe**: interrupted sessions are marked, one click resumes them where they stopped.
- **English and Uzbek** UI and prompts (`CB_LANG=en|uz`).

Everything runs locally: a daemon on `127.0.0.1:7477` (SQLite in `~/.claude/claude-board`), Claude Code hooks
that report session events to it, and a widget window.

## Install

Requirements: Python 3.9+, the `claude` CLI, `tmux`, `curl`, `git`. Optional: `gh` (PR badges).

```bash
git clone https://github.com/nurulloasawear/claude-board.git
cd claude-board
./install.sh            # asks for language and your name; add --autostart to start at login
claude-board            # start daemon + widget
```

macOS: `brew install tmux` first (or run `./install.sh --yes`). The installer creates a venv with
[pywebview](https://pywebview.flowrl.com/) for the widget. The first time the board opens a session, macOS asks
to allow controlling Terminal - press OK. iTerm2: set `CB_TERMINAL=iterm` in the config.

Linux (X11): the widget uses GTK + WebKit2GTK when available
(`sudo apt-get install -y python3-gi gir1.2-webkit2-4.1 xdotool libnotify-bin tmux`), otherwise pywebview.

The installer adds one hook command to `~/.claude/settings.json` (a backup is written first), links
`claude-board`, `cb`, `cbctl`, `cb-watch` into `~/.local/bin` and writes `~/.config/claude-board/config.env`.
`./install.sh --uninstall` removes links, hooks and autostart; your data and config stay.

## Use

| Command | What it does |
|---|---|
| `claude-board` | start daemon + widget (`stop`, `restart`, `restart-ui`, `toggle`, `status`) |
| `cb` | start `claude` inside tmux so the board can type into it (`cb --task <id>` attaches it to a task) |
| `cbctl status` / `cbctl send <id> <text>` | used by the manager session, handy for you too |
| `cb-watch <session-id>` | read-only live view of a running worker |

Global hotkey (open the panel and focus the input): bind `claude-board toggle` -
macOS: Shortcuts app -> Run Shell Script -> add a keyboard shortcut; Linux: Settings -> Keyboard -> Custom shortcut.

Without the widget the same UI works in a browser: `http://127.0.0.1:7477/ui`.

## Configure

`~/.config/claude-board/config.env` (environment variables with the same name win):

| Key | Default | |
|---|---|---|
| `CB_LANG` | `en` | `en` or `uz` |
| `CB_USER_NAME` | `$USER` | how prompts call you |
| `CB_MANAGER_MODEL` / `CB_MANAGER_MODELS` | `claude-fable-5-2` / `claude-fable-5-2,claude-opus-5-5` | manager model and the list in the UI |
| `CB_WORKER_MODEL` / `CB_SMALL_MODEL` | `claude-opus-5-5` / `claude-sonnet-5-5` | big / small parts |
| `CB_TASK_BUDGET_USD` | `15` | per task; when used up the board asks before spending more |
| `CB_DEFAULT_CWD` | `~` | manager working directory |
| `CB_PORT` | `7477` | |
| `CB_TERMINAL` | system default | macOS: `iterm`; Linux: a template like `kitty --title {title} bash -lc {cmd}` |
| `CB_DATA` | `~/.claude/claude-board` | |

Team or repo rules for every board-started session go into `~/.config/claude-board/extra_prompt.md`.

## Cost and safety

Workers run `claude -p --permission-mode auto`: they edit files and run commands in the folder from the plan
without asking. Read the plan before pressing Start, and keep the budget sane.
The daemon only accepts requests from local tools: requests from web pages (`Origin`) or a foreign `Host` are
rejected, so a website can not start sessions through it.

## Develop

```bash
tests/run_all.sh     # unit + daemon (tmux) + UI in headless Chrome (uz and en)
```

Files: `boardd.py` daemon, `hook.py` Claude Code hook, `board.py` widget (`board_gtk.py` Linux, `board_webview.py`
macOS), `ui.html` the whole UI, `osutil.py` OS specifics, `i18n.py` texts, `cbconfig.py` settings.
Some code comments are still in Uzbek.

## License

MIT

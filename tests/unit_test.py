"""Unit tests for the portable parts: config, i18n, markers, process helpers (incl. the macOS `ps` code paths,
exercised on Linux too because procps `ps` understands the same flags), opener and the widget host.
Run: python3 tests/unit_test.py   (no network, no real Claude, no GUI)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="cb-unit-")
os.makedirs(TMP + "/cfg")
with open(TMP + "/cfg/config.env", "w") as f:
    f.write("# comment\nCB_LANG=en\nCB_USER_NAME='Alex'\nCB_TASK_BUDGET_USD=7\nCB_PORT=7498\nBROKEN LINE\n")
os.environ.update(CB_CONFIG_DIR=TMP + "/cfg", CB_DATA=TMP + "/data")
for k in ("CB_LANG", "CB_USER_NAME", "CB_TASK_BUDGET_USD", "CB_PORT"):
    os.environ.pop(k, None)

import cbconfig  # noqa: E402
import i18n  # noqa: E402
import osutil  # noqa: E402
import boardd as B  # noqa: E402
import opener  # noqa: E402
import host  # noqa: E402
import gitinfo  # noqa: E402


class Config(unittest.TestCase):
    def test_env_file(self):
        self.assertEqual(cbconfig.LANG, "en")
        self.assertEqual(cbconfig.USER_NAME, "Alex")  # quotes stripped
        self.assertEqual(cbconfig.TASK_BUDGET_USD, 7.0)
        self.assertEqual(cbconfig.PORT, 7498)

    def test_env_overrides_file(self):
        with mock.patch.dict(os.environ, {"CB_USER_NAME": "Env"}):
            self.assertEqual(cbconfig.get("CB_USER_NAME"), "Env")
        self.assertEqual(cbconfig.get("NOPE", "d"), "d")

    def test_model_label(self):
        self.assertEqual(cbconfig.model_label("claude-fable-5-2"), "Fable")
        self.assertEqual(cbconfig.model_label("claude-opus-5-5"), "Opus")
        self.assertEqual(cbconfig.model_label("gpt-x"), "gpt-x")

    def test_extra_prompt(self):
        self.assertEqual(cbconfig.extra_prompt(), "")
        with open(cbconfig.EXTRA_PROMPT, "w") as f:
            f.write("  Always run tests.\n")
        try:
            self.assertEqual(cbconfig.extra_prompt(), "Always run tests.")
            self.assertIn("Always run tests.", B.system_append("ROLE"))
            self.assertTrue(B.system_append("ROLE").endswith("ROLE"))
        finally:
            os.remove(cbconfig.EXTRA_PROMPT)

    def test_data_dir_migration(self):
        home = tempfile.mkdtemp(prefix="cb-home-")
        legacy = os.path.join(home, ".claude/ozb/claude-board")
        new = os.path.join(home, ".claude/claude-board")
        os.makedirs(legacy)
        open(os.path.join(legacy, "board.db"), "w").close()
        with mock.patch.object(cbconfig, "LEGACY_DATA", legacy), mock.patch.object(cbconfig, "DEFAULT_DATA", new), \
                mock.patch.dict(os.environ, {"CB_DATA": ""}):
            with mock.patch.object(cbconfig, "_daemon_up", return_value=True):
                self.assertEqual(cbconfig.data_dir(), legacy, "running daemon: never move its data")
                self.assertTrue(os.path.isdir(legacy))
            with mock.patch.object(cbconfig, "_daemon_up", return_value=False):
                self.assertEqual(cbconfig.data_dir(), new)
                self.assertTrue(os.path.exists(os.path.join(new, "board.db")))
                self.assertFalse(os.path.exists(legacy))
                self.assertEqual(cbconfig.data_dir(), new, "second call: no-op")
        shutil.rmtree(home)


class I18n(unittest.TestCase):
    def test_same_keys(self):
        self.assertEqual(set(i18n.S["en"]), set(i18n.S["uz"]))

    def test_every_text_formats(self):
        kw = dict(user="U", title="T", fast="yes", task="t", part="p", prompt="x", id="i", state="s", q="q",
                  last="l", cwd="c", lp="lp", ctx="ctx", text="tx", budget=1.0, step=2.0, e="E", n=3, t="tt", sid="s")
        for lang in i18n.S:
            for key in i18n.S[lang]:
                out = i18n.t(key, lang=lang, **kw)
                self.assertNotIn("{user}", out, (lang, key))

    def test_no_personal_names(self):
        blob = json.dumps(i18n.S, ensure_ascii=False)
        for word in ("Nurullo", "OZB", "ozb-", "/home/"):
            self.assertNotIn(word, blob)

    def test_manager_prompt_keeps_json_braces(self):
        self.assertIn('{"summary"', i18n.t("manager_system", lang="en"))
        self.assertIn('{"summary"', i18n.t("manager_system", lang="uz"))


class Markers(unittest.TestCase):
    def test_both_languages(self):
        self.assertEqual(B.parse_markers("x\nQUESTION: Deploy? | OPTIONS: a; b\nPROGRESS: 40"), ("Deploy? | OPTIONS: a; b", 40))
        self.assertEqual(B.parse_markers("SAVOL: Ha? | VARIANTLAR: a\nPROGRESS: 140"), ("Ha? | VARIANTLAR: a", 100))
        self.assertEqual(B.parse_markers("nothing"), (None, None))

    def test_user_text(self):
        p = i18n.t("worker_state_prefix", ctx="ctx", text="hello")
        self.assertTrue(p.endswith("\nAlex: hello"))
        self.assertEqual(B.user_text(p), "hello")
        self.assertEqual(B.user_text(B.resume_prompt("x")), i18n.t("resume_label"))

    def test_original_prompt_both_languages_no_nesting(self):
        en = B.resume_prompt("do X") + "\n\n" + i18n.t("journal") + "\nfiles"
        self.assertEqual(B.original_prompt(en), "do X")
        uz = (i18n.t("resume_prompt", lang="uz") + "\n\n" + i18n.t("resume_task", lang="uz") + "\n" + en
              + "\n\n" + i18n.t("journal", lang="uz") + "\nf")
        self.assertEqual(B.original_prompt(uz), "do X", "uz resume wrapping an en resume unwraps to the task")
        self.assertEqual(B.original_prompt(i18n.t("resume_prompt")), "")
        self.assertEqual(B.original_prompt("plain"), "plain")


class UiConfig(unittest.TestCase):
    def test_served_ui_has_config_and_is_safe(self):
        with mock.patch.object(cbconfig, "USER_NAME", "</script><b>x"):
            cfg = B.ui_config()
        self.assertTrue(cfg.startswith("window.CB_CONFIG = "))
        self.assertNotIn("</script>", cfg)
        data = json.loads(cfg[len("window.CB_CONFIG = "):-1])
        self.assertEqual(data["lang"], "en")
        self.assertEqual([m["label"] for m in data["managers"]], ["Fable", "Opus"])
        with open(os.path.join(ROOT, "ui.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertEqual(html.count("/*__CB_CONFIG__*/"), 1)

    def test_http_ui(self):
        os.makedirs(TMP + "/data/logs", exist_ok=True)
        B.DATA, B.DB, B.LOGS = TMP + "/data", TMP + "/data/board.db", TMP + "/data/logs"
        B.init_db()
        srv = B.ThreadingHTTPServer(("127.0.0.1", 0), B.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            body = urllib.request.urlopen(f"http://127.0.0.1:{port}/ui", timeout=3).read().decode()
            self.assertIn('window.CB_CONFIG = {"lang": "en"', body)
            st = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/state", timeout=3).read())
            self.assertEqual(st["tasks"], [])
            req = urllib.request.Request(f"http://127.0.0.1:{port}/task", b'{"title": " "}', method="POST")
            try:
                urllib.request.urlopen(req, timeout=3)
                self.fail("empty title accepted")
            except urllib.error.HTTPError as e:
                self.assertEqual(json.loads(e.read())["error"], "title is empty")
            # CSRF / DNS rebinding: a web page must not be able to create tasks
            for hdr in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Host": f"evil.example:{port}"}):
                req = urllib.request.Request(f"http://127.0.0.1:{port}/task", b'{"title": "rm -rf"}', hdr, method="POST")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req, timeout=3)
                self.assertEqual(cm.exception.code, 403, hdr)
            req = urllib.request.Request(f"http://127.0.0.1:{port}/state", headers={"Host": "attacker.test"})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req, timeout=3)
            self.assertEqual(cm.exception.code, 403)
            ok = urllib.request.Request(f"http://127.0.0.1:{port}/focus/clear", b"{}",
                                        {"Origin": f"http://127.0.0.1:{port}"}, method="POST")
            self.assertEqual(urllib.request.urlopen(ok, timeout=3).status, 200, "the board UI itself is allowed")
            self.assertEqual(B.state()["tasks"], [], "no task was created by the forbidden requests")
        finally:
            srv.shutdown()


class Procs(unittest.TestCase):
    def setUp(self):
        # a script named `claude`: `exec -a` does not survive the macOS Python re-exec (and uutils sleep rejects it)
        fake = os.path.join(TMP, "fakebin", "claude")
        os.makedirs(os.path.dirname(fake), exist_ok=True)
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nwhile :; do sleep 1; done\n")
        os.chmod(fake, 0o755)
        self.fake = fake
        self.child = subprocess.Popen(["/bin/sh", fake, "--resume", "abc-123"],
                                      env=dict(os.environ, CB_MARK="1"))
        time.sleep(0.3)

    def tearDown(self):
        self.child.kill()
        self.child.wait()

    def _both(self, fn):
        """Run fn with the /proc implementation and with the macOS (ps based) implementation."""
        out = [fn()]
        with mock.patch.object(osutil, "HAS_PROC", False):
            out.append(fn())
        return out

    def test_argv_alive_resumed(self):
        pid = self.child.pid
        for argv in self._both(lambda: osutil.proc_argv(pid)):
            self.assertTrue(osutil.is_claude(argv), argv)
            self.assertIn("--resume", argv)
        self.assertEqual(self._both(lambda: osutil.claude_alive(pid)), [True, True])
        self.assertEqual(self._both(lambda: osutil.claude_alive(999999)), [False, False])
        for pids in self._both(lambda: osutil.resumed_pids("abc-123")):
            self.assertIn(pid, pids)

    def test_ppid_comm_env(self):
        pid = self.child.pid
        self.assertEqual(self._both(lambda: osutil.proc_ppid(pid)), [os.getpid(), os.getpid()])
        self.assertEqual(self._both(lambda: osutil.proc_ppid(999999)), [-1, -1])
        self.assertEqual(osutil.proc_env(pid).get(b"CB_MARK"), b"1")
        tree = {50: ("sh", 40), 40: ("claude", 1), 30: ("sh", 1)}
        with mock.patch.object(osutil, "proc_comm", side_effect=lambda p: tree.get(p, ("", -1))[0]), \
                mock.patch.object(osutil, "proc_ppid", side_effect=lambda p: tree.get(p, ("", -1))[1]):
            self.assertEqual(osutil.find_claude_ancestor(50), 40)
            self.assertIsNone(osutil.find_claude_ancestor(30))

    def test_kill_group_only_ours(self):
        other = subprocess.Popen(["sleep", "30"], start_new_session=True)
        try:
            B.kill_group(other.pid, "abc")
            time.sleep(0.2)
            self.assertIsNone(other.poll(), "a non-claude process must never be killed")
        finally:
            other.kill()
            other.wait()


class MacPaths(unittest.TestCase):
    """macOS branches with osascript mocked: the scripts must be built right and quoting must be safe."""

    def test_notify_and_terminal(self):
        calls = []
        with mock.patch.object(osutil, "IS_MAC", True), \
                mock.patch.object(osutil, "_run", side_effect=lambda a, **k: calls.append(a) or ""), \
                mock.patch.object(osutil.subprocess, "Popen", side_effect=lambda a, **k: calls.append(a)):
            self.assertFalse(osutil.notify('Ti"tle', "body\\x", "Open"))
            osutil.open_terminal("t", "cd '/a b' && claude --resume x")
            osutil.open_url("https://github.com/a/b/pull/1")
        self.assertEqual(calls[0][:2], ["osascript", "-e"])
        self.assertIn('with title "Ti\\"tle"', calls[0][2])
        self.assertIn('"body\\\\x"', calls[0][2])
        self.assertIn('tell application "Terminal"', calls[1][2])
        self.assertIn("cd '/a b' && claude --resume x", calls[1][2])
        self.assertEqual(calls[2], ["open", "https://github.com/a/b/pull/1"])

    def test_focus_by_tty(self):
        outs = iter(["ttys004\n", "ok\n"])
        seen = []
        with mock.patch.object(osutil, "IS_MAC", True), \
                mock.patch.object(osutil, "_run", side_effect=lambda a, **k: seen.append(a) or next(outs)):
            msg = osutil.focus_pid(123, {"terminal_opened": "OK", "terminal_not_found": "NF"})
        self.assertEqual(msg, "OK")
        self.assertIn('"/dev/ttys004"', seen[1][2])
        with mock.patch.object(osutil, "IS_MAC", True), mock.patch.object(osutil, "_run", return_value="??\n"):
            self.assertEqual(osutil.focus_pid(1, {"terminal_opened": "OK", "terminal_not_found": "NF"}), "NF")


class Opener(unittest.TestCase):
    def test_new_window_command(self):
        got = []
        with mock.patch.object(osutil, "open_terminal", side_effect=lambda title, cmd: got.append((title, cmd))), \
                mock.patch.object(opener, "_tmux_has", return_value=False), \
                mock.patch.object(osutil, "resumed_pids", return_value=[]):
            msg = opener.open_session({"id": "abcd1234-x", "role": "manager", "title": "Plan", "cwd": "/tmp/a b"})
            self.assertEqual(msg, i18n.t("opened_new_window"))
            self.assertEqual(got[-1][0], "Plan")
            self.assertIn("tmux new-session -s cbf-abcd1234 bash -lc", got[-1][1])
            self.assertIn("CB_SESSION_ROLE=board", got[-1][1])
            self.assertIn("'/tmp/a b'", subprocess.run(["bash", "-c", "printf %s " + got[-1][1].split("bash -lc ", 1)[1]],
                                                      capture_output=True, text=True).stdout)
            opener.open_session({"id": "abcd1234-x", "role": "worker", "state": "working", "title": "W"})
            self.assertIn("cb-watch", got[-1][1])
        self.assertEqual(opener.open_session({"id": "bad id; rm", "role": "worker"}), i18n.t("bad_session_id"))
        self.assertEqual(opener.open_session({"role": "terminal"}), i18n.t("window_unknown"))


class HostDispatch(unittest.TestCase):
    class Fake(host.Host):
        def __init__(self):
            self.out, self.sizes = [], []

        def js(self, code, ev=None):
            self.out.append(code)

        def set_size(self, w, h, o):
            self.sizes.append((w, h, o))

        def take_focus(self):
            self.out.append("focus")

        def pick_images(self):
            return [os.path.join(ROOT, "tests", "x.png"), __file__]

        def paste_image(self, key):
            self.out.append("paste:" + key)

    def test_messages(self):
        h = self.Fake()
        open(os.path.join(ROOT, "tests", "x.png"), "wb").close()
        try:
            h.handle({"type": "size", "w": 300, "h": 60, "open": False})
            h.handle({"type": "url", "url": "javascript:alert(1)"})
            h.handle({"type": "pick", "key": "task"})
            h.handle({"type": "paste", "key": "s1"})
            with mock.patch.object(opener, "uploads_dir", return_value=TMP + "/up"):
                h.handle({"type": "paste_data", "key": "s1", "data": "data:image/png;base64,iVBORw0KGgo="})
                h.handle({"type": "paste_data", "key": "s1", "data": ""})
        finally:
            os.remove(os.path.join(ROOT, "tests", "x.png"))
        self.assertEqual(h.sizes, [(300, 60, False)])
        joined = "\n".join(h.out)
        self.assertIn(json.dumps(i18n.t("bad_link")), joined)
        self.assertIn("x.png", joined)
        self.assertIn(json.dumps(i18n.t("not_images", n=1)), joined)
        self.assertIn("paste:s1", joined)
        self.assertTrue(any(c.startswith('attached("s1", ["' + TMP + "/up/") for c in h.out))
        self.assertIn('attached("s1", [])', joined)


class Git(unittest.TestCase):
    def test_cd_regex_mac_and_linux(self):
        f = gitinfo._CD_RE.findall
        self.assertEqual(f("cd /Users/ali/code/app && ls"), ["/Users/ali/code/app"])
        self.assertEqual(f("git -C ~/x status"), ["~/x"])
        self.assertEqual(f("cd /home/u/a"), ["/home/u/a"])
        self.assertEqual(f("cd /etc"), [])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)

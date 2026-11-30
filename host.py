"""Messages from ui.html to the widget window - shared by the GTK (Linux) and pywebview (macOS) widgets.

UI -> host messages (JSON):
  {"type": "size", "open": bool, "w": int, "h": int}
  {"type": "open", "session": {...}}     - open / bring to front the Claude window
  {"type": "resume", "session": {...}}   - resume an interrupted terminal session in a window
  {"type": "focus"}                       - global hotkey: take keyboard focus
  {"type": "pick", "key": str}            - image picker; result -> JS attached(key, [paths])
  {"type": "url", "url": "https://github.com/..."}
  {"type": "paste", "key": str}           - clipboard image -> uploads/; result -> attached(...)
  {"type": "paste_data", "key": str, "data": "<base64 png>"}  - image the web view itself read from the clipboard
  {"type": "log", "msg": str}
"""
import base64
import json
import os
import subprocess
import sys

import opener
import osutil
from i18n import t

DEBUG = bool(os.environ.get("CB_DEBUG"))


class Host:
    """Subclass implements: js(code), set_size(w, h, open_), take_focus(), pick_images() -> [paths],
    paste_image(key)."""

    prev_front = None

    def is_focused(self):
        return True

    def flash(self, msg, err=False):
        self.js(f"flash({json.dumps(msg)}{', true' if err else ''})")

    def attach_result(self, key, get):
        try:
            paths = get()
            self.js(f"attached({json.dumps(key)}, {json.dumps(paths)})")
        except Exception as e:  # noqa: BLE001 - any failure must reach the UI, never kill the widget
            self.js(f"attached({json.dumps(key)}, [])")
            self.flash(t("image_failed", e=e), True)

    def handle(self, m):
        typ = m.get("type")
        if DEBUG:
            print("ui:", m, flush=True)
        if typ == "size":
            self.set_size(int(m.get("w") or 0), int(m.get("h") or 0), bool(m.get("open")))
            if not m.get("open") and self.prev_front and self.is_focused():
                # Esc / collapse: give keyboard focus back to where it came from
                osutil.restore_front(self.prev_front)
                self.prev_front = None
        elif typ == "focus":
            self.prev_front = osutil.frontmost()
            self.take_focus()
        elif typ in ("open", "resume"):
            fn = opener.open_session if typ == "open" else opener.resume_terminal
            try:
                msg = fn(m.get("session") or {})
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                msg = t("open_failed" if typ == "open" else "resume_failed", e=e)
            self.flash(msg)
        elif typ == "url":
            url = str(m.get("url") or "")
            if url.startswith("https://github.com/") and not any(c in url for c in " \n\"'"):
                osutil.open_url(url)
                self.flash(t("opened_browser"))
            else:
                self.flash(t("bad_link"), True)
        elif typ == "pick":
            key = str(m.get("key") or "")
            self.attach_result(key, self._picked)
        elif typ == "paste":
            self.paste_image(str(m.get("key") or ""))
        elif typ == "paste_data":
            self.attach_result(str(m.get("key") or ""), lambda: [self._save_b64(m.get("data") or "")])
        elif typ == "log" and DEBUG:
            print("js-log:", m.get("msg"), file=sys.stderr, flush=True)

    def _picked(self):
        paths = self.pick_images() or []
        imgs = [p for p in paths if opener.is_image(p)]
        if len(imgs) < len(paths):
            self.flash(t("not_images", n=len(paths) - len(imgs)), True)
        return imgs

    @staticmethod
    def _save_b64(data):
        raw = base64.b64decode(data.split(",", 1)[-1], validate=False)
        if not raw or len(raw) > 20_000_000:
            raise ValueError(t("no_image"))
        path = opener.new_upload_path()
        with open(path, "wb") as f:
            f.write(raw)
        return path

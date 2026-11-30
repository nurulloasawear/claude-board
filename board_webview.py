"""macOS widget (also the Linux fallback when WebKit2GTK/X11 is not available): pywebview window.

macOS has no X input shape, so here the window itself is resized to the capsule / panel (anchored top-left).
"""
import json
import os
import shutil
import subprocess
import sys
import threading

import webview

import opener
import osutil
from host import Host
from i18n import t

LEFT, TOP = 8, 6
IMAGE_TYPES = ("Images (*.png;*.jpg;*.jpeg;*.gif;*.webp)",)


class Api:
    """Exposed to JS as window.pywebview.api (attributes starting with _ are not exposed)."""

    def __init__(self, board):
        self._board = board

    def post(self, msg):
        try:
            m = json.loads(msg) if isinstance(msg, str) else dict(msg)
        except (ValueError, TypeError):
            return
        # never block the JS bridge thread on a file dialog or osascript
        threading.Thread(target=self._board.handle, args=(m,), daemon=True).start()


class Board(Host):
    def __init__(self, url):
        self.url = url
        self.size = (260, 50)
        self._lock = threading.Lock()
        x, y = LEFT, TOP + (_menu_bar_height() if osutil.IS_MAC else 0)
        self.w = webview.create_window(
            "claude-board", url, js_api=Api(self), width=self.size[0], height=self.size[1], x=x, y=y,
            frameless=True, on_top=True, transparent=True, resizable=True, easy_drag=False,  # resizable=False blocks resize() on GTK
            background_color="#000000", min_size=(100, 30))  # default min (200, 100) would leave a dead area
        self.w.events.loaded += self._on_loaded

    def _on_loaded(self):
        if osutil.IS_MAC:
            _mac_window_setup(self.w)

    # ---- Host interface
    def js(self, code, ev=None):
        try:
            self.w.evaluate_js(code)
        except Exception as e:  # noqa: BLE001 - window may be closing
            if os.environ.get("CB_DEBUG"):
                print("js failed:", e, file=sys.stderr, flush=True)
        return False

    def set_size(self, w, h, _open):
        w, h = max(120, min(w, 580)), max(40, min(h, 940))
        with self._lock:
            if (w, h) == self.size:
                return
            self.size = (w, h)
        self.w.resize(w, h)

    def take_focus(self):
        if osutil.IS_MAC:
            _mac_activate(self.w)
        else:
            self.w.show()

    def pick_images(self):
        res = self.w.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True, file_types=IMAGE_TYPES)
        return list(res or [])

    def paste_image(self, key):
        def get():
            path = opener.new_upload_path()
            if osutil.IS_MAC:
                ok = osutil.clipboard_png(path)
            else:
                ok = _linux_clipboard_png(path)
            if not ok:
                raise ValueError(t("no_image"))
            return [path]
        self.attach_result(key, get)


def _linux_clipboard_png(path):
    for cmd in (["wl-paste", "--type", "image/png"], ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]):
        if shutil.which(cmd[0]):
            try:
                data = subprocess.run(cmd, capture_output=True, timeout=5).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            if data.startswith(b"\x89PNG"):
                with open(path, "wb") as f:
                    f.write(data)
                return True
    return False


# ---------------------------------------------------------------- macOS specifics (pyobjc ships with pywebview)
def _menu_bar_height():
    try:
        from AppKit import NSScreen
        s = NSScreen.mainScreen()
        f, v = s.frame(), s.visibleFrame()
        return int(f.size.height - (v.origin.y + v.size.height))
    except Exception:  # noqa: BLE001
        return 30


def _mac_window_setup(w):
    """No Dock icon, visible on every Space (like GTK stick())."""
    try:
        from AppKit import NSApp
        from PyObjCTools import AppHelper

        def f():
            NSApp.setActivationPolicy_(1)  # NSApplicationActivationPolicyAccessory
            nw = w.native
            nw = getattr(nw, "window", lambda: nw)() if not hasattr(nw, "setCollectionBehavior_") else nw
            nw.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))  # all spaces, stationary, fullscreen aux
        AppHelper.callAfter(f)
    except Exception as e:  # noqa: BLE001
        print("mac setup skipped:", e, file=sys.stderr, flush=True)


def _mac_activate(w):
    try:
        from AppKit import NSApp
        from PyObjCTools import AppHelper

        def f():
            NSApp.activateIgnoringOtherApps_(True)
            nw = w.native
            if hasattr(nw, "makeKeyAndOrderFront_"):
                nw.makeKeyAndOrderFront_(None)
        AppHelper.callAfter(f)
    except Exception:  # noqa: BLE001
        w.show()


def run(url):
    Board(url)
    webview.start(debug=bool(os.environ.get("CB_DEBUG")))

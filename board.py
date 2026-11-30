#!/usr/bin/env python3
"""claude-board widget: a small always-on-top window with the daemon's ui.html inside.

Linux with X11 + WebKit2GTK -> board_gtk (click-through outside the capsule via the X input shape).
macOS, or Linux without GTK (or CB_WIDGET=webview) -> board_webview (pywebview).
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import cbconfig  # noqa: E402

URL = f"http://127.0.0.1:{cbconfig.PORT}/ui" + ("#debug" if os.environ.get("CB_DEBUG") else "")


def _gtk_ok():
    if sys.platform == "darwin" or os.environ.get("CB_WIDGET") == "webview":
        return False
    if not os.environ.get("DISPLAY"):  # pure Wayland session: no X input shape
        return False
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        gi.require_version("GdkX11", "3.0")
        from gi.repository import Gtk, WebKit2, GdkX11  # noqa: F401
        return True
    except (ImportError, ValueError):
        return False


if __name__ == "__main__":
    if _gtk_ok():
        import board_gtk
        board_gtk.run(URL)
    else:
        try:
            import board_webview
        except ImportError as e:
            sys.exit(f"claude-board widget: {e}. Run ./install.sh (it installs pywebview), "
                     "or use the board in a browser: http://127.0.0.1:%d/ui" % cbconfig.PORT)
        board_webview.run(URL)

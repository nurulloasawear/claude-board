"""Linux (X11) widget: transparent always-on-top GTK window with ui.html in WebKit2GTK.

The window size never changes (WIN_W x screen height, transparent). When the capsule/panel size changes
only the X input shape changes: clicks outside it fall through to the window below. Reason: mutter does not
shrink the focused window (after the global hotkey).
"""
import json
import os

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk, WebKit2  # noqa: E402,F401  (GdkX11: get_xid)

import opener  # noqa: E402
from host import Host  # noqa: E402
from i18n import t  # noqa: E402

TOP = 6     # px from the top of the screen
WIN_W = 580  # window width is always this (panel 520 + shadow)
LEFT = 8    # px from the left edge


class Board(Gtk.Window, Host):
    def __init__(self, url):
        super().__init__(title="claude-board")
        self.url = url
        self.set_decorated(False)
        self.set_keep_above(True)
        self.stick()
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_app_paintable(True)
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.connect("destroy", Gtk.main_quit)
        self.connect("draw", self.on_draw)

        ucm = WebKit2.UserContentManager()
        ucm.register_script_message_handler("cb")
        ucm.connect("script-message-received::cb", self.on_msg)
        self.web = WebKit2.WebView.new_with_user_content_manager(ucm)
        self.web.set_background_color(Gdk.RGBA(0, 0, 0, 0))
        self.web.set_size_request(1, 1)  # let the window shrink down to the capsule
        st = self.web.get_settings()
        st.set_enable_developer_extras(bool(os.environ.get("CB_DEBUG")))
        self.web.connect("load-failed", self.on_load_failed)
        # right click: the browser menu (Back/Reload) is not wanted in the board
        self.web.connect("context-menu", lambda *_a: True)
        self.add(self.web)
        # WebKit does not reliably tell JS that the pointer left the window: forward GTK leave/enter ourselves
        self.web.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.web.connect("leave-notify-event", lambda _w, ev: self.js("hostLeave()", ev))
        self.web.connect("enter-notify-event", lambda _w, ev: self.js("hostEnter()", ev))
        self.connect("key-press-event", self.on_key)

        self.size = (260, 50)
        self.place()
        self.show_all()
        self.apply_shape()  # after realize too (the shape is applied to the X window)
        self.web.load_uri(self.url)

    # ---- Host interface
    def js(self, code, ev=None):
        if ev is not None and ev.detail == Gdk.NotifyType.INFERIOR:
            return False  # moving into a child widget - not a leave
        if os.environ.get("CB_DEBUG"):
            print("js:", code, flush=True)
        self.web.evaluate_javascript(code, -1, None, None, None, None, None)
        return False

    def set_size(self, w, h, _open):
        g = self.monitor_area()
        w = max(120, min(w, WIN_W))
        h = max(40, min(h, g.height - TOP))
        if (w, h) != self.size:
            self.size = (w, h)
            self.apply_shape()

    def is_focused(self):
        return self.is_active()

    def take_focus(self):
        self.present_with_time(Gtk.get_current_event_time() or 0)

    def pick_images(self):
        d = Gtk.FileChooserNative.new(t("pick_title"), self, Gtk.FileChooserAction.OPEN, t("pick_ok"), t("pick_cancel"))
        d.set_select_multiple(True)
        f = Gtk.FileFilter()
        f.set_name(t("images"))
        for mime in opener.IMG_MIME:
            f.add_mime_type(mime)
        d.add_filter(f)
        ok = d.run() == Gtk.ResponseType.ACCEPT
        paths = list(d.get_filenames()) if ok else []
        d.destroy()
        return paths

    def paste_image(self, key):
        """Read the clipboard ASYNCHRONOUSLY: wait_for_image() froze the whole GTK loop (the panel) when the
        clipboard owner was slow or not answering."""
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)

        def on_uris(_c, uris, *_a):
            files = [GLib.filename_from_uri(u)[0] for u in (uris or []) if u.startswith("file://")]
            files = [f for f in files if opener.is_image(f)]

            def get():
                if not files:
                    raise ValueError(t("no_image"))
                return files
            self.attach_result(key, get)

        def on_image(_c, pix, *_a):
            if pix is None:
                cb.request_uris(on_uris)
            else:
                self.attach_result(key, lambda: [save_pixbuf(pix)])
        cb.request_image(on_image)

    # ---- GTK
    def monitor_area(self):
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        return mon.get_workarea()

    def place(self):
        g = self.monitor_area()
        self.resize(WIN_W, g.height - TOP)
        self.move(g.x + LEFT, g.y + TOP)  # top left corner
        self.apply_shape()

    @staticmethod
    def on_draw(_w, cr):
        # clear the transparent window before every draw (otherwise the last frame of a closed panel stays)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        return False

    def apply_shape(self):
        w, h = self.size
        self.input_shape_combine_region(cairo.Region(cairo.RectangleInt(0, 0, min(w, WIN_W), h)))
        self.queue_draw()

    def on_key(self, _w, ev):
        # Esc does not always reach WebKit (an input method may eat it) - catch it at GTK level
        if ev.keyval == Gdk.KEY_Escape:
            self.js("hostEsc()")
        return False

    def on_load_failed(self, *_a):
        # the daemon may not be up yet - retry in 2 seconds
        GLib.timeout_add(2000, self._reload)
        return True

    def _reload(self):
        self.web.load_uri(self.url)
        return False

    def on_msg(self, _ucm, res):
        try:
            val = res.get_js_value() if hasattr(res, "get_js_value") else res
            m = json.loads(val.to_string())
        except (ValueError, AttributeError):
            return
        self.handle(m)


def save_pixbuf(img):
    """Clipboard image (screenshot, copied image) -> PNG in uploads/; returns its path."""
    path = opener.new_upload_path()
    img.savev(path, "png", [], [])
    return path


def run(url):
    Board(url)
    Gtk.main()

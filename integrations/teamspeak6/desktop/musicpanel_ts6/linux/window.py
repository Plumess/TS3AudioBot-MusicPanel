"""X11 window position, visibility and shortcuts for TeamSpeak 6."""

import os
from pathlib import Path

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk
from Xlib import X, XK, display, error
from ..ui.view import build_window, player_settings, set_dark_style, set_player_limits, set_player_status
from ..windowing.layout import FLOAT_MIN, FloatingGeometry, PanelVisibility, centered_player, fit_floating, placement
from ..windowing.theme import AppearanceTracker, chrome_points


MODIFIERS = X.ControlMask | X.ShiftMask


class Companion:
    def __init__(self, backend, profile, appearance, *, actions, on_quit):
        self.profile = profile
        self.geometry = FloatingGeometry(self.profile / "player-window.json")
        self.x = display.Display()
        self.root = self.x.screen().root
        self.atoms = {}
        self.anchor = None
        self.visibility = PanelVisibility()
        self.grabbed = self.key_latched = False
        self.last_key_release = None
        self.tracker = AppearanceTracker()
        self.sample_after = 0
        self.appearance = appearance
        self.key = self.x.keysym_to_keycode(XK.string_to_keysym("m"))
        # Include the usual Caps Lock and Num Lock modifier combinations.
        self.masks = [MODIFIERS | mask for mask in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)]
        self.backend = backend
        self.window, self.view = build_window(self.backend, self.close_panel, self.on_window_key)
        self.window.connect("destroy", lambda _: self.backend.stop.set())
        self.window.realize()
        self.window.connect("configure-event", self.update_limits)
        self.win_id = GdkX11.X11Window.get_xid(self.window.get_window())
        player_settings(self.view, self.appearance, self.change_appearance, on_quit, actions)
        self.apply_appearance(self.appearance == "dark")
        self.xwatch = GLib.io_add_watch(self.x.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, self.on_xinput)
        self.timer = GLib.timeout_add(80, self.tick)

    def open_player(self):
        self.anchor = self.ts6_window(self.active_window())
        if not self.anchor:
            self.anchor = next((candidate for wid in self.prop(self.root, "_NET_CLIENT_LIST")
                                if (candidate := self.ts6_window(int(wid))) is not None), None)
        self.sync()
        self.show_player()
        self.window.present()

    def close(self):
        self.record_frame()
        self.geometry.save()
        self.set_grab(False)
        GLib.source_remove(self.timer)
        GLib.source_remove(self.xwatch)
        self.x.close()
        self.window.destroy()

    def atom(self, key):
        atom = self.atoms.get(key)
        if atom is None:
            atom = self.atoms[key] = self.x.intern_atom(key)
        return atom

    def prop(self, window, key):
        try:
            value = window.get_full_property(self.atom(key), X.AnyPropertyType)
            return value.value if value else ()
        except error.BadWindow:
            return ()

    def active_window(self):
        active = self.prop(self.root, "_NET_ACTIVE_WINDOW")
        return int(active[0]) if len(active) and active[0] else None

    def ts6_window(self, wid):
        if not wid:
            return None
        window = self.x.create_resource_object("window", wid)
        pid = self.prop(window, "_NET_WM_PID")
        try:
            if not len(pid) or Path(os.readlink(f"/proc/{pid[0]}/exe")).name != "TeamSpeak":
                return None
            rect = window.get_geometry()
            if rect.width >= 500 and rect.height >= 350:
                return window
        except (error.BadWindow, error.BadDrawable, OSError):
            pass
        return None

    def set_grab(self, want):
        if self.grabbed == want:
            return
        trap = error.CatchError(error.BadAccess)
        for mask in self.masks:
            if want:
                self.root.grab_key(self.key, mask, False, X.GrabModeAsync, X.GrabModeAsync, onerror=trap)
            else:
                self.root.ungrab_key(self.key, mask)
        self.x.sync()
        self.grabbed = want
        if want and trap.get_error():
            print("Shortcut unavailable in this desktop", flush=True)
            self.set_grab(False)

    def tick(self):
        if self.key_latched:
            keys = self.x.query_keymap()
            self.key_latched = bool(keys[self.key // 8] & (1 << (self.key % 8)))
        self.on_xinput(None, None)
        self.sync()
        return True

    def on_xinput(self, _source, _condition):
        while self.x.pending_events():
            event = self.x.next_event()
            if event.type == X.KeyRelease and event.detail == self.key:
                self.last_key_release = event.time
                self.key_latched = False
            elif event.type == X.KeyPress and event.detail == self.key:
                if not self.key_latched and event.time != self.last_key_release:
                    self.sync(toggle=True)
                self.key_latched = True
        return True

    def on_window_key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close_panel()
            return True
        return False

    def close_panel(self, *_):
        self.visibility.auto_hidden = False
        self.collapse()

    def collapse(self):
        self.record_frame()
        self.geometry.save()
        self.window.iconify()

    def sync(self, toggle=False):
        active = self.active_window()
        current = self.ts6_window(active) if active != self.win_id else None
        if current and (not self.anchor or current.id != self.anchor.id):
            self.anchor = current
            self.tracker.reset_candidate()
        if current:
            self.track_appearance(current)
        player = active == self.win_id
        self.set_grab(bool(current or player))
        set_player_status(self.view)
        shown = self.window.is_visible() and not self.window.get_window().get_state() & Gdk.WindowState.ICONIFIED
        action = self.visibility.update(shown, current is not None, player, toggle)
        if action == "collapse":
            self.collapse()
        elif action == "open":
            self.show_player()
        elif shown:
            self.record_frame()
            self.geometry.save(GLib.get_monotonic_time())

    def show_player(self):
        location = self.initial_position()
        if location:
            x, y, width, height = location
            self.window.move(x, y)
            self.window.resize(width, height)
            self.window.show()
            self.window.deiconify()
            self.window.move(x, y)
            self.window.get_window().raise_()

    def record_frame(self):
        if self.window.is_visible():
            window = self.window.get_window()
            if not window.get_state() & Gdk.WindowState.ICONIFIED:
                self.geometry.observe((*self.window.get_position(), *self.window.get_size()), GLib.get_monotonic_time())

    def apply_appearance(self, dark):
        set_dark_style(self.window, dark)
        self.view.set_dark(dark)
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", dark)

    def change_appearance(self, mode):
        self.appearance = mode
        self.tracker.reset_candidate()
        if self.appearance != "auto" or self.tracker.observed is not None:
            self.apply_appearance(self.tracker.observed if self.appearance == "auto" else self.appearance == "dark")
        try:
            self.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
            (self.profile / "appearance").write_text(self.appearance + "\n", encoding="ascii")
        except OSError:
            pass

    def track_appearance(self, window):
        now = GLib.get_monotonic_time()
        if self.appearance != "auto" or now < self.sample_after:
            return
        self.sample_after = now + 500_000
        foreign = GdkX11.X11Window.foreign_new_for_display(self.window.get_display(), window.id)
        if foreign is None:
            return
        samples = []
        for x, y in chrome_points((0, 0, foreign.get_width(), foreign.get_height())):
            pix = Gdk.pixbuf_get_from_window(foreign, x, y, 1, 1)
            if pix is not None:
                samples.append(tuple(pix.get_pixels()[:3]))
        dark = self.tracker.feed(samples)
        if dark is not None and dark != self.view.dark:
            self.apply_appearance(dark)

    def update_limits(self, window, _event):
        monitor = window.get_display().get_monitor_at_window(window.get_window())
        if monitor:
            self.player_work_area(monitor)
        return False

    def player_work_area(self, monitor):
        work = monitor.get_workarea()
        minimum = set_player_limits(self.window, self.view, (work.width, work.height))
        return (work.x, work.y, work.x + work.width, work.y + work.height), minimum

    def initial_position(self):
        display = self.window.get_display()
        if self.geometry.position:
            x, y, width, height = self.geometry.position
            monitor = display.get_monitor_at_point(x + width // 2, y + height // 2)
            work, minimum = self.player_work_area(monitor)
            return fit_floating(self.geometry.position, work, minimum)
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        work, _ = self.player_work_area(monitor)
        fallback = centered_player(work)
        if not self.anchor:
            return fallback
        try:
            rect = self.anchor.get_geometry()
            origin = self.root.translate_coords(self.anchor, 0, 0)
            extents = self.prop(self.anchor, "_NET_FRAME_EXTENTS")
            left, right, top, bottom = extents if len(extents) == 4 else (0, 0, 0, 0)
        except (error.BadWindow, error.BadDrawable):
            return fallback
        x, y = origin.x - left, origin.y - top
        edge = origin.x + rect.width + right
        end = origin.y + rect.height + bottom
        scale = max(1, self.window.get_scale_factor())
        monitor = display.get_monitor_at_point((x + rect.width // 2) // scale, (y + rect.height // 2) // scale)
        work, _ = self.player_work_area(monitor)

        def measure(width):
            self.view.adapt(width)
            return max(FLOAT_MIN[1], self.view.get_preferred_height_for_width(width)[1] + 56)

        logical = tuple(value // scale for value in (x, y, edge, end))
        return placement(logical, work, measure) or centered_player(work)

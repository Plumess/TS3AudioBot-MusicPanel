"""Win32 window policy; GTK controls and gateway client are shared with Linux."""

import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
from math import ceil
import ntpath
import os
import threading
import winreg


user = C.WinDLL("user32", use_last_error=True)
kernel = C.WinDLL("kernel32", use_last_error=True)
dwm = C.WinDLL("dwmapi")
gdi = C.WinDLL("gdi32")


def api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


class Monitor(C.Structure):
    _fields_ = [("size", W.DWORD), ("area", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]


foreground = api(user, "GetForegroundWindow", W.HWND)
ancestor = api(user, "GetAncestor", W.HWND, W.HWND, W.UINT)
process_id = api(user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
open_process = api(kernel, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
close_handle = api(kernel, "CloseHandle", W.BOOL, W.HANDLE)
image_path = api(kernel, "QueryFullProcessImageNameW", W.BOOL,
                 W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD))
rectangle = api(user, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
find_window = api(user, "FindWindowExW", W.HWND, W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR)
enum_callback = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
enum_windows = api(user, "EnumWindows", W.BOOL, enum_callback, W.LPARAM)
show_window = api(user, "ShowWindow", W.BOOL, W.HWND, C.c_int)
set_foreground = api(user, "SetForegroundWindow", W.BOOL, W.HWND)
window_at_point = api(user, "WindowFromPoint", W.HWND, W.POINT)
get_screen_dc = api(user, "GetDC", W.HDC, W.HWND)
release_screen_dc = api(user, "ReleaseDC", C.c_int, W.HWND, W.HDC)
pixel = api(gdi, "GetPixel", W.COLORREF, W.HDC, C.c_int, C.c_int)
set_window_pos = api(user, "SetWindowPos", W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
set_dwm_attribute = api(dwm, "DwmSetWindowAttribute", C.c_long, W.HWND, W.DWORD, C.c_void_p, W.DWORD)
minimized = api(user, "IsIconic", W.BOOL, W.HWND)
visible = api(user, "IsWindowVisible", W.BOOL, W.HWND)
monitor_near = api(user, "MonitorFromWindow", W.HANDLE, W.HWND, W.DWORD)
monitor_at = api(user, "MonitorFromRect", W.HANDLE, C.POINTER(W.RECT), W.DWORD)
monitor_info = api(user, "GetMonitorInfoW", W.BOOL, W.HANDLE, C.POINTER(Monitor))
register = api(user, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
unregister = api(user, "UnregisterHotKey", W.BOOL, W.HWND, C.c_int)
peek = api(user, "PeekMessageW", W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)

PER_MONITOR_V2 = C.c_void_p(-4)
NO_ACTIVATE = 0x0010
NO_OWNER_ZORDER = 0x0200
SHOW_WITHOUT_ACTIVATION = 4

try:
    api(user, "SetProcessDpiAwarenessContext", W.BOOL, W.HANDLE)(PER_MONITOR_V2)
except AttributeError:
    pass

try:
    set_thread_dpi = api(user, "SetThreadDpiAwarenessContext", W.HANDLE, W.HANDLE)
    window_dpi = api(user, "GetDpiForWindow", W.UINT, W.HWND)
except AttributeError:
    set_thread_dpi = window_dpi = None

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from ..ui.view import build_window, player_settings, set_dark_style, set_player_density, set_player_status
from ..windowing.layout import FLOAT_MIN, FLOAT_WIDTH, FloatingGeometry, PanelVisibility, centered_player, fit_floating
from ..windowing.theme import AppearanceTracker, chrome_points
from .geometry import content_density, windows_placement


def pid_of(window):
    pid = W.DWORD()
    process_id(window, C.byref(pid))
    return pid.value


def native_handle(title):
    handle = None
    while True:
        handle = find_window(None, handle, None, title)
        if not handle or pid_of(handle) == os.getpid():
            return handle


def style_caption(handle, dark):
    if not handle:
        return
    # DWM ignores unsupported attributes, so older Windows keeps its ordinary title bar.
    for attr, value in ((20, int(dark)), (33, 3), (34, 0x6E5446 if dark else 0xC8BEB8),
                        (35, 0x2C1A12 if dark else 0xEBEBEB), (36, 0xFFF5ED if dark else 0x2C2119)):
        data = W.DWORD(value)
        set_dwm_attribute(handle, attr, C.byref(data), C.sizeof(data))


def system_dark():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def sample_client_chrome(anchor):
    with native_pixels():
        rect = bounds(anchor)
        dpi = (window_dpi(anchor) if window_dpi else 0) or 96
        screen = get_screen_dc(None) if rect else None
        if not screen:
            return []
        samples = []
        try:
            for x, y in chrome_points(rect, dpi / 96):
                hit = window_at_point(W.POINT(x, y))
                if not hit or ancestor(hit, 2) != anchor:
                    continue
                value = pixel(screen, x, y)
                if value != 0xFFFFFFFF:
                    samples.append((value & 255, (value >> 8) & 255, (value >> 16) & 255))
        finally:
            release_screen_dc(None, screen)
    return samples


def executable(pid):
    handle = open_process(0x1000, False, pid)
    if not handle:
        return ""
    try:
        buf = C.create_unicode_buffer(32768)
        size = W.DWORD(len(buf))
        return ntpath.basename(buf.value).lower() if image_path(handle, 0, buf, C.byref(size)) else ""
    finally:
        close_handle(handle)


def bounds(handle):
    rect = W.RECT()
    if rectangle(handle, C.byref(rect)):
        return rect.left, rect.top, rect.right, rect.bottom


def work_area(handle):
    monitor = Monitor(size=C.sizeof(Monitor))
    if handle and monitor_info(handle, C.byref(monitor)):
        work = monitor.work
        return work.left, work.top, work.right, work.bottom


@contextmanager
def native_pixels():
    # Do not let GDK's thread context virtualize Win32 screen coordinates.
    previous = set_thread_dpi(PER_MONITOR_V2) if set_thread_dpi else None
    try:
        yield
    finally:
        if previous:
            set_thread_dpi(previous)


class Hotkey:
    def __init__(self, callback):
        self.want = threading.Event()
        self.stop = threading.Event()
        self.roots = ()
        self.callback = callback
        threading.Thread(target=self.watch, daemon=True, name="win32-musicpanel-hotkey").start()

    def watch(self):
        enabled = False
        tick = W.MSG()
        while not self.stop.wait(.04):
            should = self.want.is_set()
            if should and not enabled:
                # Ctrl + Shift + M, never active while an unrelated app is focused.
                enabled = bool(register(None, 1, 0x4000 | 0x0002 | 0x0004, ord("M")))
                if not enabled:
                    self.stop.wait(.3)
            if enabled and not should:
                unregister(None, 1)
                enabled = False
            while peek(C.byref(tick), None, 0x0312, 0x0312, 1):
                if should and enabled:
                    root = ancestor(foreground(), 2)
                    if root and root in self.roots:
                        GLib.idle_add(self.dispatch, root)
        if enabled:
            unregister(None, 1)

    def dispatch(self, root):
        if root in self.roots and root == ancestor(foreground(), 2):
            self.callback(True)
        return GLib.SOURCE_REMOVE


class Companion:
    def __init__(self, backend, profile, appearance, *, actions, on_quit):
        self.backend = backend
        Gtk.Settings.get_default().set_property("gtk-font-name", "Segoe UI 9")
        self.window, self.view = build_window(self.backend, self.close_panel, self.on_window_key)
        self.handle = None
        self.tracker = AppearanceTracker()
        self.sample_after = 0
        self.set_appearance(appearance)
        self.window.connect("destroy", self.on_destroy)
        self.window.realize()
        self.anchor = None
        self.closed = False
        self.visibility = PanelVisibility()
        self.geometry = FloatingGeometry(profile / "player-window.json")
        player_settings(self.view, appearance, self.change_appearance, on_quit, actions)
        self.hotkey = Hotkey(self.sync)
        self.timer = GLib.timeout_add(80, self.tick)

    def close(self):
        self.read_frame()
        self.geometry.save()
        GLib.source_remove(self.timer)
        self.window.destroy()

    def on_window_key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close_panel()
            return True
        return False

    def close_panel(self, *_):
        self.visibility.auto_hidden = False
        self.collapse()

    def collapse(self):
        self.read_frame()
        self.geometry.save()
        self.window.iconify()

    def set_dark(self, dark):
        self.dark = dark
        set_dark_style(self.window, dark)
        style_caption(self.handle, dark)
        self.view.set_dark(dark)

    def set_appearance(self, mode):
        self.appearance = mode
        self.tracker.reset_candidate()
        observed = self.tracker.observed
        dark = (observed if observed is not None else system_dark()) if mode == "auto" else mode == "dark"
        self.apply_appearance(dark)

    def apply_appearance(self, dark):
        self.set_dark(dark)
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", dark)

    def change_appearance(self, mode):
        self.set_appearance(mode)
        if self.geometry.path:
            try:
                self.geometry.path.with_name("appearance").write_text(mode + "\n", encoding="ascii")
            except OSError:
                pass

    def track_appearance(self, root):
        now = GLib.get_monotonic_time()
        if self.appearance != "auto" or self.anchor != root or now < self.sample_after:
            return
        self.sample_after = now + 500_000
        dark = self.tracker.feed(sample_client_chrome(self.anchor))
        if dark is not None and dark != self.dark:
            self.apply_appearance(dark)

    def open_player(self):
        self.anchor = self.find_ts6()
        self.sync()
        self.show()
        self.window.present()

    @staticmethod
    def find_ts6():
        candidates = []

        @enum_callback
        def check(handle, _data):
            if visible(handle) and executable(pid_of(handle)) == "teamspeak.exe":
                with native_pixels():
                    rect = bounds(handle)
                if rect:
                    width, height = rect[2] - rect[0], rect[3] - rect[1]
                    if width >= 500 and height >= 350:
                        candidates.append((width * height, handle))
            return True

        enum_windows(check, 0)
        return max(candidates)[1] if candidates else None

    def on_destroy(self, *_):
        self.closed = True
        self.hotkey.stop.set()
        self.backend.stop.set()

    def tick(self):
        self.sync()
        return GLib.SOURCE_CONTINUE

    def sync(self, toggle=False):
        if self.closed:
            return GLib.SOURCE_REMOVE
        front = foreground()
        root = ancestor(front, 2) if front else None
        if root and root != self.anchor and executable(pid_of(root)) == "teamspeak.exe":
            with native_pixels():
                rect = bounds(root)
            if rect and rect[2] - rect[0] >= 500 and rect[3] - rect[1] >= 350:
                self.anchor = root
                self.tracker.reset_candidate()
        if root:
            self.track_appearance(root)
        ts6 = bool(root and root == self.anchor and not minimized(self.anchor))
        player = bool(root and root == self.handle)
        self.hotkey.roots = (self.anchor, self.handle)
        (self.hotkey.want.set if ts6 or player else self.hotkey.want.clear)()
        set_player_status(self.view)
        shown = self.window.is_visible() and self.handle and not minimized(self.handle)
        action = self.visibility.update(shown, ts6, player, toggle)
        if action == "collapse":
            self.collapse()
        elif action == "open":
            self.show()
        elif shown:
            self.read_frame()
            self.apply_density(self.handle)
            self.geometry.save(GLib.get_monotonic_time())
        return GLib.SOURCE_REMOVE

    def initial_position(self):
        with native_pixels():
            anchor = bounds(self.anchor) if self.anchor and visible(self.anchor) and not minimized(self.anchor) else None
            work = work_area(monitor_near(self.anchor, 2)) if anchor else work_area(monitor_at(C.byref(W.RECT()), 2))
            dpi = window_dpi(self.anchor) if anchor and window_dpi else 0
            if self.geometry.position:
                x, y, width, height = self.geometry.position
                rect = W.RECT(x, y, x + width, y + height)
                display = work_area(monitor_at(C.byref(rect), 2)) or work
                if display:
                    return fit_floating(self.geometry.position, display)
        if not work:
            return None
        gtk_scale = max(1, self.window.get_scale_factor())
        dpi = dpi or 96 * gtk_scale

        def measure(width):
            gtk_width = ceil(width * dpi / (96 * gtk_scale))
            self.view.adapt(gtk_width)
            height = self.view.get_preferred_height_for_width(gtk_width)[1]
            return max(FLOAT_MIN[1], ceil(height * gtk_scale * 96 / dpi) + 56)

        if not anchor:
            width, height = round(FLOAT_WIDTH * dpi / 96), round(FLOAT_MIN[1] * dpi / 96)
            return centered_player(work, width, height)
        return windows_placement(anchor, work, dpi, measure)

    def show(self):
        self.apply_density(self.anchor)
        position = self.initial_position()
        if not position:
            return
        if not self.handle:
            self.handle = native_handle(self.window.get_title())
        self.apply_position(position)
        self.window.show()
        if not self.handle:
            self.handle = native_handle(self.window.get_title())
        if self.handle and minimized(self.handle):
            show_window(self.handle, SHOW_WITHOUT_ACTIVATION)
        style_caption(self.handle, self.dark)
        minimum, work = self.apply_density(self.handle)
        if work:
            position = fit_floating(position, work, minimum)
        self.apply_position(position)
        if self.anchor and foreground() == self.handle:
            set_foreground(self.anchor)
        self.read_frame()

    def apply_density(self, handle):
        with native_pixels():
            dpi = window_dpi(handle) if handle and window_dpi else 0
            work = work_area(monitor_near(handle, 2)) if handle else None
        scale = max(1, self.window.get_scale_factor())
        density = content_density(dpi, scale)
        available = ((work[2] - work[0]) // scale, (work[3] - work[1]) // scale) if work else None
        minimum = set_player_density(self.window, self.view, density, self.window.get_allocated_width(), available)
        return tuple(value * scale for value in minimum), work

    def apply_position(self, position):
        with native_pixels():
            # Raise once on opening, using the normal window order (not HWND_TOPMOST).
            return self.handle and set_window_pos(
                self.handle, None, *position, NO_ACTIVATE | NO_OWNER_ZORDER)

    def read_frame(self):
        if not self.handle or not self.window.is_visible() or minimized(self.handle):
            return
        with native_pixels():
            rect = bounds(self.handle)
        if rect:
            x, y, right, bottom = rect
            self.geometry.observe((x, y, right - x, bottom - y), GLib.get_monotonic_time())

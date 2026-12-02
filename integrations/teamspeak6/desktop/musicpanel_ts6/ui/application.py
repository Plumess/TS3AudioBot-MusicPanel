"""Lifetime of the TS6 player shared by Windows and Linux."""

from gi.repository import Gtk

from ..remote_apps import AutoBot


class Application:
    def __init__(self, profile, load, save, companion_factory):
        try:
            appearance = (profile / "appearance").read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            appearance = "auto"
        if appearance not in ("auto", "dark", "light"):
            appearance = "auto"
        self.backend = AutoBot(load, save)
        self.companion = companion_factory(
            self.backend, profile, appearance,
            actions=(("重新连接 TeamSpeak", self.backend.retry.set),), on_quit=Gtk.main_quit)
        self.companion.open_player()

    def shutdown(self):
        self.backend.stop.set()
        self.companion.close()

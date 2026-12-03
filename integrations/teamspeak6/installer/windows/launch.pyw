"""MusicPanel Windows entry point. Loads only the bundled runtime."""

from pathlib import Path
from functools import partial
import os
import subprocess
import sys


APP = Path(__file__).resolve().parent
RUNTIME = APP.parent / "runtime"
PROFILE = Path(os.environ["LOCALAPPDATA"]) / "MusicPanel"
PROFILE.mkdir(parents=True, exist_ok=True)
os.environ["PATH"] = str(RUNTIME / "bin") + os.pathsep + os.environ.get("PATH", "")
os.environ["GI_TYPELIB_PATH"] = str(RUNTIME / "lib" / "girepository-1.0")
os.environ["PYGI_DLL_PATH"] = str(RUNTIME / "bin")
os.environ["XDG_DATA_DIRS"] = str(RUNTIME / "share")
os.environ["GTK_DATA_PREFIX"] = str(RUNTIME)
os.environ["GDK_BACKEND"] = "win32"
sys.path.insert(0, str(APP))
dlls = os.add_dll_directory(str(RUNTIME / "bin"))


def prepare_images():
    cache = PROFILE / "loaders.cache"
    loader = next((RUNTIME / "lib" / "gdk-pixbuf-2.0").glob("*/loaders/pixbufloader_svg.dll"))
    with cache.open("wb") as output:
        subprocess.run([str(RUNTIME / "bin" / "gdk-pixbuf-query-loaders.exe"), str(loader)],
                       stdout=output, stderr=subprocess.DEVNULL, timeout=8, check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    os.environ["GDK_PIXBUF_MODULE_FILE"] = str(cache)


def main():
    prepare_images()
    from musicpanel_ts6.windows.storage import existing_instance, load, save
    handle, already_running = existing_instance()
    if already_running:
        return
    import gi
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import PangoCairo
    from musicpanel_ts6.windows.fonts import panel_family
    from musicpanel_ts6.windows.window import Companion, Gtk
    from musicpanel_ts6.ui.application import Application
    family = panel_family(PangoCairo.FontMap.get_default(), APP / "fonts")
    Gtk.Settings.get_default().set_property("gtk-font-name", family + " 9")
    Gtk.Window.set_default_icon_from_file(str(APP / "musicpanel.png"))
    path = PROFILE / "remote-app.dat"
    application = Application(PROFILE, partial(load, path), partial(save, path), Companion)
    try:
        Gtk.main()
    finally:
        application.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        from ctypes import windll
        (PROFILE / "startup.log").write_text(type(error).__name__ + "\n", encoding="ascii", errors="replace")
        windll.user32.MessageBoxW(None, "MusicPanel 未能启动。请检查安装是否完整后重试。", "MusicPanel", 0x10)

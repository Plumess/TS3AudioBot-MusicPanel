"""Launch the native Linux/X11 MusicPanel client."""

from functools import partial
import json
import os
from pathlib import Path
import tempfile

from .window import Companion, Gtk
from ..ui.application import Application


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def save(path, data):
    fd, filename = tempfile.mkstemp(prefix=".connection-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
        os.replace(filename, path)
    finally:
        Path(filename).unlink(missing_ok=True)


def main():
    profile = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "musicpanel-ts6"
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    profile.chmod(0o700)
    path = profile / "remote-app.json"
    app = Application(profile, partial(load, path), partial(save, path), Companion)
    try:
        Gtk.main()
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()

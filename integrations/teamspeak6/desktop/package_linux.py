"""Package the standalone MusicPanel TS6 Linux client."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


DESKTOP = Path(__file__).resolve().parent
INTEGRATION = DESKTOP.parent
ROOT = INTEGRATION.parents[1]
VERSION_FILE = INTEGRATION / "VERSION"
VERSION = VERSION_FILE.read_text(encoding="ascii").strip()


if __name__ == "__main__":
    directory = ROOT / "dist/ts6"
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"MusicPanel-TS6-{VERSION}-Linux-x64.zip"
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.write(DESKTOP / "run-linux.sh", "run-linux.sh")
        archive.write(VERSION_FILE, "VERSION")
        for name in ("gateway_client.py", "remote_apps.py"):
            archive.write(DESKTOP / "musicpanel_ts6" / name, "musicpanel_ts6/" + name)
        for group in ("ui", "windowing", "linux"):
            for path in sorted((DESKTOP / "musicpanel_ts6" / group).glob("*.py")):
                archive.write(path, path.relative_to(DESKTOP))
        protocol = INTEGRATION / "protocol"
        for path in sorted((protocol / "musicpanel_protocol").glob("*.py")):
            archive.write(path, path.relative_to(protocol))
        archive.write(ROOT / "docs/ts6-client.md", "README.md")
        archive.write(ROOT / "LICENSE", "LICENSE")
    print(output)

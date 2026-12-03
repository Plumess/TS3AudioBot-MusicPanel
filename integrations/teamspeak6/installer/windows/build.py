"""Build the per-user Windows installer from a local MSYS2 UCRT64 installation."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import quote
from urllib.request import urlopen


HERE = Path(__file__).resolve().parent
INTEGRATION = HERE.parents[1]
DESKTOP = INTEGRATION / "desktop"
ROOT = INTEGRATION.parents[1]
VERSION = (INTEGRATION / "VERSION").read_text(encoding="ascii").strip()
FONT_COMMIT = "523d033d6cb47f4a80c58a35753646f5c3608a78"
FONT_FILES = {
    "NotoSansSC-VF.ttf": (
        "Sans/Variable/TTF/Subset/NotoSansSC-VF.ttf",
        "d68bafcb48a2707749396aa12bbbd833cb70401f3a9a689fd2902c7e0d295964",
    ),
    "NotoSansSC-LICENSE.txt": ("LICENSE", "6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2"),
}


def bundle_fonts(path):
    path.mkdir()
    for name, (source, digest) in FONT_FILES.items():
        with urlopen(f"https://raw.githubusercontent.com/notofonts/noto-cjk/{FONT_COMMIT}/{source}",
                     timeout=60) as response:
            payload = response.read(20_000_000)
        if sha256(payload).hexdigest() != digest:
            raise SystemExit(f"Unrecognized upstream Noto font asset: {name}")
        (path / name).write_bytes(payload)


def runtime_sources(manifest, database):
    installed = {}
    for desc in database.glob("mingw-w64-ucrt-x86_64-*/desc"):
        fields = {}
        for block in desc.read_text(encoding="utf-8").strip().split("\n\n"):
            key, _, value = block.partition("\n")
            fields[key] = value
        installed[fields["%NAME%"], fields["%VERSION%"]] = fields["%BASE%"]
    lines = [
        "MusicPanel TS6 for Windows: third-party runtime sources",
        "Unmodified MSYS2 UCRT64 runtime files. License texts: runtime/share/licenses/.",
        "Source tarballs: https://repo.msys2.org/mingw/sources/",
        "MusicPanel source: https://github.com/Plumess/TS3AudioBot-MusicPanel/tree/v" + VERSION,
        "Noto Sans SC, SIL Open Font License 1.1 (app/fonts/NotoSansSC-LICENSE.txt):",
        "  https://github.com/notofonts/noto-cjk/tree/" + FONT_COMMIT,
        "",
    ]
    for line in manifest.splitlines():
        name, version = line.split()
        base = installed.get((name, version))
        if not base:
            raise SystemExit(f"No package base for the bundled {name} {version}")
        tarball = quote(f"{base}-{version.split(':')[-1]}.src.tar.zst", safe="")
        lines.extend((line, "  https://repo.msys2.org/mingw/sources/" + tarball,
                      "  https://packages.msys2.org/packages/" + quote(name, safe="")))
    return "\n".join(lines) + "\n"


def build(args, scratch):
    ucrt = args.ucrt64.resolve()
    payload, art = scratch / "payload", scratch / "art"
    art.mkdir()
    app = payload / "app"
    app.mkdir(parents=True)
    runtime = payload / "runtime"
    (runtime / "bin").mkdir(parents=True)
    if not (ucrt / "bin" / "libgtk-3-0.dll").is_file():
        raise SystemExit("GTK 3 was not found in the UCRT64 runtime")
    if not any(ucrt.glob("lib/python3.*/site-packages/websockets/legacy/client.py")):
        raise SystemExit("Python websockets was not found in the UCRT64 runtime")

    def magick(*command):
        subprocess.run((args.magick, *map(str, command)), check=True)

    shutil.copy2(HERE / "brand.png", art / "musicpanel.png")
    magick(art / "musicpanel.png", "-define", "icon:auto-resize=64,48,32,16", art / "musicpanel.ico")
    magick("-size", "164x314", "xc:#edf3fa", art / "musicpanel.png", "-gravity", "center",
           "-composite", f"BMP3:{art / 'welcome.bmp'}")
    for filename in ("musicpanel.png", "musicpanel.ico"):
        shutil.copy2(art / filename, app)
    shutil.copy2(HERE / "launch.pyw", app)
    shutil.copy2(ROOT / "LICENSE", payload / "License.txt")
    for name in ("ui", "windowing", "windows"):
        shutil.copytree(DESKTOP / "musicpanel_ts6" / name, app / "musicpanel_ts6" / name,
                        ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("gateway_client.py", "remote_apps.py"):
        shutil.copy2(DESKTOP / "musicpanel_ts6" / name, app / "musicpanel_ts6" / name)
    shutil.copytree(INTEGRATION / "protocol/musicpanel_protocol", app / "musicpanel_protocol",
                    ignore=shutil.ignore_patterns("__pycache__"))
    bundle_fonts(app / "fonts")

    for path in sorted((ucrt / "bin").glob("*.dll")):
        shutil.copy2(path, runtime / "bin")
    for name in ("python.exe", "pythonw.exe", "gdk-pixbuf-query-loaders.exe"):
        shutil.copy2(ucrt / "bin" / name, runtime / "bin")
    for path in (*sorted(ucrt.glob("lib/python3.*")), ucrt / "lib/girepository-1.0",
                 ucrt / "lib/gdk-pixbuf-2.0", ucrt / "etc",
                 *(ucrt / "share" / part for part in ("icons", "licenses", "glib-2.0"))):
        if path.is_dir():
            shutil.copytree(path, runtime / path.relative_to(ucrt),
                            ignore=shutil.ignore_patterns("__pycache__", "test", "tests", "*.a",
                                                          "idlelib", "tkinter", "ensurepip", "*.h"))
    if sys.platform == "win32":
        env = dict(os.environ, PATH=str(runtime / "bin") + os.pathsep + os.environ.get("PATH", ""),
                   GI_TYPELIB_PATH=str(runtime / "lib/girepository-1.0"), PYGI_DLL_PATH=str(runtime / "bin"))
        subprocess.run((str(runtime / "bin/python.exe"), "-B", "-E", "-s", str(HERE / "verify_font.py"),
                        str(payload)), env=env, check=True, timeout=30)
    manifest = args.packages.read_text(encoding="utf-8").strip()
    if not manifest or not (runtime / "share/licenses").is_dir():
        raise SystemExit("Supply the runtime package manifest and installed license texts")
    notice = runtime_sources(manifest, args.package_db)
    (payload / "Third-party.txt").write_text(notice, encoding="utf-8")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"MusicPanel-TS6-{VERSION}-Windows-x64.exe"
    subprocess.run((args.makensis, f"-DART={art}", f"-DPAYLOAD={payload}", f"-DOUTPUT={path}",
                    f"-DVERSION={VERSION}", str(HERE / "MusicPanel.nsi")), check=True)
    (output / f"MusicPanel-TS6-{VERSION}-Windows-runtime-sources.txt").write_text(notice, encoding="utf-8")
    print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ucrt64", type=Path, required=True)
    parser.add_argument("--packages", type=Path, required=True, help="UCRT64 pacman -Q output")
    parser.add_argument("--package-db", type=Path, required=True, help="Local pacman database directory")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/ts6")
    parser.add_argument("--magick", default="magick")
    parser.add_argument("--makensis", default="makensis")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="musicpanel-build-") as directory:
        build(args, Path(directory))


if __name__ == "__main__":
    main()

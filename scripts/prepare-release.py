#!/usr/bin/env python3
"""Check a matched set of client/server assets and create a release manifest."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import re
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent.parent


def version(integration):
    value = (ROOT / "integrations" / integration / "VERSION").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", value, re.ASCII):
        raise ValueError(f"Invalid {integration} version: {value}")
    return value


def manifest(directory, tag=None):
    ts3, ts6 = version("teamspeak3"), version("teamspeak6")
    if ts3 != ts6:
        raise ValueError("The TS3 and TS6 releases must use the same version")
    if tag is not None and tag != f"v{ts6}":
        raise ValueError(f"Release tag must match the MusicPanel version (v{ts6})")
    runtime_notice = f"MusicPanel-TS6-{ts6}-Windows-runtime-sources.txt"
    expected = {
        f"MusicPanel-{ts3}-windows-x64.ts3_plugin": {"package.ini", "plugins/music_seek.dll"},
        f"MusicPanel-{ts3}-linux-amd64.ts3_plugin": {"package.ini", "plugins/music_seek.so"},
        f"MusicPanel-TS6-{ts6}-Windows-x64.exe": None,
        runtime_notice: None,
        f"MusicPanel-TS6-{ts6}-Linux-x64.zip": {"README.md", "VERSION", "run-linux.sh"},
        "MusicSeekStock.dll": None,
        "MusicPanelGateway.dll": None,
        "MusicPanel-TS6-Gateway.zip": {"gateway/gateway.sh", "gateway/DIRECT_TLS_V2"},
        "install-server.py": None,
    }
    entries = {path.name: path for path in directory.iterdir() if path.name != "SHA256SUMS"}
    if entries.keys() != expected.keys():
        missing, unexpected = sorted(expected.keys() - entries.keys()), sorted(entries.keys() - expected.keys())
        raise ValueError(f"Release assets do not match: missing {missing}, unexpected {unexpected}")
    lines = []
    for name, path in sorted(entries.items()):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{name} must be a regular file")
        if name == runtime_notice:
            notice = path.read_text(encoding="utf-8")
            if (f"tree/v{ts6}" not in notice or ".src.tar.zst" not in notice
                    or "mingw-w64-ucrt-x86_64-gtk3" not in notice or "NotoSansSC-LICENSE.txt" not in notice):
                raise ValueError(f"{name} is missing bundled runtime source information")
        elif name == "install-server.py":
            if path.read_bytes() != (ROOT / "scripts" / name).read_bytes():
                raise ValueError(f"{name} differs from the release source")
        elif expected[name] is None:
            with path.open("rb") as source:
                if source.read(2) != b"MZ":
                    raise ValueError(f"{name} is not a Windows executable or DLL")
        else:
            with ZipFile(path) as archive:
                if not expected[name] <= set(archive.namelist()) or archive.testzip() is not None:
                    raise ValueError(f"{name} is incomplete or damaged")
                if name.endswith(".ts3_plugin"):
                    meta = archive.read("package.ini").decode("utf-8")
                    if f"Version = {ts3}" not in meta.splitlines():
                        raise ValueError(f"{name} contains the wrong TS3 package version")
                if name == f"MusicPanel-TS6-{ts6}-Linux-x64.zip":
                    if archive.read("VERSION").decode("ascii").strip() != ts6:
                        raise ValueError(f"{name} contains the wrong TS6 package version")
        lines.append(f"{sha256(path.read_bytes()).hexdigest()}  {name}\n")
    (directory / "SHA256SUMS").write_text("".join(lines), encoding="ascii")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("--tag")
    options = parser.parse_args()
    manifest(options.assets, options.tag)


if __name__ == "__main__":
    main()

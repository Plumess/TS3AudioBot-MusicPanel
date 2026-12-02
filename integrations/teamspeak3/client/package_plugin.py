"""Package a release build in TeamSpeak's native addon installer format."""

import argparse
from pathlib import Path
import struct
import zipfile


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
VERSION = (ROOT.parent / "VERSION").read_text(encoding="ascii").strip()
TARGETS = {
    "linux-amd64": ("linux_amd64", "music_seek.so"),
    "windows-x64": ("win64", "music_seek.dll"),
}


def valid_binary(target, data):
    if target == "linux-amd64":
        return data[:6] == b"\x7fELF\x02\x01" and data[16:20] == b"\x03\x00\x3e\x00"
    if data[:2] != b"MZ" or len(data) < 64:
        return False
    offset, = struct.unpack_from("<I", data, 60)
    return data[offset:offset + 6] == b"PE\0\0\x64\x86"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=TARGETS)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--output", type=Path, default=REPO / "dist" / "ts3")
    args = parser.parse_args()
    binary = args.binary.read_bytes()
    if not valid_binary(args.target, binary):
        parser.error(f"{args.binary} is not a {args.target} plugin binary")

    platform, filename = TARGETS[args.target]
    manifest = (
        "Name = MusicPanel\r\n"
        "Type = Plugin\r\n"
        "Author = Plumess\r\n"
        f"Version = {VERSION}\r\n"
        f"Platforms = {platform}\r\n"
        'Description = "Music controls on supported TeamSpeak bot profiles."\r\n'
    )
    args.output.mkdir(parents=True, exist_ok=True)
    package = args.output / f"MusicPanel-{VERSION}-{args.target}.ts3_plugin"
    member = zipfile.ZipInfo(f"plugins/{filename}")
    member.compress_type = zipfile.ZIP_DEFLATED
    member.external_attr = 0o100644 << 16
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("package.ini", manifest)
        archive.write(REPO / "LICENSE", "LICENSE")
        archive.writestr(member, binary)
    print(package)


if __name__ == "__main__":
    main()

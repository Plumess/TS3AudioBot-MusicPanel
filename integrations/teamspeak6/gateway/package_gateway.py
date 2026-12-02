"""Package the standalone TS6 gateway for GitHub Releases."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def main():
    output = ROOT / "dist/server/MusicPanel-TS6-Gateway.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    files = (
        HERE / "gateway.sh",
        *sorted((HERE / "musicpanel_gateway").glob("*.py")),
        *sorted((HERE.parent / "protocol/musicpanel_protocol").glob("*.py")),
    )
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(HERE.parent))
        archive.write(ROOT / "LICENSE", "LICENSE")
        archive.writestr("gateway/LOCAL_SOCKET_V1", "1\n")
        archive.writestr("gateway/DIRECT_TLS_V2", "2\n")
    print(output)


if __name__ == "__main__":
    main()

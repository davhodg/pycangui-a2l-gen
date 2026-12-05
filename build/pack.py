# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""Pack the plugin as the zip pycangui installs, and write plugins.json for a release.

    python build/pack.py                     the zip, in dist/, from a2lgen/bin as it is
    python build/pack.py v0.1                the zip, refused unless the tag is VERSION
    python build/pack.py --list ZIP          plugins.json written for ZIP, a release's zip

One zip for Windows, Linux and macOS, on x86-64 and ARM64: it carries a2ltool
for each, and the plugin runs the one for the computer it is on. The CI builds
each on its own kind of runner and packs them when a tag v<VERSION> is pushed.

The zip is not the same from one build to the next -- compilers stamp what
they make -- so plugins.json is written from the zip the release has, once it
has it:

    gh release download v0.1 --pattern "*.zip" --dir dist
    python build/pack.py --list dist/a2lgen-0.1.zip
"""

import ast
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "a2lgen"
FOLDER = ROOT / NAME
LISTING = ROOT / "plugins.json"
#: Where a release's zip is, for plugins.json.
RELEASE = "https://github.com/davhodg/pycangui-a2l-gen/releases/download/v{version}/{zip}"
PAGE = "https://github.com/davhodg/pycangui-a2l-gen"
#: The programs the plugin carries, for each system and processor: as
#: a2lgen/a2ltool.py names them, the Mac's one program serving both kinds.
PROGRAMS = (
    "bin/a2ltool-x86_64.exe",
    "bin/a2ltool-arm64.exe",
    "bin/a2ltool-linux-x86_64",
    "bin/a2ltool-linux-arm64",
    "bin/a2ltool-macos",
)
#: a2ltool's licence, beside it in bin.
LICENCES = ("bin/a2ltool-LICENSE-MIT", "bin/a2ltool-LICENSE-APACHE")
#: The plugin's own licence and notice, beside it in the zip.
LEGAL = ("LICENSE", "NOTICE")
EPOCH = (1980, 1, 1, 0, 0, 0)


def read_info() -> dict:
    """NAME, VERSION, API_VERSION and DESCRIPTION, read out of plugin.py without running it."""
    tree = ast.parse((FOLDER / "plugin.py").read_text(encoding="utf-8"))
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                continue
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = value
    return found


def add(archive: zipfile.ZipFile, name: str, data: bytes, mode: int = 0o644) -> None:
    member = zipfile.ZipInfo(f"{NAME}/{name}", EPOCH)
    member.compress_type = zipfile.ZIP_DEFLATED
    member.create_system = 3  # Unix, so pycangui keeps the programs' executable bit
    member.external_attr = mode << 16
    archive.writestr(member, data)


def text(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def pack(dest: Path) -> Path:
    missing = [name for name in (*PROGRAMS, *LICENCES) if not (FOLDER / name).is_file()]
    if missing:
        sys.exit(f"Not built: {', '.join(missing)}. Each program is built on its own system.")
    sources = sorted(
        path
        for path in FOLDER.rglob("*.py")
        if "__pycache__" not in path.parts and "bin" not in path.relative_to(FOLDER).parts
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w") as archive:
        for path in sources:
            add(archive, path.relative_to(FOLDER).as_posix(), text(path))
        for name in PROGRAMS:
            add(archive, name, (FOLDER / name).read_bytes(), 0o755)
        for name in LICENCES:
            add(archive, name, text(FOLDER / name))
        for name in LEGAL:
            add(archive, name, text(ROOT / name))
    return dest


def entry(zip_path: Path, info: dict) -> dict:
    version = str(info["VERSION"])
    return {
        "name": NAME,
        "title": info.get("NAME", NAME),
        "description": info["DESCRIPTION"],
        "version": version,
        "api_version": int(info.get("API_VERSION", 1)),
        "url": RELEASE.format(version=version, zip=zip_path.name),
        "sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
        "page": PAGE,
    }


def main(args: list[str]) -> int:
    info = read_info()
    version = str(info["VERSION"])
    if "--list" in args:
        released = Path(args[args.index("--list") + 1])
        if released.name != f"{NAME}-{version}.zip":
            print(f"{released.name} is not the zip for VERSION {version}.", file=sys.stderr)
            return 1
        with zipfile.ZipFile(released) as archive:
            names = set(archive.namelist())
        if not {f"{NAME}/{program}" for program in PROGRAMS} <= names:
            print(f"{released.name} does not carry a2ltool for every system.", file=sys.stderr)
            return 1
        listing = {"format": 1, "plugins": [entry(released, info)]}
        LISTING.write_text(json.dumps(listing, indent=2) + "\n", encoding="utf-8")
        print(LISTING)
        return 0
    tag = next((a for a in args if not a.startswith("--")), None)
    if tag is not None and tag.removeprefix("v") != version:
        print(f"Tag {tag} is not the plugin's VERSION, {version}.", file=sys.stderr)
        return 1
    print(pack(ROOT / "dist" / f"{NAME}-{version}.zip"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

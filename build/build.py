# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""Build a2ltool from its submodule and put it in the plugin's bin folder.

    python build/build.py

a2ltool is built from external/a2ltool, at the release the submodule is pinned
to, with the versions of its crates its Cargo.lock names (``--locked``). On
macOS it is built for Apple silicon and for Intel and the two joined into one
program with lipo, so one plugin runs on either; the two targets must be
installed (``rustup target add aarch64-apple-darwin x86_64-apple-darwin``).

What is built must run on any computer of its kind, not just the one it was
built on. On Windows the C runtime is linked in (``crt-static``), so no Visual
C++ redistributable is needed; on Linux it is built against musl and linked
statically, so it does not depend on the glibc of the system that built it
(``rustup target add x86_64-unknown-linux-musl``, or ``aarch64-unknown-linux-musl``
on ARM). macOS has its runtime on every Mac.

Windows and Linux programs are built for the processor of the computer that
builds them, x86-64 or ARM64, and named for it: the CI builds each on its own
kind of runner.

Cargo's output goes to build/target rather than into the submodule, which stays
as it was checked out. a2ltool's two licence files go into bin beside it: the
plugin carries a2ltool, so it carries its licence.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "external" / "a2ltool"
TARGET = ROOT / "build" / "target"
BIN = ROOT / "a2lgen" / "bin"
#: The program's name in bin, for each system and processor: as a2lgen/a2ltool.py has it.
PROGRAMS = {
    ("win32", "x86_64"): "a2ltool-x86_64.exe",
    ("win32", "arm64"): "a2ltool-arm64.exe",
    ("linux", "x86_64"): "a2ltool-linux-x86_64",
    ("linux", "arm64"): "a2ltool-linux-arm64",
    ("darwin", "x86_64"): "a2ltool-macos",
    ("darwin", "arm64"): "a2ltool-macos",
}
#: A target triple's processor, as the names say it.
ARCHES = {"x86_64": "x86_64", "aarch64": "arm64"}
#: Both kinds of Mac, joined into one program.
MAC_TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin")
LICENCES = ("LICENSE-MIT", "LICENSE-APACHE")


def cargo(*args: str, rustflags: str = "") -> None:
    command = [
        "cargo",
        "build",
        "--release",
        "--locked",
        "--manifest-path",
        str(SOURCE / "Cargo.toml"),
    ]
    env = {**os.environ, "CARGO_TARGET_DIR": str(TARGET)}
    if rustflags:
        # With --target given, these apply to the program only, not to the build
        # scripts and macros cargo runs on this computer.
        env["RUSTFLAGS"] = rustflags
    subprocess.run([*command, *args], check=True, env=env)


def host() -> str:
    """The target triple of this computer, as rustc gives it."""
    about = subprocess.run(["rustc", "-vV"], check=True, capture_output=True, text=True).stdout
    return next(
        line.split(":", 1)[1].strip() for line in about.splitlines() if line.startswith("host:")
    )


def name_in_bin(target: str, system: str = sys.platform) -> str:
    """What the program built for ``target`` is called in bin."""
    arch = ARCHES.get(target.split("-")[0])
    if (system, arch) not in PROGRAMS:
        sys.exit(f"a2lgen carries no a2ltool for {target}")
    return PROGRAMS[(system, arch)]


def build() -> tuple[Path, str]:
    """Build it, and answer where the program is and its name in bin."""
    if sys.platform == "darwin":
        built = []
        for target in MAC_TARGETS:
            cargo("--target", target)
            built.append(TARGET / target / "release" / "a2ltool")
        joined = TARGET / "a2ltool-universal"
        subprocess.run(["lipo", "-create", "-output", str(joined), *map(str, built)], check=True)
        return joined, name_in_bin(host())
    target = host()
    if sys.platform == "win32":
        cargo("--target", target, rustflags="-C target-feature=+crt-static")
        return TARGET / target / "release" / "a2ltool.exe", name_in_bin(target)
    target = target.replace("-gnu", "-musl")
    cargo("--target", target)
    return TARGET / target / "release" / "a2ltool", name_in_bin(target)


def main() -> int:
    if not (SOURCE / "Cargo.toml").is_file():
        sys.exit("external/a2ltool is empty: git submodule update --init")
    program, name = build()
    BIN.mkdir(parents=True, exist_ok=True)
    placed = BIN / name
    shutil.copy2(program, placed)
    placed.chmod(placed.stat().st_mode | 0o755)
    for name in LICENCES:
        shutil.copy2(SOURCE / name, BIN / f"a2ltool-{name}")
    print(placed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
